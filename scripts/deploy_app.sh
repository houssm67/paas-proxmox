#!/usr/bin/env bash
# Clone le dépôt, installe les dépendances, crée le service systemd et configure Nginx.
# Usage : deploy_app.sh <framework> <github_url> <branch> <app_name>
set -euo pipefail

FRAMEWORK="${1:?framework manquant}"
GITHUB_URL="${2:?url manquante}"
BRANCH="${3:-main}"
APP_NAME="${4:?nom manquant}"

APP_DIR="/opt/app"
# Journal lisible : pas de barres de progression ni de couleurs
export PIP_PROGRESS_BAR=off PIP_NO_COLOR=1 NO_COLOR=1 npm_config_progress=false
USER_APP="appuser"
SERVICE="/etc/systemd/system/app.service"
NGINX_CONF="/etc/nginx/sites-available/app"

run_as_app() { runuser -u "$USER_APP" -- env HOME="/home/$USER_APP" PIP_PROGRESS_BAR=off PIP_NO_COLOR=1 NO_COLOR=1 bash -c "$1"; }

echo "[deploy] Récupération du code ($GITHUB_URL @ $BRANCH)"
rm -rf "$APP_DIR"
mkdir -p "$APP_DIR"
chown "$USER_APP":"$USER_APP" "$APP_DIR"
run_as_app "git clone --depth 1 --branch '$BRANCH' '$GITHUB_URL' '$APP_DIR'"

write_service() {
  # $1 = ExecStart, $2 = variables d'environnement supplémentaires (optionnel)
  cat > "$SERVICE" <<EOF
[Unit]
Description=Application $APP_NAME
After=network.target

[Service]
User=$USER_APP
WorkingDirectory=$APP_DIR
ExecStart=$1
Restart=always
RestartSec=3
${2:-}

[Install]
WantedBy=multi-user.target
EOF
  systemctl daemon-reload
  systemctl enable app
  systemctl restart app
}

write_nginx_proxy() {
  # $1 = port local de l'application
  cat > "$NGINX_CONF" <<EOF
server {
    listen 80 default_server;
    server_name _;
    location / {
        proxy_pass http://127.0.0.1:$1;
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto \$scheme;
    }
}
EOF
}

write_nginx_root() {
  # $1 = racine, $2 = bloc PHP optionnel
  cat > "$NGINX_CONF" <<EOF
server {
    listen 80 default_server;
    server_name _;
    root $1;
    index index.php index.html;
    location / {
        try_files \$uri \$uri/ ${3:-=404};
    }
${2:-}
}
EOF
}

case "$FRAMEWORK" in
  django)
    echo "[deploy] Django"
    run_as_app "cd '$APP_DIR' && python3 -m venv venv && venv/bin/pip install --upgrade pip && \
      { [ -f requirements.txt ] && venv/bin/pip install -r requirements.txt || true; } && venv/bin/pip install gunicorn"
    MANAGE="$(find "$APP_DIR" -maxdepth 2 -name manage.py | head -n1)"
    [ -n "$MANAGE" ] || { echo "manage.py introuvable" >&2; exit 1; }
    PROJECT_DIR="$(dirname "$MANAGE")"
    WSGI="$(find "$PROJECT_DIR" -maxdepth 2 -name wsgi.py | head -n1)"
    [ -n "$WSGI" ] || { echo "wsgi.py introuvable" >&2; exit 1; }
    MODULE="$(basename "$(dirname "$WSGI")").wsgi:application"
    run_as_app "cd '$PROJECT_DIR' && '$APP_DIR/venv/bin/python' manage.py migrate --noinput || true"
    run_as_app "cd '$PROJECT_DIR' && '$APP_DIR/venv/bin/python' manage.py collectstatic --noinput || true"
    cat > "$SERVICE" <<EOF
[Unit]
Description=Application $APP_NAME
After=network.target

[Service]
User=$USER_APP
WorkingDirectory=$PROJECT_DIR
Environment=DJANGO_ALLOWED_HOSTS=*
ExecStart=$APP_DIR/venv/bin/gunicorn --bind 127.0.0.1:8000 $MODULE
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
EOF
    systemctl daemon-reload && systemctl enable app && systemctl restart app
    write_nginx_proxy 8000
    ;;
  flask)
    echo "[deploy] Flask"
    run_as_app "cd '$APP_DIR' && python3 -m venv venv && venv/bin/pip install --upgrade pip && \
      { [ -f requirements.txt ] && venv/bin/pip install -r requirements.txt || true; } && venv/bin/pip install gunicorn"
    ENTRY="app:app"
    [ -f "$APP_DIR/wsgi.py" ] && ENTRY="wsgi:app"
    write_service "$APP_DIR/venv/bin/gunicorn --bind 127.0.0.1:8000 $ENTRY"
    write_nginx_proxy 8000
    ;;
  nodejs)
    echo "[deploy] Node.js"
    run_as_app "cd '$APP_DIR' && npm install --omit=dev"
    write_service "$(command -v npm) start" "Environment=PORT=3000
Environment=NODE_ENV=production"
    write_nginx_proxy 3000
    ;;
  laravel)
    echo "[deploy] Laravel"
    run_as_app "cd '$APP_DIR' && composer install --no-dev --optimize-autoloader --no-interaction"
    run_as_app "cd '$APP_DIR' && { [ -f .env ] || cp .env.example .env; } && php artisan key:generate --force"
    chown -R "$USER_APP":www-data "$APP_DIR/storage" "$APP_DIR/bootstrap/cache" 2>/dev/null || true
    chmod -R 775 "$APP_DIR/storage" "$APP_DIR/bootstrap/cache" 2>/dev/null || true
    SOCK="$(ls /run/php/php*-fpm.sock | head -n1)"
    PHP_BLOCK="    location ~ \\.php\$ {
        include snippets/fastcgi-php.conf;
        fastcgi_pass unix:$SOCK;
    }"
    write_nginx_root "$APP_DIR/public" "$PHP_BLOCK" "/index.php?\$query_string"
    # PHP-FPM tourne déjà ; pas de service applicatif séparé
    systemctl disable --now app 2>/dev/null || true
    systemctl restart "$(basename "$SOCK" .sock)"
    ;;
  static)
    echo "[deploy] Site statique"
    ROOT="$APP_DIR"
    [ -d "$APP_DIR/dist" ] && ROOT="$APP_DIR/dist"
    [ -d "$APP_DIR/public" ] && [ ! -f "$APP_DIR/index.html" ] && ROOT="$APP_DIR/public"
    write_nginx_root "$ROOT"
    ;;
  *)
    echo "Framework non supporté : $FRAMEWORK" >&2
    exit 1
    ;;
esac

ln -sf "$NGINX_CONF" /etc/nginx/sites-enabled/app
rm -f /etc/nginx/sites-enabled/default
nginx -t
systemctl reload nginx || systemctl restart nginx

echo "[deploy] Application en ligne"
