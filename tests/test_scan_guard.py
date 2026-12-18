"""
Ne pas enrichir pendant un scan Kavita (Kavita 0.9.2).

`GET /api/Server/activity` liste ce qui tourne ; un scan de bibliothèque y
apparaît sous `FileScanProgress` puis `ScanProgress` (vu sur un Kavita 0.9.2
réel) et disparaît à la fin de sa tâche. Lot, auto-sync et webhook attendent
cette fin, sous un plafond. Sur un Kavita plus ancien (404) ou en cas d'erreur,
rien n'attend : c'est le comportement d'avant.
"""

from __future__ import annotations

import logging

import pytest
import requests

import services.background_tasks as bg
from kavita_api import KavitaAPI
from services import scan_guard as sg

T = {}


def _api():
    api = KavitaAPI("http://kavita.local", "fake-api-key")
    api.token = "fake-token"
    api.headers = {"Authorization": "Bearer fake-token"}
    return api


@pytest.fixture(autouse=True)
def _clean_state():
    KavitaAPI._unavailable_routes.clear()
    sg.reset_state()
    yield
    KavitaAPI._unavailable_routes.clear()
    sg.reset_state()


def _snapshot(*running):
    return {"bootId": "b", "running": list(running), "scheduled": [], "recentJobs": []}


FILE_SCAN = {
    "name": "FileScanProgress",
    "title": "Scanning Mangas",
    "eventType": "updated",
    "body": {"libraryId": 1, "libraryName": "Mangas"},
}
COVERS = {"name": "CoverUpdateProgress", "title": "Refreshing Covers", "body": {"libraryId": 1}}


class TestScanActivity:
    def test_kavita_092_reports_a_running_scan(self, mocker):
        get = mocker.patch(
            "kavita_api.requests.get",
            return_value=mocker.Mock(status_code=200, text="{}", json=lambda: _snapshot(FILE_SCAN, COVERS)),
        )
        activity = _api().get_scan_activity()

        assert get.call_args[0][0] == "http://kavita.local/api/Server/activity"
        assert activity == {"scanning": True, "library_ids": [1], "titles": ["Scanning Mangas"]}

    def test_other_tasks_are_not_a_scan(self, mocker):
        mocker.patch(
            "kavita_api.requests.get",
            return_value=mocker.Mock(status_code=200, text="{}", json=lambda: _snapshot(COVERS)),
        )
        assert _api().get_scan_activity()["scanning"] is False

    def test_an_older_kavita_answers_404_once(self, mocker):
        get = mocker.patch("kavita_api.requests.get", return_value=mocker.Mock(status_code=404, text=""))
        api = _api()

        assert api.get_scan_activity() is None
        assert api.get_scan_activity() is None
        assert get.call_count == 1

    def test_a_network_error_is_unknown_and_retried(self, mocker):
        get = mocker.patch("kavita_api.requests.get", side_effect=requests.exceptions.ConnectTimeout("t"))
        api = _api()

        assert api.get_scan_activity() is None
        assert api.get_scan_activity() is None
        assert get.call_count == 2


class _FakeApi:
    """Rend les états successifs, puis répète le dernier."""

    def __init__(self, *states):
        self.states = list(states)
        self.calls = 0

    def get_scan_activity(self):
        self.calls += 1
        state = self.states[min(self.calls - 1, len(self.states) - 1)]
        if state is None:
            return None
        return {"scanning": state, "library_ids": [1], "titles": ["Scanning Mangas"] if state else []}


class _Clock:
    def __init__(self):
        self.now = 1000.0
        self.sleeps = []

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds


def _wait(api, clock, config=None, **kw):
    return sg.wait_for_kavita_scan(
        config if config is not None else {}, T, label="Saga", api=api, sleep=clock.sleep, clock=clock, **kw
    )


def test_no_scan_means_no_wait():
    clock, api = _Clock(), _FakeApi(False)
    assert _wait(api, clock) == "idle"
    assert clock.sleeps == []


def test_a_running_scan_is_waited_for_and_logged(caplog):
    clock, api = _Clock(), _FakeApi(True, True, False)
    with caplog.at_level(logging.INFO):
        assert _wait(api, clock) == "waited"

    assert clock.sleeps == [sg.SCAN_POLL_S, sg.SCAN_POLL_S]
    assert "Scanning Mangas" in caplog.text
    assert "reprend" in caplog.text


def test_the_wait_is_capped_and_not_repeated_for_the_same_scan(caplog):
    clock, api = _Clock(), _FakeApi(True)
    with caplog.at_level(logging.WARNING):
        assert _wait(api, clock) == "timeout"
    assert sum(clock.sleeps) == sg.SCAN_WAIT_MAX_S, "jamais d'attente infinie"
    assert "10 min" in caplog.text

    clock.sleeps.clear()
    assert _wait(api, clock) == "timeout"
    assert clock.sleeps == [], "la série suivante ne repaie pas trente minutes pour le même scan"


def test_after_the_scan_ends_a_new_scan_is_waited_for_again():
    clock, api = _Clock(), _FakeApi(True)
    _wait(api, clock)
    api.states, api.calls = [False], 0
    clock.now += sg.IDLE_TTL_S
    assert _wait(api, clock) == "idle"
    api.states, api.calls = [True, False], 0
    clock.now += sg.IDLE_TTL_S
    clock.sleeps.clear()
    assert _wait(api, clock) == "waited"
    assert clock.sleeps == [sg.SCAN_POLL_S]


