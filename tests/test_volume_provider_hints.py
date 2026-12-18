"""Le chemin par tome ne doit pas redeviner une série déjà appariée.

La série a été appariée une fois, par l'enrichissement par série, et Kavita en
garde la trace dans les sept identifiants de correspondance externe de son
`SeriesDto`. Le plan par tome ne les transmettait pas : il ne passait que l'année,
si bien que `_resolve_volume_id` de ComicVine repartait d'une **recherche par
titre** à chaque passe.

Ce n'est pas théorique. Sur « Gaston Lagaffe », l'Inventaire obtient bien 23 tomes
attendus via ComicVine — le fournisseur connaît donc la série — et l'aperçu par
tome affiche pourtant « aucun fournisseur ne connaît cette série ». Une recherche
par titre qui tombe sur une autre édition rend un index parfaitement valide dont
aucun numéro d'album ne recoupe ceux de Kavita.

Les clés sont nommées par fournisseur, jamais génériques : `forced_id_for`
documente déjà pourquoi un `provider_id` passe-partout est dangereux — un
identifiant AniList lu comme un numéro de run ComicVine rend l'index complet
d'une œuvre sans rapport, que l'appariement écrirait tome par tome, verrous
compris.
"""
from __future__ import annotations

from services.volume_enrichment.job import provider_hints


class TestCeQueLaSerieSaitDElleMeme:
    def test_l_identifiant_comicvine_est_transmis(self):
        hints = provider_hints({"comicVineId": 12345, "year": 1957})

        assert hints["comicvine_id"] == "12345"
        assert hints["year"] == 1957

    def test_les_sept_identifiants_sont_couverts(self):
        hints = provider_hints(
            {
                "aniListId": 1,
                "malId": 2,
                "hardcoverId": 3,
                "metronId": 4,
                "comicVineId": 5,
                "mangaBakaId": 6,
                "cbrId": 7,
            }
        )

        assert hints["anilist_id"] == "1"
        assert hints["mal_id"] == "2"
        assert hints["hardcover_id"] == "3"
        assert hints["metron_id"] == "4"
        assert hints["comicvine_id"] == "5"
        assert hints["mangabaka_id"] == "6"
        assert hints["cbr_id"] == "7"

    def test_zero_est_une_absence_pas_un_numero(self):
        """Kavita rend `0` pour « pas d'identifiant » : l'envoyer ferait chercher
        le run 0, et ComicVine répondrait quelque chose."""
        hints = provider_hints({"comicVineId": 0, "malId": 0})

        assert "comicvine_id" not in hints
        assert "mal_id" not in hints

    def test_une_valeur_illisible_est_ignoree_sans_lever(self):
        hints = provider_hints({"comicVineId": "pas un nombre", "malId": None})

        assert "comicvine_id" not in hints
        assert "mal_id" not in hints

    def test_aucune_cle_generique_n_est_produite(self):
        """`_resolve_volume_id` lit aussi `provider_id` et `url` : les remplir
        ferait accepter par ComicVine un identifiant venu d'ailleurs."""
        hints = provider_hints({"comicVineId": 42, "aniListId": 99})

        assert "provider_id" not in hints
        assert "url" not in hints

    def test_une_serie_vide_rend_quand_meme_l_annee(self):
        assert provider_hints(None) == {"year": None}
        assert provider_hints({}) == {"year": None}

    def test_le_titre_vf_kavita_est_transmis(self):
        hints = provider_hints(
            {
                "localizedName": "Gloutons et Dragons",
                "originalName": "Dungeon Meshi",
                "alternativeNames": ["Dungeon Meshi"],
            }
        )

        assert hints["localizedName"] == "Gloutons et Dragons"
        assert hints["alternative_titles"] == ["Dungeon Meshi"]


