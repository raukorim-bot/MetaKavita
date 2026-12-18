"""Library hygiene APIs — volume report, duplicates, catalogue, scan, dismiss, script."""

from __future__ import annotations

import logging

from flask import Blueprint, Response, jsonify, request

from config_manager import load_config, save_config
from db_manager import (
    delete_dup_dismissal,
    get_all_cached_data,
    get_catalog_expected_override,
    get_duplicate_groups_cache,
    get_hygiene_library_meta,
    get_inventory_excluded_ids,
    get_series_audit_flags,
    get_volume_report_cache,
    get_volume_report_hygiene_map,
    has_duplicate_groups_cache,
    list_catalog_expected_overrides,
    list_dup_dismissals,
    purge_series_hygiene_cache,
    save_dup_dismissal,
    save_volume_report_cache,
    set_catalog_expected_override,
    set_hygiene_library_meta,
    set_inventory_excluded,
)
from kavita_api import KavitaAPI
from routes.volume_enrichment import volume_enrichment_enabled
from secure_logging import safe_exc_str
from services.library_audit import (
    build_duplicate_folder_script,
    build_volume_report,
    duplicates_to_csv,
    duplicates_to_txt,
    inventory_folder_path_prefix_from_config,
    volume_report_to_csv,
    volume_report_to_txt,
)
from services.library_audit.catalog_count import (
    apply_catalog_override,
    resolve_catalog_expected,
)
from services.library_audit.export_csv import (
    missing_volumes_to_csv,
    missing_volumes_to_txt,
)
from services.library_audit.dup_script import ScriptRequestError
from services.library_audit.duplicates import group_completeness
from services.library_audit.hygiene_scan import (
    cancel_hygiene_scan,
    get_hygiene_scan_state,
    start_hygiene_scan,
)
from services.library_audit.series_identity import merge_series_identity
from translations import translations

library_audit_bp = Blueprint("library_audit", __name__)


def _api() -> KavitaAPI:
    config = load_config()
    return KavitaAPI(config.get("KAVITA_URL"), config.get("KAVITA_API_KEY"))


def _t():
    config = load_config()
    return translations.get(config.get("UI_LANG", "fr"), translations["fr"])


def inventory_enabled(config: dict = None) -> bool:
    """L'inventaire est-il activé ? (défaut oui, pour ne rien changer aux
    installations existantes)."""
    cfg = config if config is not None else load_config()
    return cfg.get("LIBRARY_INVENTORY_ENABLED", True) is not False


#: Le détail tome par tome, reconstruit depuis Kavita seul (aucun appel de
#: fournisseur, aucun attendu de catalogue). C'est la surface d'aperçu de
#: l'enrichissement par tome, une fonctionnalité voisine mais distincte : la
#: couper avec l'Inventaire rendait celle-ci injoignable alors que son propre
#: interrupteur était allumé.
_REACHABLE_FOR_VOLUME_ENRICHMENT = frozenset(
    {"library_audit.series_volume_report_units"}
)

#: Plafond de l'attendu saisi à la main. `missing_volume_numbers` en énumère
#: chaque numéro absent : sans borne, un `999999` tapé par mégarde produisait
#: une liste de 50 000 entiers, sérialisée dans la réponse, écrite dans le cache
#: puis relue à chaque badge. Une collection réelle n'approche jamais ce chiffre.
MAX_CATALOG_EXPECTED = 5000

#: Motif de refus du générateur de script → clé de traduction du message rendu.
_SCRIPT_ERROR_KEYS = {
    "no_selection": "audit_dup_script_empty",
    "invalid_mode": "audit_dup_script_invalid_mode",
    "invalid_format": "audit_dup_script_invalid_format",
    "invalid_library": "audit_dup_script_invalid_library",
}


@library_audit_bp.before_request
def _guard_inventory_disabled():
    """Coupe toutes les routes d'inventaire quand la fonctionnalité est éteinte :
    l'interface la masque déjà, mais un onglet resté ouvert ne doit pas relancer
    de scan ni de cascade provider en arrière-plan."""
    if inventory_enabled():
        return None
    if request.endpoint in _REACHABLE_FOR_VOLUME_ENRICHMENT and volume_enrichment_enabled():
        return None
    t = _t()
    return jsonify(
        {
            "success": False,
            "error": t.get("audit_err_disabled", "Inventaire désactivé."),
            "disabled": True,
        }
    ), 403


def _series_media_errors(api, series: dict) -> list:
    """Fichiers illisibles de la série, ou liste vide (Kavita < 0.9.2, erreur).

    Un appel global plutôt que `media-errors-for-series` : juste après le scan
    qui la trouve, l'erreur d'une archive illisible n'a pas encore de série, et
    seule la liste globale permet de la rattacher par dossier.
    """
    fetch = getattr(api, "get_media_errors_by_series", None)
    if fetch is None:
        return []
    try:
        return (fetch([series]) or {}).get(int(series.get("id") or 0)) or []
    except Exception as e:
        logging.warning("media errors %s: %s", series.get("id"), safe_exc_str(e))
        return []


