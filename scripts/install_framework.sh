#!/usr/bin/env bash
# Installe Nginx et l'environnement d'exécution du framework choisi.
# Usage : install_framework.sh <django|flask|nodejs|laravel|static>
set -euo pipefail

FRAMEWORK="${1:?framework manquant}"
export DEBIAN_FRONTEND=noninteractive

echo "[install] Mise à jour des paquets"
# Check-Valid-Until/Check-Date : tolère une horloge d'hyperviseur décalée
# (sinon apt refuse les dépôts « not valid yet »)
apt-get -o Acquire::Check-Valid-Until=false -o Acquire::Check-Date=false update -y
apt-get install -y --no-install-recommends curl ca-certificates git nginx unzip

case "$FRAMEWORK" in
  django|flask)
    echo "[install] Python et environnement virtuel"
    apt-get install -y python3 python3-venv python3-pip python3-dev build-essential
    ;;
  nodejs)
    echo "[install] Node.js 20"
    curl -fsSL https://deb.nodesource.com/setup_20.x | bash -
    apt-get install -y nodejs
    ;;
  laravel)
    echo "[install] PHP-FPM et Composer"
    apt-get install -y php-fpm php-cli php-mbstring php-xml php-curl php-zip php-sqlite3 php-mysql
    curl -fsSL https://getcomposer.org/installer -o /tmp/composer-setup.php
    php /tmp/composer-setup.php --install-dir=/usr/local/bin --filename=composer
    rm -f /tmp/composer-setup.php
    ;;
  static)
    echo "[install] Site statique : Nginx suffit"
    ;;
  *)
    echo "Framework non supporté : $FRAMEWORK" >&2
    exit 1
    ;;
esac

# Utilisateur non privilégié qui exécutera l'application
id appuser >/dev/null 2>&1 || useradd --system --create-home --shell /bin/bash appuser

systemctl enable nginx
echo "[install] Terminé"
