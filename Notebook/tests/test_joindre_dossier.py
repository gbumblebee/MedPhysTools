"""Vérifie l'ajout d'un dossier de pièces jointes, utilisé par MedPhysAnalysis."""

from datetime import date, datetime, timedelta, timezone

import pytest

from medphystools.archive import Archive, PageRefusee
from medphystools.page import Page

HEURE = datetime(2026, 11, 14, 9, 30, tzinfo=timezone(timedelta(hours=1)))


@pytest.fixture
def arc(tmp_path):
    return Archive.creer(tmp_path / "archive", "CHU X", "G.", date(2026, 11, 1))


@pytest.fixture
def identifiant(arc):
    ident = arc.nouvel_identifiant(HEURE, "linéarité")
    arc.creer_page(
        Page(id=ident, titre="L", date_mesure=HEURE, date_saisie=HEURE, auteur="G.")
    )
    return ident


@pytest.fixture
def analyse(tmp_path):
    dossier = tmp_path / "analyse"
    (dossier / "scripts" / "outils").mkdir(parents=True)
    (dossier / "analyse.json").write_text("{}", encoding="utf-8")
    (dossier / "scripts" / "outils" / "fit.py").write_text("x = 1\n", encoding="utf-8")
    return dossier


def test_un_dossier_s_ajoute_aux_pieces_jointes(arc, identifiant, analyse):
    pieces = arc.joindre_dossier(identifiant, analyse, "analyses/a1")

    chemins = sorted(p.chemin for p in pieces)
    assert chemins == [
        "pieces_jointes/analyses/a1/analyse.json",
        "pieces_jointes/analyses/a1/scripts/outils/fit.py",
    ]
    page = arc.lire_page(identifiant)
    assert {p.chemin for p in page.pieces_jointes} == set(chemins)
    assert arc.historique(identifiant)[-1].nature == "ajout"
    assert arc.etat_piece_jointe(identifiant, page.pieces_jointes[0]) == "intact"


def test_une_page_validee_garde_son_statut_mais_exige_un_motif(
    arc, identifiant, analyse
):
    arc.valider_page(identifiant)
    with pytest.raises(PageRefusee):
        arc.joindre_dossier(identifiant, analyse, "analyses/a1")
    assert not (arc.racine / "pages" / identifiant / "pieces_jointes").exists()

    arc.joindre_dossier(identifiant, analyse, "analyses/a1", motif="Ajout de l'analyse")
    page = arc.lire_page(identifiant)
    assert page.statut == "validée"
    entree = arc.historique(identifiant)[-1]
    assert entree.motif == "Ajout de l'analyse"


def test_un_dossier_existant_n_est_jamais_ecrase(arc, identifiant, analyse):
    arc.joindre_dossier(identifiant, analyse, "analyses/a1")
    with pytest.raises(FileExistsError):
        arc.joindre_dossier(identifiant, analyse, "analyses/a1")
    with pytest.raises(PageRefusee):
        arc.joindre_dossier(identifiant, analyse, "../ailleurs")