def _build_full_report(series_id: int, *, with_catalog: bool = True) -> dict:
    config = load_config()
    api = _api()
    series = api.get_series(series_id)
    if not series:
        raise LookupError(f"Series {series_id} not found in Kavita")
    name = series.get("name") or ""
    metadata = api.get_series_metadata(series_id) or {}
    volumes = api.get_series_volumes(series_id)
    catalog = None
    if with_catalog:
        cached = get_all_cached_data().get(series_id) or {}
        lib_type = (
            series.get("libraryType")
            or api.get_library_type_for_series(series_id)
            or "Manga"
        )
        identity = merge_series_identity(
            series,
            metadata,
            forced_id=cached.get("forced_id") or "",
            forced_provider=cached.get("forced_provider") or "",
            series_name=name,
            library_type=lib_type,
        )
        catalog = resolve_catalog_expected(
            identity=identity,
            library_type=lib_type,
            series_name=name,
            forced_id=cached.get("forced_id") or "",
            forced_provider=cached.get("forced_provider") or "",
            config=config,
            series=series,
            metadata=metadata,
        )
    else:
        cached_rep = get_volume_report_cache(series_id) or {}
        catalog = dict(cached_rep.get("catalog") or {}) if cached_rep.get("catalog") else None
    catalog = apply_catalog_override(
        catalog, get_catalog_expected_override(series_id)
    )
    report = build_volume_report(
        series_id,
        volumes,
        series_name=name,
        catalog=catalog,
        media_errors=_series_media_errors(api, {**series, "id": series_id}),
    )
    save_volume_report_cache(series_id, report)
    report["inventory_excluded"] = series_id in get_inventory_excluded_ids()
    return report


@library_audit_bp.route("/api/series/<int:series_id>/volume-report", methods=["GET"])
def series_volume_report(series_id: int):
    t = _t()
    fmt = (request.args.get("format") or "json").lower()
    with_catalog = request.args.get("catalog", "1") not in ("0", "false", "no")
    refresh = request.args.get("refresh") in ("1", "true", "yes")
    try:
        # Default: cache if fresh enough for UI; refresh=1 forces rebuild.
        if not refresh and fmt == "json":
            cached = get_volume_report_cache(series_id)
            if cached:
                cached["inventory_excluded"] = series_id in get_inventory_excluded_ids()
                return jsonify({"success": True, "cached": True, **cached})
        report = _build_full_report(series_id, with_catalog=with_catalog)
        if fmt == "csv":
            return Response(
                volume_report_to_csv(report),
                mimetype="text/csv",
                headers={
                    "Content-Disposition": f"attachment; filename=volume-report-{series_id}.csv"
                },
            )
        if fmt == "txt":
            return Response(
                volume_report_to_txt(report),
                mimetype="text/plain",
                headers={
                    "Content-Disposition": f"attachment; filename=volume-report-{series_id}.txt"
                },
            )
        return jsonify({"success": True, "cached": False, **report})
    except LookupError as e:
        return jsonify({"success": False, "error": str(e)}), 404
    except Exception as e:
        logging.error("volume-report failed: %s", safe_exc_str(e))
        return jsonify({"success": False, "error": t.get("audit_err_generic", safe_exc_str(e))}), 500


@library_audit_bp.route("/api/series/<int:series_id>/volume-report/summary", methods=["GET"])
def series_volume_report_summary(series_id: int):
    refresh = request.args.get("refresh") in ("1", "true", "yes")
    if refresh:
        return series_volume_report(series_id)
    cached = get_volume_report_cache(series_id)
    if cached:
        cached["inventory_excluded"] = series_id in get_inventory_excluded_ids()
        return jsonify({"success": True, "cached": True, **cached})
    return jsonify({"success": False, "error": "no_cache", "cached": False}), 404


@library_audit_bp.route("/api/series/<int:series_id>/volume-report/units", methods=["GET"])
def series_volume_report_units(series_id: int):
    """Détail tome par tome, reconstruit depuis Kavita seul.

    Le cache ne stocke que le résumé (les `units` de 1000 séries pèseraient des
    dizaines de Mo), si bien que la modale ouvrait un tableau vide jusqu'au
    « Rafraîchir ». Cette route relit les volumes Kavita — un appel local — et
    réutilise l'attendu catalogue déjà connu, sans toucher aux providers.
    """
    t = _t()
    try:
        api = _api()
        series = api.get_series(series_id)
        if not series:
            return jsonify({"success": False, "error": f"Series {series_id} not found in Kavita"}), 404
        name = series.get("name") or ""
        volumes = api.get_series_volumes(series_id)
        cached = get_volume_report_cache(series_id) or {}
        catalog = dict(cached.get("catalog") or {})
        catalog = apply_catalog_override(
            catalog or None, get_catalog_expected_override(series_id)
        )
        report = build_volume_report(
            series_id,
            volumes,
            series_name=name or cached.get("series_name") or "",
            catalog=catalog,
            media_errors=_series_media_errors(api, {**series, "id": series_id}),
        )
        save_volume_report_cache(series_id, report)
        report["inventory_excluded"] = series_id in get_inventory_excluded_ids()
        return jsonify({"success": True, "cached": False, "local_only": True, **report})
    except Exception as e:
        logging.error("volume-report units failed: %s", safe_exc_str(e))
        return jsonify({"success": False, "error": t.get("audit_err_generic", safe_exc_str(e))}), 500


