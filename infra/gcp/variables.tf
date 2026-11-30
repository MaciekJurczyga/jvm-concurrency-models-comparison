variable "project" {
  type = string
}

variable "region" {
  type    = string
  default = "europe-central2"
}

variable "zone" {
  type    = string
  default = "europe-central2-a"
}

variable "admin_cidr" {
  description = "Address allowed to SSH into the VMs, e.g. 203.0.113.7/32 (infra/gcp/tf.sh fills it in)."
  type        = string
}

variable "admin_ssh_public_key" {
  type    = string
  default = "~/.ssh/id_ed25519.pub"
}

variable "admin_ssh_private_key" {
  type    = string
  default = "~/.ssh/id_ed25519"
}

variable "running" {
  description = "false stops all VMs (only disks are billed); true starts them again."
  type        = bool
  default     = true
}

# Sizes from the laptop pilots: SUT 4 cores as before, k6 needed ~3.6 CPUs at 6000 req/s and the target is
# ~12-15k req/s, the fake API was close to 2 CPUs at 10000 req/s (DECISIONS.md, D23).
# highcpu: the SUT is capped at mem_limit 1g, so 8 GB is plenty; SMT off leaves 4 physical cores (DECISIONS.md, D23).
variable "sut_machine_type" {
  type    = string
  default = "n2-highcpu-8"
}

variable "dep_machine_type" {
  type    = string
  default = "n2-standard-8"
}

variable "load_machine_type" {
  type    = string
  default = "n2-highcpu-16"
}
