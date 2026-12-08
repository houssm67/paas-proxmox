"""Backend Flask de la plateforme PaaS privée (Proxmox + Terraform)."""
import ipaddress
import json
import os
import re
import shutil
import subprocess
import threading
import uuid
from datetime import datetime
from functools import wraps
from pathlib import Path

from flask import Flask, Response, jsonify, render_template, request

BASE_DIR = Path(__file__).resolve().parent


def load_dotenv(path):
    """Charge le fichier .env (sans dépendance externe). Les variables déjà
    définies dans l'environnement sont prioritaires ; les espaces sont retirés."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


load_dotenv(BASE_DIR / ".env")
# --------------------------------------------------------------------------
# Configuration (variables d'environnement, voir .env.example)
# --------------------------------------------------------------------------
TERRAFORM_BIN = os.getenv("TERRAFORM_BIN", "terraform")
TEMPLATE_DIR = Path(os.getenv("TEMPLATE_DIR", BASE_DIR / "terraform"))
WORK_DIR = Path(os.getenv("WORK_DIR", BASE_DIR / "deployments"))
STATE_FILE = Path(os.getenv("STATE_FILE", BASE_DIR / "state.json"))
PLUGIN_CACHE_DIR = Path(os.getenv("TF_PLUGIN_CACHE_DIR", BASE_DIR / ".terraform-plugins"))

PROXMOX_NODE = os.getenv("PROXMOX_NODE", "pve")
PROXMOX_DATASTORE = os.getenv("PROXMOX_DATASTORE", "local-lvm")
PROXMOX_BRIDGE = os.getenv("PROXMOX_BRIDGE", "vmbr0")
VM_TEMPLATE_ID = int(os.getenv("VM_TEMPLATE_ID", "9000"))
LXC_TEMPLATE_FILE = os.getenv("LXC_TEMPLATE_FILE", "local:vztmpl/ubuntu-22.04-standard_22.04-1_amd64.tar.zst")

IP_POOL_START = os.getenv("IP_POOL_START", "192.168.1.100")
IP_POOL_END = os.getenv("IP_POOL_END", "192.168.1.150")
NET_PREFIX = int(os.getenv("NET_PREFIX", "24"))
GATEWAY = os.getenv("GATEWAY", "192.168.1.1")
DNS_SERVER = os.getenv("DNS_SERVER", "1.1.1.1")

SSH_PUBLIC_KEY_FILE = os.getenv("SSH_PUBLIC_KEY_FILE", str(Path.home() / ".ssh/id_rsa.pub"))
SSH_PRIVATE_KEY_FILE = os.getenv("SSH_PRIVATE_KEY_FILE", str(Path.home() / ".ssh/id_rsa"))

AUTH_USER = os.getenv("AUTH_USER", "")
AUTH_PASSWORD = os.getenv("AUTH_PASSWORD", "")

# --------------------------------------------------------------------------
# Validation (listes blanches + expressions régulières)
# --------------------------------------------------------------------------
FRAMEWORKS = {"django", "flask", "nodejs", "laravel", "static"}
MACHINE_TYPES = {"vm", "lxc"}
SIZES = {
    "small": {"cpu": 1, "memory": 1024, "disk": 8},
    "medium": {"cpu": 2, "memory": 2048, "disk": 16},
    "large": {"cpu": 4, "memory": 4096, "disk": 32},
}
NAME_RE = re.compile(r"^[a-z][a-z0-9-]{1,30}[a-z0-9]$")
BRANCH_RE = re.compile(r"^[A-Za-z0-9._/-]{1,60}$")
ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")  # codes couleur / curseur des outils
GITHUB_RE = re.compile(r"^https://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+?(\.git)?$")

app = Flask(__name__)
_lock = threading.Lock()


# --------------------------------------------------------------------------
# Authentification HTTP Basic (optionnelle)
# --------------------------------------------------------------------------
def requires_auth(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if AUTH_USER:
            auth = request.authorization
            if not auth or auth.username != AUTH_USER or auth.password != AUTH_PASSWORD:
                return Response("Authentification requise", 401,
                                {"WWW-Authenticate": 'Basic realm="PaaS"'})
        return f(*args, **kwargs)
    return wrapper


# --------------------------------------------------------------------------
# Stockage de l'état (fichier JSON protégé par un verrou)
# --------------------------------------------------------------------------
def load_state():
    if not STATE_FILE.exists():
        return {}
    with open(STATE_FILE, "r", encoding="utf-8") as f:
        return json.load(f)


def save_state(state):
    tmp = STATE_FILE.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2, ensure_ascii=False)
    tmp.replace(STATE_FILE)


def update_deployment(dep_id, **fields):
    with _lock:
        state = load_state()
        if dep_id in state:
            state[dep_id].update(fields)
            save_state(state)


def allocate_ip():
    """Retourne la première IP libre du pool, ou None. À appeler sous verrou."""
    start = ipaddress.ip_address(IP_POOL_START)
    end = ipaddress.ip_address(IP_POOL_END)
    used = {d["ip"] for d in load_state().values()}
    ip = start
    while ip <= end:
        if str(ip) not in used:
            return str(ip)
        ip += 1
    return None


# --------------------------------------------------------------------------
# Terraform
# --------------------------------------------------------------------------
def terraform_env():
    env = os.environ.copy()
    # Le jeton n'est jamais écrit dans les fichiers : variable d'environnement uniquement.
    env["PROXMOX_VE_ENDPOINT"] = os.getenv("PROXMOX_VE_ENDPOINT", "")
    env["PROXMOX_VE_API_TOKEN"] = os.getenv("PROXMOX_VE_API_TOKEN", "")
    env["PROXMOX_VE_INSECURE"] = os.getenv("PROXMOX_VE_INSECURE", "false")
    env["TF_IN_AUTOMATION"] = "1"
    # Cache partagé : le provider est téléchargé une seule fois pour tous les déploiements
    env["TF_PLUGIN_CACHE_DIR"] = str(PLUGIN_CACHE_DIR)
    return env


def run_terraform(workdir, log_path, *args):
    with open(log_path, "a", encoding="utf-8") as log:
        log.write(f"\n$ terraform {' '.join(args)}\n")
        log.flush()
        proc = subprocess.run(
            [TERRAFORM_BIN, *args],
            cwd=workdir, env=terraform_env(),
            stdout=log, stderr=subprocess.STDOUT,
        )
    return proc.returncode == 0


def deploy_worker(dep_id):
    workdir = WORK_DIR / dep_id
    log_path = workdir / "deploy.log"
    update_deployment(dep_id, status="deploying")
    ok = run_terraform(workdir, log_path, "init", "-input=false", "-no-color") and \
        run_terraform(workdir, log_path, "apply", "-auto-approve", "-input=false", "-no-color",
                      "-var-file=terraform.tfvars.json")
    update_deployment(dep_id, status="online" if ok else "failed",
                      finished_at=datetime.now().isoformat(timespec="seconds"))


def destroy_worker(dep_id):
    workdir = WORK_DIR / dep_id
    log_path = workdir / "deploy.log"
    update_deployment(dep_id, status="destroying")
    ok = run_terraform(workdir, log_path, "destroy", "-auto-approve", "-input=false", "-no-color",
                       "-var-file=terraform.tfvars.json")
    if ok:
        with _lock:
            state = load_state()
            state.pop(dep_id, None)  # libère l'adresse IP
            save_state(state)
        shutil.rmtree(workdir, ignore_errors=True)
    else:
        update_deployment(dep_id, status="failed")


# --------------------------------------------------------------------------
# Routes
# --------------------------------------------------------------------------
def public(dep):
    d = dict(dep)
    d["url"] = f"http://{d['ip']}" if d["status"] == "online" else None
    return d


@app.route("/")
@requires_auth
def index():
    return render_template("index.html")


@app.route("/api/deploy", methods=["POST"])
@requires_auth
def deploy():
    data = request.get_json(silent=True) or {}
    name = str(data.get("name", "")).strip()
    machine_type = str(data.get("machine_type", "")).strip()
    framework = str(data.get("framework", "")).strip()
    github_url = str(data.get("github_url", "")).strip()
    branch = str(data.get("branch", "main")).strip() or "main"
    size = str(data.get("size", "small")).strip()

    errors = []
    if not NAME_RE.match(name):
        errors.append("Nom invalide (minuscules, chiffres, tirets ; 3 à 32 caractères).")
    if machine_type not in MACHINE_TYPES:
        errors.append("Type de machine invalide (vm ou lxc).")
    if framework not in FRAMEWORKS:
        errors.append("Framework non supporté.")
    if not GITHUB_RE.match(github_url):
        errors.append("URL invalide : seul https://github.com/utilisateur/projet est accepté.")
    if not BRANCH_RE.match(branch) or ".." in branch:
        errors.append("Nom de branche invalide.")
    if size not in SIZES:
        errors.append("Taille invalide.")
    if errors:
        return jsonify({"errors": errors}), 400

    # Vérifie la configuration du serveur avant de réserver une adresse IP
    if not os.getenv("PROXMOX_VE_API_TOKEN") or "xxxx" in os.getenv("PROXMOX_VE_API_TOKEN", ""):
        return jsonify({"errors": ["Jeton Proxmox non configuré (PROXMOX_VE_API_TOKEN dans .env)."]}), 500
    for key_file in (SSH_PUBLIC_KEY_FILE, SSH_PRIVATE_KEY_FILE):
        if not Path(key_file).is_file():
            return jsonify({"errors": [f"Clé SSH introuvable : {key_file}"]}), 500

    with _lock:
        state = load_state()
        if any(d["name"] == name for d in state.values()):
            return jsonify({"errors": ["Une application porte déjà ce nom."]}), 409
        ip = allocate_ip()
        if ip is None:
            return jsonify({"errors": ["Plus d'adresse IP disponible dans le pool."]}), 503
        dep_id = uuid.uuid4().hex[:8]
        state[dep_id] = {
            "id": dep_id, "name": name, "machine_type": machine_type,
            "framework": framework, "github_url": github_url, "branch": branch,
            "size": size, "ip": ip, "status": "pending",
            "created_at": datetime.now().isoformat(timespec="seconds"),
        }
        save_state(state)

    # Répertoire de travail propre au déploiement
    workdir = WORK_DIR / dep_id
    try:
        prepare_workdir(dep_id, workdir, name, machine_type, framework, github_url, branch, size, ip)
    except Exception as exc:  # libère l'IP si la préparation échoue
        shutil.rmtree(workdir, ignore_errors=True)
        with _lock:
            state = load_state()
            state.pop(dep_id, None)
            save_state(state)
        return jsonify({"errors": [f"Préparation impossible : {exc}"]}), 500

    threading.Thread(target=deploy_worker, args=(dep_id,), daemon=True).start()
    return jsonify(public(load_state()[dep_id])), 202


def prepare_workdir(dep_id, workdir, name, machine_type, framework, github_url, branch, size, ip):
    WORK_DIR.mkdir(parents=True, exist_ok=True)
    shutil.copytree(TEMPLATE_DIR, workdir, ignore=shutil.ignore_patterns(".terraform*", "*.tfstate*"))
    shutil.copytree(BASE_DIR / "scripts", workdir / "scripts")

    s = SIZES[size]
    tfvars = {
        "app_name": name, "machine_type": machine_type, "framework": framework,
        "github_url": github_url, "branch": branch,
        "cpu": s["cpu"], "memory": s["memory"], "disk": s["disk"],
        "ip_address": ip, "net_prefix": NET_PREFIX, "gateway": GATEWAY, "dns": DNS_SERVER,
        "node_name": PROXMOX_NODE, "datastore": PROXMOX_DATASTORE, "bridge": PROXMOX_BRIDGE,
        "vm_template_id": VM_TEMPLATE_ID, "lxc_template_file": LXC_TEMPLATE_FILE,
        "ssh_public_key": Path(SSH_PUBLIC_KEY_FILE).read_text(encoding="utf-8").strip(),
        "ssh_private_key_file": SSH_PRIVATE_KEY_FILE,
    }
    with open(workdir / "terraform.tfvars.json", "w", encoding="utf-8") as f:
        json.dump(tfvars, f, indent=2)


@app.route("/api/deployments")
@requires_auth
def list_deployments():
    with _lock:
        deps = [public(d) for d in load_state().values()]
    deps.sort(key=lambda d: d["created_at"], reverse=True)
    return jsonify(deps)


@app.route("/api/deployments/<dep_id>")
@requires_auth
def get_deployment(dep_id):
    with _lock:
        dep = load_state().get(dep_id)
    if not dep:
        return jsonify({"errors": ["Déploiement introuvable."]}), 404
    return jsonify(public(dep))


@app.route("/api/deployments/<dep_id>/logs")
@requires_auth
def get_logs(dep_id):
    if not re.fullmatch(r"[0-9a-f]{8}", dep_id):
        return jsonify({"errors": ["Identifiant invalide."]}), 400
    log_path = WORK_DIR / dep_id / "deploy.log"
    if not log_path.exists():
        return jsonify({"logs": ""})
    text = ANSI_RE.sub("", log_path.read_text(encoding="utf-8", errors="replace"))
    lines = text.splitlines()
    return jsonify({"logs": "\n".join(lines[-150:])})


@app.route("/api/deployments/<dep_id>", methods=["DELETE"])
@requires_auth
def delete_deployment(dep_id):
    with _lock:
        dep = load_state().get(dep_id)
    if not dep:
        return jsonify({"errors": ["Déploiement introuvable."]}), 404
    if dep["status"] in ("deploying", "destroying"):
        return jsonify({"errors": ["Opération en cours, réessayez plus tard."]}), 409
    threading.Thread(target=destroy_worker, args=(dep_id,), daemon=True).start()
    return jsonify({"message": "Destruction lancée."}), 202


if __name__ == "__main__":
    WORK_DIR.mkdir(parents=True, exist_ok=True)
    PLUGIN_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    if "xxxx" in os.getenv("PROXMOX_VE_API_TOKEN", "xxxx"):
        print("ATTENTION : PROXMOX_VE_API_TOKEN n'est pas configuré dans .env ; les déploiements échoueront.")
    app.run(host=os.getenv("HOST", "0.0.0.0"), port=int(os.getenv("PORT", "5000")))
