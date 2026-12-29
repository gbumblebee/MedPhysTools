"""Vérifie les séries d'une machine : mêmes chiffres que les scripts, et rien de caché."""

import json
from datetime import date, datetime, timedelta, timezone

import numpy as np
import pytest
from creer_demo import ACTIVIMETRE, SCANNER
from medphysanalysis.archivage import analyses_enregistrees, mesures_historiques
from medphysanalysis.script import ResultatsPrecedents
from medphystools import Archive
from medphystools.donnees_historiques import creer_page_historique, lire_historique
from medphystools.page import Page

from medphyssuivi import extraits
from medphyssuivi.extraits import CacheExtraits
from medphyssuivi.registre import examiner_cahier, lire_registre
from medphyssuivi.series import lire_series

DEBUT = datetime(2026, 1, 10, 9, tzinfo=timezone.utc)


@pytest.fixture
def activimetre(demo):
    return examiner_cahier(lire_registre(demo), ACTIVIMETRE).archive


@pytest.fixture
def cahier(tmp_path):
    """Un cahier vide."""
    return Archive.creer(tmp_path / "cahier", "CHU X", "G.", date(2026, 1, 1))


@pytest.fixture
def controler(cahier, tmp_path):
    """Ajoute au cahier une page, avec une analyse écrite directement, sans script."""

    def ajouter(
        jour, valeur=1.0, unite="MBq", version="1.0", script="lin", page=None, rang=0
    ):
        if page is None:
            quand = DEBUT + timedelta(days=jour)
            page = cahier.nouvel_identifiant(quand, "controle")
            cahier.creer_page(
                Page(
                    id=page,
                    titre=f"Contrôle {jour}",
                    date_mesure=quand,
                    date_saisie=quand,
                    auteur="G.",
                )
            )
        nom = f"2026-06-01T10-00-{rang:02d}_{script}"
        dossier = tmp_path / "preparation" / page / nom
        dossier.mkdir(parents=True)
        analyse = {
            "script": {"nom": script, "titre": f"Titre {version}", "version": version},
            "date_enregistrement": f"2026-06-01T10:00:{rang:02d}+00:00",
        }
        grandeur = {"valeur": valeur, "u": 0.1, "unite": unite, "libelle": "Activité"}
        (dossier / "analyse.json").write_text(json.dumps(analyse), "utf-8")
        (dossier / "resultats.json").write_text(
            json.dumps({"grandeurs": {"a": grandeur}}), "utf-8"
        )
        cahier.joindre_dossier(page, dossier, f"analyses/{nom}")
        return page

    return ajouter


def importer(archive, dossier, lignes):
    chemin = dossier / "h.csv"
    chemin.write_text(f"date;grandeur;valeur;u;unite;commentaire\n{lignes}", "utf-8")
    return creer_page_historique(archive, lire_historique(chemin), "G.")


def valeurs(serie):
    return [p.valeur for p in serie.points]


# --- La démonstration -------------------------------------------------------------------


def test_les_series_sont_celles_des_scripts(activimetre):
    resultat = lire_series(activimetre)

    assert resultat.problemes == ()
    assert resultat.retirees == {}
    script = "activimetre_linearite"
    precedents = ResultatsPrecedents(
        analyses_enregistrees(activimetre, script),
        mesures_historiques(activimetre, script),
    )
    grandeurs = {g for analyse in precedents for g in analyse.grandeurs}
    assert set(resultat.series) == {f"{script}.{g}" for g in grandeurs}
    for grandeur in grandeurs:
        attendue = precedents.serie(grandeur)
        serie = resultat.series[f"{script}.{grandeur}"]
        assert [p.date for p in serie.points] == attendue["date"].tolist()
        assert [p.page for p in serie.points] == attendue["page"].tolist()
        assert [p.version for p in serie.points] == attendue["version"].tolist()
        np.testing.assert_array_equal(valeurs(serie), attendue["valeur"])
        np.testing.assert_array_equal([p.u for p in serie.points], attendue["u"])
        assert serie.unite == attendue["unite"].iloc[-1]


def test_un_point_ramene_a_son_controle(activimetre):
    serie = lire_series(activimetre).series["activimetre_linearite.ecart_max"]

    assert serie.titre_script == "Activimètre — linéarité (décroissance Tc-99m)"
    assert [p.historique for p in serie.points] == [True] * 10 + [False] * 3
    assert serie.points[0].commentaire == "ancien tableur du service"
    premier, *_, dernier = [p for p in serie.points if not p.historique]
    assert (premier.statut, premier.brouillon) == ("validée", False)
    assert dernier.brouillon
    assert (dernier.dossier / "analyse.json").is_file()
    assert activimetre.lire_page(dernier.page).titre == dernier.titre_page


