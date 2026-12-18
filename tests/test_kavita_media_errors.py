"""
Fichiers illisibles dans l'Inventaire (Kavita 0.9.2).

Kavita 0.9.2 dit à quelle série appartient un fichier qu'un scan n'a pas pu
lire (`MediaErrorDto.seriesId`), par `GET /api/Server/media-errors` (tout le
serveur) et `GET /api/Server/media-errors-for-series` (une série). Le rapport
de tomes les montre à part des métadonnées manquantes. Sur un Kavita plus
ancien, les deux lectures rendent une liste vide sans rien casser, et la route
absente n'est pas redemandée à chaque série.
"""

from __future__ import annotations

import pytest
import requests

from kavita_api import KavitaAPI, normalize_media_error
from services.library_audit import build_volume_report
from services.library_audit import hygiene_scan as hs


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


def _resp(mocker, status, payload=None, text=None):
    body = text if text is not None else ("" if payload is None else "[...]")
    return mocker.Mock(status_code=status, text=body, json=lambda: payload)


ERR_SAGA = {
    "id": 4,
    "extension": "cbz",
    "filePath": "/lib/Saga/Saga v03.cbz",
    "details": "Zip end of central directory not found",
    "producer": 2,
    "reason": 3,
    "seriesId": 1,
    "seriesName": "Saga",
    "libraryId": 1,
    "isDismissed": False,
    "lastSeenUtc": "2026-12-18T15:10:00Z",
}


class TestMediaErrorsBySeries:
    def test_kavita_092_one_call_grouped_by_series(self, mocker):
        dismissed = dict(ERR_SAGA, id=5, filePath="/lib/Saga/old.cbz", isDismissed=True)
        imported = dict(ERR_SAGA, id=6, filePath="/lib/Saga/v01.cbz", reason=10)
        other = dict(ERR_SAGA, id=7, filePath="/lib/Autre/x.cbz", seriesId=2)
        get = mocker.patch(
            "kavita_api.requests.get",
            return_value=_resp(mocker, 200, [ERR_SAGA, dismissed, imported, other]),
        )

        grouped = _api().get_media_errors_by_series()

        assert get.call_count == 1
        assert get.call_args[0][0].endswith("/api/Server/media-errors")
        assert sorted(grouped) == [1, 2]
        assert [e["path"] for e in grouped[1]] == ["/lib/Saga/Saga v03.cbz"], (
            "une erreur masquée par l'administrateur, ou un fichier importé malgré "
            "l'erreur, n'est pas un fichier illisible"
        )
        err = grouped[1][0]
        assert err["reason"] == "unreadable_archive"
        assert err["file"] == "Saga v03.cbz"
        assert "central directory" in err["details"]

    def test_an_error_without_series_yet_is_attached_by_folder(self, mocker):
        """Vu sur Kavita 0.9.2 : juste après le scan qui trouve une archive
        corrompue, son erreur porte `seriesId: null` et seulement `libraryId`."""
        fresh = dict(ERR_SAGA, seriesId=None, seriesName=None)
        elsewhere = dict(ERR_SAGA, id=9, filePath="/lib/Inconnu/z.cbz", seriesId=None)
        other_lib = dict(ERR_SAGA, id=10, filePath="/lib/Saga/w.cbz", seriesId=None, libraryId=2)
        mocker.patch(
            "kavita_api.requests.get",
            return_value=_resp(mocker, 200, [fresh, elsewhere, other_lib]),
        )
        series = [
            {"id": 1, "libraryId": 1, "folderPath": "/lib/Saga"},
            {"id": 2, "libraryId": 1, "folderPath": "/lib/Autre"},
        ]

        grouped = _api().get_media_errors_by_series(series)

        assert list(grouped) == [1]
        assert [e["path"] for e in grouped[1]] == ["/lib/Saga/Saga v03.cbz"], (
            "un fichier hors du dossier de toute série, ou d'une autre bibliothèque, "
            "ne se rattache à rien"
        )

    def test_two_series_in_the_same_folder_leave_the_file_unattached(self, mocker):
        fresh = dict(ERR_SAGA, seriesId=None)
        mocker.patch("kavita_api.requests.get", return_value=_resp(mocker, 200, [fresh]))
        series = [
            {"id": 1, "libraryId": 1, "folderPath": "/lib/Saga"},
            {"id": 3, "libraryId": 1, "folderPath": "/lib/Saga"},
        ]
        assert _api().get_media_errors_by_series(series) == {}

    def test_an_older_kavita_answers_404_once_and_is_not_asked_again(self, mocker):
        get = mocker.patch("kavita_api.requests.get", return_value=_resp(mocker, 404, text=""))
        api = _api()

        assert api.get_media_errors_by_series() == {}
        assert api.get_media_errors_by_series() == {}
        assert _api().get_media_errors_by_series() == {}, "mémorisé pour tout le processus"
        assert get.call_count == 1, "mille séries ne doivent pas payer mille 404"

    def test_an_older_kavita_lists_errors_without_series_and_gives_nothing(self, mocker):
        """Avant 0.9.2, la route globale existait déjà, mais sans `seriesId`."""
        legacy = {"extension": "cbz", "filePath": "/lib/Saga/v03.cbz", "comment": "x", "details": "y"}
        get = mocker.patch("kavita_api.requests.get", return_value=_resp(mocker, 200, [legacy]))
        api = _api()
        series = [{"id": 1, "libraryId": 1, "folderPath": "/lib/Saga"}]

        assert api.get_media_errors_by_series(series) == {}
        assert api.get_media_errors_by_series(series) == {}
        assert get.call_count == 1

    def test_a_network_error_returns_nothing_and_is_retried_next_time(self, mocker):
        get = mocker.patch(
            "kavita_api.requests.get", side_effect=requests.exceptions.ConnectionError("boom")
        )
        api = _api()

        assert api.get_media_errors_by_series() == {}
        assert api.get_media_errors_by_series() == {}
        assert get.call_count == 2, "une panne passagère ne vaut pas « route absente »"

    def test_a_non_admin_key_is_not_asked_again(self, mocker):
        get = mocker.patch("kavita_api.requests.get", return_value=_resp(mocker, 403, text=""))
        api = _api()

        assert api.get_media_errors_by_series() == {}
        assert api.get_media_errors_by_series() == {}
        assert get.call_count == 1


