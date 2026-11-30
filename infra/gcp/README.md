# GCP measurement environment

Three VMs in `europe-central2-a`, internal network only between them (DECISIONS.md, D23).

| VM | Type | Runs |
|---|---|---|
| `jcmc-sut` | n2-highcpu-8, SMT off → 4 physical cores, 8 GB, Ice Lake | SUT (`mem_limit 1g`) |
| `jcmc-dep` | n2-standard-8, Ice Lake | fake API (cpuset `0-2,4-6`), Prometheus + Grafana (`3,7`), runner |
| `jcmc-load` | n2-highcpu-16, Ice Lake | k6 |

From outside only SSH (port 22) from the admin's current IP. Grafana and Prometheus through an SSH tunnel.

## Prerequisites (laptop)

- `gcloud` logged in, project set (`gcloud config get-value project`), quota `CPUS_ALL_REGIONS` ≥ 32.
- Terraform ≥ 1.9, Git Bash (`ssh`, `tar`), SSH key `~/.ssh/id_ed25519`.

## Workflow

All commands from the repo root in Git Bash.

```bash
bash infra/gcp/tf.sh plan              # review
bash infra/gcp/tf.sh apply             # create (or update the SSH allow-list after an IP change)
bash infra/gcp/bootstrap.sh            # once per fresh VMs: wait for cloud-init, sync repo, Docker contexts

bash infra/gcp/sync.sh                 # after every code change: mirror the working tree (+ .git) to /opt/jcmc

SSH="ssh -F infra/gcp/.generated/ssh_config"
$SSH jcmc-dep                          # runner lives here; start series inside tmux so they survive disconnects
#   tmux new -s run
#   cd /opt/jcmc && python3 runner/run_matrix.py --config runner/gcp-capacity.yaml --kind smoke --label gcp-capacity --only 'cap-*'
#   (detach: Ctrl-b d, re-attach: tmux attach -t run)

$SSH -N -L 3000:127.0.0.1:3000 -L 9090:127.0.0.1:9090 jcmc-dep   # Grafana http://localhost:3000, Prometheus :9090

bash infra/gcp/pull_results.sh <series_id>    # copy a finished series into results/ (write-once)

bash infra/gcp/tf.sh apply -var running=false # stop VMs between sessions (only disks are billed)
bash infra/gcp/tf.sh apply                    # start again (new external IPs -> ssh_config is regenerated)
bash infra/gcp/tf.sh destroy                  # remove everything at the end
```

If `gcloud` or `terraform` are not on `PATH`, set `GCLOUD=` / `TERRAFORM=` to their full paths.

## Notes

- Budget alerts on the billing account: gross spend before credits against the credit amount (25/50/75/90/100 %),
  and real charges after credits above 10 PLN.
- `.generated/` holds the SSH config, known hosts and the runner's private key; it and the Terraform state are
  git-ignored. Destroying the infrastructure invalidates the key.
- The runner records per role (sut/dep/load) the machine type, CPU platform, kernel limits and Docker version in
  `series.json` (`versions.hosts`).
