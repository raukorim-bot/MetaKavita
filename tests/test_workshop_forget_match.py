"""
« Oublier le mauvais appariement » (Kavita 0.9.2).

`POST /api/Series/clear-external-ids` efface tous les identifiants externes
d'une série et de ses chapitres. L'Atelier l'appelle, puis oublie ce que
MetaKavita a retenu de l'appariement (ID forcé, reviews en attente, index de
tomes mémoïsé, cache d'Inventaire). Sur un Kavita plus ancien, rien n'est
touché d'un côté ni de l'autre, et le message le dit.
"""

from __future__ import annotations

import pytest
import requests
from flask import Flask

from kavita_api import KavitaAPI
from models import SeriesOverride


def _api():
    api = KavitaAPI("http://kavita.local", "fake-api-key")
    api.token = "fake-token"
    api.headers = {"Authorization": "Bearer fake-token"}
    return api


@pytest.fixture(autouse=True)
def _forget_unavailable_routes():
    KavitaAPI._unavailable_routes.clear()
    yield
    KavitaAPI._unavailable_routes.clear()


class TestClearSeriesExternalIds:
    def test_kavita_092_clears_the_ids(self, mocker):
        post = mocker.patch("kavita_api.requests.post", return_value=mocker.Mock(status_code=200, text=""))

        assert _api().clear_series_external_ids(7) == ("ok", "")
        assert post.call_args[0][0] == "http://kavita.local/api/Series/clear-external-ids?seriesId=7"

    def test_an_older_kavita_answers_404_once_and_is_not_asked_again(self, mocker):
        post = mocker.patch("kavita_api.requests.post", return_value=mocker.Mock(status_code=404, text=""))
        api = _api()

        assert api.clear_series_external_ids(7) == ("unsupported", "")
        assert api.clear_series_external_ids(8)[0] == "unsupported"
        assert post.call_count == 1

    def test_an_unknown_series_on_kavita_092_is_not_an_old_kavita(self, mocker):
        """`NotFound()` du contrôleur porte un corps problem+json ; la route, elle, existe."""
        problem = '{"title":"Not Found","status":404}'
        post = mocker.patch(
            "kavita_api.requests.post", return_value=mocker.Mock(status_code=404, text=problem)
        )
        api = _api()

        assert api.clear_series_external_ids(999) == ("not_found", "")
        assert api.clear_series_external_ids(999) == ("not_found", "")
        assert post.call_count == 2, "une série inconnue ne fait pas passer la route pour absente"

    def test_a_network_error_never_raises(self, mocker):
        mocker.patch(
            "kavita_api.requests.post", side_effect=requests.exceptions.ConnectionError("boom")
        )
        state, detail = _api().clear_series_external_ids(7)
        assert state == "error"
        assert detail


class _FakeApi:
    def __init__(self, state="ok", series=True):
        self.state = state
        self.series = series
        self.cleared = []

    def fetch_series(self, sid, timeout=15):
        if not self.series:
            return None, "series_not_found"
        return {"id": sid, "name": "Saga"}, None

    def clear_series_external_ids(self, sid):
        self.cleared.append(sid)
        return self.state, ("HTTP 500" if self.state == "error" else "")


@pytest.fixture
def seeded(isolated_db, monkeypatch):
    """Une série appariée de force à la mauvaise œuvre, avec ce que Meta en retient."""
    db = isolated_db
    db.save_series_override(
        SeriesOverride(
            series_id=1,
            forced_id="30013",
            alternative_title="Saga (VF)",
            forced_provider="ANILIST",
            targeted_fields="summary,genres",
            publisher_pref="LOCALIZED",
            alt_title_langs="fr",
        )
    )
    db.park_pending_review("rev-1", 1, "Saga", "[]")
    db.save_volume_report_cache(1, {"badge": "2/9", "catalog": {"provider_id": "30013"}})
    forgotten = []
    monkeypatch.setattr("services.workshop.forget_series", lambda sid: forgotten.append(sid) or 3)
    return {"db": db, "forgotten": forgotten}


def _row(db):
    return db.get_all_cached_data()[1]


def test_kavita_092_forgets_the_match_on_both_sides(seeded):
    from services.workshop import forget_series_match

    api = _FakeApi("ok")
    result = forget_series_match(api, 1)

    db = seeded["db"]
    row = _row(db)
    assert result["success"] is True
    assert api.cleared == [1]
    assert not row["forced_id"]
    assert row["forced_provider"] == "AUTO"
    assert row["alternative_title"] == "Saga (VF)", "le titre alternatif dit comment écrire, pas quoi"
    assert row["publisher_pref"] == "LOCALIZED"
    assert row["targeted_fields"] == "summary,genres"
    assert db.count_pending_reviews() == 0, "les candidats de la review venaient du mauvais appariement"
    assert seeded["forgotten"] == [1], "l'index de tomes mémoïsé ramènerait le même appariement"
    assert db.get_volume_report_cache(1) is None, "l'attendu de l'Inventaire venait des anciens identifiants"
    assert result["reviews_dropped"] == 1


@pytest.mark.parametrize("state", ["unsupported", "error", "not_found"])
def test_when_kavita_does_not_clear_nothing_is_forgotten_here(seeded, state):
    from services.workshop import forget_series_match

    result = forget_series_match(_FakeApi(state), 1)

    db = seeded["db"]
    row = _row(db)
    assert result == {"success": False, "error": state, "detail": "HTTP 500" if state == "error" else ""}
    assert row["forced_id"] == "30013"
    assert row["forced_provider"] == "ANILIST"
    assert db.count_pending_reviews() == 1
    assert seeded["forgotten"] == []
    assert db.get_volume_report_cache(1) is not None


def test_an_unknown_series_is_not_sent_to_kavita(seeded):
    from services.workshop import forget_series_match

    api = _FakeApi(series=False)
    assert forget_series_match(api, 1) == {"success": False, "error": "not_found"}
    assert api.cleared == []


@pytest.fixture
def client(isolated_db, monkeypatch):
    import routes.workshop as rw

    config = {"UI_LANG": "fr", "VOLUME_ENRICHMENT_ENABLED": True, "KAVITA_URL": "http://k", "KAVITA_API_KEY": "x"}
    monkeypatch.setattr(rw, "load_config", lambda: config)
    app = Flask(__name__)
    app.config.update(TESTING=True, SECRET_KEY="test-secret")
    app.register_blueprint(rw.workshop_bp)
    return app.test_client()


def test_route_says_an_older_kavita_needs_092(client, monkeypatch):
    import routes.workshop as rw

    monkeypatch.setattr(rw, "_api", lambda: _FakeApi("unsupported"))
    res = client.post("/api/series/1/workshop/forget-match", json={})

    assert res.status_code == 409
    body = res.get_json()
    assert body["success"] is False
    assert "0.9.2" in body["error"]
    assert body["reason"] == "unsupported"


def test_route_reports_success(client, monkeypatch, seeded):
    import routes.workshop as rw

    monkeypatch.setattr(rw, "_api", lambda: _FakeApi("ok"))
    res = client.post("/api/series/1/workshop/forget-match", json={})

    assert res.status_code == 200
    body = res.get_json()
    assert body["success"] is True
    assert body["forced_cleared"] is True
    assert body["reviews_dropped"] == 1


def test_route_on_network_error_names_the_cause(client, monkeypatch):
    import routes.workshop as rw

    monkeypatch.setattr(rw, "_api", lambda: _FakeApi("error"))
    res = client.post("/api/series/1/workshop/forget-match", json={})

    assert res.status_code == 502
    assert "HTTP 500" in res.get_json()["error"]