def _duplicate_flags_payload(series_ids=None) -> dict:
    stored = get_series_audit_flags(series_ids)
    out = {}
    for sid, flag in stored.items():
        out[str(sid)] = {
            "has_external_id": bool(flag.get("has_external_id")),
            "duplicate_group_id": flag.get("duplicate_group_id") or "",
        }
    if series_ids:
        for sid in series_ids:
            key = str(int(sid))
            out.setdefault(key, {"has_external_id": False, "duplicate_group_id": ""})
    return out


def _with_completeness(groups):
    """Ajoute à chaque groupe la volumétrie de ses membres, en tomes équivalents.

    Dérivée **au moment de servir**, jamais rangée dans `duplicate_group_cache` :
    ce payload est retaillé par index lors du nettoyage des orphelines et de la
    purge d'une série, et une liste dérivée de plus serait une occasion de plus
    de se périmer. Recalculée ici, elle est juste par construction et les caches
    d'avant BF201 fonctionnent sans migration.

    C'est aussi ce qui permet au navigateur d'ignorer la règle : il compare des
    nombres. Le ratio chapitres/tome vit d'un seul côté, en un seul endroit.
    """
    out = []
    for g in groups or []:
        if not isinstance(g, dict):
            continue
        scores = group_completeness(
            g.get("series_ids") or [],
            g.get("volume_counts") or [],
            g.get("chapter_counts") or [],
            g.get("library_type"),
        )
        # Le poids seul : le second terme du score ne sert qu'à départager côté
        # serveur, et n'a rien à dire au navigateur.
        out.append({**g, "completeness": [round(w, 3) for w, _chaps in scores]})
    return out


def _duplicates_json(library_id, groups, *, cached: bool, series_ids=None):
    groups = _with_completeness(groups)
    member_ids = []
    for g in groups or []:
        member_ids.extend(g.get("series_ids") or [])
    meta = get_hygiene_library_meta(library_id)
    cfg = load_config() or {}
    return {
        "success": True,
        "library_id": library_id,
        "cached": cached,
        "groups": groups,
        "count": len(groups or []),
        "member_ids": [int(x) for x in member_ids],
        "flags": _duplicate_flags_payload(series_ids),
        "meta": meta,
        "folder_path_prefix": inventory_folder_path_prefix_from_config(cfg),
        "folder_trash": cfg.get("INVENTORY_FOLDER_TRASH") or "",
    }


@library_audit_bp.route("/api/libraries/<library_id>/duplicates", methods=["GET"])
def library_duplicates(library_id):
    t = _t()
    fmt = (request.args.get("format") or "json").lower()
    refresh = request.args.get("refresh") in ("1", "true", "yes")
    try:
        if refresh:
            return jsonify(
                {
                    "success": False,
                    "error": t.get(
                        "audit_err_run_analyser",
                        "Lancez Analyser la bibliothèque pour rafraîchir les doublons.",
                    ),
                }
            ), 400

        if not has_duplicate_groups_cache(library_id):
            if fmt == "csv":
                return Response(
                    duplicates_to_csv([], library_id=library_id),
                    mimetype="text/csv",
                    headers={
                        "Content-Disposition": f"attachment; filename=duplicates-{library_id}.csv"
                    },
                )
            if fmt == "txt":
                return Response(
                    duplicates_to_txt([], library_id=library_id),
                    mimetype="text/plain",
                    headers={
                        "Content-Disposition": f"attachment; filename=duplicates-{library_id}.txt"
                    },
                )
            return jsonify(
                {
                    "success": False,
                    "error": t.get(
                        "audit_err_run_analyser",
                        "Lancez Analyser la bibliothèque pour scanner les doublons.",
                    ),
                    "groups": [],
                    "count": 0,
                }
            ), 404

        cached = get_duplicate_groups_cache(library_id)
        if fmt == "csv":
            return Response(
                duplicates_to_csv(cached, library_id=library_id),
                mimetype="text/csv",
                headers={
                    "Content-Disposition": f"attachment; filename=duplicates-{library_id}.csv"
                },
            )
        if fmt == "txt":
            return Response(
                duplicates_to_txt(cached, library_id=library_id),
                mimetype="text/plain",
                headers={
                    "Content-Disposition": f"attachment; filename=duplicates-{library_id}.txt"
                },
            )
        return jsonify(_duplicates_json(library_id, cached, cached=True))
    except Exception as e:
        logging.error("duplicates report failed: %s", safe_exc_str(e))
        return jsonify({"success": False, "error": t.get("audit_err_generic", safe_exc_str(e))}), 500


