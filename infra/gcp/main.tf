# GCP measurement environment: three VMs in one zone, talking over internal IPs (DECISIONS.md, D23).
#   jcmc-sut   system under test only
#   jcmc-dep   fake API, Prometheus, Grafana, runner
#   jcmc-load  k6 only
# Usage and the full workflow: infra/gcp/README.md.

terraform {
  required_version = ">= 1.9"
  required_providers {
    google = { source = "hashicorp/google", version = "~> 7.0" }
    tls    = { source = "hashicorp/tls", version = "~> 4.0" }
    local  = { source = "hashicorp/local", version = "~> 2.5" }
  }
}

provider "google" {
  project = var.project
  region  = var.region
  zone    = var.zone
}

locals {
  vms = {
    sut = {
      machine_type = var.sut_machine_type
      # SMT off: the SUT gets whole physical cores, so "4 cores" in H2 is literal and no hyperthread sibling
      # is shared with the OS or Docker (DECISIONS.md, D23).
      threads_per_core = 1
      disk_gb          = 30
    }
    dep = {
      machine_type     = var.dep_machine_type
      threads_per_core = null
      disk_gb          = 50
    }
    load = {
      machine_type     = var.load_machine_type
      threads_per_core = null
      disk_gb          = 30
    }
  }
  ssh_user = "jcmc"
  ssh_keys = join("\n", [
    "${local.ssh_user}:${trimspace(file(pathexpand(var.admin_ssh_public_key)))}",
    "${local.ssh_user}:${trimspace(tls_private_key.runner.public_key_openssh)}",
  ])
}

resource "google_compute_network" "jcmc" {
  name                    = "jcmc"
  auto_create_subnetworks = false
}

resource "google_compute_subnetwork" "jcmc" {
  name          = "jcmc-${var.region}"
  network       = google_compute_network.jcmc.id
  region        = var.region
  ip_cidr_range = "10.10.0.0/24"
}

# From outside only SSH, only from the admin's address. Grafana and Prometheus are reached through SSH tunnels.
resource "google_compute_firewall" "ssh_admin" {
  name          = "jcmc-ssh-admin"
  network       = google_compute_network.jcmc.id
  source_ranges = [var.admin_cidr]
  target_tags   = ["jcmc"]
  allow {
    protocol = "tcp"
    ports    = ["22"]
  }
}

resource "google_compute_firewall" "internal" {
  name          = "jcmc-internal"
  network       = google_compute_network.jcmc.id
  source_ranges = [google_compute_subnetwork.jcmc.ip_cidr_range]
  target_tags   = ["jcmc"]
  allow { protocol = "tcp" }
  allow { protocol = "udp" }
  allow { protocol = "icmp" }
}

# The runner on jcmc-dep drives Docker on the other two VMs over SSH with this key (Docker contexts).
# It lives in the local Terraform state and in .generated/, both git-ignored.
resource "tls_private_key" "runner" {
  algorithm = "ED25519"
}

resource "google_compute_instance" "vm" {
  for_each = local.vms

  name         = "jcmc-${each.key}"
  machine_type = each.value.machine_type
  # N2 offers Cascade Lake and Ice Lake; pinning the minimum to Ice Lake fixes the CPU generation across series.
  min_cpu_platform          = "Intel Ice Lake"
  desired_status            = var.running ? "RUNNING" : "TERMINATED"
  allow_stopping_for_update = true
  tags                      = ["jcmc", "jcmc-${each.key}"]
  labels                    = { project = "jcmc", role = each.key }

  dynamic "advanced_machine_features" {
    for_each = each.value.threads_per_core == null ? [] : [each.value.threads_per_core]
    content {
      threads_per_core = advanced_machine_features.value
    }
  }

  boot_disk {
    initialize_params {
      image = "ubuntu-os-cloud/ubuntu-2404-lts-amd64"
      size  = each.value.disk_gb
      type  = "pd-balanced"
    }
  }

  network_interface {
    subnetwork = google_compute_subnetwork.jcmc.id
    # Ephemeral public IP: SSH from the admin and outbound access for packages and images.
    access_config {}
  }

  metadata = {
    enable-oslogin = "FALSE"
    ssh-keys       = local.ssh_keys
    user-data      = templatefile("${path.module}/cloud-init.yaml", { ssh_user = local.ssh_user })
  }

  scheduling {
    # No spot/preemptible VMs: a preemption in the middle of a run would invalidate it (DECISIONS.md, D23).
    provisioning_model  = "STANDARD"
    on_host_maintenance = "MIGRATE"
    automatic_restart   = true
  }
}

resource "local_file" "ssh_config" {
  filename        = "${path.module}/.generated/ssh_config"
  file_permission = "0600"
  content = join("\n", [for role, vm in google_compute_instance.vm : <<-EOT
    Host ${vm.name}
      HostName ${vm.network_interface[0].access_config[0].nat_ip}
      User ${local.ssh_user}
      IdentityFile ${var.admin_ssh_private_key}
      StrictHostKeyChecking accept-new
      UserKnownHostsFile ${abspath(path.module)}/.generated/known_hosts
      ServerAliveInterval 30
    EOT
  ])
}

resource "local_sensitive_file" "runner_key" {
  filename        = "${path.module}/.generated/runner_key"
  file_permission = "0600"
  content         = tls_private_key.runner.private_key_openssh
}
