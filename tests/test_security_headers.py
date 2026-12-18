"""BF217 / BF218 — bibliothèques servies par MetaKavita, en-têtes de sécurité.

Trois constats de l'audit du 18/12, faits sur l'application lancée :

* `socket.io` et `chart.js` venaient d'un CDN, sans contrôle d'intégrité : une
  instance sans Internet perdait le journal en direct, et `/stats` levait
  `Chart is not defined` ;
* aucune réponse ne portait d'en-tête de sécurité ;
* `app.py` avait été enregistré une fois dans le mauvais encodage.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest
from flask import Flask, make_response

from companion_csp import apply_companion_embed_framing_headers
from security_headers import apply_security_headers

ROOT = Path(__file__).resolve().parent.parent
TEMPLATES = sorted((ROOT / "templates").rglob("*.html"))


@pytest.fixture
def client():
    app = Flask(__name__)
    app.after_request(apply_security_headers)

    @app.route("/page")
    def page():
        return "<p>ok</p>"

    @app.route("/embed")
    def embed():
        return apply_companion_embed_framing_headers(
            make_response("<p>embed</p>"), ["http://kavita.local"]
        )

    @app.route("/deja")
    def deja():
        resp = make_response("x")
        resp.headers["Referrer-Policy"] = "no-referrer"
        resp.headers["X-Content-Type-Options"] = "nosniff"
        return resp

    @app.route("/xfo")
    def xfo():
        resp = make_response("x")
        resp.headers["X-Frame-Options"] = "SAMEORIGIN"
        return resp

    return app.test_client()


def test_an_ordinary_page_cannot_be_framed_by_another_site(client):
    headers = client.get("/page").headers

    assert headers["Content-Security-Policy"] == "frame-ancestors 'self'"
    assert headers["X-Frame-Options"] == "SAMEORIGIN"
    assert headers["X-Content-Type-Options"] == "nosniff"
    assert headers["Referrer-Policy"] == "same-origin"


def test_errors_carry_the_headers_too(client):
    res = client.get("/absente")

    assert res.status_code == 404
    assert res.headers["X-Frame-Options"] == "SAMEORIGIN"
    assert res.headers["X-Content-Type-Options"] == "nosniff"


def test_the_companion_embed_keeps_its_own_framing_policy(client):
    """Seul document fait pour être encadré par Kavita : remplacer sa politique
    fermerait la Super Review dans la page Kavita."""
    headers = client.get("/embed").headers

    assert "http://kavita.local" in headers["Content-Security-Policy"]
    assert headers["Content-Security-Policy"] != "frame-ancestors 'self'"
    assert "X-Frame-Options" not in headers
    assert headers["X-Content-Type-Options"] == "nosniff"


def test_a_header_already_chosen_by_a_route_is_kept(client):
    headers = client.get("/deja").headers

    assert headers["Referrer-Policy"] == "no-referrer"
    assert headers.get_all("X-Content-Type-Options") == ["nosniff"]


def test_a_declared_dashboard_may_frame_metakavita(client, monkeypatch):
    monkeypatch.setenv("FRAME_ANCESTORS", "https://dash.exemple/, https://autre.exemple")

    headers = client.get("/page").headers

    assert headers["Content-Security-Policy"] == (
        "frame-ancestors 'self' https://dash.exemple https://autre.exemple"
    )
    # `X-Frame-Options` ne connaît pas de liste : le garder refuserait le tableau de bord.
    assert "X-Frame-Options" not in headers
    # Y compris celui qu'une route aurait posé d'elle-même.
    assert "X-Frame-Options" not in client.get("/xfo").headers


@pytest.mark.parametrize(
    "raw",
    [
        "*",
        "javascript:alert(1)",
        "https://dash.exemple/chemin",
        "'none'; script-src *",
        "",
        # Une origine « valide » suivie d'autre chose : dans l'en-tête, la suite
        # serait une seconde source, ou une seconde directive.
        "https://dash.exemple *",
        "https://dash.exemple; script-src *",
        "https://dash exemple",
    ],
)
def test_a_value_that_is_not_an_origin_opens_nothing(client, monkeypatch, raw):
    monkeypatch.setenv("FRAME_ANCESTORS", raw)

    headers = client.get("/page").headers

    assert headers["Content-Security-Policy"] == "frame-ancestors 'self'"
    assert headers["X-Frame-Options"] == "SAMEORIGIN"


def test_the_application_installs_the_headers():
    """`app.py` n'est importé par aucun test (il démarre les fils de fond) : le
    branchement se lit donc dans sa source."""
    source = (ROOT / "app.py").read_text(encoding="utf-8")

    assert "from security_headers import apply_security_headers" in source
    assert re.search(
        r"@app\.after_request\s+def add_security_headers\(response\):\s+return apply_security_headers\(response\)",
        source,
    )


# --- Bibliothèques tierces ---------------------------------------------------


def test_there_are_templates_to_read():
    assert len(TEMPLATES) >= 5


@pytest.mark.parametrize("template", TEMPLATES, ids=lambda p: p.name)
def test_no_template_runs_a_script_from_another_host(template):
    html = template.read_text(encoding="utf-8")

    assert not re.findall(r"<script[^>]+src\s*=\s*[\"'](?:https?:)?//[^\"']+", html, flags=re.I)


def test_every_vendored_library_a_template_asks_for_exists():
    asked = set()
    for template in TEMPLATES:
        asked.update(re.findall(r"filename='(vendor/[^']+)'", template.read_text(encoding="utf-8")))

    assert {"vendor/socket.io-4.0.1.min.js", "vendor/chart-4.4.7.umd.min.js"} <= asked
    for name in asked:
        path = ROOT / "static" / name
        assert path.is_file() and path.stat().st_size > 10_000, name


@pytest.mark.parametrize(
    "name,marker",
    [
        ("socket.io-4.0.1.min.js", "Socket.IO v4.0.1"),
        ("chart-4.4.7.umd.min.js", "Chart.js v4.4.7"),
    ],
)
def test_a_vendored_file_is_the_version_its_name_says(name, marker):
    text = (ROOT / "static" / "vendor" / name).read_text(encoding="utf-8")

    assert marker in text[:300]
    # Pas de carte de sources à aller chercher : elle n'est pas embarquée.
    assert "sourceMappingURL" not in text


def test_the_pages_that_open_a_socket_load_the_client():
    """`websocket.js` se tait si `io` n'existe pas : un gabarit qui oublierait
    le client perdrait le journal en direct sans la moindre erreur."""
    for name in ("index.html", "volumes.html", "companion_embed.html"):
        html = (ROOT / "templates" / name).read_text(encoding="utf-8")
        client_at = html.index("vendor/socket.io-4.0.1.min.js")
        assert client_at < html.index("js/websocket.js"), name


# --- Encodage ------------------------------------------------------------------


def test_app_py_is_not_double_encoded():
    """De l'UTF-8 relu en cp1252 puis réenregistré : « entrÃ©e », « âš ï¸ »."""
    source = (ROOT / "app.py").read_text(encoding="utf-8")

    assert not re.findall("Ã.|â€|ðŸ|âš", source)
    assert "Point d'entrée de l'application MetaKavita." in source


@pytest.mark.parametrize(
    "origin,expected",
    [
        ("https://kavita.exemple", True),
        ("http://192.168.1.5:5000", True),
        ("http://[::1]:5000", True),
        ("http://nas", True),
        ("https://kavita.exemple *", False),
        ("https://kavita.exemple; script-src *", False),
        ("https://user:pass@kavita.exemple", False),
        ("https://kavita.exemple/chemin", False),
        ("ftp://kavita.exemple", False),
    ],
)
def test_an_origin_is_a_host_and_a_port_and_nothing_else(origin, expected):
    """`top_origin` vient de l'adresse de l'embed du Companion et finit dans sa
    `Content-Security-Policy` : il ne doit rien pouvoir y ajouter."""
    from companion_csp import is_http_origin

    assert is_http_origin(origin) is expected
