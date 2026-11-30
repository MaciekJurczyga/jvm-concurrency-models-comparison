#!/usr/bin/env bash
# One-time setup after "tf.sh apply" (safe to re-run): waits for cloud-init, syncs the repo, gives the runner on
# jcmc-dep SSH-based Docker contexts for jcmc-sut and jcmc-load, and prints the facts the compose cpusets rely on.
set -euo pipefail
cd "$(dirname "$0")/../.."
SSH=(ssh -F infra/gcp/.generated/ssh_config)

for h in jcmc-sut jcmc-dep jcmc-load; do
  echo "== $h: waiting for cloud-init"
  # Right after creation the GCE guest agent may not have installed the SSH keys yet.
  for _ in $(seq 30); do "${SSH[@]}" -o BatchMode=yes -o ConnectTimeout=5 "$h" true 2>/dev/null && break; sleep 5; done
  "${SSH[@]}" "$h" 'cloud-init status --wait >/dev/null; test -f /var/lib/jcmc-ready && docker version --format "docker {{.Server.Version}}"'
done

bash infra/gcp/sync.sh

# Load generator only (never the SUT): with host networking all k6 connections to one ip:port share the VM's ephemeral
# ports, by default 32768-60999 (~28k). A fully open flood needs rate x timeout connections (5000 x 10 s = 50k, D21),
# and closed ones sit in TIME_WAIT for 60 s, so the next run would start without free ports (DECISIONS.md, D23).
echo "== jcmc-load: client-side TCP limits"
"${SSH[@]}" jcmc-load 'sudo tee /etc/sysctl.d/90-jcmc-loadgen.conf >/dev/null <<EOF
net.ipv4.ip_local_port_range = 1024 65535
net.ipv4.tcp_tw_reuse = 1
EOF
sudo sysctl -q --system && sysctl net.ipv4.ip_local_port_range net.ipv4.tcp_tw_reuse'

echo "== jcmc-dep: runner key, SSH config, Docker contexts"
"${SSH[@]}" jcmc-dep 'install -d -m 700 ~/.ssh && cat > ~/.ssh/id_ed25519 && chmod 600 ~/.ssh/id_ed25519' \
  <infra/gcp/.generated/runner_key
# ControlMaster: every docker CLI call opens an SSH session; multiplexing keeps that at a few ms.
"${SSH[@]}" jcmc-dep 'cat > ~/.ssh/config && chmod 600 ~/.ssh/config' <<'EOF'
Host jcmc-sut jcmc-load
  User jcmc
  IdentityFile ~/.ssh/id_ed25519
  StrictHostKeyChecking accept-new
  ControlMaster auto
  ControlPath ~/.ssh/cm-%r@%h:%p
  ControlPersist 10m
EOF
"${SSH[@]}" jcmc-dep 'for h in jcmc-sut jcmc-load; do
  docker context inspect $h >/dev/null 2>&1 || docker context create $h --docker host=ssh://jcmc@$h >/dev/null
  docker --context $h info --format "$h: {{.NCPU}} CPUs, {{.MemTotal}} B, kernel {{.KernelVersion}}, docker {{.ServerVersion}}"
done'

echo "== jcmc-sut: expect 4 CPUs, 1 thread per core"
"${SSH[@]}" jcmc-sut 'nproc; lscpu | grep -E "Model name|Thread\(s\) per core"'
echo "== jcmc-dep: hyperthread siblings (compose cpuset assumes CPU n and n+4 share a CORE)"
"${SSH[@]}" jcmc-dep 'lscpu -e=CPU,CORE; lscpu | grep "Model name"'
echo "== jcmc-load"
"${SSH[@]}" jcmc-load 'nproc; lscpu | grep "Model name"'