def test_an_older_kavita_or_an_error_never_waits():
    clock, api = _Clock(), _FakeApi(None)
    assert _wait(api, clock) == "unknown"
    assert clock.sleeps == []


def test_the_setting_turns_it_off():
    clock, api = _Clock(), _FakeApi(True)
    assert _wait(api, clock, {"WAIT_FOR_KAVITA_SCAN": False}) == "off"
    assert api.calls == 0


def test_a_stop_ends_the_wait():
    clock, api = _Clock(), _FakeApi(True)
    assert _wait(api, clock, should_stop=lambda: True) == "stopped"
    assert clock.sleeps == []


def test_a_batch_does_not_read_the_activity_before_every_series():
    clock, api = _Clock(), _FakeApi(False)
    assert _wait(api, clock) == "idle"
    assert _wait(api, clock) == "idle"
    assert api.calls == 1
    clock.now += sg.IDLE_TTL_S
    _wait(api, clock)
    assert api.calls == 2


@pytest.mark.parametrize(
    "item, waits",
    [
        ({"is_batch": True, "origin": "batch"}, True),
        ({"origin": "auto"}, True),
        ({"origin": "webhook"}, True),
        ({"origin": "webhook", "super_review": True}, False),
        ({"origin": "webhook", "force_auto": True}, False),
        ({"origin": "row"}, False),
        ({"origin": "workshop"}, False),
    ],
)
def test_who_waits(item, waits):
    assert bg._waits_for_kavita_scan(item) is waits


def test_the_worker_waits_before_writing_a_batch_series(mocker, isolated_db):
    from services import batch_queue as bq

    mocker.patch("services.background_tasks.load_config", return_value={"UI_LANG": "fr"})
    mocker.patch("services.background_tasks.broadcast_batch_progress")
    order = []
    mocker.patch(
        "services.background_tasks._wait_for_kavita_scan",
        side_effect=lambda *a, **k: order.append("wait") or "waited",
    )
    mocker.patch(
        "services.background_tasks.enrich_series",
        side_effect=lambda sid, *a, **k: order.append(("enrich", sid)) or (True, "Succès", []),
    )

    bg.register_batch_enqueue(1, new_batch=True)
    bq.enqueue_items([{"series_id": 5, "series_name": "Saga", "force_update": False}])
    bg.sync_queue.put(bg.make_sync_item(5, "Saga", False, is_batch=True, origin="batch"))
    bg.sync_queue.put(bg.make_sync_item(6, "Ligne", False, origin="row"))
    bg.sync_queue.put(None)
    bg._worker()

    assert order == ["wait", ("enrich", 5), ("enrich", 6)], "la ligne cliquée n'attend pas"


def test_a_batch_stopped_during_the_wait_writes_nothing(mocker, isolated_db):
    mocker.patch("services.background_tasks.load_config", return_value={"UI_LANG": "fr"})
    mocker.patch("services.background_tasks.broadcast_batch_progress")
    enrich = mocker.patch("services.background_tasks.enrich_series", return_value=(True, "Succès", []))
    mocker.patch("services.background_tasks._wait_for_kavita_scan", return_value="stopped")

    bg.register_batch_enqueue(1, new_batch=True)
    # Aucune ligne active dans `batch_queue` : c'est l'état laissé par un Stop.
    bg.sync_queue.put(bg.make_sync_item(5, "Saga", False, is_batch=True, origin="batch"))
    bg.sync_queue.put(None)
    bg._worker()

    enrich.assert_not_called()


@pytest.fixture
def config_client(tmp_path, monkeypatch, isolated_db):
    import config_manager
    from flask import Flask

    from routes.config import config_bp

    monkeypatch.setattr(config_manager, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(config_manager, "CONFIG_FILE", str(tmp_path / "config.json"))
    for key in ("KAVITA_URL", "KAVITA_API_KEY", "UI_LANG", "WAIT_FOR_KAVITA_SCAN"):
        monkeypatch.delenv(key, raising=False)
    config_manager.save_config(
        {"SECRET_KEY": "test-secret", "WEBHOOK_TOKEN": "wh", "KAVITA_URL": "http://k", "KAVITA_API_KEY": "k"}
    )
    app = Flask(__name__)
    app.config.update(TESTING=True, SECRET_KEY="test-secret")
    app.register_blueprint(config_bp)
    return app.test_client(), config_manager


def test_the_setting_is_on_by_default_and_survives_a_save(config_client):
    """Réglage tracé de bout en bout : case de la modale, JS, route, fichier, lecture."""
    from pathlib import Path

    client, cm = config_client
    assert cm.load_config()["WAIT_FOR_KAVITA_SCAN"] is True

    assert client.post("/save-config", data={"WAIT_FOR_KAVITA_SCAN": "false"}).status_code == 200
    assert cm.load_config()["WAIT_FOR_KAVITA_SCAN"] is False
    assert sg.scan_wait_enabled(cm.load_config()) is False

    client.post("/save-config", data={"UI_LANG": "fr"})
    assert cm.load_config()["WAIT_FOR_KAVITA_SCAN"] is False, "un POST partiel ne le rallume pas"

    root = Path(__file__).resolve().parents[1]
    assert 'id="config_wait_for_kavita_scan"' in (root / "templates/partials/_config_modal.html").read_text(encoding="utf-8")
    js = (root / "static/js/config.js").read_text(encoding="utf-8")
    assert "config_wait_for_kavita_scan" in js and "WAIT_FOR_KAVITA_SCAN" in js