@library_audit_bp.route("/api/libraries/<library_id>/duplicates/recluster", methods=["POST"])
def library_duplicates_recluster(library_id):
    t = _t()
    try:
        data = request.get_json(silent=True) or {}
        raw_threshold = data.get("threshold")
        try:
            threshold = float(raw_threshold) if raw_threshold is not None else 0.92
        except (TypeError, ValueError):
            threshold = 0.92
        threshold = max(0.10, min(1.0, threshold))

        if not has_duplicate_groups_cache(library_id):
            return jsonify(
                {
                    "success": False,
                    "error": t.get(
                        "audit_err_run_analyser",
                        "Lancez Analyser la bibliothèque pour scanner les doublons.",
                    ),
                    "groups": [],
                    "count": 0,
                }
            ), 404

        cfg = load_config() or {}
        cfg["DUP_ACCEPT_THRESHOLD"] = threshold
        cfg["DUP_THRESHOLD_CUSTOM"] = True
        save_config(cfg)

        from services.library_audit.duplicates import recluster_library_duplicates

        new_groups = recluster_library_duplicates(library_id, threshold, config=cfg)
        return jsonify(_duplicates_json(library_id, new_groups, cached=True))
    except Exception as e:
        logging.error("duplicates recluster failed: %s", safe_exc_str(e))
        return jsonify({"success": False, "error": t.get("audit_err_generic", safe_exc_str(e))}), 500


@library_audit_bp.route("/api/libraries/<library_id>/duplicates/dismiss", methods=["POST"])
def library_duplicates_dismiss(library_id):
    t = _t()
    payload = request.get_json(silent=True) or {}
    series_ids = payload.get("series_ids") or []
    reason = (payload.get("reason") or "not_duplicate").strip()
    try:
        from services.library_audit.duplicates import dup_group_key
        from db_manager import save_duplicate_groups_cache

        # Récupérer le groupe dans le cache avant éviction pour conserver son payload
        grps = get_duplicate_groups_cache(library_id)
        matching_group = next(
            (g for g in grps if set(g.get("series_ids") or []) == set(series_ids)),
            None,
        )
        gkey = save_dup_dismissal(library_id, series_ids, reason, payload=matching_group)
        # Drop from cache groups if present

        def _evict_from_cache(lid, gk):
            """Retire le groupe dismissé du cache d'une vue donnée."""
            grps = get_duplicate_groups_cache(lid)
            remaining = [
                g for g in grps
                if dup_group_key(g.get("series_ids") or []) != gk
                and g.get("group_key") != gk
            ]
            if len(remaining) != len(grps):
                save_duplicate_groups_cache(lid, remaining)
                m = get_hygiene_library_meta(lid)
                if m and isinstance(m.get("counts"), dict):
                    c = dict(m["counts"])
                    c["duplicates"] = len(remaining)
                    set_hygiene_library_meta(lid, c, scanned_at=m.get("scanned_at"))
            return len(remaining) != len(grps)

        _evict_from_cache(library_id, gkey)

        # Synchronisation cross-vue : si on dismiss dans une bibliothèque
        # spécifique, le cache « all » doit aussi être nettoyé et vice versa.
        if str(library_id).lower() != "all":
            _evict_from_cache("all", gkey)
        else:
            # Dismiss depuis la vue globale : chercher chaque lib spécifique
            # qui pourrait contenir ce groupe et la nettoyer aussi.
            try:
                from db_manager import _connect, _ensure_library_audit_tables
                conn = _connect()
                try:
                    c = conn.cursor()
                    _ensure_library_audit_tables(c)
                    c.execute(
                        "SELECT DISTINCT library_id FROM duplicate_group_cache "
                        "WHERE library_id != 'all'"
                    )
                    other_libs = [row[0] for row in c.fetchall()]
                finally:
                    # Sans ce `finally`, une exception ici fuitait la connexion —
                    # et l'`except` englobant l'avalait sans laisser de trace.
                    conn.close()
                for lid in other_libs:
                    _evict_from_cache(lid, gkey)
            except Exception as e:
                logging.warning(
                    "[Inventaire] doublons écartés non propagés aux autres "
                    "bibliothèques : %s",
                    safe_exc_str(e),
                )

        return jsonify({"success": True, "group_key": gkey})
    except ValueError as e:
        return jsonify({"success": False, "error": str(e)}), 400
    except Exception as e:
        logging.error("dismiss failed: %s", safe_exc_str(e))
        return jsonify({"success": False, "error": t.get("audit_err_generic", safe_exc_str(e))}), 500


@library_audit_bp.route("/api/libraries/<library_id>/duplicates/dismiss", methods=["DELETE"])
def library_duplicates_undismiss(library_id):
    t = _t()
    payload = request.get_json(silent=True) or {}
    series_ids = payload.get("series_ids")
    group_key = payload.get("group_key")
    try:
        ok = delete_dup_dismissal(library_id, series_ids=series_ids, group_key=group_key)
        return jsonify({"success": True, "deleted": ok})
    except ValueError as e:
        return jsonify({"success": False, "error": str(e)}), 400
    except Exception as e:
        logging.error("undismiss failed: %s", safe_exc_str(e))
        return jsonify({"success": False, "error": t.get("audit_err_generic", safe_exc_str(e))}), 500