class TestLePlanLesTransmet:
    """Le garde-fou qui compte : la fonction peut exister et n'être pas branchée."""

    def test_build_series_plan_passe_les_indices_au_fournisseur(self, monkeypatch):
        from services.volume_enrichment import job

        vu = {}

        class _Api:
            def get_series(self, series_id):
                return {
                    "id": series_id,
                    "name": "Gaston Lagaffe",
                    "libraryType": "ComicFlexible",
                    "year": 1957,
                    "comicVineId": 4242,
                }

            def get_series_volumes(self, series_id):
                return [{"id": 1, "number": 1, "chapters": [{"id": 11, "number": "1"}]}]

        def _fake_resolve(series_id, name, units, **kwargs):
            vu.update(kwargs.get("existing_metadata") or {})
            return "COMICVINE", {}, False

        monkeypatch.setattr(job, "resolve_index_cached", _fake_resolve)
        monkeypatch.setattr(job, "get_all_cached_data", lambda: {})
        monkeypatch.setattr(job, "translate_plan_summaries", lambda plan, config: plan)

        job.build_series_plan(_Api(), 6317, config={})

        assert vu.get("comicvine_id") == "4242", (
            "l'identifiant connu de Kavita n'est pas arrivé au fournisseur : "
            "la série sera redevinée par recherche de titre"
        )


def _vol(vol_id, number, chapters):
    return {"id": vol_id, "number": number, "chapters": chapters}


class TestLesIndicesDEdition:
    """Un catalogue rangé par édition (standard, deluxe, intégrale ; fr, en) ne
    peut choisir la bonne qu'en sachant ce que la bibliothèque possède."""

    def _units(self, volumes):
        from services.volume_enrichment.matching import units_from_volumes

        return units_from_volumes(volumes)

    def test_isbns_volume_count_et_langue_sont_transmis(self):
        units = self._units(
            [
                _vol(1, 1, [{"id": 11, "number": "1", "isbn": "978-2-505-00001-2", "language": "fr"}]),
                _vol(2, 2, [{"id": 12, "number": "2", "isbn": "9782505000029", "language": "FR"}]),
                _vol(3, 100000, [{"id": 13, "number": "0", "isbn": "2505000031", "isSpecial": True}]),
            ]
        )

        hints = provider_hints({"year": 2001}, units)

        assert hints["isbns"] == ["9782505000012", "9782505000029", "2505000031"]
        assert hints["volume_count"] == 2
        assert hints["language"] == "fr"
        assert hints["year"] == 2001

    def test_les_isbn_sont_dedoublonnes_et_plafonnes(self):
        from services.volume_enrichment.job import MAX_ISBN_HINTS

        chapters = [
            {"id": 100 + n, "number": str(n), "isbn": f"978000000{n:04d}"} for n in range(30)
        ]
        units = self._units([_vol(n, n, [c]) for n, c in enumerate(chapters, start=1)])
        units.append(dict(units[0]))  # le même ISBN une deuxième fois

        hints = provider_hints({}, units[:2] + [units[-1]])
        assert hints["isbns"] == ["9780000000000", "9780000000001"]

        assert len(provider_hints({}, units)["isbns"]) == MAX_ISBN_HINTS

    def test_un_isbn_illisible_est_ecarte(self):
        units = self._units([_vol(1, 1, [{"id": 11, "number": "1", "isbn": "12345"}])])

        assert "isbns" not in provider_hints({}, units)

    def test_jamais_la_cle_isbn_au_singulier(self):
        """`isbn` est lu par les scrapers comme « l'ISBN de ce livre-ci » : posé
        par la série, il désignerait le tome 1 pour tous les autres."""
        units = self._units([_vol(1, 1, [{"id": 11, "number": "1", "isbn": "9782505000012"}])])

        assert "isbn" not in provider_hints({}, units)

    def test_une_cle_inconnue_reste_absente(self):
        units = self._units([_vol(1, 100000, [{"id": 11, "number": "0", "isSpecial": True}])])

        hints = provider_hints({"year": 1990}, units)

        assert "isbns" not in hints
        assert "volume_count" not in hints
        assert "language" not in hints
        assert provider_hints({"year": 1990}) == {"year": 1990}

    def test_volume_count_compte_des_tomes_pas_des_chapitres(self):
        """Deux cents chapitres libres ne font pas deux cents tomes : le
        fournisseur écarterait l'édition en vingt volumes, la bonne."""
        en_tomes = self._units(
            [_vol(1, 1, [{"id": 11, "number": "1"}, {"id": 12, "number": "2"}, {"id": 13, "number": "3"}])]
        )
        assert provider_hints({}, en_tomes)["volume_count"] == 1

        libres = self._units(
            [_vol(9, -100000, [{"id": 20 + n, "number": str(n)} for n in range(1, 6)])]
        )
        assert libres and "volume_count" not in provider_hints({}, libres)

    def test_des_langues_qui_divergent_ne_disent_rien(self):
        units = self._units(
            [
                _vol(1, 1, [{"id": 11, "number": "1", "language": "fr"}]),
                _vol(2, 2, [{"id": 12, "number": "2", "language": "en"}]),
            ]
        )

        assert "language" not in provider_hints({}, units)

    def test_la_langue_de_la_serie_passe_avant_les_chapitres(self):
        units = self._units([_vol(1, 1, [{"id": 11, "number": "1", "language": "en"}])])

        assert provider_hints({"language": "fr-FR"}, units)["language"] == "fr"
        assert "language" not in provider_hints({"language": "Français"}, [])


