"""Vérifie le visualiseur dans une page : superposition choisie, profils, ROI et captures."""

import json
from datetime import date

import numpy as np
import pytest
from fabrique_dicom import dose_rt, ecrire, serie_ct, serie_tep
from PySide6.QtGui import QImageReader
from test_interface_dicom import HEURE, importer, montree, relue

from medphystools import Archive
from medphystools.interface.espace_saisie import DescriptionPage, EspaceSaisie
from medphystools.interface.onglet_tableau import EditeurTableau
from medphystools.interface.onglets import EditeurNotes
from medphystools.interface.theme import FEUILLE_DE_STYLE
from medphystools.outils_image import ROI
from medphystools.page import OngletGraphes, Tableau


@pytest.fixture
def espace(qtbot, tmp_path, monkeypatch, qapp):
    qapp.setStyleSheet(FEUILLE_DE_STYLE)
    arc = Archive.creer(tmp_path / "A", "CHU X", "Resp.", date(2026, 11, 1))
    resultat = EspaceSaisie()
    resultat.resize(1300, 900)
    qtbot.addWidget(resultat)
    resultat.installer(arc)
    resultat.erreurs = []
    monkeypatch.setattr(resultat, "afficher_erreur", resultat.erreurs.append)
    monkeypatch.setattr(resultat, "_confirmer", lambda *_: True)
    assert resultat.creer_page(DescriptionPage("CQ", HEURE, "G.", None, ()))
    resultat.show()
    qtbot.waitExposed(resultat)
    yield resultat
    qapp.setStyleSheet("")


@pytest.fixture
def editeur(espace):
    resultat = espace.ajouter_onglet("dicom")
    espace.onglets.setCurrentWidget(resultat)
    return resultat


def rang_de(editeur, modalite):
    return next(
        i
        for i, lien in enumerate(editeur.liens)
        if lien.fichier.dicom.modalite == modalite
    )


@pytest.fixture
def scanner_montre(qtbot, espace, editeur, tmp_path):
    espace.onglets.setCurrentWidget(editeur)
    importer(qtbot, editeur, ecrire(serie_ct(melanger=False), tmp_path / "src"))
    return montree(qtbot, editeur)


# --- Superposition choisie dans l'onglet --------------------------------------------------


def test_une_tep_se_choisit_comme_superposition(qtbot, espace, editeur, tmp_path):
    espace.onglets.setCurrentWidget(editeur)
    importer(qtbot, editeur, ecrire(serie_ct() + serie_tep(), tmp_path / "src"))
    visu = montree(qtbot, editeur, rang_de(editeur, "CT"))
    assert visu.superposition is None
    choix = editeur.choix_superposition
    textes = [choix.itemText(i) for i in range(choix.count())]
    assert textes[:2] == ["Automatique : dose de même repère", "Aucune"]
    rang_tep = next(i for i, t in enumerate(textes) if t.startswith("dicom_PT"))
    assert not any(t.startswith("dicom_CT") for t in textes)
    choix.setCurrentIndex(rang_tep)
    editeur._superposition_choisie(rang_tep)
    qtbot.waitUntil(lambda: not editeur.panneau.en_cours, timeout=20000)
    assert visu.superposition is not None
    assert visu.superposition.volume.modalite == "PT"
    assert visu.titre_dose.text() == "Superposition : dicom_PT"
    assert visu.choix_palette.currentData() == "chaud"


def test_aucune_superposition_retire_la_dose_automatique(
    qtbot, espace, editeur, tmp_path
):
    espace.onglets.setCurrentWidget(editeur)
    importer(
        qtbot, editeur, ecrire(serie_ct(melanger=False) + [dose_rt()], tmp_path / "src")
    )
    visu = montree(qtbot, editeur, rang_de(editeur, "CT"))
    assert visu.dose is not None
    editeur.choix_superposition.setCurrentIndex(1)
    editeur._superposition_choisie(1)
    qtbot.waitUntil(lambda: not editeur.panneau.en_cours, timeout=20000)
    assert visu.dose is None


# --- Profils et ROI dans la page ----------------------------------------------------------