@library_audit_bp.route("/api/hygiene/dismissals", methods=["GET"])
def hygiene_dismissals():
    library_id = request.args.get("library_id")
    if not library_id:
        return jsonify({"success": False, "error": "library_id required"}), 400
    return jsonify({"success": True, "dismissals": list_dup_dismissals(library_id)})


@library_audit_bp.route("/api/libraries/<library_id>/audit-badges", methods=["GET"])
def library_audit_badges(library_id):
    try:
        ids = request.args.get("ids")
        want = [int(x) for x in ids.split(",") if x.strip().isdigit()] if ids else None
        hygiene_map = get_volume_report_hygiene_map(want)
        badges = {}
        items = {}
        for k, v in hygiene_map.items():
            b = v.get("badge") or "—"
            badges[str(k)] = b
            items[str(k)] = {
                "badge": b,
                "state": v.get("completion_state") or "",
                "forced": bool(v.get("forced_expected")),
                "unit": v.get("unit") or "volumes",
            }
        return jsonify({"success": True, "badges": badges, "items": items})
    except Exception as e:
        logging.error("audit-badges failed: %s", safe_exc_str(e))
        return jsonify({"success": False, "error": safe_exc_str(e)}), 500


def _start_scan_handler(library_id):
    t = _t()
    payload = request.get_json(silent=True) or {}
    raw_ids = payload.get("series_ids") or request.form.getlist("selected_series")
    series_ids = []
    for x in raw_ids:
        try:
            series_ids.append(int(x))
        except (TypeError, ValueError):
            continue
    with_catalog = payload.get("catalog", True)
    if isinstance(with_catalog, str):
        with_catalog = with_catalog not in ("0", "false", "no")
    mode = str(payload.get("mode") or request.form.get("mode") or "full")
    result = start_hygiene_scan(
        library_id, series_ids or None, with_catalog=bool(with_catalog), mode=mode
    )
    if not result.get("success"):
        return jsonify(
            {
                "success": False,
                "error": t.get("audit_scan_busy", "Scan already running"),
                **result,
            }
        ), 409
    return jsonify(result)


def _library_scope_ids(library_id) -> set:
    """Séries appartenant à une bibliothèque donnée.

    Le scan range déjà chaque identité avec son `libraryId` : la lire ici évite
    de redemander l'inventaire complet à Kavita, ce que faisait chaque clic
    d'exclusion et chaque attendu forcé — deux fois, une fois par vue touchée.
    Kavita ne sert plus que de recours quand la table n'a pas encore été peuplée
    (installation d'avant C114, ou aucun scan depuis).
    """
    lib = str(library_id)
    try:
        from db_manager import get_hygiene_series_identities

        cached = get_hygiene_series_identities(lib) or []
        ids = {int(i["id"]) for i in cached if i.get("id") is not None}
        if ids:
            return ids
    except Exception as e:
        logging.debug("[Inventaire] périmètre local indisponible : %s", safe_exc_str(e))
    try:
        series = _api().get_all_series(library_id=library_id) or []
        return {int(s["id"]) for s in series if s.get("id") is not None}
    except Exception:
        logging.warning(
            "[Inventaire] Impossible de résoudre le périmètre de la bibliothèque %s "
            "— le rapport de manquants sera vide plutôt que global.",
            library_id,
        )
        return set()


def _missing_volumes_rows(library_id, *, include_unknown: bool = False) -> list:
    """Build missing-volumes list from hygiene cache (optionally include N/?)."""
    hygiene_map = get_volume_report_hygiene_map()
    # Scope filter: for a concrete library, keep series whose libraryId matches
    # when we can resolve it from Kavita; otherwise return all cached (all scope).
    scope_ids = None
    if library_id and str(library_id).lower() != "all":
        scope_ids = _library_scope_ids(library_id)
    excluded_ids = get_inventory_excluded_ids()

    def _row(sid, hy, missing) -> dict:
        return {
            "series_id": int(sid),
            "name": hy.get("series_name") or str(sid),
            "badge": hy.get("badge") or "",
            "kavita_count": hy.get("kavita_count"),
            "catalog_expected": hy.get("catalog_expected"),
            "catalog_status": (hy.get("catalog_status") or "").lower(),
            "catalog_provider": hy.get("catalog_provider") or "",
            "publication_status": hy.get("publication_status") or "UNKNOWN",
            "reason": hy.get("catalog_reason") or "",
            "missing_volumes": list(missing),
            "missing_label": hy.get("missing_label") or "",
            "unit": hy.get("unit") or "volumes",
            "unit_mode": hy.get("unit_mode") or "volumes",
            "count": hy.get("primary_count"),
            "expected": hy.get("primary_expected"),
            "completion_state": hy.get("completion_state") or "unknown",
            "completion_ratio": hy.get("completion_ratio"),
            "forced_expected": bool(hy.get("forced_expected")),
        }

    rows = []
    for sid, hy in hygiene_map.items():
        if scope_ids is not None and int(sid) not in scope_ids:
            continue
        if int(sid) in excluded_ids:
            continue
        missing = hy.get("missing_volumes") or []
        cat_status = (hy.get("catalog_status") or "").lower()
        if missing:
            rows.append(_row(sid, hy, missing))
        elif include_unknown and (
            cat_status == "unknown" or (hy.get("completion_state") == "unknown")
        ):
            rows.append(_row(sid, hy, []))
    # Le plus incomplet d'abord : c'est ce qu'on vient chercher dans ce rapport.
    severity = {"poor": 0, "partial": 1, "near": 2, "overshoot": 3, "unknown": 4}
    rows.sort(
        key=lambda r: (
            severity.get(r.get("completion_state"), 5),
            -(len(r.get("missing_volumes") or [])),
            (r.get("name") or "").lower(),
        )
    )
    return rows