def test_aucune_image_n_est_lue(activimetre, monkeypatch):
    def interdit(*_args, **_kwargs):
        raise AssertionError("Une image a été lue.")

    monkeypatch.setattr(np, "load", interdit)
    monkeypatch.setattr("medphysanalysis.archivage.lire_resultats", interdit)
    for page in activimetre.identifiants():
        for piece in activimetre.lire_page(page).pieces_jointes:
            if piece.chemin.endswith((".npz", ".png", ".pdf")):
                activimetre.emplacement_piece_jointe(page, piece.chemin).unlink()

    assert len(lire_series(activimetre).series) > 1


def test_lire_ne_change_pas_le_cahier(activimetre):
    def etat():
        return {
            f: f.stat().st_mtime_ns
            for f in activimetre.racine.rglob("*")
            if f.is_file()
        }

    avant = etat()
    lire_series(activimetre)
    assert etat() == avant


def test_un_cahier_vide_n_a_aucune_serie(demo):
    archive = examiner_cahier(lire_registre(demo), SCANNER).archive
    resultat = lire_series(archive)
    assert (resultat.series, resultat.retirees, resultat.problemes) == ({}, {}, ())


# --- Règles ------------------------------------------------------------------------------


def test_seule_la_derniere_analyse_d_une_page_compte(cahier, controler):
    page = controler(0, 1.0)
    controler(0, 2.0, page=page, rang=1)
    controler(0, 9.0, page=page, rang=2, script="autre")

    series = lire_series(cahier).series

    assert valeurs(series["lin.a"]) == [2.0]
    assert valeurs(series["autre.a"]) == [9.0]


def test_un_changement_de_version_est_repere(cahier, controler):
    for jour, version in enumerate(("1.0", "1.0", "2.0", "2.0")):
        controler(jour, version=version)

    serie = lire_series(cahier).series["lin.a"]

    assert serie.changements_de_version == [2]
    assert serie.titre_script == "Titre 2.0"
    assert serie.libelle == "Activité"


def test_les_unites_sont_celles_de_l_analyse_la_plus_recente(cahier, controler):
    controler(0, 2.0, "GBq")
    controler(1, 1990.0, "MBq")

    serie = lire_series(cahier).series["lin.a"]

    assert serie.unite == "MBq"
    assert valeurs(serie) == pytest.approx([2000.0, 1990.0])


def test_une_unite_incompatible_retire_la_seule_serie_concernee(cahier, controler):
    controler(0, unite="mm")
    controler(1, unite="MBq")
    controler(2, script="autre")

    resultat = lire_series(cahier)

    assert set(resultat.series) == {"autre.a"}
    assert "Conversion impossible" in resultat.retirees["lin.a"]


def test_une_mesure_historique_sans_script_va_a_ceux_qui_ont_la_grandeur(
    cahier, controler, tmp_path
):
    controler(0)
    controler(1, script="autre")
    importer(
        cahier,
        tmp_path,
        "01/02/2025;a;5;;MBq;\n01/02/2025;b;6;;mm;\n01/02/2025;ancien.c;7;;mm;\n",
    )

    series = lire_series(cahier).series

    assert set(series) == {"lin.a", "autre.a", "b", "ancien.c"}
    assert valeurs(series["lin.a"]) == valeurs(series["autre.a"]) == [5.0, 1.0]
    assert (series["b"].script, valeurs(series["b"])) == ("", [6.0])


# --- Cahier abîmé -------------------------------------------------------------------------


@pytest.mark.parametrize("fichier", ["analyse.json", "resultats.json"])
@pytest.mark.parametrize("contenu", ["{", "[]", '{"grandeurs": {"a": {}}}'])
def test_une_analyse_illisible_est_signalee(cahier, controler, fichier, contenu):
    controler(0, 1.0)
    abimee = controler(1, 2.0)
    controler(2, 3.0)
    (chemin,) = cahier.emplacement_page(abimee).rglob(fichier)
    chemin.write_text(contenu, "utf-8")

    resultat = lire_series(cahier)

    assert valeurs(resultat.series["lin.a"]) == [1.0, 3.0]
    (probleme,) = resultat.problemes
    assert abimee in probleme


def test_une_page_illisible_est_signalee(cahier, controler):
    controler(0, 1.0)
    abimee = controler(1, 2.0)
    (cahier.emplacement_page(abimee) / "page.json").write_text("{", "utf-8")

    resultat = lire_series(cahier)

    assert valeurs(resultat.series["lin.a"]) == [1.0]
    (probleme,) = resultat.problemes
    assert abimee in probleme