def test_reason_given_by_name_is_understood_too():
    assert normalize_media_error(dict(ERR_SAGA, reason="CorruptEpub"))["reason"] == "corrupt_epub"
    assert normalize_media_error(dict(ERR_SAGA, reason="EpubNotStrict")) is None


VOLUMES = [
    {
        "id": 10,
        "number": 1,
        "chapters": [
            {"id": 100, "number": 1, "summary": "ok", "files": [{"filePath": "/lib/Saga/Saga v01.cbz"}]}
        ],
    },
    {
        "id": 11,
        "number": 2,
        "chapters": [
            {"id": 101, "number": 2, "summary": "ok", "files": [{"filePath": "/lib/Saga/Saga v02.cbz"}]}
        ],
    },
]


class TestVolumeReport:
    def test_unreadable_files_are_reported_apart_from_missing_metadata(self):
        errors = [
            {"path": "/lib/Saga/Saga v03.cbz", "file": "Saga v03.cbz", "reason": "unreadable_archive", "details": "zip"},
            {"path": "/lib/Saga/Saga v03.cbz", "file": "Saga v03.cbz", "reason": "no_pages", "details": ""},
        ]
        report = build_volume_report(1, VOLUMES, series_name="Saga", media_errors=errors)

        assert report["stats"]["unreadable_files"] == 1, "un fichier, deux raisons : une ligne"
        assert report["media_errors"][0]["path"] == "/lib/Saga/Saga v03.cbz"
        assert report["stats"]["missing_summary"] == 0, "rien à voir avec les métadonnées"
        assert not any(u["unreadable"] for u in report["units"]), (
            "le fichier illisible n'a pas de chapitre : aucune unité ne le porte"
        )

    def test_a_unit_whose_file_is_reported_is_flagged(self):
        errors = [{"path": "/lib/Saga/Saga v02.cbz", "reason": "cover_failed"}]
        report = build_volume_report(1, VOLUMES, series_name="Saga", media_errors=errors)

        flagged = [u["chapter_id"] for u in report["units"] if u["unreadable"]]
        assert flagged == [101]

    def test_no_media_errors_means_nothing_reported(self):
        report = build_volume_report(1, VOLUMES, series_name="Saga")
        assert report["stats"]["unreadable_files"] == 0
        assert report["media_errors"] == []