def test_les_profils_s_enregistrent_en_tableau_avec_leur_graphe(
    qtbot, espace, editeur, scanner_montre
):
    visu = scanner_montre
    assert not visu.mesures.bouton_page_profils.isHidden()
    premier = visu.ajouter_profil((-10.0, -16.0, 105.0), (8.0, -16.0, 105.0))
    second = visu.ajouter_profil((-10.0, -14.0, 105.0), (0.0, -14.0, 105.0))
    visu.mesures.bouton_page_profils.click()
    assert "profils_dicom_CT" in visu.mesures.message.text()
    assert espace.onglets.currentWidget() is editeur
    assert espace.enregistrer_maintenant()
    assert espace.erreurs == []
    page = relue(espace)
    tableau = page.grandeur("profils_dicom_CT")
    assert isinstance(tableau, Tableau)
    assert [c.nom for c in tableau.colonnes] == ["distance", "profil_1", "profil_2"]
    assert [c.unite for c in tableau.colonnes] == ["mm", "HU", "HU"]
    graphe = next(o for o in page.onglets if isinstance(o, OngletGraphes))
    assert graphe.reglages.tableau == "profils_dicom_CT"
    assert graphe.reglages.x == "distance"
    assert graphe.reglages.y == ("profil_1", "profil_2")
    lu = espace.archive.page(page.id).tableau("profils_dicom_CT")
    np.testing.assert_allclose(lu["distance"], premier.distance_mm, atol=1e-9)
    np.testing.assert_allclose(lu["profil_1"], premier.valeurs, rtol=1e-9)
    court = lu["profil_2"].to_numpy()
    np.testing.assert_allclose(court[: len(second.valeurs)], second.valeurs, rtol=1e-9)
    assert np.isnan(court[len(second.valeurs) :]).all()


def test_les_roi_s_enregistrent_avec_leur_definition(
    qtbot, espace, editeur, scanner_montre
):
    visu = scanner_montre
    roi = visu.ajouter_roi(
        ROI("insert", "sphere", centre_mm=visu.position_mm(), rayon_mm=4.0)
    )
    visu.mesures.bouton_page_rois.click()
    assert "roi_dicom_CT" in visu.mesures.message.text()
    assert espace.enregistrer_maintenant()
    assert espace.erreurs == []
    lu = espace.archive.page(espace.page.id).tableau("roi_dicom_CT")
    assert list(lu["roi"]) == ["insert"]
    ((statistiques, _autre),) = visu.statistiques_rois()
    assert lu["moyenne"][0] == pytest.approx(statistiques.moyenne)
    assert lu["voxels"][0] == statistiques.nombre_voxels
    relue_roi = ROI.depuis_dict(json.loads(lu["definition"][0]))
    assert np.array_equal(relue_roi.masque(visu.volume), roi.masque(visu.volume))


def test_une_capture_svg_rejoint_les_notes_et_se_lit_par_qt(
    qtbot, espace, editeur, scanner_montre
):
    visu = scanner_montre
    visu.mesures.bouton_capture.click()
    assert "onglet de notes" in visu.mesures.message.text()
    (piece,) = espace.pieces.pieces
    assert piece.chemin.startswith("pieces_jointes/capture_dicom_CT_")
    assert piece.chemin.endswith(".svg")
    notes = next(e for e in espace.editeurs() if isinstance(e, EditeurNotes))
    assert [p.chemin for p in notes.photos] == [piece.chemin]
    chemin = espace.pieces.emplacement(piece.chemin)
    assert QImageReader(str(chemin)).canRead()
    assert espace.enregistrer_maintenant()
    assert espace.erreurs == []


def test_des_unites_inconnues_de_la_page_sont_remplacees_et_signalees(
    qtbot, espace, editeur, scanner_montre
):
    visu = scanner_montre
    visu.volume.unite = "coups"
    visu.ajouter_profil((-10.0, -16.0, 105.0), (8.0, -16.0, 105.0))
    visu.mesures.bouton_page_profils.click()
    tableau = next(e for e in espace.editeurs() if isinstance(e, EditeurTableau))
    assert "coups écrit 1" in tableau._commentaire
    assert espace.enregistrer_maintenant()
    colonnes = relue(espace).grandeur("profils_dicom_CT").colonnes
    assert [c.unite for c in colonnes] == ["mm", "1"]


def test_une_capture_svg_des_notes_apparait_dans_le_pdf_du_cahier(
    qtbot, espace, editeur, scanner_montre, tmp_path
):
    from pypdf import PdfReader

    from medphystools.interface.export_pdf import exporter_pdf
    from medphystools.interface.photos import charger_image

    visu = scanner_montre
    visu.ajouter_roi(
        ROI("insert", "sphere", centre_mm=visu.position_mm(), rayon_mm=4.0)
    )
    visu.mesures.bouton_capture.click()
    assert espace.enregistrer_maintenant()
    (piece,) = espace.pieces.pieces
    image = charger_image(espace.pieces.emplacement(piece.chemin), 1600)
    assert not image.isNull() and image.width() > 100
    chemin = tmp_path / "page.pdf"
    assert exporter_pdf(espace.archive, [espace.page.id], chemin)
    images = [img for page in PdfReader(chemin).pages for img in page.images]
    assert images
