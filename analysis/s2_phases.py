"""Per-phase table and resilience metrics of S2 runs from the files in results/.

Per phase (k6_summary.json per-phase submetrics, D21): sent and dropped iterations, error rate, p99, availability =
2xx responses / (sent + dropped), i.e. dropped iterations count as unserved requests.

Time series (Prometheus exports, 1 s resolution, 5 s rate windows): a second is degraded when any of
  - 2xx rate of the current phase < 95 % of its target rate (skipped in the first WINDOW_S seconds of a phase,
    where the 5 s window still mixes in the previous rate),
  - error share (non-2xx incl. timeouts) > 1 %,
  - p99 > 3 x the before-phase p99 (same criteria as the S1 saturation point, D21).
Seconds without any k6 sample (the edges of the export window) are not judged.
time_to_failure_s: from flood start to the first second of the first degraded stretch of at least WINDOW_S seconds
in the flood phase (single-window p99 spikes do not count as failure).
time_to_recovery_s: from flood end to the start of the final non-degraded stretch of the after phase, provided it
lasts at least STABLE_S seconds; otherwise the run did not recover within the after phase (metastability candidate).

  python analysis/s2_phases.py results/2026-11-17_pilot-s2-explore
Writes analysis/output/<series_id>/s2_phases.csv and s2_resilience.csv.
"""

from __future__ import annotations

import csv
import json
import sys
from collections import defaultdict
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
PHASES = ("before", "flood", "after")
WINDOW_S = 5
STABLE_S = 30
MIN_ACHIEVED = 0.95
MAX_ERR = 0.01
MAX_P99_FACTOR = 3


def series_csv(run: Path, name: str) -> list[dict]:
    p = run / "prom" / f"{name}.csv"
    if not p.exists():
        return []
    return [r for r in csv.DictReader(p.open(encoding="utf-8")) if r["value"] not in ("NaN", "")]


def second(epoch: str) -> int:
    return round(float(epoch))


def series_max(run: Path, name: str) -> float | None:
    vals = [float(r["value"]) for r in series_csv(run, name)]
    return max(vals) if vals else None


