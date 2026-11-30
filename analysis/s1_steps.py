"""Per-step table of S1 runs from the files in results/ (Prometheus exports, 1 s resolution).

For each step (k6 tag `stage`): achieved rate (2xx) and error rate (non-2xx incl. status 0 = timeout or connection
error) as all per-second samples of the step's 5 s rate series summed and divided by the step length (each request
appears in five consecutive windows with weight 1/5, so the sum restores the request count; a mean over a trimmed
window underestimates it by ~10 % at the step edges), client p99 as the median and max of the 5 s-window p99 values inside the step, dropped iterations in the
step, mean in-flight requests and CPU of the SUT. The first TRIM_S seconds of a step are skipped, so the 5 s
rate windows do not mix two steps.

When k6_summary.json has per-step submetrics (s1_baseline.js thresholds, D20), the step's request count, error
rate and p99 come from there exactly (columns k6_*); the Prometheus-derived columns stay for older runs.
The saturation point per run follows D21: the highest step before the first one with achieved rate < 95 % of the
target, error rate > 1 % or p99 > 3 x the first step's p99.

  python analysis/s1_steps.py results/2026-11-17_pilot-s1-explore
Writes analysis/output/<series_id>/s1_steps.csv and s1_saturation.csv (results/README.md: derived data never goes
into results/).
"""

from __future__ import annotations

import csv
import json
import statistics
import sys
from collections import defaultdict
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
TRIM_S = 5
MIN_ACHIEVED = 0.95
MAX_ERR = 0.01
MAX_P99_FACTOR = 3
MAX_DROPPED_FRACTION = 0.001


def series_csv(run: Path, name: str) -> list[dict]:
    p = run / "prom" / f"{name}.csv"
    if not p.exists():
        return []
    return [r for r in csv.DictReader(p.open(encoding="utf-8")) if r["value"] not in ("NaN", "")]


def by_epoch(rows: list[dict]) -> dict[float, float]:
    out: dict[float, float] = defaultdict(float)
    for r in rows:
        out[float(r["epoch"])] += float(r["value"])
    return out


def window_values(series: dict[float, float], start: float, end: float) -> list[float]:
    return [v for t, v in sorted(series.items()) if start <= t <= end]


def analyse_run(run: Path) -> list[dict]:
    meta = json.loads((run / "meta.json").read_text(encoding="utf-8"))
    params = meta["params"]
    summary_path = run / "k6_summary.json"
    k6m = json.loads(summary_path.read_text(encoding="utf-8"))["metrics"] if summary_path.exists() else {}
    rps = series_csv(run, "k6_rps_by_status")
    windows: dict[int, list[float]] = defaultdict(list)
    for r in rps:
        windows[int(r["stage"])].append(float(r["epoch"]))
    ok = defaultdict(lambda: defaultdict(float))
    err = defaultdict(lambda: defaultdict(float))
    for r in rps:
        target = ok if r["status"].startswith("2") else err
        target[int(r["stage"])][float(r["epoch"])] += float(r["value"])
    p99 = by_epoch(series_csv(run, "k6_p99"))
    dropped = by_epoch(series_csv(run, "k6_dropped_iterations"))
    inflight = by_epoch(series_csv(run, "sut_inflight_requests"))
    cpu = by_epoch(series_csv(run, "sut_cpu"))

    rows = []
    for stage in sorted(windows):
        first, last = min(windows[stage]), max(windows[stage])
        # The step itself lasts STEP_DURATION_S from its first sample; later samples are the 5 s rate tail.
        start, end = first + TRIM_S, min(last, first + params["STEP_DURATION_S"])
        rate = params["START_RATE"] + (stage - 1) * params["STEP_RATE"]
        step_s = params["STEP_DURATION_S"]
        ok_rps = sum(ok[stage].values()) / step_s
        err_rps = sum(err[stage].values()) / step_s
        p99v = window_values(p99, start, end)
        dv = window_values(dropped, first - 1, end)
        rows.append({
            "run_id": meta["run_id"], "test": meta["test"], "model": meta["model"], "rep": meta["rep"],
            "valid_run": meta["valid"], "stage": stage, "target_rps": rate, "step_s": step_s,
            "ok_rps": round(ok_rps, 1), "err_rps": round(err_rps, 1),
            "err_pct": round(100 * err_rps / (ok_rps + err_rps), 2) if ok_rps + err_rps else None,
            "p99_ms_median": round(1000 * statistics.median(p99v), 1) if p99v else None,
            "p99_ms_max": round(1000 * max(p99v), 1) if p99v else None,
            "dropped": round(max(dv) - min(dv)) if len(dv) > 1 else (0 if not dropped else None),
            "sut_inflight_mean": round(statistics.mean(window_values(inflight, start, end)), 1)
            if window_values(inflight, start, end) else None,
            "sut_cpu_mean": round(statistics.mean(window_values(cpu, start, end)), 3)
            if window_values(cpu, start, end) else None,
        })
        reqs = k6m.get(f"http_reqs{{stage:{stage}}}", {}).get("values", {})
        if reqs:
            failed = k6m[f"http_req_failed{{stage:{stage}}}"]["values"]["rate"]
            rows[-1].update({
                "k6_ok_rps": round(reqs["count"] * (1 - failed) / step_s, 1),
                "k6_err_pct": round(100 * failed, 2),
                "k6_p99_ms": round(k6m[f"http_req_duration{{stage:{stage}}}"]["values"]["p(99)"], 1),
            })
    return rows


