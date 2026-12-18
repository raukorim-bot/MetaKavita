"""BF216 — Kavita 0.9.2 ne rend plus `coverImage`.

Jusqu'à la 0.9.1, `SeriesDto`, `VolumeDto` et `ChapterDto` portaient le nom du
fichier de jaquette. MetaKavita s'en servait de version (`?v=`) pour le cache
de l'Atelier, et de preuve qu'une jaquette existe pour l'Inventaire. La 0.9.2
l'a remplacé par le booléen `hasCoverImage` : plus rien ne change dans le DTO
quand la jaquette change.

Sans correctif : `?v=0` pour toujours, un fichier de cache jamais relu, donc
l'ancienne jaquette à l'écran après un envoi — et « sans jaquette » partout.
"""
from __future__ import annotations

import os
import time

import pytest
from flask import Flask

from kavita_api import KavitaAPI
from services import kavita_cover_cache
from services.library_audit.volume_report import _has_cover
from services.workshop import cover_url_for


class FakeResponse:
    def __init__(self, status_code=200):
        self.status_code = status_code
        self.text = ""


@pytest.fixture
def api():
    client = KavitaAPI("http://kavita.test", "key")
    client.token = "jeton"
    return client


@pytest.fixture
def client(isolated_db, monkeypatch):
    import routes.workshop as rw
    from routes.workshop import workshop_bp

    config = {
        "VOLUME_ENRICHMENT_ENABLED": True,
        "KAVITA_URL": "http://kavita.local",
        "KAVITA_API_KEY": "secret-key",
    }
    monkeypatch.setattr(rw, "load_config", lambda: config)

    app = Flask(__name__)
    app.config.update(TESTING=True, SECRET_KEY="test-secret")
    app.register_blueprint(workshop_bp)
    return app.test_client()


class CountingApi:
    def __init__(self):
        self.calls = []
        self.image = b"\xff\xd8\xffA"

    def fetch_kavita_image(self, kind, entity_id):
        self.calls.append((kind, entity_id))
        return self.image, "image/jpeg"


def _version(url: str) -> str:
    return url.rsplit("v=", 1)[1]


# --- Version de la jaquette -------------------------------------------------


def test_a_kavita_cover_name_still_wins():
    """Kavita ≤ 0.9.1 : le nom du fichier reste la version, même si MetaKavita
    a noté un envoi entre-temps."""
    before = cover_url_for("series", 7, "series7.png")
    kavita_cover_cache.bump("series", 7)

    assert cover_url_for("series", 7, "series7.png") == before
    assert not kavita_cover_cache.is_weak(_version(before))


def test_without_a_cover_name_the_version_follows_what_metakavita_sent():
    assert _version(cover_url_for("chapter", 42, "")) == "0"

    stamp = kavita_cover_cache.bump("chapter", 42)

    assert stamp
    assert _version(cover_url_for("chapter", 42, "")) == stamp
    # Un repère par entité : la série voisine ne change pas d'adresse.
    assert _version(cover_url_for("series", 42, "")) == "0"
    assert _version(cover_url_for("chapter", 43, "")) == "0"


def test_two_sends_give_two_versions():
    first = kavita_cover_cache.bump("series", 7)
    time.sleep(0.005)
    assert kavita_cover_cache.bump("series", 7) != first


def test_a_local_version_is_a_valid_weak_etag():
    stamp = kavita_cover_cache.bump("series", 7)

    assert kavita_cover_cache.safe_etag(stamp) == stamp
    assert kavita_cover_cache.is_weak(stamp)
    assert kavita_cover_cache.is_weak("0")
    assert kavita_cover_cache.is_weak("../etc/passwd")
    assert not kavita_cover_cache.is_weak("abc123def456")


def test_the_stamp_survives_the_pruning_of_old_cover_files():
    stamp = kavita_cover_cache.bump("series", 7)
    kavita_cover_cache.write("series", 7, stamp, b"img", "image/jpeg")

    assert kavita_cover_cache.local_version("series", 7) == stamp


def test_purging_a_series_drops_its_stamp_too():
    kavita_cover_cache.bump("series", 7)
    kavita_cover_cache.bump("series", 70)

    kavita_cover_cache.purge_series(7)

    assert kavita_cover_cache.local_version("series", 7) == ""
    assert kavita_cover_cache.local_version("series", 70) != ""


# --- Les envois notent la jaquette ------------------------------------------


def test_a_series_cover_upload_changes_the_version(api, monkeypatch):
    monkeypatch.setattr(KavitaAPI, "_download_cover_base64", lambda self, url: ("QUJD", ""))
    monkeypatch.setattr("kavita_api.requests.post", lambda url, **kw: FakeResponse(200))

    ok, _msg = api.upload_series_cover(7, "https://cdn.test/c.jpg")

    assert ok is True
    assert kavita_cover_cache.local_version("series", 7) != ""


def test_a_chapter_cover_upload_changes_the_version(api, monkeypatch):
    monkeypatch.setattr(KavitaAPI, "_download_cover_base64", lambda self, url: ("QUJD", ""))
    monkeypatch.setattr("kavita_api.requests.post", lambda url, **kw: FakeResponse(200))

    ok, _msg = api.upload_chapter_cover(42, "https://cdn.test/c.jpg")

    assert ok is True
    assert kavita_cover_cache.local_version("chapter", 42) != ""


