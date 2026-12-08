# PaaS privée : Proxmox + Terraform + Flask

Plateforme permettant de déployer une application web depuis un dépôt GitHub sur une
infrastructure Proxmox VE (VM ou conteneur LXC), via une interface web.

Frameworks pris en charge : Django, Flask, Node.js, Laravel, site statique.

![Démo : déploiement d'une application Flask depuis l'interface](docs/images/demo.gif)

*Déploiement réel d'une application Flask + SQLite dans un conteneur LXC : saisie du
formulaire, suivi du journal Terraform en direct, puis ouverture de l'application (≈ 3 min 40 s,
accéléré).*

## Fonctionnement

![Architecture de la plateforme](docs/images/architecture.svg)

1. L'utilisateur remplit le formulaire (nom, VM ou LXC, framework, dépôt GitHub, branche, taille).
2. Le backend Flask valide les champs, réserve une IP libre du pool et prépare un dossier
   Terraform propre au déploiement.
3. Terraform crée la VM ou le conteneur via l'API Proxmox.
4. Terraform se connecte en SSH et exécute `install_framework.sh` puis `deploy_app.sh`,
   qui clone le dépôt, installe les dépendances, crée le service systemd et configure Nginx.
5. Le statut passe à « en ligne » et l'interface affiche l'adresse de l'application.

## Captures d'écran

| Tableau de bord | Mode sombre |
|---|---|
| ![Tableau de bord](docs/images/dashboard.png) | ![Tableau de bord en mode sombre](docs/images/dashboard-dark.png) |

**Validation des entrées** : nom mal formé, URL non GitHub et tentative d'injection de commande
dans la branche sont refusés avant tout appel à Terraform.

![Validation des entrées](docs/images/validation.png)

**Journal Terraform** consultable depuis l'interface pendant et après le déploiement :

![Journal d'un déploiement](docs/images/logs.png)

**Application déployée** (exemple [`examples/flask-sqlite`](examples/flask-sqlite)) :

![Application Flask déployée](docs/images/app-flask.png)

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
├── examples/                 # Applications de test (Flask + SQLite, site statique)
├── docs/images/              # Captures, démo animée, schéma d'architecture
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

## Exemples et résultats des tests

Le dossier [`examples/`](examples) contient les deux applications utilisées pour valider la
plateforme. Pour les déployer, copiez un dossier à la racine d'un dépôt GitHub public, puis
indiquez l'URL de ce dépôt dans le formulaire.

- [`examples/static-site`](examples/static-site) : un simple `index.html` (framework **statique**).
- [`examples/flask-sqlite`](examples/flask-sqlite) : Flask + SQLite (framework **flask**), plus
  exigeante : dépendances pip, Gunicorn derrière Nginx, base écrite par `appuser`, API JSON,
  route `/crash` pour tester le redémarrage automatique.

Résultats mesurés sur un nœud Proxmox de test (2 vCPU, 2 Go de RAM), conteneurs LXC Ubuntu 24.04 :

| Test | Résultat |
|---|---|
| Déploiement d'un site statique (LXC) | ✅ en ligne en ≈ 100 s |
| Déploiement Flask + SQLite (LXC) | ✅ en ligne en 185 à 240 s |
| Trois applications en parallèle | ✅ IP distinctes (`.50`, `.51`, `.52`) |
| Entrées invalides (nom, URL non GitHub, branche `main;rm -rf /`) | ✅ refusées (HTTP 400) |
| Nom déjà utilisé | ✅ refusé (HTTP 409) |
| Écriture SQLite par l'utilisateur non privilégié `appuser` | ✅ |
| IP réelle du client transmise par Nginx (`X-Forwarded-For`) | ✅ |
| Crash de l'application (`/crash`) | ✅ relancée par systemd en ≈ 1 s, données conservées |
| Suppression | ✅ conteneur détruit dans Proxmox, IP libérée |