def test_the_volume_report_route_and_its_cache_carry_the_unreadable_files(isolated_db, monkeypatch):
    from flask import Flask

    from routes.library_audit import library_audit_bp

    app = Flask(__name__)
    app.secret_key = "test"
    app.register_blueprint(library_audit_bp)

    class FakeAPI:
        def __init__(self, *a, **k):
            pass

        def get_series(self, sid):
            return {"id": sid, "name": "Saga", "libraryId": 1, "libraryType": "Manga"}

        def get_library_type_for_series(self, sid):
            return "Manga"

        def get_series_metadata(self, sid):
            return {}

        def get_series_volumes(self, sid):
            return VOLUMES

        def get_media_errors_by_series(self, series_list=None):
            assert series_list and series_list[0]["id"] == 1, "la série sert à rattacher par dossier"
            return {
                1: [{"path": "/lib/Saga/Saga v03.cbz", "file": "Saga v03.cbz", "reason": "unreadable_archive"}],
                2: [{"path": "/lib/Autre/x.cbz", "reason": "io_error"}],
            }

    monkeypatch.setattr("routes.library_audit.KavitaAPI", FakeAPI)
    monkeypatch.setattr(
        "routes.library_audit.load_config",
        lambda: {"UI_LANG": "en", "KAVITA_URL": "http://x", "KAVITA_API_KEY": "k"},
    )
    monkeypatch.setattr(
        "routes.library_audit.resolve_catalog_expected",
        lambda *a, **k: {"expected": 2, "provider": "ANILIST", "unit": "volumes", "status": "ok"},
    )
    client = app.test_client()

    fresh = client.get("/api/series/1/volume-report?refresh=1").get_json()
    assert fresh["stats"]["unreadable_files"] == 1
    assert fresh["media_errors"][0]["file"] == "Saga v03.cbz"

    cached = client.get("/api/series/1/volume-report/summary").get_json()
    assert cached["cached"] is True
    assert cached["media_errors"][0]["file"] == "Saga v03.cbz", "le cache garde la liste"

    units = client.get("/api/series/1/volume-report/units").get_json()
    assert units["stats"]["unreadable_files"] == 1, "seules les erreurs de cette série"


class _ScanKavita:
    media_calls = 0

    def __init__(self, *a, **k):
        pass

    def get_all_series(self, library_id=None):
        return [{"id": 1, "name": "Saga"}, {"id": 2, "name": "Autre"}, {"id": 3, "name": "Trois"}]

    def get_library_type_for_series(self, sid):
        return "Manga"

    def get_series_metadata(self, sid):
        return {}

    def get_series_volumes(self, sid):
        return []

    def get_media_errors_by_series(self, series_list=None):
        type(self).media_calls += 1
        assert [s["id"] for s in series_list] == [1, 2, 3]
        return {2: [{"path": "/lib/Autre/x.cbz", "reason": "unreadable_archive"}]}


def test_the_library_scan_makes_one_call_for_all_series(monkeypatch):
    saved = {}
    _ScanKavita.media_calls = 0
    monkeypatch.setattr(hs, "KavitaAPI", _ScanKavita)
    monkeypatch.setattr(hs, "load_config", lambda: {})
    monkeypatch.setattr(hs, "get_all_cached_data", lambda: {})
    monkeypatch.setattr(hs, "get_inventory_excluded_ids", lambda: set())
    monkeypatch.setattr(hs, "merge_series_identity", lambda *a, **k: {"ids": {}})
    monkeypatch.setattr(hs, "identity_has_external_id", lambda identity: False)
    monkeypatch.setattr(hs, "save_volume_report_cache", lambda sid, rep: saved.__setitem__(sid, rep))
    monkeypatch.setattr(hs, "get_volume_report_cache", lambda sid: None)
    monkeypatch.setattr(hs, "get_catalog_expected_override", lambda sid: None)
    monkeypatch.setattr(hs, "apply_catalog_override", lambda catalog, override: catalog)
    monkeypatch.setattr(hs, "list_dismissed_group_keys", lambda library_id: [])
    monkeypatch.setattr(hs, "get_dup_accept_threshold", lambda config: 0.8)
    monkeypatch.setattr(hs, "cluster_duplicate_series", lambda *a, **k: [])
    monkeypatch.setattr(hs, "save_duplicate_groups_cache", lambda *a, **k: None)
    monkeypatch.setattr(hs, "set_hygiene_library_meta", lambda *a, **k: None)
    monkeypatch.setattr(hs, "set_series_external_id_flags", lambda flags: None)
    monkeypatch.setattr(hs, "_emit_progress", lambda payload: None)
    for key, value in (("done", 0), ("total", 0), ("cancelled", False), ("running", True)):
        monkeypatch.setitem(hs._state, key, value)

    hs._run_scan("1", [], False, "full")

    assert _ScanKavita.media_calls == 1
    assert saved[2]["stats"]["unreadable_files"] == 1
    assert saved[1]["stats"]["unreadable_files"] == 0
