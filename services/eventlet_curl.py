"""libcurl sous eventlet : chaque requête `curl_cffi` passe par un vrai thread.

`curl_cffi` est libcurl, du C que `eventlet.monkey_patch()` n'atteint pas. Sous
le worker gunicorn eventlet — un seul processus, une seule boucle — une requête
`curl_cffi` ordinaire exécute `perform()` dans le greenthread appelant, et plus
rien d'autre ne tourne tant qu'elle n'a pas rendu la main : ni page, ni
événement Socket.IO, ni battement de cœur du worker.

Ce battement, gunicorn le surveille. Trente secondes de silence (son `--timeout`
par défaut) et l'arbitre tue le worker puis en relance un — « WORKER TIMEOUT »,
puis « was sent SIGKILL! Perhaps out of memory? », qui n'a rien à voir avec la
mémoire. Vu de l'extérieur, le conteneur redémarre : les scrapers se ré-amorcent,
la passe en cours est perdue, l'interface se reconnecte. Le sitemap Babelio
(~5 Mo, délai 30 s) suffit seul à franchir la limite sur une connexion lente.

La bibliothèque prévoit la parade : `Session(thread="eventlet")` fait passer
`perform()` par `eventlet.tpool`, donc par un thread système, et le hub continue
de tourner pendant le transfert. Les couvertures Kavita l'utilisaient déjà
(`kavita_api._cover_http_session`) ; les scrapers ne l'utilisaient pas.

Le réglage est posé ICI, une fois, plutôt que dans chaque scraper : les
scrapers communautaires (`data/scrapers/`) en profitent sans être modifiés, et
un nouveau scraper ne peut pas l'oublier. `curl_cffi.requests.get()` et ses
sœurs construisent elles aussi une `Session` : elles sont couvertes du même
coup.

Limite connue, documentée par `kavita_api._cover_http_session` : le mode flux
(`stream=True`) ignore `thread`. Aucun appel `curl_cffi` du dépôt ne s'en sert.
"""
from __future__ import annotations

import functools

_MARKER = "_mk_eventlet_thread_default"


def install() -> bool:
    """Fait de `thread="eventlet"` le défaut de `curl_cffi.requests.Session`.

    Sans effet hors eventlet (tests, scripts) : un pool de threads y coûterait
    sans rien protéger. Idempotent. Un `thread` passé explicitement par
    l'appelant est respecté.

    Rend True si le défaut est en place à la sortie.
    """
    import eventlet.patcher

    if not eventlet.patcher.is_monkey_patched("thread"):
        return False

    from curl_cffi.requests import Session

    original = Session.__init__
    if getattr(original, _MARKER, False):
        return True

    @functools.wraps(original)
    def __init__(self, curl=None, thread=None, *args, **kwargs):
        original(self, curl, thread or "eventlet", *args, **kwargs)

    setattr(__init__, _MARKER, True)
    Session.__init__ = __init__
    return True
