locals {
  is_vm    = var.machine_type == "vm"
  ssh_user = local.is_vm ? "ubuntu" : "root"
}

# ---------------------------------------------------------------------------
# Machine virtuelle : clone d'un template cloud-init Ubuntu
# ---------------------------------------------------------------------------
resource "proxmox_virtual_environment_vm" "app" {
  count     = local.is_vm ? 1 : 0
  name      = var.app_name
  node_name = var.node_name
  tags      = ["paas", var.framework]

  clone {
    vm_id = var.vm_template_id
    full  = false
  }

  agent {
    enabled = false
  }

  cpu {
    cores = var.cpu
    type  = "host"
  }

  memory {
    dedicated = var.memory
  }

  disk {
    datastore_id = var.datastore
    interface    = "scsi0"
    size         = var.disk
  }

  network_device {
    bridge = var.bridge
  }

  initialization {
    datastore_id = var.datastore

    ip_config {
      ipv4 {
        address = "${var.ip_address}/${var.net_prefix}"
        gateway = var.gateway
      }
    }

    dns {
      servers = [var.dns]
    }

    user_account {
      username = "ubuntu"
      keys     = [var.ssh_public_key]
    }
  }
}

# ---------------------------------------------------------------------------
# Conteneur LXC
# ---------------------------------------------------------------------------
resource "proxmox_virtual_environment_container" "app" {
  count         = local.is_vm ? 0 : 1
  node_name     = var.node_name
  tags          = ["paas", var.framework]
  unprivileged  = true
  start_on_boot = true

  features {
    nesting = true
  }

  cpu {
    cores = var.cpu
  }

  memory {
    dedicated = var.memory
    swap      = 0
  }

  disk {
    datastore_id = var.datastore
    size         = var.disk
  }

  network_interface {
    name   = "eth0"
    bridge = var.bridge
  }

  operating_system {
    template_file_id = var.lxc_template_file
    type             = "ubuntu"
  }

  initialization {
    hostname = var.app_name

    ip_config {
      ipv4 {
        address = "${var.ip_address}/${var.net_prefix}"
        gateway = var.gateway
      }
    }

    dns {
      servers = [var.dns]
    }

    user_account {
      keys = [var.ssh_public_key]
    }
  }
}

# ---------------------------------------------------------------------------
# Provisionnement : copie et exécution des scripts par SSH
# ---------------------------------------------------------------------------
resource "terraform_data" "provision" {
  depends_on = [
    proxmox_virtual_environment_vm.app,
    proxmox_virtual_environment_container.app,
  ]

  connection {
    type        = "ssh"
    host        = var.ip_address
    user        = local.ssh_user
    private_key = file(var.ssh_private_key_file)
    timeout     = "10m"
  }

  # Un fichier par provisioner : l'envoi d'un dossier ne fonctionne pas depuis Windows
  provisioner "file" {
    source      = "${path.module}/scripts/install_framework.sh"
    destination = "/tmp/install_framework.sh"
  }

  provisioner "file" {
    source      = "${path.module}/scripts/deploy_app.sh"
    destination = "/tmp/deploy_app.sh"
  }

  provisioner "remote-exec" {
    inline = [
      "set -e",
      "if [ \"$(id -u)\" -eq 0 ]; then S=''; else S='sudo'; fi",
      "$S sed -i 's/\r$//' /tmp/install_framework.sh /tmp/deploy_app.sh",
      "$S bash /tmp/install_framework.sh '${var.framework}'",
      "$S bash /tmp/deploy_app.sh '${var.framework}' '${var.github_url}' '${var.branch}' '${var.app_name}'",
    ]
  }
}
