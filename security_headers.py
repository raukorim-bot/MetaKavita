"""En-têtes de sécurité posés sur toutes les réponses HTTP.

MetaKavita est une interface d'administration : elle écrit dans Kavita au nom
de celui qui est connecté. Trois en-têtes, choisis pour ne rien casser :

* ``X-Content-Type-Options: nosniff`` — le navigateur ne devine plus un type à
  la place de celui que le serveur annonce.
* ``Referrer-Policy: same-origin`` — l'adresse d'une page MetaKavita ne part
  plus vers un site tiers quand on suit un lien (fiche fournisseur, Kavita).
* ``frame-ancestors 'self'`` et ``X-Frame-Options: SAMEORIGIN`` — aucune page
  n'est affichable dans le cadre d'un autre site.

L'embed du Companion est le seul document conçu pour être encadré par une autre
origine : sa route pose elle-même sa politique (``companion_csp``), avec les
origines autorisées, et retire ``X-Frame-Options``. Une réponse qui porte déjà
une ``Content-Security-Policy`` est donc laissée telle quelle — la remplacer
fermerait la Super Review dans Kavita.

Un tableau de bord servi par une autre origine (Organizr, Homarr…) qui encadre
MetaKavita se déclare par la variable d'environnement ``FRAME_ANCESTORS``.

Volontairement pas de ``script-src`` : les gabarits portent des scripts en
ligne, et une politique qui les autoriserait tous ne protégerait de rien.
"""
from __future__ import annotations

import os
from typing import List, Optional

from companion_csp import is_http_origin, normalize_origin

FRAME_ANCESTORS_SELF = "frame-ancestors 'self'"


def parse_frame_ancestors(raw: Optional[str] = None) -> List[str]:
    """Origines autorisées à encadrer MetaKavita (variable `FRAME_ANCESTORS`).

    Pour qui affiche MetaKavita dans un tableau de bord (Organizr, Homarr…)
    servi par une autre origine : CSV d'origines exactes, `https://dash.exemple`.
    Tout ce qui n'est pas une origine http(s) nue est ignoré — `*` compris, qui
    reviendrait à retirer la protection.
    """
    if raw is None:
        raw = os.environ.get("FRAME_ANCESTORS", "")
    origins: List[str] = []
    for part in str(raw or "").split(","):
        origin = normalize_origin(part)
        if is_http_origin(origin) and origin not in origins:
            origins.append(origin)
    return origins


def apply_security_headers(response, frame_ancestors: Optional[List[str]] = None):
    if frame_ancestors is None:
        frame_ancestors = parse_frame_ancestors()
    headers = response.headers
    headers.setdefault("X-Content-Type-Options", "nosniff")
    headers.setdefault("Referrer-Policy", "same-origin")
    if "Content-Security-Policy" not in headers:
        if frame_ancestors:
            # `X-Frame-Options` ne sait dire que « même origine » : avec une
            # liste, seule la CSP peut l'exprimer, et l'en-tête la contredirait.
            headers["Content-Security-Policy"] = " ".join([FRAME_ANCESTORS_SELF, *frame_ancestors])
            headers.pop("X-Frame-Options", None)
        else:
            headers["Content-Security-Policy"] = FRAME_ANCESTORS_SELF
            headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    return response