@pytest.mark.parametrize("method,kind", [("upload_series_cover", "series"), ("upload_chapter_cover", "chapter")])
def test_a_refused_upload_leaves_the_version_alone(api, monkeypatch, method, kind):
    """Kavita a gardé l'ancienne jaquette : changer d'adresse ferait relire la
    même image pour rien."""
    monkeypatch.setattr(KavitaAPI, "_download_cover_base64", lambda self, url: ("QUJD", ""))
    monkeypatch.setattr("kavita_api.requests.post", lambda url, **kw: FakeResponse(400))

    ok, _msg = getattr(api, method)(7, "https://cdn.test/c.jpg")

    assert ok is False
    assert kavita_cover_cache.local_version(kind, 7) == ""


def test_a_broken_cache_never_fails_a_successful_upload(api, monkeypatch):
    monkeypatch.setattr(KavitaAPI, "_download_cover_base64", lambda self, url: ("QUJD", ""))
    monkeypatch.setattr("kavita_api.requests.post", lambda url, **kw: FakeResponse(200))

    def boom(kind, entity_id):
        raise OSError("disque plein")

    monkeypatch.setattr(kavita_cover_cache, "bump", boom)

    ok, _msg = api.upload_series_cover(7, "https://cdn.test/c.jpg")

    assert ok is True


# --- Le proxy de jaquettes ---------------------------------------------------


@pytest.mark.parametrize("version", ["0", "w19a2b3c4d5"])
def test_a_weak_version_is_neither_immutable_nor_answered_304(client, monkeypatch, version):
    import routes.workshop as rw

    fake = CountingApi()
    monkeypatch.setattr(rw, "_api", lambda: fake)
    url = f"/api/kavita-cover/series/7?v={version}"

    first = client.get(url)
    again = client.get(url, headers={"If-None-Match": f'"{version}"'})

    assert first.status_code == 200
    assert again.status_code == 200
    assert again.data == fake.image
    cache_control = first.headers.get("Cache-Control") or ""
    assert "immutable" not in cache_control
    assert f"max-age={kavita_cover_cache.WEAK_TTL}" in cache_control
    # Dans la fenêtre de fraîcheur, le disque sert : un seul appel à Kavita.
    assert fake.calls == [("series", 7)]


def test_a_weak_cover_file_is_read_again_from_kavita_once_stale(client, monkeypatch):
    """La jaquette a changé depuis Kavita même (scan, envoi à la main) : aucun
    repère ne le dit, seul l'âge du fichier le rattrape."""
    import routes.workshop as rw

    fake = CountingApi()
    monkeypatch.setattr(rw, "_api", lambda: fake)
    url = "/api/kavita-cover/series/7?v=0"

    assert client.get(url).data == b"\xff\xd8\xffA"

    fake.image = b"\xff\xd8\xffB"
    blob, _mime = kavita_cover_cache._paths("series", 7, "0")
    old = time.time() - kavita_cover_cache.WEAK_TTL - 5
    os.utime(blob, (old, old))

    assert client.get(url).data == b"\xff\xd8\xffB"
    assert len(fake.calls) == 2


def test_a_strong_cover_file_never_goes_stale(client, monkeypatch):
    """Kavita ≤ 0.9.1 : le nom du fichier change avec la jaquette, le cache
    reste donc sans limite d'âge — c'est tout son intérêt pour le rail."""
    import routes.workshop as rw

    fake = CountingApi()
    monkeypatch.setattr(rw, "_api", lambda: fake)
    url = "/api/kavita-cover/series/7?v=abc123def456"

    client.get(url)
    blob, _mime = kavita_cover_cache._paths("series", 7, "abc123def456")
    old = time.time() - 10 * kavita_cover_cache.WEAK_TTL
    os.utime(blob, (old, old))
    cached = client.get(url)
    not_modified = client.get(url, headers={"If-None-Match": '"abc123def456"'})

    assert fake.calls == [("series", 7)]
    assert "immutable" in (cached.headers.get("Cache-Control") or "")
    assert not_modified.status_code == 304


def test_the_cover_just_sent_is_the_one_served(client, api, monkeypatch):
    """Le scénario entier, tel que Kavita 0.9.2 le fait vivre à l'Atelier."""
    import routes.workshop as rw

    fake = CountingApi()
    monkeypatch.setattr(rw, "_api", lambda: fake)
    monkeypatch.setattr(KavitaAPI, "_download_cover_base64", lambda self, url: ("QUJD", ""))
    monkeypatch.setattr("kavita_api.requests.post", lambda url, **kw: FakeResponse(200))

    before = cover_url_for("chapter", 42, "")
    assert client.get(before).data == b"\xff\xd8\xffA"

    fake.image = b"\xff\xd8\xffB"
    assert api.upload_chapter_cover(42, "https://cdn.test/c.jpg")[0] is True
    after = cover_url_for("chapter", 42, "")

    assert after != before
    assert client.get(after).data == b"\xff\xd8\xffB"


# --- Inventaire ---------------------------------------------------------------


@pytest.mark.parametrize(
    "dto,expected",
    [
        ({"coverImage": "chapter42.png"}, True),   # Kavita ≤ 0.9.1
        ({"hasCoverImage": True}, True),           # Kavita 0.9.2
        ({"hasCoverImage": False}, False),
        ({"coverImage": "", "hasCoverImage": False}, False),
        ({"coverImageLocked": True}, False),       # un verrou n'est pas une image
        ({}, False),
    ],
)
def test_a_cover_is_recognised_on_both_sides_of_kavita_092(dto, expected):
    assert _has_cover(dto) is expected
