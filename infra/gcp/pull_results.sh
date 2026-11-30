#!/usr/bin/env bash
# Copies a finished series from jcmc-dep into the local results/ (write-once: refuses to overwrite).
#   bash infra/gcp/pull_results.sh 2026-12-01_pilot-gcp-s1
set -euo pipefail
cd "$(dirname "$0")/../.."
series=${1:?usage: pull_results.sh <series_id>}
SSH=(ssh -F infra/gcp/.generated/ssh_config)

[ ! -e "results/$series" ] || { echo "results/$series already exists locally" >&2; exit 1; }
"${SSH[@]}" jcmc-dep "tar -c -C /opt/jcmc/results '$series'" | tar -x -C results
echo "results/$series: $(find "results/$series" -name meta.json | wc -l) runs"
