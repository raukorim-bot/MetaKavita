"""
Point d'entrée de l'application MetaKavita.

Ce module reste volontairement fin depuis le refactor architecture (voir
DEVELOPER.md section 11) : il assemble l'application Flask (extensions,
logging, middlewares, blueprints, handlers socket, workers de fond) mais ne
contient plus aucune logique métier ni aucune route directement. Toute la
logique a été déplacée vers :
  - kavita_constants.py / models.py : contrats de données partagés
  - services/            : moteur d'enrichissement, workers de fond, changelog
  - routes/              : blueprints HTTP (auth, pages, config, series, sync, misc)
  - sockets/handlers.py  : handlers Socket.IO

⚠️ Contrainte figée : Gunicorn est démarré avec `app:app` (voir Dockerfile).
Cette variable `app` doit donc rester un objet Flask créé au niveau module,
et NON le résultat d'une fabrique appelée conditionnellement.
"""

import eventlet
eventlet.monkey_patch()

# libcurl (`curl_cffi`, utilisé par les scrapers) échappe au monkey-patch : sans
# ceci, une requête lente gèle tout le worker et gunicorn finit par le tuer — le
# conteneur semble redémarrer. Voir services/eventlet_curl.py.
from services.eventlet_curl import install as _install_eventlet_curl  # noqa: E402

_install_eventlet_curl()

import os
import logging
import secrets
from datetime import timedelta

from extensions import socketio

# --- LOGGING : CONFIGURÉ EN TOUT PREMIER, AVANT TOUT AUTRE IMPORT INTERNE ---
# ⚠️ Ordre volontaire et fragile : `logging.info()` / `logging.warning()` etc.
# (les fonctions de module, PAS `logging.getLogger(x).info()`) appellent
# silencieusement `logging.basicConfig()` avec des réglages par défaut si le
# root logger n'a encore AUCUN handler. Plusieurs modules du projet
# (ex: `config_manager.load_config()`) journalisent ainsi dès leur premier
# appel. Si l'un d'eux s'exécute avant le `logging.basicConfig(handlers=[...])`
# ci-dessous, ce dernier devient un no-op (Python n'applique `basicConfig` que
# si le root logger n'a pas déjà de handler) : le `FileHandler` et surtout le
# `WebSocketLogHandler` (Live Logs de l'UI) ne sont alors JAMAIS attachés,
# silencieusement — seul un `StreamHandler` par défaut reste actif. C'est
# exactement ce qui s'est produit quand `config_manager.load_config()` a
# gagné son log diagnostique "[Config] Fichier de configuration : ..." : le
# tout premier appel (`_boot_config = load_config()` plus bas) s'exécutait
# avant que ce bloc n'existe encore à cet endroit, cassant les Live Logs sans
# aucune erreur visible. La logique ci-dessous doit donc rester la toute
# première chose que ce module fait après le monkey-patch eventlet — avant
# `config_manager`, `auth_manager`, `db_manager`, ou tout module qui pourrait
# journaliser à l'import.
class WebSocketLogHandler(logging.Handler):
    def emit(self, record):
        # On masque les logs verbeux de DEBUG pour ne pas polluer la console Web UI
        if record.levelno < logging.INFO:
            return

        log_entry = self.format(record)

        # Ignorer les lignes contenant [DEBUG] dans l'interface Web
        if '[DEBUG]' in log_entry:
            return

        try:
            # `socketio.emit()` échoue AVANT `socketio.init_app(app)` (`server`
            # vaut `None`) — typiquement pendant `_boot_config = load_config()`
            # ou le chargement des scrapers à l'import. Un `emit()` de Handler
            # ne doit JAMAIS faire remonter d'exception (sinon ça casse le boot)
            # NI appeler `handleError()` pour ce cas attendu : handleError dump
            # un traceback "--- Logging error ---" sur stderr à chaque ligne
            # loguée pendant le démarrage Gunicorn, ce qui pollue les logs Docker
            # sans apport (le FileHandler / StreamHandler ont déjà écrit la ligne).
            if getattr(socketio, "server", None) is None:
                return
            socketio.emit('log_update', {'data': log_entry})
        except Exception:
            # Best-effort Live Logs : ignorer silencieusement (pas de handleError).
            return

ws_handler = WebSocketLogHandler()
ws_formatter = logging.Formatter('%(asctime)s | %(message)s', datefmt='%H:%M:%S')
ws_handler.setFormatter(ws_formatter)

if not os.path.exists("data"):
    os.makedirs("data")

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler("data/metakavita.log", encoding='utf-8'),
        logging.StreamHandler(),
        ws_handler
    ]
)

logging.getLogger('werkzeug').setLevel(logging.ERROR)

from werkzeug.middleware.proxy_fix import ProxyFix
from flask import Flask, request, make_response

from auth_manager import (
    get_trusted_proxy_count,
    is_authenticated,
    login_gate,
    seed_user_from_env,
    setup_gate,
)
from config_manager import load_config
from translations import get_ui_translations
from cors_config import (
    parse_cors_allowed_origins_detailed,
    log_cors_config,
    is_origin_allowed,
)
from db_manager import init_db
from security_headers import apply_security_headers
from services.changelog_service import get_current_version
from services.background_tasks import start_background_workers

