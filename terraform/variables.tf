variable "app_name" {
  type = string
}

variable "machine_type" {
  type = string
  validation {
    condition     = contains(["vm", "lxc"], var.machine_type)
    error_message = "machine_type doit valoir vm ou lxc."
  }
}

variable "framework" {
  type = string
}

variable "github_url" {
  type = string
}

variable "branch" {
  type    = string
  default = "main"
}

variable "cpu" {
  type    = number
  default = 1
}

variable "memory" {
  type    = number
  default = 1024
}

variable "disk" {
  type    = number
  default = 8
}

variable "ip_address" {
  type = string
}

variable "net_prefix" {
  type    = number
  default = 24
}

variable "gateway" {
  type = string
}

variable "dns" {
  type    = string
  default = "1.1.1.1"
}

variable "node_name" {
  type    = string
  default = "pve"
}

variable "datastore" {
  type    = string
  default = "local-lvm"
}

variable "bridge" {
  type    = string
  default = "vmbr0"
}

variable "vm_template_id" {
  type    = number
  default = 9000
}

variable "lxc_template_file" {
  type    = string
  default = "local:vztmpl/ubuntu-22.04-standard_22.04-1_amd64.tar.zst"
}

variable "ssh_public_key" {
  type = string
}

variable "ssh_private_key_file" {
  type = string
}
