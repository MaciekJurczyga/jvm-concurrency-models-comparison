#!/usr/bin/env bash
# Mirrors the working tree (tracked and untracked non-ignored files, plus .git) to /opt/jcmc on the VMs.
# results/ is never sent and never deleted on the VMs. With .git included, the runner on jcmc-dep records the same
# commit and dirty state as the laptop in meta.json.
#   bash infra/gcp/sync.sh                  # all three VMs
#   bash infra/gcp/sync.sh jcmc-dep         # selected VMs
set -euo pipefail
cd "$(dirname "$0")/../.."
SSH=(ssh -F infra/gcp/.generated/ssh_config)
hosts=("$@")
[ ${#hosts[@]} -gt 0 ] || hosts=(jcmc-sut jcmc-dep jcmc-load)

list=$(mktemp)
trap 'rm -f "$list"' EXIT
git ls-files -co --exclude-standard -z | while IFS= read -r -d '' f; do
  case "$f" in results/*) continue ;; esac
  [ -e "$f" ] && printf '%s\0' "$f"
done >"$list"
printf '.git\0' >>"$list"

for h in "${hosts[@]}"; do
  echo "== sync -> $h"
  tar -c --null -T "$list" | "${SSH[@]}" "$h" \
    'cd /opt/jcmc && find . -mindepth 1 -maxdepth 1 ! -name results -exec rm -rf {} + && tar -x && git status --short -- . ":(exclude)results" | wc -l | xargs echo "dirty files (without results/):"'
done