app = Flask(__name__)
# SECRET_KEY : toujours fournie par load_config() (générée au 1er boot).
# Jamais de fallback hardcodé public (ex-L1 audit).
_boot_config = load_config()
_secret_key = (_boot_config.get("SECRET_KEY") or "").strip()
if not _secret_key:
    _secret_key = secrets.token_hex(24)
    logging.error(
        get_ui_translations().get(
            "log_security_secret_key_ephemeral",
            "[Security] SECRET_KEY missing after load_config — ephemeral key generated for this process only. Check data/config.json.",
        )
    )
app.config['SECRET_KEY'] = _secret_key
# Cookie de session : Lax réduit le CSRF cross-site classique ; Secure à activer
# derrière HTTPS via reverse-proxy (SESSION_COOKIE_SECURE=1).
app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'
app.config['SESSION_COOKIE_HTTPONLY'] = True
if str(os.environ.get('SESSION_COOKIE_SECURE', '')).lower() in ('1', 'true', 'yes'):
    app.config['SESSION_COOKIE_SECURE'] = True

# --- CORS WHITELIST (Docker env CORS_ALLOWED_ORIGINS) ---
# Origins explicites uniquement ; liste vide = Same-Origin (on ne passe pas le
# kwarg à Socket.IO pour conserver le comportement par défaut du package).
CORS_ALLOWED_ORIGINS, CORS_STAR_IGNORED = parse_cors_allowed_origins_detailed()
if CORS_ALLOWED_ORIGINS:
    socketio.init_app(app, cors_allowed_origins=CORS_ALLOWED_ORIGINS)
else:
    socketio.init_app(app)
# --- SUPPORT REVERSE PROXY & SUBPATH (TICKET C17) ---
# Le nombre de proxies de confiance décide si les en-têtes `X-Forwarded-*` sont
# crus ou ignorés, et ce n'est PAS un détail cosmétique : `x_for` remplace
# `request.remote_addr` par la valeur de `X-Forwarded-For`. Derrière un reverse
# proxy c'est le comportement correct. En exposition directe — l'application
# écoute sur 0.0.0.0, choix explicite du mainteneur pour l'extension Companion —
# cet en-tête est fourni par le client lui-même, donc le faire varier suffirait à
# rendre le verrouillage par IP de `auth_manager` totalement inopérant.
#
# `TRUSTED_PROXY_COUNT=0` désactive l'ensemble des en-têtes forwarded et fait
# autorité sur le pair TCP réel. Défaut `1` : comportement historique inchangé
# pour les installations existantes derrière un proxy.
_trusted_proxies = get_trusted_proxy_count()
if _trusted_proxies:
    app.wsgi_app = ProxyFix(
        app.wsgi_app,
        x_for=_trusted_proxies,
        x_proto=_trusted_proxies,
        x_host=_trusted_proxies,
        x_prefix=_trusted_proxies,
    )
else:
    logging.info(
        get_ui_translations().get(
            "log_security_proxy_count_zero",
            "[Security] TRUSTED_PROXY_COUNT=0 — X-Forwarded-* headers ignored; IP lockout uses the real TCP peer address.",
        )
    )

# Env Docker prime ; sinon valeur persistée via setup/Config (C64 wizard).
root_path = (os.environ.get('ROOT_PATH') or '').strip() or (_boot_config.get('ROOT_PATH') or '').strip()
if root_path:
    root_path = '/' + root_path.strip('/')

    class ScriptNameStripper(object):
        def __init__(self, wsgi_app, script_name):
            self.wsgi_app = wsgi_app
            self.script_name = script_name

        def __call__(self, environ, start_response):
            path_info = environ.get('PATH_INFO', '')
            if path_info.startswith(self.script_name):
                environ['SCRIPT_NAME'] = self.script_name
                environ['PATH_INFO'] = path_info[len(self.script_name):] or '/'
            return self.wsgi_app(environ, start_response)

    app.wsgi_app = ScriptNameStripper(app.wsgi_app, root_path)

init_db()

# Amorçage optionnel du compte admin depuis ADMIN_PASSWORD_HASH (docker-compose).
# Sans effet si un compte existe déjà : cette fonction ne peut pas écraser un mot
# de passe en place.
seed_user_from_env()

# Durée de vie explicite de la session. Flask applique 31 jours par défaut à une
# session `permanent`, ce qui est très long pour une interface d'administration :
# 7 jours conserve le confort du « rester connecté » sans qu'un poste oublié
# reste indéfiniment authentifié.
app.config['PERMANENT_SESSION_LIFETIME'] = timedelta(days=7)

log_cors_config(CORS_ALLOWED_ORIGINS, star_ignored=CORS_STAR_IGNORED)


