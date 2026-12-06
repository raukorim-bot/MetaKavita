"""
Deux régressions frontend faciles à réintroduire, vérifiées sur les sources :

1. i18n — le JS lit `window.AppTranslations.<clé>` avec une valeur de repli en
   dur. Une clé oubliée dans le gabarit ne casse rien : elle affiche simplement
   le repli, donc de l'anglais dans une UI française (et l'inverse).
   Rien ne le signalait.
2. échappement HTML — quatre helpers coexistaient, dont deux n'échappaient pas
   l'apostrophe alors que des attributs sont construits en quotes simples. Ils
   délèguent désormais tous à `escapeHtmlText` (utils.js).

⚠️ Le premier point se vérifiait jusqu'ici sur une LISTE ÉCRITE À LA MAIN, et
seulement pour le tableau de bord. Une liste « à garder synchronisée » ne l'est
jamais : elle ignorait l'atelier, dont les scripts partagés (covers.js,
manual_review.js) lisaient dix clés que la page n'injectait pas — deux étaient
atteintes pour de bon. Les clés sont donc DÉRIVÉES des sources, page par page.
"""
import os
import re

import pytest

from translations import translations

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))

# Les pages qui montent leur propre dictionnaire `window.AppTranslations`.
# `companion_embed.html` reçoit le sien déjà composé par le serveur
# (`routes/companion.py::_mr_translations`) : il n'y a pas de liste à oublier.
_PAGES = ("templates/index.html", "templates/volumes.html")

_KEY = r"[a-z][a-z0-9_]{2,}"


def _read(rel):
    with open(os.path.join(_ROOT, rel), encoding="utf-8") as fh:
        return fh.read()


def _dictionary_names(src):
    """Les noms locaux qui désignent `window.AppTranslations` dans un script.

    Trois formes coexistent et il faut les trois, sinon la recherche de clés ne
    voit qu'une partie du fichier : l'alias direct (`const T = window.App…`), le
    helper à clé (`function t(key, fallback)`) et le helper qui rend le
    dictionnaire (`function _auditT() { return window.App… }`).
    """
    aliases = set(re.findall(r"(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*window\.AppTranslations", src))
    by_key = set(
        m.group(1)
        for m in re.finditer(
            r"function\s+([A-Za-z_$][\w$]*)\s*\(\s*key[^)]*\)\s*\{[^}]{0,200}?window\.AppTranslations",
            src,
            re.S,
        )
    )
    by_dict = set(
        re.findall(r"function\s+([A-Za-z_$][\w$]*)\s*\(\s*\)\s*\{\s*return\s+window\.AppTranslations", src)
    )
    return aliases, by_key, by_dict


def _keys_read(src):
    """Clés NOMMÉES EN DUR qu'un script lit dans le dictionnaire.

    Les clés composées à l'exécution (`tr['audit_state_' + state]`) n'ont pas de
    nom littéral : elles ressortent ici sous leur préfixe, qui n'existe pas dans
    `translations`. Le filtre final les écarte — et il écarte du même coup les
    faux positifs d'un alias qui n'en est pas un.
    """
    aliases, by_key, by_dict = _dictionary_names(src)
    found = set(re.findall(rf"AppTranslations\.({_KEY})", src))
    found |= set(re.findall(rf"AppTranslations\[\s*['\"]({_KEY})['\"]\s*\]", src))
    for name in by_key:
        found |= set(re.findall(rf"\b{re.escape(name)}\(\s*['\"]({_KEY})['\"]", src))
    for name in by_dict:
        found |= set(re.findall(rf"\b{re.escape(name)}\(\)\.({_KEY})", src))
        found |= set(re.findall(rf"\b{re.escape(name)}\(\)\[\s*['\"]({_KEY})['\"]\s*\]", src))
    for name in aliases:
        found |= set(re.findall(rf"\b{re.escape(name)}\.({_KEY})", src))
        found |= set(re.findall(rf"\b{re.escape(name)}\[\s*['\"]({_KEY})['\"]\s*\]", src))
    return {k for k in found if k in translations["fr"]}


def _injected(rel):
    """Ce qu'un gabarit met dans `window.AppTranslations` : clés et préfixes.

    Deux formes d'affectation comptent — la littérale et le `Object.assign`
    qu'`index.html` ajoute pour les familles injectées en boucle.
    """
    src = _read(rel)
    blocks = []
    for match in re.finditer(
        r"(window\.AppTranslations\s*=\s*\{|Object\.assign\(window\.AppTranslations\s*,\s*\{)", src
    ):
        i, depth = match.end() - 1, 0
        while True:
            if src[i] == "{":
                depth += 1
            elif src[i] == "}":
                depth -= 1
                if depth == 0:
                    break
            i += 1
        blocks.append(src[match.start():i + 1])
    block = "\n".join(blocks)
    explicit = set(re.findall(rf"^\s*['\"]?({_KEY})['\"]?\s*:", block, re.M))
    prefixes = re.findall(r"startswith\('([a-z_]+)'\)", block)
    return explicit, prefixes


def _scripts_of(rel):
    return sorted(set(re.findall(r"js/([a-z_]+\.js)", _read(rel))))


