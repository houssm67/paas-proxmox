terraform {
  required_version = ">= 1.5.0"

  required_providers {
    proxmox = {
      source  = "bpg/proxmox"
      version = "0.125.0" # version fixe : déjà autorisée par Windows Smart App Control
    }
  }
}

# L'endpoint et le jeton d'API sont fournis par les variables d'environnement
# PROXMOX_VE_ENDPOINT, PROXMOX_VE_API_TOKEN et PROXMOX_VE_INSECURE.
# Ils ne sont jamais écrits dans les fichiers de variables.
provider "proxmox" {}