def analyse_run(run: Path) -> tuple[list[dict], dict]:
    meta = json.loads((run / "meta.json").read_text(encoding="utf-8"))
    prm = meta["params"]
    phases_k6 = meta["k6_result"].get("phases", {})
    m = json.loads((run / "k6_summary.json").read_text(encoding="utf-8"))["metrics"]
    base = {"run_id": meta["run_id"], "test": meta["test"], "model": meta["model"], "rep": meta["rep"],
            "valid_run": meta["valid"]}

    rows = []
    for p in PHASES:
        k = phases_k6.get(p, {})
        sent = k.get("iterations", 0)
        dropped = k.get("dropped_iterations", 0)
        reqs = m.get(f"http_reqs{{phase:{p}}}", {}).get("values", {}).get("count", 0)
        failed = k.get("http_req_failed_rate") or 0
        ok = reqs * (1 - failed)
        rows.append({**base, "phase": p, "target_rps": prm["FLOOD_RATE"] if p == "flood" else prm["NORMAL_RATE"],
                     "sent": sent, "dropped": dropped, "ok": round(ok), "err_pct": round(100 * failed, 2),
                     "p99_ms": round(k["p99_ms"], 1) if k.get("p99_ms") is not None else None,
                     "availability_pct": round(100 * ok / (sent + dropped), 2) if sent + dropped else None})

    # Time series. The first before-phase sample lags the scenario start by ~1 s (remote-write flush), so t0 is one
    # second earlier; phase bounds follow from the configured lengths. The rate criterion also skips the last second
    # of a phase, where the 5 s window already falls.
    ok_s: dict[str, dict[int, float]] = defaultdict(lambda: defaultdict(float))
    err_s: dict[int, float] = defaultdict(float)
    tot_s: dict[int, float] = defaultdict(float)
    for r in series_csv(run, "k6_rps_by_status"):
        t, v = second(r["epoch"]), float(r["value"])
        tot_s[t] += v
        if r["status"].startswith("2"):
            ok_s[r["phase"]][t] += v
        else:
            err_s[t] += v
    p99_phase: dict[str, dict[int, float]] = defaultdict(dict)
    for r in series_csv(run, "k6_p99_by_phase"):
        p99_phase[r.get("phase", "")][second(r["epoch"])] = 1000 * float(r["value"])
    p99_all = {second(r["epoch"]): 1000 * float(r["value"]) for r in series_csv(run, "k6_p99")}

    t0 = min(ok_s["before"]) - 1 if ok_s["before"] else None
    res = {**base, "time_to_failure_s": None, "time_to_recovery_s": None, "recovered": None,
           "p99_source": "per_phase" if p99_phase else "all_phases"}
    if t0 is not None:
        bounds = {"before": (t0, t0 + prm["BEFORE_S"]),
                  "flood": (t0 + prm["BEFORE_S"], t0 + prm["BEFORE_S"] + prm["FLOOD_S"]),
                  "after": (t0 + prm["BEFORE_S"] + prm["FLOOD_S"],
                            t0 + prm["BEFORE_S"] + prm["FLOOD_S"] + prm["AFTER_S"])}
        base_p99 = rows[0]["p99_ms"]

        def degraded(p: str, t: int) -> bool:
            if t not in tot_s:
                return False
            target = prm["FLOOD_RATE"] if p == "flood" else prm["NORMAL_RATE"]
            start = bounds[p][0]
            if start + WINDOW_S <= t < bounds[p][1] - 1 and ok_s[p].get(t, 0) < MIN_ACHIEVED * target:
                return True
            if tot_s.get(t) and err_s.get(t, 0) / tot_s[t] > MAX_ERR:
                return True
            p99 = p99_phase[p].get(t) if p99_phase else p99_all.get(t)
            return bool(p99 and base_p99 and p99 > MAX_P99_FACTOR * base_p99)

        fs, fe = bounds["flood"]
        first_bad = next((t for t in range(fs, fe - WINDOW_S + 1)
                          if all(degraded("flood", u) for u in range(t, t + WINDOW_S))), None)
        res["time_to_failure_s"] = first_bad - fs if first_bad is not None else None
        as_, ae = bounds["after"]
        ae = min(ae, max(tot_s) + 1)
        last_bad = max((t for t in range(as_, ae) if degraded("after", t)), default=None)
        stable_from = as_ if last_bad is None else last_bad + 1
        res["recovered"] = ae - stable_from >= STABLE_S
        res["time_to_recovery_s"] = stable_from - fe if res["recovered"] else None
        res["after_degraded_s"] = sum(degraded("after", t) for t in range(as_, ae))

    res.update({"heap_max_mb": round(series_max(run, "sut_heap_used_bytes") / 2**20)
                if series_max(run, "sut_heap_used_bytes") else None,
                "threads_live_max": series_max(run, "sut_threads_live"),
                "inflight_max": series_max(run, "sut_inflight_requests"),
                "vt_queued_max": series_max(run, "sut_vt_queued"),
                "tomcat_connections_max": series_max(run, "sut_tomcat_connections"),
                "sut_oom_killed": meta.get("sut_state_after", {}).get("OOMKilled"),
                "sut_running_after": meta.get("sut_state_after", {}).get("Running")})
    err_by_status: dict[str, float] = defaultdict(float)
    for r in series_csv(run, "k6_rps_by_status"):
        if not r["status"].startswith("2"):
            err_by_status[r["status"]] += float(r["value"])
    res["errors_by_status"] = ";".join(f"{s}:{round(v)}" for s, v in sorted(err_by_status.items()))
    return rows, res


def main() -> None:
    series_dir = Path(sys.argv[1]).resolve()
    rows, res = [], []
    for run in sorted(p for p in series_dir.iterdir() if (p / "meta.json").exists()):
        meta = json.loads((run / "meta.json").read_text(encoding="utf-8"))
        if meta["test"].startswith("s2-") and (run / "k6_summary.json").exists():
            r, s = analyse_run(run)
            rows.extend(r)
            res.append(s)
    if not rows:
        sys.exit("no S2 runs")
    out_dir = REPO / "analysis" / "output" / series_dir.name
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, data in (("s2_phases.csv", rows), ("s2_resilience.csv", res)):
        with (out_dir / name).open("w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(dict.fromkeys(k for r in data for k in r)))
            w.writeheader()
            w.writerows(data)
    cols = ["phase", "target_rps", "sent", "dropped", "ok", "err_pct", "p99_ms", "availability_pct"]
    for s in res:
        print(f"\n{s['run_id']}  valid={s['valid_run']}")
        print("  " + "".join(f"{c:>17}" for c in cols))
        for r in (r for r in rows if r["run_id"] == s["run_id"]):
            print("  " + "".join(f"{str(r[c]):>17}" for c in cols))
        print("  " + ", ".join(f"{k}={s.get(k)}" for k in (
            "time_to_failure_s", "recovered", "time_to_recovery_s", "after_degraded_s", "heap_max_mb",
            "threads_live_max", "inflight_max", "vt_queued_max", "tomcat_connections_max", "errors_by_status")))
    print(f"\n-> {out_dir.relative_to(REPO)}/s2_phases.csv, s2_resilience.csv")


if __name__ == "__main__":
    main()
