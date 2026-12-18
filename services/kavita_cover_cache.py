"""Cache disque des jaquettes déjà lues chez Kavita.

Le rail de l'atelier affiche une vignette par série. Sans fichier local, chaque
GET re-télécharge l'image chez Kavita (jeton, timeout, octets) — y compris pour
la même couverture vue dix fois. Les fichiers vivent sous `DATA_DIR/kavita_covers`,
clé `(kind, id, etag)` : l'etag est le `?v=` dérivé de `coverImage`, donc un
changement de jaquette manque le cache au lieu de servir l'ancienne.

Kavita 0.9.2 a retiré `coverImage` de ses DTO (il ne reste que le booléen
`hasCoverImage`) : plus rien, dans ce que Kavita rend, ne dit qu'une jaquette a
changé. Deux garde-fous prennent le relais, et ne jouent que dans ce cas :

* MetaKavita note lui-même chaque jaquette qu'il envoie (`bump`). Ce repère
  devient le `?v=` : l'image qu'on vient de remplacer change d'adresse, donc
  manque le cache du disque comme celui du navigateur.
* Une version qui ne vient pas de Kavita est **faible** (`is_weak`) : elle ne
  dit rien d'une jaquette changée depuis Kavita même (scan, envoi à la main).
  Son fichier n'est donc servi que `WEAK_TTL` secondes avant d'être relu.
"""
from __future__ import annotations

import os
import re
import threading
import time
from typing import Optional, Tuple

_DIR_NAME = "kavita_covers"
_ETAG_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}$")
_lock = threading.Lock()

#: Durée de vie d'une jaquette dont la version ne vient pas de Kavita, sur le
#: disque comme dans le navigateur (`routes/workshop.py`).
WEAK_TTL = 300
#: Préfixe d'une version posée par MetaKavita. Hors de l'hexadécimal, pour ne
#: jamais se confondre avec le condensé d'un `coverImage`.
_LOCAL_PREFIX = "w"


def _root() -> str:
    from db_manager import DATA_DIR

    return os.path.join(DATA_DIR, _DIR_NAME)


def safe_etag(raw: str) -> str:
    text = str(raw or "").strip()
    return text if text and _ETAG_RE.fullmatch(text) else "0"


def is_weak(etag: str) -> bool:
    """Vrai si la version ne vient pas du `coverImage` de Kavita."""
    etag = safe_etag(etag)
    return etag == "0" or etag.startswith(_LOCAL_PREFIX)


def _stamp_path(kind: str, entity_id: int) -> str:
    # `kind_id.stamp`, sans le `_` final du préfixe des images : le ménage de
    # `write` ne le prend donc pas pour une ancienne version à supprimer.
    return os.path.join(_root(), f"{kind}_{int(entity_id)}.stamp")


def local_version(kind: str, entity_id) -> str:
    """Repère de la dernière jaquette envoyée par MetaKavita, `""` sinon."""
    try:
        with open(_stamp_path(kind, entity_id), "r", encoding="utf-8") as fh:
            stamp = safe_etag(fh.read())
    except (OSError, TypeError, ValueError):
        return ""
    return stamp if stamp.startswith(_LOCAL_PREFIX) else ""


def bump(kind: str, entity_id) -> str:
    """Note qu'une jaquette vient d'être envoyée à Kavita ; rend le repère."""
    try:
        path = _stamp_path(kind, entity_id)
    except (TypeError, ValueError):
        return ""
    stamp = f"{_LOCAL_PREFIX}{time.time_ns() // 1_000_000:x}"
    tmp = path + ".tmp"
    with _lock:
        try:
            os.makedirs(_root(), exist_ok=True)
            with open(tmp, "w", encoding="utf-8") as fh:
                fh.write(stamp)
            os.replace(tmp, path)
        except OSError:
            try:
                os.remove(tmp)
            except OSError:
                pass
            return ""
    return stamp


def _stem(kind: str, entity_id: int, etag: str) -> str:
    return f"{kind}_{int(entity_id)}_{safe_etag(etag)}"


def _paths(kind: str, entity_id: int, etag: str) -> Tuple[str, str]:
    stem = os.path.join(_root(), _stem(kind, entity_id, etag))
    return stem, stem + ".mime"


def read(kind: str, entity_id: int, etag: str) -> Optional[Tuple[bytes, str]]:
    blob_path, mime_path = _paths(kind, entity_id, etag)
    try:
        if is_weak(etag) and time.time() - os.path.getmtime(blob_path) > WEAK_TTL:
            return None
        with open(blob_path, "rb") as fh:
            data = fh.read()
        if not data:
            return None
        ctype = "image/jpeg"
        if os.path.isfile(mime_path):
            with open(mime_path, "r", encoding="utf-8") as fh:
                ctype = (fh.read() or "").strip() or ctype
        return data, ctype
    except OSError:
        return None


def write(kind: str, entity_id: int, etag: str, data: bytes, content_type: str) -> None:
    if not data:
        return
    root = _root()
    os.makedirs(root, exist_ok=True)
    etag = safe_etag(etag)
    blob_path, mime_path = _paths(kind, entity_id, etag)
    tmp = blob_path + ".tmp"
    ctype = (content_type or "image/jpeg").split(";")[0].strip() or "image/jpeg"
    prefix = f"{kind}_{int(entity_id)}_"
    with _lock:
        try:
            with open(tmp, "wb") as fh:
                fh.write(data)
            os.replace(tmp, blob_path)
            with open(mime_path, "w", encoding="utf-8") as fh:
                fh.write(ctype)
        except OSError:
            try:
                os.remove(tmp)
            except OSError:
                pass
            return
        keep = {os.path.basename(blob_path), os.path.basename(mime_path)}
        try:
            for name in os.listdir(root):
                if not name.startswith(prefix) or name in keep:
                    continue
                try:
                    os.remove(os.path.join(root, name))
                except OSError:
                    pass
        except OSError:
            pass


def purge_series(series_id: int) -> int:
    """Supprime tous les fichiers de jaquettes associés à cette série dans le cache disque."""
    root = _root()
    if not os.path.isdir(root):
        return 0
    prefix = f"series_{int(series_id)}_"
    stamp = f"series_{int(series_id)}.stamp"
    deleted = 0
    with _lock:
        try:
            for name in os.listdir(root):
                if name.startswith(prefix) or name == stamp:
                    try:
                        os.remove(os.path.join(root, name))
                        deleted += 1
                    except OSError:
                        pass
        except OSError:
            pass
    return deleted