def _read_by_page(rel):
    out = {}
    for script in _scripts_of(rel):
        for key in _keys_read(_read("static/js/" + script)):
            out.setdefault(key, []).append(script)
    return out


@pytest.mark.parametrize("page", _PAGES)
def test_the_extraction_still_finds_keys(page):
    """Garde-fou du garde-fou : un motif de recherche cassé rendrait les deux
    tests suivants verts sans rien vérifier.

    Le plancher est haut exprès. Les deux pages en lisent plus d'une centaine ;
    une version de ce fichier a perdu la limite de mot de ses motifs d'alias et
    n'en voyait plus que dix — assez pour qu'un seuil poli reste vert, alors que
    tout ce qui passe par `T.clé` ou `t('clé')` n'était plus vérifié du tout.
    """
    assert len(_read_by_page(page)) >= 50, (
        f"trop peu de clés lues pour {page} ({len(_read_by_page(page))}) : "
        "les motifs de recherche ont dû changer"
    )


@pytest.mark.parametrize("page", _PAGES)
def test_a_page_injects_every_key_its_scripts_can_read(page):
    """Une clé lue mais non injectée ne lève rien : le repli en dur s'affiche,
    dans la langue où il a été écrit.

    La règle ne juge pas si le chemin est atteignable aujourd'hui — un noeud
    absent de la page n'est pas une garantie, il peut arriver demain. Un script
    chargé par la page voit le dictionnaire de la page : ce qu'il sait lire doit
    y être.
    """
    explicit, prefixes = _injected(page)
    gaps = {
        key: who
        for key, who in _read_by_page(page).items()
        if key not in explicit and not any(key.startswith(p) for p in prefixes)
    }

    assert not gaps, "clés lues par le JS mais absentes du dictionnaire de " + page + " : " + ", ".join(
        f"{k} ({'/'.join(w)})" for k, w in sorted(gaps.items())
    )


@pytest.mark.parametrize("page", _PAGES)
def test_every_key_a_page_reads_exists_in_both_languages(page):
    for key in _read_by_page(page):
        assert translations["fr"].get(key), f"clé française manquante : {key}"
        assert translations["en"].get(key), f"clé anglaise manquante : {key}"


def test_the_diagnostics_page_translates_its_cover_count():
    """`${result.covers.count} cover(s)` était le seul libellé du fichier écrit en
    dur : « 3 cover(s) » au milieu d'une interface française."""
    diag = _read("static/js/diagnostics.js")

    assert not re.search(r"\$\{[^}]*covers\.count[^}]*\}\s*cover\(s\)", diag), (
        "libellé de couverture toujours écrit en dur"
    )
    for lang in ("fr", "en"):
        assert translations[lang].get("diag_covers_count"), f"clé manquante en {lang}"


def test_the_diagnostics_page_injects_every_key_its_js_reads():
    """`diagnostics.js` a son propre dictionnaire, `window.DIAG_I18N`, monté clé
    par clé par son gabarit. Une clé absente du gabarit ne lève rien : `t()` rend
    son repli, écrit en anglais dans un fichier par ailleurs traduit — passer un
    libellé par `t()` sans l'injecter ne le traduit donc pas."""
    keys = set(re.findall(r"\bt\(\s*\"([a-z0-9_]+)\"", _read("static/js/diagnostics.js")))
    template = _read("templates/diagnostics.html")

    assert keys, "aucune clé lue : le motif de recherche a dû changer"
    for key in sorted(keys):
        assert f"'{key}':" in template, (
            f"diagnostics.js lit DIAG_I18N.{key}, que le gabarit n'injecte pas : "
            "le repli en dur restera affiché"
        )


def test_the_shared_escape_helper_covers_the_single_quote():
    utils = _read("static/js/utils.js")
    body = utils.split("function escapeHtmlText")[1].split("}")[0]
    for needle in ("&amp;", "&lt;", "&gt;", "&quot;", "&#39;"):
        assert needle in body, f"escapeHtmlText n'échappe pas {needle}"


def test_no_module_reimplements_its_own_escaping():
    """Un helper local est autorisé, mais il doit déléguer à utils.js."""
    for rel in (
        "static/js/library_audit.js",
        "static/js/manual_review.js",
        "static/js/scraper_hub.js",
        "static/js/series_list.js",
    ):
        src = _read(rel)
        assert "escapeHtmlText" in src, f"{rel} n'utilise pas l'échappement partagé"
        assert "&quot;" not in src, (
            f"{rel} réimplémente un échappement local : les divergences "
            "(apostrophe oubliée) sont exactement ce qu'on veut éviter"
        )


def test_the_row_buttons_do_not_hardcode_their_result_label():
    """Un libellé littéral reste toléré en valeur de repli (`T.action_ok || '…'`),
    jamais en affectation directe : c'est celle-ci qui trahissait la langue."""
    batch = _read("static/js/batch.js")

    literals = re.findall(r"innerText\s*=\s*[\"'](?:✅|❌)[^\"']*[\"']", batch)

    assert literals == [], f"libellés en dur assignés directement : {literals}"
    assert "action_fail" in batch and "action_ok" in batch
