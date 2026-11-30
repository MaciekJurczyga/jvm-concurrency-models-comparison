// S2: HTTP flood in phases: normal -> flood -> normal; time to failure and time to recovery (plan section 5, Huang et al.).
// Env: ENDPOINT, NORMAL_RATE, FLOOD_RATE, BEFORE_S, FLOOD_S, AFTER_S, PRE_VUS, MAX_VUS (flood phase),
// NORMAL_PRE_VUS, NORMAL_MAX_VUS (before/after phases).
import { commonOptions, GRACEFUL_STOP, hit, num } from '../lib/common.js';

export { handleSummary } from '../lib/common.js';

const NORMAL_RATE = num('NORMAL_RATE');
const FLOOD_RATE = num('FLOOD_RATE');
const BEFORE_S = num('BEFORE_S');
const FLOOD_S = num('FLOOD_S');
const AFTER_S = num('AFTER_S');
const PRE_VUS = num('PRE_VUS', 50);
const MAX_VUS = num('MAX_VUS');
// The "after" phase must keep its arrival rate even while flood requests are still timing out,
// so it gets the same VU budget as the flood by default.
const NORMAL_MAX_VUS = num('NORMAL_MAX_VUS', MAX_VUS);
// Each phase has its own VU pool and k6 preallocates all of them up front (~240 KB per VU measured in E6),
// so the normal phases get their own, usually smaller, preallocation instead of the flood's.
const NORMAL_PRE_VUS = num('NORMAL_PRE_VUS', PRE_VUS);

// Open model in every phase (plan section 5); one scenario per phase so each request carries its phase tag.
function phase(name, rate, startS, durationS, preVUs, maxVUs) {
  return {
    executor: 'constant-arrival-rate',
    rate,
    timeUnit: '1s',
    startTime: `${startS}s`,
    duration: `${durationS}s`,
    preAllocatedVUs: Math.min(preVUs, maxVUs),
    maxVUs,
    gracefulStop: GRACEFUL_STOP,
    tags: { test: 's2', phase: name },
  };
}

const PHASES = ['before', 'flood', 'after'];

// Always-passing thresholds only make k6 keep per-phase submetrics in summary.json, including dropped iterations
// per phase, which the runner's validity check reads for the before phase (DECISIONS.md, D21).
const thresholds = {};
PHASES.forEach((p) => {
  thresholds[`http_reqs{phase:${p}}`] = ['count>=0'];
  thresholds[`http_req_failed{phase:${p}}`] = ['rate>=0'];
  thresholds[`http_req_duration{phase:${p}}`] = ['max>=0'];
  thresholds[`iterations{scenario:${p}}`] = ['count>=0'];
  thresholds[`dropped_iterations{scenario:${p}}`] = ['count>=0'];
});

export const options = {
  ...commonOptions,
  thresholds,
  scenarios: {
    before: phase('before', NORMAL_RATE, 0, BEFORE_S, NORMAL_PRE_VUS, NORMAL_MAX_VUS),
    flood: phase('flood', FLOOD_RATE, BEFORE_S, FLOOD_S, PRE_VUS, MAX_VUS),
    after: phase('after', NORMAL_RATE, BEFORE_S + FLOOD_S, AFTER_S, NORMAL_PRE_VUS, NORMAL_MAX_VUS),
  },
};

export default function () {
  hit({});
}
