output "vms" {
  value = {
    for role, vm in google_compute_instance.vm : role => {
      name             = vm.name
      machine_type     = vm.machine_type
      min_cpu_platform = vm.min_cpu_platform
      cpu_platform     = vm.cpu_platform
      internal_ip      = vm.network_interface[0].network_ip
      external_ip      = try(vm.network_interface[0].access_config[0].nat_ip, null)
      status           = vm.current_status
    }
  }
}