def _sync_library_counts(series_id: int, *, excluded_delta: int = 0) -> dict:
    """Recalcule `missing` (et déplace `excluded`) pour les vues concernées.

    Rend `{library_id: counts}` pour que l'appelant renvoie au navigateur les
    valeurs exactes plutôt que de le laisser incrémenter ses pastilles à
    l'estime. Un échec Kavita ne doit pas faire échouer l'action déjà effectuée :
    on rend alors un dictionnaire vide, et le front garde ses compteurs.
    """
    out: dict = {}
    try:
        api = _api()
        s_dto = api.get_series(series_id) or {}
        target_libs = ["all"]
        if s_dto.get("libraryId"):
            target_libs.append(str(s_dto["libraryId"]))
        for t_lib in target_libs:
            m = get_hygiene_library_meta(t_lib)
            if not (m and isinstance(m.get("counts"), dict)):
                continue
            c = dict(m["counts"])
            if excluded_delta:
                c["excluded"] = max(0, int(c.get("excluded", 0)) + excluded_delta)
            c["missing"] = len(_missing_volumes_rows(t_lib, include_unknown=False))
            set_hygiene_library_meta(t_lib, c, scanned_at=m.get("scanned_at"))
            out[str(t_lib)] = c
    except Exception as e:
        logging.warning(
            "[Inventaire] compteurs non resynchronisés pour la série %s : %s",
            series_id,
            safe_exc_str(e),
        )
    return out


@library_audit_bp.route("/api/libraries/<library_id>/missing-volumes", methods=["GET"])
def library_missing_volumes(library_id):
    t = _t()
    fmt = (request.args.get("format") or "json").lower()
    include_unknown = request.args.get("include_unknown") in ("1", "true", "yes")
    meta = get_hygiene_library_meta(library_id)
    if not meta:
        if fmt == "csv":
            return Response(
                missing_volumes_to_csv([], library_id=library_id),
                mimetype="text/csv",
                headers={
                    "Content-Disposition": f"attachment; filename=missing-volumes-{library_id}.csv"
                },
            )
        if fmt == "txt":
            return Response(
                missing_volumes_to_txt([], library_id=library_id),
                mimetype="text/plain",
                headers={
                    "Content-Disposition": f"attachment; filename=missing-volumes-{library_id}.txt"
                },
            )
        return jsonify(
            {
                "success": False,
                "error": t.get(
                    "audit_err_run_analyser",
                    "Lancez Analyser la bibliothèque pour mettre à jour ce rapport.",
                ),
                "rows": [],
                "count": 0,
            }
        ), 404
    rows = _missing_volumes_rows(library_id, include_unknown=include_unknown)
    if fmt == "csv":
        return Response(
            missing_volumes_to_csv(rows, library_id=library_id),
            mimetype="text/csv",
            headers={
                "Content-Disposition": f"attachment; filename=missing-volumes-{library_id}.csv"
            },
        )
    if fmt == "txt":
        return Response(
            missing_volumes_to_txt(rows, library_id=library_id),
            mimetype="text/plain",
            headers={
                "Content-Disposition": f"attachment; filename=missing-volumes-{library_id}.txt"
            },
        )
    return jsonify(
        {
            "success": True,
            "library_id": library_id,
            "rows": rows,
            "count": len(rows),
            "meta": meta,
        }
    )