class TestLaPasseLesTransmet:
    def test_build_series_plan_passe_les_indices_d_edition(self, monkeypatch):
        from services.volume_enrichment import job

        vu = {}

        class _Api:
            def get_series(self, series_id):
                return {"id": series_id, "name": "Blacksad", "libraryType": "Comic"}

            def get_series_volumes(self, series_id):
                return [
                    _vol(1, 1, [{"id": 11, "number": "1", "isbn": "9782205050165", "language": "fr"}]),
                    _vol(2, 2, [{"id": 12, "number": "2"}]),
                ]

        def _fake_resolve(series_id, name, units, **kwargs):
            vu.update(kwargs.get("existing_metadata") or {})
            return "BEDETHEQUE", {}, False

        monkeypatch.setattr(job, "resolve_index_cached", _fake_resolve)
        monkeypatch.setattr(job, "get_all_cached_data", lambda: {})
        monkeypatch.setattr(job, "translate_plan_summaries", lambda plan, config: plan)

        job.build_series_plan(_Api(), 42, config={})

        assert vu.get("isbns") == ["9782205050165"]
        assert vu.get("volume_count") == 2
        assert vu.get("language") == "fr"

    def test_la_passe_compte_aussi_les_tomes_deja_regles_a_la_reprise(self, monkeypatch):
        """La reprise retire les unités déjà réglées : les indices décrivent ce
        que la bibliothèque possède, pas ce qu'il reste à écrire."""
        from services.volume_enrichment import job

        vu = {}

        class _Api:
            def get_library_type_for_series(self, series_id):
                return "Comic"

            def fetch_series_volumes(self, series_id):
                return [
                    _vol(1, 1, [{"id": 11, "number": "1", "isbn": "9782205050165"}]),
                    _vol(2, 2, [{"id": 12, "number": "2"}]),
                ], None

        def _fake_resolve(name, units, **kwargs):
            vu.update(kwargs.get("existing_metadata") or {})
            return "", {}

        monkeypatch.setattr(job, "resolve_index", _fake_resolve)
        monkeypatch.setattr(job, "get_volume_unit_states", lambda sid: {11: {"status": "done"}})
        monkeypatch.setattr(job, "get_volume_unit_overrides", lambda sid: {})
        monkeypatch.setattr(job, "mark_series_pass_done", lambda *a, **k: None)
        monkeypatch.setattr(job, "_SETTLED_UNIT_STATES", {"done"})

        job._enrich_one_series_locked(_Api(), {"id": 7, "name": "Blacksad"}, resume=True, cache={})

        assert vu.get("isbns") == ["9782205050165"]
        assert vu.get("volume_count") == 2
