"""Variability of the key results across repetitions of one series (E7 variability pilot, plan section 6).

Per configuration (test x model): the per-repetition values, median, min-max range and relative spread
((max - min) / median) of
  - S1: saturation point (analysis/s1_steps.py, D21),
  - S2: availability per phase, flood p99, time to failure, time to recovery (analysis/s2_phases.py, D21, D22).
Only valid runs count (runner validity and, for S1, drops up to the saturation step).

  python analysis/variability.py results/2026-11-17_pilot-variability
Writes analysis/output/<series_id>/variability.csv.
"""

from __future__ import annotations

import csv
import json
import statistics
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import s1_steps  # noqa: E402
import s2_phases  # noqa: E402

REPO = Path(__file__).resolve().parents[1]


def spread(values: list[float]) -> dict:
    vals = [v for v in values if v is not None]
    if not vals:
        return {"n": 0, "values": "", "median": None, "min": None, "max": None, "rel_range_pct": None}
    med = statistics.median(vals)
    return {"n": len(vals), "values": ";".join(f"{v:g}" for v in vals), "median": round(med, 2),
            "min": min(vals), "max": max(vals),
            "rel_range_pct": round(100 * (max(vals) - min(vals)) / med, 1) if med else None}


def main() -> None:
    series_dir = Path(sys.argv[1]).resolve()
    metrics: dict[tuple[str, str, str], list] = defaultdict(list)
    invalid = []
    for run in sorted(p for p in series_dir.iterdir() if (p / "meta.json").exists()):
        meta = json.loads((run / "meta.json").read_text(encoding="utf-8"))
        key = (meta["test"], meta["model"])
        if not meta["valid"]:
            invalid.append((meta["run_id"], "; ".join(meta.get("invalid_reasons", []))))
            continue
        if meta["test"].startswith("s1-"):
            sat = s1_steps.saturation(s1_steps.analyse_run(run))
            if not sat["valid_drops"]:
                invalid.append((meta["run_id"], f"{sat['dropped_up_to_saturation']} dropped up to saturation"))
                continue
            metrics[(*key, "saturation_rps")].append(sat["saturation_rps"])
        elif meta["test"].startswith("s2-") and (run / "k6_summary.json").exists():
            rows, res = s2_phases.analyse_run(run)
            for r in rows:
                metrics[(*key, f"availability_{r['phase']}_pct")].append(r["availability_pct"])
            metrics[(*key, "p99_flood_ms")].append(rows[1]["p99_ms"])
            metrics[(*key, "p99_after_ms")].append(rows[2]["p99_ms"])
            metrics[(*key, "time_to_failure_s")].append(res["time_to_failure_s"])
            metrics[(*key, "time_to_recovery_s")].append(res["time_to_recovery_s"])
            metrics[(*key, "recovered")].append(1.0 if res["recovered"] else 0.0)
            metrics[(*key, "heap_max_mb")].append(res["heap_max_mb"])
    out = [{"test": t, "model": m, "metric": k, **spread(v)} for (t, m, k), v in sorted(metrics.items())]
    out_dir = REPO / "analysis" / "output" / series_dir.name
    out_dir.mkdir(parents=True, exist_ok=True)
    with (out_dir / "variability.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(out[0]))
        w.writeheader()
        w.writerows(out)
    print(f"{'test':<8}{'model':<10}{'metric':<26}{'n':>3}  {'values':<32}{'median':>10}{'rel_range_%':>13}")
    for r in out:
        print(f"{r['test']:<8}{r['model']:<10}{r['metric']:<26}{r['n']:>3}  {r['values']:<32}"
              f"{str(r['median']):>10}{str(r['rel_range_pct']):>13}")
    if invalid:
        print("\nexcluded runs:")
        for run_id, why in invalid:
            print(f"  {run_id}: {why}")
    print(f"\n-> {out_dir.relative_to(REPO)}/variability.csv")


if __name__ == "__main__":
    main()