def _apply_cors_headers(response):
    """Pose les headers CORS uniquement si Origin est dans la whitelist Docker."""
    origin = request.headers.get("Origin")
    if not is_origin_allowed(origin, CORS_ALLOWED_ORIGINS):
        return response
    # Écho uniquement d'une origin whitelistée (jamais un reflet aveugle).
    response.headers["Access-Control-Allow-Origin"] = origin.strip().rstrip("/")
    response.headers["Access-Control-Allow-Credentials"] = "true"
    response.headers["Access-Control-Allow-Headers"] = (
        "Content-Type, Authorization, X-Requested-With, X-CSRF-Token"
    )
    response.headers["Access-Control-Allow-Methods"] = "GET, POST, PUT, DELETE, OPTIONS"
    response.headers.add("Vary", "Origin")
    return response


@app.before_request
def handle_cors_preflight():
    """Répond au preflight OPTIONS avant le gate login (sinon redirect 302 casse CORS)."""
    if request.method != "OPTIONS":
        return None
    if not is_origin_allowed(request.headers.get("Origin"), CORS_ALLOWED_ORIGINS):
        return None
    return _apply_cors_headers(make_response(("", 204)))


@app.after_request
def add_cors_headers(response):
    return _apply_cors_headers(response)


@app.after_request
def add_security_headers(response):
    return apply_security_headers(response)


# --- GATES D'AUTHENTIFICATION ---
# L'ORDRE D'ENREGISTREMENT EST SIGNIFICATIF. Flask exécute les `before_request`
# dans leur ordre de déclaration :
#
#   1. handle_cors_preflight (déclaré plus haut) — un OPTIONS doit recevoir ses
#      en-têtes CORS et non un 302, sinon le preflight casse.
#   2. setup_gate — sur une installation neuve aucun compte n'existe ; rediriger
#      d'abord vers /login n'offrirait aucun moyen d'entrer.
#   3. login_gate — exige une session une fois le compte créé.
#
# Les deux gates vivent dans `auth_manager.py` plutôt qu'ici, et ce n'est pas un
# choix esthétique : `tests/conftest.py` n'importe jamais `app.py` (threads de
# fond, logging fichier, chargement des scrapers à l'import), donc une logique
# écrite directement dans ce module serait impossible à tester. Voir
# tests/test_auth.py, qui les enregistre sur une app Flask ad hoc.
#
# ⚠️ Les deux listes blanches portent sur des NOMS D'ENDPOINTS Flask
# ('auth.login', 'sync.webhook', 'misc.healthz'...) : renommer un blueprint ou
# une vue déplace donc silencieusement la frontière de sécurité.
app.before_request(setup_gate)
app.before_request(login_gate)


@app.before_request
def csrf_protect():
    from csrf_utils import csrf_protect_before_request
    return csrf_protect_before_request()

# --- ENREGISTREMENT DES BLUEPRINTS (ROUTES HTTP PAR DOMAINE) ---
from routes.auth import auth_bp
from routes.pages import pages_bp
from routes.config import config_bp
from routes.series import series_bp
from routes.sync import sync_bp
from routes.misc import misc_bp
from routes.manual_review import manual_review_bp
from routes.diagnostics import diagnostics_bp
from routes.scrapers_manage import scrapers_manage_bp
from routes.companion import companion_bp
from routes.library_audit import library_audit_bp
from routes.volume_enrichment import volume_enrichment_bp
from routes.workshop import workshop_bp

app.register_blueprint(auth_bp)
app.register_blueprint(pages_bp)
app.register_blueprint(config_bp)
app.register_blueprint(series_bp)
app.register_blueprint(sync_bp)
app.register_blueprint(misc_bp)
app.register_blueprint(manual_review_bp)
app.register_blueprint(diagnostics_bp)
app.register_blueprint(scrapers_manage_bp)
app.register_blueprint(companion_bp)
app.register_blueprint(library_audit_bp)
app.register_blueprint(volume_enrichment_bp)
app.register_blueprint(workshop_bp)

# --- ENREGISTREMENT DES HANDLERS SOCKET.IO (effet de bord à l'import) ---
import sockets.handlers  # noqa: F401

# --- VERSION & CONTEXTE GLOBAL DES TEMPLATES ---
APP_VERSION = get_current_version()
from services.build_info import build_commit_short  # noqa: E402

@app.context_processor
def inject_globals():
    from csrf_utils import ensure_csrf_token
    from scrapers import ScraperRegistry
    return {
        'app_version': APP_VERSION,
        'build_commit_short': build_commit_short(),
        'csrf_token': ensure_csrf_token(),
        'is_authenticated': is_authenticated(),
        'proxy_cover_hosts': ScraperRegistry.get_proxy_cover_hosts(),
    }

# --- DÉMARRAGE DES WORKERS DE FOND (file de sync + auto-sync périodique) ---
# Démarré une seule fois au chargement du module, comme avant le refactor,
# pour rester compatible avec un déploiement Gunicorn à worker unique (-w 1).
start_background_workers()

if __name__ == '__main__':
    socketio.run(app, host='0.0.0.0', port=5010, allow_unsafe_werkzeug=True, debug=False)
