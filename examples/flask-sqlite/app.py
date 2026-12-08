"""Application de test « difficile » pour la PaaS privée.

Elle vérifie que la plateforme sait :
  - installer des dépendances pip (Flask-SQLAlchemy, SQLAlchemy) ;
  - lancer l'application avec Gunicorn derrière Nginx (en-têtes X-Forwarded-*) ;
  - écrire sur le disque en tant qu'utilisateur non privilégié (base SQLite) ;
  - servir des fichiers statiques et des templates ;
  - survivre à un redémarrage (systemd Restart=always) sans perdre les données.
"""
import getpass
import os
import platform
import socket
import time
from datetime import datetime, timezone

from flask import Flask, jsonify, redirect, render_template, request, url_for
from flask_sqlalchemy import SQLAlchemy
from werkzeug.middleware.proxy_fix import ProxyFix

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
os.makedirs(DATA_DIR, exist_ok=True)

app = Flask(__name__)
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///" + os.path.join(DATA_DIR, "app.db")
db = SQLAlchemy(app)

STARTED_AT = time.time()


class Message(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    author = db.Column(db.String(40), nullable=False)
    text = db.Column(db.String(280), nullable=False)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))

    def to_dict(self):
        return {"id": self.id, "author": self.author, "text": self.text,
                "created_at": self.created_at.isoformat()}


with app.app_context():
    db.create_all()


@app.route("/")
def index():
    messages = Message.query.order_by(Message.id.desc()).limit(50).all()
    return render_template("index.html", messages=messages, host=socket.gethostname())


@app.route("/messages", methods=["POST"])
def add_message():
    author = request.form.get("author", "").strip()[:40]
    text = request.form.get("text", "").strip()[:280]
    if author and text:
        db.session.add(Message(author=author, text=text))
        db.session.commit()
    return redirect(url_for("index"))


@app.route("/api/messages", methods=["GET", "POST"])
def api_messages():
    if request.method == "POST":
        data = request.get_json(silent=True) or {}
        author = str(data.get("author", "")).strip()[:40]
        text = str(data.get("text", "")).strip()[:280]
        if not author or not text:
            return jsonify({"error": "author et text sont obligatoires"}), 400
        msg = Message(author=author, text=text)
        db.session.add(msg)
        db.session.commit()
        return jsonify(msg.to_dict()), 201
    return jsonify([m.to_dict() for m in Message.query.order_by(Message.id).all()])


@app.route("/api/health")
def health():
    try:
        count = Message.query.count()
        return jsonify({"status": "ok", "database": "ok", "messages": count})
    except Exception as exc:  # base inaccessible = application dégradée
        return jsonify({"status": "error", "database": str(exc)}), 500


@app.route("/api/info")
def info():
    return jsonify({
        "hostname": socket.gethostname(),
        "python": platform.python_version(),
        "pid": os.getpid(),
        "user": getpass.getuser(),
        "uptime_s": round(time.time() - STARTED_AT, 1),
        "client_ip": request.remote_addr,
        "scheme": request.scheme,
        "host": request.host,
        "data_dir_writable": os.access(DATA_DIR, os.W_OK),
    })


@app.route("/api/compute")
def compute():
    """Petit calcul CPU : nombre de nombres premiers inférieurs à n (n <= 200000)."""
    try:
        n = min(max(int(request.args.get("n", 50000)), 2), 200000)
    except ValueError:
        return jsonify({"error": "n doit être un entier"}), 400
    t0 = time.perf_counter()
    sieve = bytearray([1]) * n
    sieve[0:2] = b"\x00\x00"
    for i in range(2, int(n ** 0.5) + 1):
        if sieve[i]:
            sieve[i * i::i] = bytearray(len(sieve[i * i::i]))
    return jsonify({"n": n, "primes": sum(sieve),
                    "ms": round((time.perf_counter() - t0) * 1000, 2)})


@app.route("/crash")
def crash():
    """Tue le processus : systemd doit relancer l'application en quelques secondes."""
    os._exit(1)


if __name__ == "__main__":
    app.run(debug=True)
