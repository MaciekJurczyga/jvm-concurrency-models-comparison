# Methodology

How the measurements for the article are taken and how the resilience metrics are computed.
Parameters live in `runner/experiments.yaml` (a copy is stored with every series). The reasons behind each choice
are in `DECISIONS.md` (referenced as Dn). Environment: `ENVIRONMENT.md`.

## Systems under test

Three functionally identical HTTP services (contract test `runner/contract_test.py`, D19):

| Model | Stack | Concurrency |
|---|---|---|
| `platform` | Spring MVC + Tomcat | 200 platform threads, `max-connections` 8192, `accept-count` 100 (D9) |
| `virtual` | Spring MVC + Tomcat | one virtual thread per request (D9) |
| `reactive` | Spring WebFlux + Netty | event loop, one group shared by server and upstream client (D14); bcrypt on `Schedulers.parallel()` (D13) |

Endpoints: `GET /io` calls the fake API with a 100 ms delay (I/O-bound); `GET /cpu` runs one bcrypt `matches()`
at cost 10, ~61 ms at low load (CPU-bound, D8, D20). Actuator metrics are served on a separate management port so
that scrapes neither queue behind nor take capacity from the measured server (D20); in the `virtual` profile that
server keeps platform threads (D22). Under CPU overload the platform model still loses some scrapes (200 runnable
threads on 4 CPUs), which leaves short gaps in server-side series only.

Containers (Docker Compose, D16): SUT on CPUs 0–3 with 1 GB of memory, fake API on 4–5, k6 on 6–9, Prometheus
and Grafana on 10–11. JVM: G1, `MaxRAMPercentage=75` (D5); no `ExitOnOutOfMemoryError` (D6).

## Load generation

k6 2.4.0 in the **open model** (arrival-rate executors): requests keep arriving at the configured rate when the
server slows down, so coordinated omission does not hide the degradation. Request timeout 10 s; a timed-out request
counts as an error (status 0).

Every preallocated k6 VU keeps its own keep-alive connection, so the VU budget also fixes the number of TCP
connections to the SUT (D19 item 6). Budgets are fixed per test and identical for all models
(`PRE_VUS = MAX_VUS`, D20). When all VUs wait on slow responses, k6 cannot start new iterations and records them as
**dropped iterations**; these are requests the client wanted to send but could not.

Limits of the load generator on this laptop (D19, D21): about 6000 requests/s and about 15000–20000 pending
requests. They bound the S1-IO range and the S2-IO flood rate.

## Run procedure

Per run (D18): fresh SUT container → separate warm-up k6 run at a moderate rate for 60 s (discarded) → scenario →
artefact collection (k6 summary, Prometheus `query_range` exports at 1 s, `docker stats`, container logs,
`meta.json`) → validation → 60 s cool-down. Configurations and repetitions run in a random interleaved order with a
recorded seed (Papadopoulos et al. P1–P8). Results layout: `results/README.md` (D17).

A run is **invalid** (kept, marked, repeated) when the measurement setup and not the SUT may have shaped the result:
- k6 CPU p95 > 320 % (80 % of its 4 CPUs);
- S1: dropped iterations in steps up to the saturation step (analysis);
- S2: dropped iterations in the `before` phase > 0.1 % of its planned iterations (D21).

A crash or OOM of the SUT is a result, not an invalid run.

## Scenarios

**S1 – baseline in steps** (`s1_baseline.js`): the arrival rate jumps to each level and holds it for 30 s.
- S1-IO: 500 → 6000/s in steps of 500, 3000 VUs.
- S1-CPU: 30 → 75/s in steps of 5, 1000 VUs.

**S2 – flood in phases** (`s2_flood.js`, after Huang et al.): `before` at the normal rate → `flood` → `after` at
the normal rate again. The rates are absolute and the same for every model (D18, D21).
- S2-IO: phases 60 / 120 / 180 s; normal 1000/s, flood 5000/s; VUs 1500 / 5000 / 1500 (total below Tomcat
  `max-connections`).
- S2-CPU: phases 60 / 60 / 300 s (the MVC backlog of abandoned requests takes minutes to drain, D22); normal 25/s,
  flood 120/s; VUs 300 / 1500 / 300 (≥ rate × timeout: a fully open model).

## Metrics

Client side (k6) is primary: per-step / per-phase counts, error rates and percentiles from the k6 summary
(always-passing thresholds keep the submetrics, D20, D21); time series from k6 remote write into Prometheus native
histograms (5 s windows). Server side (Micrometer, 1 s scrape): CPU, heap, GC, live threads, in-flight requests,
Tomcat connections, the virtual-thread scheduler queue (requests waiting for a carrier are not yet counted as
in flight, D22); `docker stats` for container CPU/memory; container state for OOM-kill.

**Saturation point (S1)** – the highest step before the first step that violates any of (D21):
1. achieved rate (2xx/s) < 95 % of the target,
2. error rate > 1 %,
3. p99 > 3 × the p99 of the first step.

Resolution is one step; a model that never violates them within the range is reported as "≥ upper end".

**Availability (S2)** – per phase: 2xx responses / (sent + dropped iterations).

**Degraded second (S2)** – any of: 2xx rate of the current phase < 95 % of its target (ignored in the first 5 s of
a phase), error share > 1 %, p99 (per phase) > 3 × the `before` p99.

**Time to failure** – from the start of the flood to its first degraded second.

**Time to recovery** – from the end of the flood to the start of the final non-degraded stretch of the `after`
phase, if it lasts at least 30 s; otherwise **not recovered** (a metastability candidate).

Analysis scripts: `analysis/s1_steps.py`, `analysis/s2_phases.py` (output in `analysis/output/<series>/`).

## Repetitions and variability

Pilot: 3 repetitions per configuration (to be filled in from the variability pilot). Main series: 5 repetitions
(plan section 6). Reported: medians with IQR and the individual values; no mandatory significance tests.

## Known limitations

One laptop (Windows 11, WSL2), shared by load generator and SUT on disjoint CPU sets; thermals; load generator
limits above; no database; narrowed scope (S3, S4 left for the thesis).