@library_audit_bp.route("/api/series/<int:series_id>/catalog-expected", methods=["POST"])
def series_catalog_expected(series_id: int):
    t = _t()
    payload = request.get_json(silent=True) or {}
    raw = payload.get("expected", payload.get("catalog_expected"))
    try:
        if raw is None or raw == "":
            expected = None
        else:
            try:
                expected = int(raw)
            except (TypeError, ValueError):
                return jsonify(
                    {
                        "success": False,
                        "error": t.get(
                            "audit_expected_invalid",
                            "Attendu invalide : saisissez un nombre entier.",
                        ),
                    }
                ), 400
            if not 1 <= expected <= MAX_CATALOG_EXPECTED:
                return jsonify(
                    {
                        "success": False,
                        "error": t.get(
                            "audit_expected_out_of_range",
                            "L'attendu doit être compris entre 1 et {max}.",
                        ).format(max=MAX_CATALOG_EXPECTED),
                    }
                ), 400
        set_catalog_expected_override(series_id, expected)
        # Réutilise le catalogue déjà en cache s'il existe pour éviter un scrape externe
        # inutile (AniList, MAL…) et son risque de timeout / erreur 500 sur un simple
        # enregistrement local. Si aucun rapport n'était encore en cache, on résout le catalogue.
        cached_rep = get_volume_report_cache(series_id)
        has_cached_cat = bool(cached_rep and cached_rep.get("catalog"))
        report = _build_full_report(series_id, with_catalog=not has_cached_cat)
        return jsonify(
            {
                "success": True,
                "series_id": series_id,
                "expected": expected,
                "badge": report.get("badge"),
                "missing_volumes": report.get("missing_volumes") or [],
                "catalog": report.get("catalog") or {},
                "publication_status": report.get("publication_status"),
                "report": report,
                "counts": _sync_library_counts(series_id),
            }
        )
    except ValueError as e:
        return jsonify({"success": False, "error": str(e)}), 400
    except LookupError as e:
        return jsonify({"success": False, "error": str(e)}), 404
    except Exception as e:
        logging.error("catalog-expected failed: %s", safe_exc_str(e))
        return jsonify({"success": False, "error": t.get("audit_err_generic", safe_exc_str(e))}), 500


@library_audit_bp.route("/api/libraries/<library_id>/hygiene-scan", methods=["POST"])
def library_hygiene_scan(library_id):
    return _start_scan_handler(library_id)


@library_audit_bp.route("/api/libraries/<library_id>/volume-hygiene-scan", methods=["POST"])
def library_volume_hygiene_scan(library_id):
    """Alias of hygiene-scan."""
    return _start_scan_handler(library_id)


@library_audit_bp.route("/api/libraries/<library_id>/hygiene-scan/status", methods=["GET"])
def library_hygiene_scan_status(library_id):
    state = get_hygiene_scan_state()
    meta = get_hygiene_library_meta(library_id)
    return jsonify({"success": True, **state, "meta": meta})


@library_audit_bp.route("/api/volume-hygiene-scan/status", methods=["GET"])
def volume_hygiene_scan_status():
    return jsonify({"success": True, **get_hygiene_scan_state()})


@library_audit_bp.route("/api/hygiene-scan/cancel", methods=["POST"])
def hygiene_scan_cancel():
    """Arrête le scan en cours entre deux séries (un parcours complet peut durer
    des dizaines de minutes sur une grosse bibliothèque)."""
    return jsonify(cancel_hygiene_scan())


@library_audit_bp.route("/api/series/<int:series_id>/inventory-exclude", methods=["POST"])
def series_inventory_exclude(series_id: int):
    """Exclut une série de l'inventaire (ou la réintègre).

    Pour les séries qu'aucun catalogue ne connaîtra jamais : elles gonflaient les
    compteurs de manquants sans recours autre que couper l'inventaire entier.
    """
    t = _t()
    payload = request.get_json(silent=True) or {}
    excluded = payload.get("excluded", True)
    if isinstance(excluded, str):
        excluded = excluded not in ("0", "false", "no")
    try:
        # `changed` distingue une bascule réelle d'un POST répété : l'exclusion
        # s'offre depuis deux surfaces (modale des manquants, modale rapport)
        # dont l'une peut afficher un instantané périmé, et un compteur ajusté
        # à l'aveugle dérivait d'autant.
        changed = set_inventory_excluded(series_id, bool(excluded))
        if excluded:
            # Le rapport en cache ferait survivre la cartouche d'une série exclue.
            purge_series_hygiene_cache(series_id, keep_overrides=True)
        counts_by_lib = _sync_library_counts(
            series_id, excluded_delta=(1 if excluded else -1) if changed else 0
        )
        return jsonify(
            {
                "success": True,
                "series_id": series_id,
                "excluded": bool(excluded),
                "changed": changed,
                # Les compteurs exacts, recalculés côté serveur : le front les
                # devinait par incréments et divergeait dès qu'il excluait une
                # série qui ne manquait de rien.
                "counts": counts_by_lib,
            }
        )
    except Exception as e:
        logging.error("inventory-exclude failed: %s", safe_exc_str(e))
        return jsonify({"success": False, "error": t.get("audit_err_generic", safe_exc_str(e))}), 500


@library_audit_bp.route("/api/hygiene/catalog-overrides", methods=["GET"])
def hygiene_catalog_overrides():
    """Tous les attendus forcés, pour les revoir et les relâcher d'un endroit."""
    try:
        overrides = list_catalog_expected_overrides()
        hygiene_map = get_volume_report_hygiene_map(list(overrides.keys()) or None)
        rows = []
        for sid, expected in sorted(overrides.items()):
            hy = hygiene_map.get(sid) or {}
            rows.append(
                {
                    "series_id": int(sid),
                    "expected": int(expected),
                    "name": hy.get("series_name") or str(sid),
                    "badge": hy.get("badge") or "",
                    "unit": hy.get("unit") or "volumes",
                    "completion_state": hy.get("completion_state") or "unknown",
                }
            )
        return jsonify({"success": True, "rows": rows, "count": len(rows)})
    except Exception as e:
        logging.error("catalog-overrides failed: %s", safe_exc_str(e))
        return jsonify({"success": False, "error": safe_exc_str(e)}), 500


