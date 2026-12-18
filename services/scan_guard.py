"""Ne pas enrichir pendant un scan de bibliothèque Kavita (Kavita 0.9.2+).

Un scan de Kavita relit les fichiers et réécrit les séries qu'il traite. Une
écriture de MetaKavita pendant ce temps se croise avec la sienne : au mieux
elle est perdue, au pire elle est faite sur une série que le scan est en train
de recomposer. `GET /api/Server/activity` (Kavita 0.9.2) dit ce qui tourne :
un scan y apparaît sous `FileScanProgress` puis `ScanProgress`, et disparaît
quand sa tâche se termine (vu sur un Kavita 0.9.2 réel).

L'attente est plafonnée (`SCAN_WAIT_MAX_S`) : au-delà, l'enrichissement
reprend, et ne se remet pas à attendre tant que ce même scan dure. Sur un
Kavita plus ancien, ou si l'activité est illisible, rien n'attend :
c'est le comportement d'avant. Le réglage `WAIT_FOR_KAVITA_SCAN` coupe tout.
"""

from __future__ import annotations

import logging
import time
from typing import Callable, Optional

from kavita_api import KavitaAPI

#: Plafond d'attente d'un scan, par scan. Court à dessein : la file de
#: synchronisation n'a qu'un consommateur, donc une série demandée à la main
#: patiente derrière le lot qui attend.
SCAN_WAIT_MAX_S = 10 * 60
#: Intervalle entre deux lectures de l'activité pendant l'attente.
SCAN_POLL_S = 10.0
#: « Aucun scan » vu il y a moins de ce délai reste vrai : un lot de mille
#: séries ne relit pas l'activité avant chacune.
IDLE_TTL_S = 10.0

_state = {"idle_at": None, "gave_up": False}


def scan_wait_enabled(config: Optional[dict]) -> bool:
    return (config or {}).get("WAIT_FOR_KAVITA_SCAN", True) is not False


def reset_state() -> None:
    """Pour les tests."""
    _state["idle_at"] = None
    _state["gave_up"] = False


def wait_for_kavita_scan(
    config: Optional[dict],
    t: dict,
    *,
    label: str = "",
    should_stop: Optional[Callable[[], bool]] = None,
    api: Optional[KavitaAPI] = None,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> str:
    """Attend la fin d'un scan Kavita en cours, sans jamais dépasser le plafond.

    Rend « off » (réglage coupé), « unknown » (activité illisible : Kavita
    antérieur à 0.9.2, clé sans droit d'administration, erreur), « idle »
    (aucun scan), « waited » (un scan a fini pendant l'attente), « stopped »
    (`should_stop` a répondu vrai) ou « timeout » (plafond atteint, ou déjà
    atteint pour ce même scan).
    """
    if not scan_wait_enabled(config):
        return "off"
    idle_at = _state["idle_at"]
    if idle_at is not None and clock() - idle_at < IDLE_TTL_S:
        return "idle"
    if api is None:
        api = KavitaAPI((config or {}).get("KAVITA_URL"), (config or {}).get("KAVITA_API_KEY"))

    started = clock()
    logged = False
    while True:
        activity = api.get_scan_activity()
        if activity is None:
            return "unknown"
        if not activity.get("scanning"):
            _state["idle_at"] = clock()
            _state["gave_up"] = False
            if logged:
                logging.info(
                    t.get("log_scan_wait_done", "▶️ [{0}] Scan Kavita terminé : l'enrichissement reprend.").format(label)
                )
                return "waited"
            return "idle"
        _state["idle_at"] = None
        if _state["gave_up"]:
            # Plafond déjà atteint pour ce scan : on n'attend pas une seconde fois.
            return "timeout"
        if not logged:
            logging.info(
                t.get(
                    "log_scan_wait",
                    "⏸️ [{0}] Scan Kavita en cours ({1}) : l'enrichissement attend sa fin (au plus {2} min).",
                ).format(
                    label,
                    ", ".join(activity.get("titles") or []) or "scan",
                    SCAN_WAIT_MAX_S // 60,
                )
            )
            logged = True
        if should_stop is not None and should_stop():
            return "stopped"
        elapsed = clock() - started
        if elapsed >= SCAN_WAIT_MAX_S:
            _state["gave_up"] = True
            logging.warning(
                t.get(
                    "log_scan_wait_timeout",
                    "⚠️ [{0}] Scan Kavita toujours en cours après {1} min : l'enrichissement reprend sans attendre.",
                ).format(label, SCAN_WAIT_MAX_S // 60)
            )
            return "timeout"
        sleep(min(SCAN_POLL_S, SCAN_WAIT_MAX_S - elapsed))
