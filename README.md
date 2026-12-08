# PaaS privée : Proxmox + Terraform + Flask

Plateforme permettant de déployer une application web depuis un dépôt GitHub sur une
infrastructure Proxmox VE (VM ou conteneur LXC), via une interface web.

Frameworks pris en charge : Django, Flask, Node.js, Laravel, site statique.

## Structure

```
paas/
├── app.py                    # Backend Flask (API + orchestration Terraform)
├── templates/index.html      # Interface web
├── terraform/                # Template Terraform unique (VM ou LXC)
│   ├── providers.tf
│   ├── variables.tf
│   ├── main.tf
│   └── outputs.tf
├── scripts/
│   ├── install_framework.sh  # Installe Nginx + environnement d'exécution
│   └── deploy_app.sh         # Clone, installe, crée le service systemd, configure Nginx
├── requirements.txt
├── .env.example
└── .gitignore
```

## Prérequis

**Sur la machine qui héberge la plateforme** : Python 3.10+, Terraform >= 1.5, une paire de
clés SSH (`ssh-keygen -t rsa -b 4096`), accès réseau à Proxmox et au réseau des applications.

**Sur Proxmox** :

1. **Compte et jeton d'API dédiés** (moindre privilège) :
   ```bash
   pveum user add terraform@pve
   pveum role add PaaS -privs "VM.Allocate VM.Clone VM.Config.CPU VM.Config.Memory VM.Config.Disk VM.Config.Network VM.Config.Cloudinit VM.Config.Options VM.PowerMgmt VM.Audit Datastore.AllocateSpace Datastore.Audit SDN.Use Sys.Audit Pool.Allocate"
   pveum aclmod / -user terraform@pve -role PaaS
   pveum user token add terraform@pve paas --privsep 0
   ```
2. **Template VM cloud-init Ubuntu** (ID 9000 par défaut) :
   ```bash
   wget https://cloud-images.ubuntu.com/jammy/current/jammy-server-cloudimg-amd64.img
   qm create 9000 --name ubuntu-template --memory 1024 --net0 virtio,bridge=vmbr0 --scsihw virtio-scsi-pci
   qm importdisk 9000 jammy-server-cloudimg-amd64.img local-lvm
   qm set 9000 --scsi0 local-lvm:vm-9000-disk-0 --ide2 local-lvm:cloudinit --boot c --bootdisk scsi0 --serial0 socket --vga serial0
   qm template 9000
   ```
3. **Template LXC** : `pveam update && pveam download local ubuntu-22.04-standard_22.04-1_amd64.tar.zst`
4. Réserver, hors DHCP, le pool d'adresses IP défini par `IP_POOL_START` / `IP_POOL_END`.

## Installation

```bash
cd paas
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env      # puis éditer
set -a; source .env; set +a
python app.py
```

Interface : http://localhost:5000 (identifiants `AUTH_USER` / `AUTH_PASSWORD`).

En production, préférer : `gunicorn -w 1 --threads 8 -b 0.0.0.0:5000 app:app`
(un seul processus, car l'état est un fichier JSON protégé par un verrou en mémoire).

## API

| Méthode | Route | Description |
|---|---|---|
| POST | `/api/deploy` | Crée un déploiement |
| GET | `/api/deployments` | Liste les applications |
| GET | `/api/deployments/<id>` | Détail |
| GET | `/api/deployments/<id>/logs` | 150 dernières lignes du journal |
| DELETE | `/api/deployments/<id>` | Détruit l'infrastructure |

Exemple :

```bash
curl -u admin:changez-moi -X POST http://localhost:5000/api/deploy \
  -H 'Content-Type: application/json' \
  -d '{"name":"demo","machine_type":"lxc","framework":"flask",
       "github_url":"https://github.com/utilisateur/projet","branch":"main","size":"small"}'
```

## Convention des dépôts déployés

- **Flask** : `requirements.txt` et objet `app` dans `app.py` (ou `wsgi.py` exposant `app`).
- **Django** : `manage.py` et `wsgi.py` présents ; `ALLOWED_HOSTS` doit accepter l'IP (la variable `DJANGO_ALLOWED_HOSTS=*` est fournie).
- **Node.js** : script `npm start`, application à l'écoute sur `process.env.PORT` (3000).
- **Laravel** : `composer.json`, `artisan` et `.env.example` à la racine.
- **Statique** : `index.html` à la racine, ou dans `dist/` ou `public/`.

## Sécurité

Entrées validées par liste blanche et expressions régulières (seules les URL
`https://github.com/utilisateur/projet` sont acceptées), jeton Proxmox transmis uniquement par
variable d'environnement, applications exécutées par un utilisateur non privilégié.
Recommandé : VLAN dédié aux machines déployées et HTTPS devant l'interface (reverse proxy).

## Limites

État en fichier JSON, HTTP sans domaine dédié, dépôts privés et variables d'environnement
applicatives non gérés, pas de supervision. Voir le rapport pour les perspectives.

## Notes (plateforme lancée sous Windows)

- **Smart App Control** peut bloquer un provider Terraform fraîchement téléchargé. La version
  du provider est donc fixée (`0.125.0`) et partagée entre déploiements via le cache
  `.terraform-plugins/` (variable `TF_PLUGIN_CACHE_DIR`).
- Les scripts sont envoyés un par un (l'envoi d'un dossier par le provisioner `file` échoue
  depuis Windows) et leurs fins de ligne CRLF sont retirées sur la machine cible.
- **Horloge de Proxmox** : si elle est décalée, apt refuse les dépôts (« not valid yet »).
  `install_framework.sh` tolère ce décalage, mais il faut resynchroniser l'heure :
  `systemctl restart chrony && chronyc makestep`.
- Réseau VMware NAT (VMnet8) : pool `192.168.33.50`–`.99`, passerelle `192.168.33.2`,
  hors de la plage DHCP de VMware (`.128`–`.254`).

## Application de test

https://github.com/houssm67/paas-test-flask- : Flask + SQLite (dépendances pip, Gunicorn,
Nginx, écriture par `appuser`, redémarrage automatique par systemd).
