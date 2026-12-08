# paas-test-flask

Application de test pour la PaaS privée (Proxmox + Terraform + Flask).
Elle est plus exigeante qu'un site statique : dépendances pip, Gunicorn derrière Nginx,
base SQLite écrite par un utilisateur non privilégié, API JSON, fichiers statiques.

## Déploiement sur la PaaS

Framework : **flask** · Branche : **main** · Point d'entrée : `app:app`

## Tests à réaliser après le déploiement

| Test | Commande | Résultat attendu |
|---|---|---|
| Page d'accueil + CSS | ouvrir `http://<ip>/` | page stylée, formulaire |
| Santé + base | `curl http://<ip>/api/health` | `{"status":"ok","database":"ok"}` |
| Écriture SQLite | `curl -X POST -H "Content-Type: application/json" -d '{"author":"test","text":"bonjour"}' http://<ip>/api/messages` | HTTP 201 |
| Utilisateur non privilégié | `curl http://<ip>/api/info` | `"user": "appuser"`, `data_dir_writable: true` |
| En-têtes du proxy Nginx | `curl http://<ip>/api/info` | `client_ip` = IP du client, pas 127.0.0.1 |
| Charge CPU | `curl "http://<ip>/api/compute?n=200000"` | `primes: 17984` |
| Redémarrage auto (systemd) | `curl http://<ip>/crash` puis attendre 5 s | l'appli répond de nouveau, nouveau `pid` |
| Persistance | refaire `GET /api/messages` après le crash | les messages sont toujours là |