def saturation(rows: list[dict]) -> dict:
    """D21 criteria on one run's steps; exact k6 columns when present, otherwise the Prometheus ones."""
    exact = "k6_ok_rps" in rows[0]
    ok, err, p99 = ("k6_ok_rps", "k6_err_pct", "k6_p99_ms") if exact else ("ok_rps", "err_pct", "p99_ms_median")
    base_p99 = rows[0][p99]
    sat, reason = None, None
    for r in rows:
        why = []
        if r[ok] < MIN_ACHIEVED * r["target_rps"]:
            why.append(f"achieved {r[ok]} < {MIN_ACHIEVED:.0%}")
        if (r[err] or 0) > 100 * MAX_ERR:
            why.append(f"errors {r[err]} %")
        if r[p99] is not None and base_p99 and r[p99] > MAX_P99_FACTOR * base_p99:
            why.append(f"p99 {r[p99]} ms > {MAX_P99_FACTOR} x {base_p99}")
        if why:
            reason = f"step {r['target_rps']}: " + "; ".join(why)
            break
        sat = r["target_rps"]
    # Validity (D20): drops count only in steps up to the saturation step.
    upto = [r for r in rows if sat is not None and r["target_rps"] <= sat]
    dropped = sum(r["dropped"] or 0 for r in upto)
    planned = sum(r["target_rps"] for r in upto) * rows[0]["step_s"]
    return {"run_id": rows[0]["run_id"], "test": rows[0]["test"], "model": rows[0]["model"], "rep": rows[0]["rep"],
            "valid_run": rows[0]["valid_run"], "source": "k6_summary" if exact else "prometheus",
            "saturation_rps": sat, "not_saturated_in_range": reason is None, "first_violation": reason,
            "dropped_up_to_saturation": dropped,
            "valid_drops": planned == 0 or dropped / planned <= MAX_DROPPED_FRACTION}


def main() -> None:
    series_dir = Path(sys.argv[1]).resolve()
    rows, sats = [], []
    for run in sorted(p for p in series_dir.iterdir() if (p / "meta.json").exists()):
        meta = json.loads((run / "meta.json").read_text(encoding="utf-8"))
        if meta["test"].startswith("s1-"):
            run_rows = analyse_run(run)
            rows.extend(run_rows)
            sats.append(saturation(run_rows))
    if not rows:
        sys.exit("no S1 runs")
    out_dir = REPO / "analysis" / "output" / series_dir.name
    out_dir.mkdir(parents=True, exist_ok=True)
    with (out_dir / "s1_steps.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(dict.fromkeys(k for r in rows for k in r)))
        w.writeheader()
        w.writerows(rows)
    with (out_dir / "s1_saturation.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(sats[0]))
        w.writeheader()
        w.writerows(sats)
    cols = ["target_rps", "ok_rps", "err_pct", "p99_ms_median", "p99_ms_max", "dropped", "sut_inflight_mean",
            "sut_cpu_mean"]
    for (test, model) in sorted({(r["test"], r["model"]) for r in rows}):
        print(f"\n{test} / {model}")
        print("  " + "".join(f"{c:>18}" for c in cols))
        for r in (r for r in rows if r["test"] == test and r["model"] == model):
            print("  " + "".join(f"{str(r[c]):>18}" for c in cols))
    print("\nsaturation (D21):")
    for s in sats:
        print(f"  {s['run_id']:<28} valid={s['valid_run']!s:<5} {s['source']:<11} saturation={s['saturation_rps']}"
              f"  {s['first_violation'] or 'not saturated in range'}")
    print(f"\n-> {out_dir.relative_to(REPO)}/s1_steps.csv, s1_saturation.csv")


if __name__ == "__main__":
    main()