@library_audit_bp.route("/api/libraries/<library_id>/duplicates/script", methods=["POST"])
def library_duplicates_script(library_id):
    """Rend un script bash à copier ou télécharger. Meta n'exécute rien."""
    t = _t()
    payload = request.get_json(silent=True) or {}
    series_ids = payload.get("series_ids") or []
    mode = (payload.get("mode") or "trash").strip().lower()
    script_format = (payload.get("format") or "sh").strip().lower()
    trigger_scan = bool(payload.get("trigger_scan"))
    try:
        if not has_duplicate_groups_cache(library_id):
            return jsonify(
                {
                    "success": False,
                    "error": t.get(
                        "audit_err_run_analyser",
                        "Lancez Analyser la bibliothèque pour scanner les doublons.",
                    ),
                }
            ), 404
        groups = get_duplicate_groups_cache(library_id)
        cfg = load_config() or {}
        script, meta = build_duplicate_folder_script(
            groups,
            series_ids,
            mode=mode,
            script_format=script_format,
            trash_dir=cfg.get("INVENTORY_FOLDER_TRASH") or "",
            path_prefix=inventory_folder_path_prefix_from_config(cfg),
            trigger_scan=trigger_scan,
            kavita_url=cfg.get("KAVITA_URL") or "",
            # Aucune clé API : le script la lit dans l'environnement du terminal.
            # L'y recopier la faisait passer par le navigateur (aperçu en direct
            # à chaque coche), le presse-papier, le fichier téléchargé et
            # l'historique du shell.
            library_id=library_id,
        )
        if meta.get("empty"):
            return jsonify(
                {
                    "success": False,
                    "error": t.get(
                        "audit_dup_script_empty",
                        "Aucune ligne Jeter n'a de dossier à déplacer.",
                    ),
                    **meta,
                }
            ), 400
        return jsonify({"success": True, "script": script, **meta})
    except ScriptRequestError as e:
        # Chaque motif a son message : le `ValueError` nu répondait « Cochez au
        # moins une série à jeter » aussi bien à un format inconnu qu'à une
        # bibliothèque non numérique, sans rapport avec le vrai problème.
        return jsonify(
            {
                "success": False,
                "error": t.get(
                    _SCRIPT_ERROR_KEYS.get(e.code, "audit_dup_script_empty"),
                    "Cochez au moins une série à jeter.",
                ),
                "code": e.code,
            }
        ), 400
    except Exception as e:
        logging.error("duplicates-script failed: %s", safe_exc_str(e))
        return jsonify({"success": False, "error": t.get("audit_err_generic", safe_exc_str(e))}), 500


@library_audit_bp.route("/api/libraries/<library_id>/kavita-scan", methods=["POST"])
def library_kavita_scan(library_id):
    """Déclenche le scan de la bibliothèque directement dans Kavita."""
    t = _t()
    try:
        api = _api()
        ok = api.scan_library(library_id)
        if not ok:
            err_msg = t.get(
                "audit_dup_scan_failed",
                "Impossible de déclencher le scan Kavita : {error}",
            ).format(error="Kavita unreachable or returned error")
            return jsonify({"success": False, "error": err_msg}), 502
        return jsonify({
            "success": True,
            "message": t.get(
                "audit_dup_scan_triggered",
                "Scan de la bibliothèque Kavita déclenché avec succès !",
            ),
        })
    except Exception as e:
        err_msg = t.get(
            "audit_dup_scan_failed",
            "Impossible de déclencher le scan Kavita : {error}",
        ).format(error=safe_exc_str(e))
        return jsonify({"success": False, "error": err_msg}), 500


@library_audit_bp.route("/api/series/<series_id>/purge-empty", methods=["POST"])
def series_purge_empty(series_id):
    """Supprime une série vide (0 volume) dans Kavita et nettoie son cache."""
    t = _t()
    try:
        sid = int(series_id)
        api = _api()
        if not api.is_series_empty(sid):
            return jsonify({
                "success": False,
                "error": t.get(
                    "audit_empty_series_not_empty",
                    "Cette série contient des tomes ou des chapitres et ne peut être purgée comme série vide.",
                ),
            }), 400
        ok = api.delete_series(sid)
        if not ok:
            return jsonify({
                "success": False,
                "error": t.get(
                    "audit_empty_series_delete_failed",
                    "Échec de la suppression dans Kavita.",
                ),
            }), 502
        # Purger du cache local MetaKavita (chirurgicalement, sans toucher aux autres)
        from db_manager import purge_single_series_from_all_caches
        purge_single_series_from_all_caches(sid)
        try:
            from extensions import socketio
            socketio.emit("series_removed", {"series_id": sid})
        except Exception:
            pass
        return jsonify({
            "success": True,
            "message": t.get(
                "audit_empty_series_purged",
                "Série vide supprimée de Kavita avec succès.",
            ),
        })
    except Exception as e:
        return jsonify({"success": False, "error": safe_exc_str(e)}), 500
