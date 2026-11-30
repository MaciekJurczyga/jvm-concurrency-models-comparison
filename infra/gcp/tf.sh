#!/usr/bin/env bash
# Terraform in infra/gcp with gcloud's credentials, the gcloud project and the current public IP as the SSH allow-list.
#   bash infra/gcp/tf.sh plan | apply | destroy
#   bash infra/gcp/tf.sh apply -var running=false     # stop the VMs between sessions (disks stay)
set -euo pipefail
cd "$(dirname "$0")"
GCLOUD=${GCLOUD:-gcloud}
TERRAFORM=${TERRAFORM:-terraform}

GOOGLE_OAUTH_ACCESS_TOKEN=$("$GCLOUD" auth print-access-token)
export GOOGLE_OAUTH_ACCESS_TOKEN
export TF_VAR_project=${TF_VAR_project:-$("$GCLOUD" config get-value project 2>/dev/null | tr -d '[:space:]')}
# A home IP can change: re-run "apply" and only the firewall rule is updated.
export TF_VAR_admin_cidr=${TF_VAR_admin_cidr:-$(curl -fsS https://checkip.amazonaws.com | tr -d '[:space:]')/32}

[ -d .terraform ] || "$TERRAFORM" init -input=false
exec "$TERRAFORM" "$@"