def test_un_resultat_modifie_a_la_main_est_signale(cahier, controler):
    page = controler(0, 1.0)
    (chemin,) = cahier.emplacement_page(page).rglob("resultats.json")
    chemin.write_text(chemin.read_text("utf-8").replace("1.0", "1.5"), "utf-8")

    resultat = lire_series(cahier)

    assert valeurs(resultat.series["lin.a"]) == [1.5]
    (probleme,) = resultat.problemes
    assert "hors du logiciel" in probleme


# --- Cache --------------------------------------------------------------------------------


@pytest.fixture
def cache(tmp_path):
    return CacheExtraits(tmp_path / "cache")


@pytest.fixture
def relues(monkeypatch):
    """Les pages réellement relues, et non reprises du cache."""
    pages = []
    extraire = extraits._extraire

    def noter(archive, id_page, *reste):
        pages.append(id_page)
        return extraire(archive, id_page, *reste)

    monkeypatch.setattr(extraits, "_extraire", noter)
    return pages


@pytest.mark.parametrize("rapide", [False, True])
def test_le_cache_donne_les_memes_series(activimetre, cache, relues, rapide):
    attendu = lire_series(activimetre)
    assert lire_series(activimetre, cache) == attendu
    relues.clear()

    assert lire_series(activimetre, cache, rapide) == attendu
    assert relues == []


@pytest.mark.parametrize("rapide", [False, True])
def test_seule_la_page_changee_est_relue(cahier, controler, cache, relues, rapide):
    controler(0, 1.0)
    changee = controler(1, 2.0)
    lire_series(cahier, cache)
    relues.clear()

    controler(1, 5.0, page=changee, rang=1)
    nouvelle = controler(2, 3.0)

    serie = lire_series(cahier, cache, rapide).series["lin.a"]
    assert valeurs(serie) == [1.0, 5.0, 3.0]
    assert sorted(relues) == sorted([changee, nouvelle])


def test_une_page_supprimee_quitte_le_cache(cahier, controler, cache):
    controler(0, 1.0)
    supprimee = controler(1, 2.0)
    lire_series(cahier, cache)
    cahier.supprimer_page(supprimee)

    for rapide in (True, True, False):
        serie = lire_series(cahier, cache, rapide).series["lin.a"]
        assert valeurs(serie) == [1.0]


def test_une_valeur_historique_corrigee_est_relue(cahier, cache, tmp_path):
    page = importer(cahier, tmp_path, "01/02/2025;a;5;0,1;MBq;\n")
    lire_series(cahier, cache)
    (tableau,) = [g.nom for g in page.mesures]
    donnees = cahier.lire_tableau(page.id, tableau).to_dict("list") | {"valeur": [6.0]}
    cahier.modifier_page(page, tableaux={tableau: donnees})

    assert valeurs(lire_series(cahier, cache, rapide=True).series["a"]) == [6.0]


def test_un_probleme_reste_signale_avec_le_cache(cahier, controler, cache):
    controler(0, 1.0)
    page = controler(1, 2.0)
    lire_series(cahier, cache)
    (chemin,) = cahier.emplacement_page(page).rglob("resultats.json")
    chemin.write_text(chemin.read_text("utf-8").replace("2.0", "2.55"), "utf-8")

    for rapide in (False, False, True, True):
        resultat = lire_series(cahier, cache, rapide)
        assert valeurs(resultat.series["lin.a"]) == [1.0, 2.55]
        assert len(resultat.problemes) == 1


@pytest.mark.parametrize("contenu", ["{", "[]", '{"format": 0}', '{"format": 1}'])
def test_un_cache_abime_ou_efface_se_reconstruit(cahier, controler, cache, contenu):
    controler(0, 1.0)
    attendu = lire_series(cahier, cache)
    cache.chemin(cahier).write_text(contenu, "utf-8")
    assert lire_series(cahier, cache, rapide=True) == attendu
    cache.chemin(cahier).unlink()
    assert lire_series(cahier, cache, rapide=True) == attendu
    assert cache.chemin(cahier).is_file()


def test_un_cache_impossible_a_ecrire_ne_gene_pas(cahier, controler, tmp_path):
    controler(0, 1.0)
    (tmp_path / "fichier").write_text("", "utf-8")
    cache = CacheExtraits(tmp_path / "fichier" / "cache")
    assert valeurs(lire_series(cahier, cache).series["lin.a"]) == [1.0]
