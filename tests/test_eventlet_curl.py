"""Une requête `curl_cffi` ne gèle plus le worker eventlet.

Sans `thread="eventlet"`, libcurl exécute `perform()` dans le greenthread
appelant : le hub s'arrête pour toute la durée du transfert. Au-delà de trente
secondes, gunicorn tue le worker (« WORKER TIMEOUT ») et en relance un — le
conteneur semble redémarrer. Les couvertures Kavita étaient protégées, les
scrapers ne l'étaient pas.
"""
import os
import subprocess
import sys
import textwrap

import pytest
from curl_cffi import requests as cffi_requests
from curl_cffi.requests import Session

from services import eventlet_curl

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))


@pytest.fixture
def pristine_session(monkeypatch):
    """Rend `Session.__init__` d'origine à la fin du test, quoi qu'`install` fasse."""
    monkeypatch.setattr(Session, "__init__", Session.__init__)
    return Session


def _under_eventlet(mocker, patched=True):
    mocker.patch("eventlet.patcher.is_monkey_patched", return_value=patched)


def test_nothing_changes_outside_eventlet(mocker, pristine_session):
    _under_eventlet(mocker, patched=False)
    before = Session.__init__

    assert eventlet_curl.install() is False
    assert Session.__init__ is before
    assert Session()._thread is None


def test_a_session_defaults_to_the_eventlet_thread(mocker, pristine_session):
    _under_eventlet(mocker)

    assert eventlet_curl.install() is True
    assert Session()._thread == "eventlet"
    assert Session(impersonate="chrome110")._thread == "eventlet"


def test_an_explicit_thread_is_respected(mocker, pristine_session):
    _under_eventlet(mocker)
    eventlet_curl.install()

    assert Session(thread="gevent")._thread == "gevent"


def test_installing_twice_wraps_once(mocker, pristine_session):
    _under_eventlet(mocker)
    eventlet_curl.install()
    once = Session.__init__

    assert eventlet_curl.install() is True
    assert Session.__init__ is once


def test_the_module_level_helpers_are_covered(mocker, pristine_session, monkeypatch):
    """`requests.get(...)` construit sa propre `Session` : c'est la forme qu'un
    scraper communautaire a le plus de chances d'employer."""
    _under_eventlet(mocker)
    eventlet_curl.install()
    monkeypatch.setattr(Session, "request", lambda self, *a, **k: self._thread)

    assert cffi_requests.get("http://example.invalid/") == "eventlet"


def test_the_app_installs_it_right_after_the_monkey_patch():
    with open(os.path.join(_ROOT, "app.py"), encoding="utf-8") as fh:
        src = fh.read()
    patch_at = src.index("eventlet.monkey_patch()")
    install_at = src.index("_install_eventlet_curl()")

    assert patch_at < install_at < src.index("from extensions import")


def test_the_hub_keeps_beating_during_a_slow_request():
    """Le défaut lui-même, mesuré sous un vrai monkey-patch.

    Un serveur local accepte la connexion puis se tait ; la requête attend son
    délai (2 s). Sans le correctif, le battement de cœur s'arrête ces deux
    secondes ; avec lui, il ne manque aucun tour.
    """
    script = textwrap.dedent(
        """
        import eventlet
        eventlet.monkey_patch()
        import socket, sys, time
        sys.path.insert(0, sys.argv[1])
        from services.eventlet_curl import install
        from curl_cffi import requests

        install()
        srv = socket.socket(); srv.bind(("127.0.0.1", 0)); srv.listen(4)
        port = srv.getsockname()[1]
        held = []
        eventlet.spawn(lambda: held.append(srv.accept()))

        gaps, stop = [], [False]
        def beat():
            last = time.monotonic()
            while not stop[0]:
                eventlet.sleep(0.05)
                now = time.monotonic(); gaps.append(now - last); last = now
        hb = eventlet.spawn(beat)
        eventlet.sleep(0.2)
        try:
            requests.Session().get(f"http://127.0.0.1:{port}/", timeout=2)
        except Exception:
            pass
        stop[0] = True; hb.wait()
        print(max(gaps))
        """
    )
    out = subprocess.run(
        [sys.executable, "-c", script, _ROOT],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert out.returncode == 0, out.stderr
    longest_silence = float(out.stdout.strip().splitlines()[-1])

    assert longest_silence < 1.0, (
        f"le hub s'est tu {longest_silence:.1f} s pendant la requête : libcurl "
        "s'exécute de nouveau dans le greenthread"
    )


def test_the_worker_outlives_a_sqlite_lock_wait():
    """L'attente d'un verrou SQLite est du C qui ne rend pas la main au hub.

    Elle doit se solder par « database is locked », que l'application traite,
    et non par la mort du worker. Le délai gunicorn doit donc la dépasser — avec
    le défaut (30 s), les deux tombaient à la même seconde.
    """
    import re

    with open(os.path.join(_ROOT, "Dockerfile"), encoding="utf-8") as fh:
        cmd = [line for line in fh if line.startswith("CMD ")]
    with open(os.path.join(_ROOT, "db_manager.py"), encoding="utf-8") as fh:
        busy_ms = int(re.search(r"busy_timeout=(\d+)", fh.read()).group(1))

    assert len(cmd) == 1
    worker_timeout = re.search(r'"--timeout",\s*"(\d+)"', cmd[0])
    assert worker_timeout, "plus de --timeout : gunicorn retombe sur 30 s"
    assert int(worker_timeout.group(1)) >= 2 * busy_ms / 1000
