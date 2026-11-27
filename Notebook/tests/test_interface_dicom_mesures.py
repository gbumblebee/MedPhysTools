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
from medphystools.interface.onglet_dicom import DialogueSeries, EditeurDicom
from medphystools.interface.onglet_tableau import EditeurTableau
from medphystools.interface.onglets import EditeurNotes
from medphystools.interface.theme import FEUILLE_DE_STYLE
from medphystools.outils_image import ROI, AnnotationImage
from medphystools.page import OngletDicom, OngletGraphes, Tableau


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


# --- Mesures gardées dans l'onglet --------------------------------------------------------


def _tracer_trois_mesures(visu):
    centre = visu.position_mm()
    visu.ajouter_roi(ROI("insert", "sphere", centre_mm=centre, rayon_mm=4.0))
    visu.ajouter_profil((-10.0, -16.0, 105.0), (8.0, -16.0, 105.0))
    indice = visu.vues["axial"].indice
    visu.ajouter_annotation(
        AnnotationImage(
            "fleche", "axial", indice, np.array([centre - (5, 5, 0), centre])
        )
    )


def _editeur_dicom(espace):
    return next(e for e in espace.editeurs() if isinstance(e, EditeurDicom))


def test_les_mesures_se_retrouvent_a_la_reouverture_de_la_page(
    qtbot, espace, editeur, scanner_montre
):
    visu = scanner_montre
    _tracer_trois_mesures(visu)
    assert espace.enregistrer_maintenant()
    assert espace.erreurs == []
    onglet = next(o for o in relue(espace).onglets if isinstance(o, OngletDicom))
    (gardees,) = onglet.mesures
    assert (
        gardees.cadre_reference == editeur.liens[0].fichier.dicom.frame_of_reference_uid
    )
    assert [r.nom for r in gardees.rois] == ["insert"]
    assert [p.nom for p in gardees.profils] == ["profil_1"]
    assert [a.forme for a in gardees.annotations] == ["fleche"]

    assert espace.ouvrir_page(espace.page.id)
    rouvert = _editeur_dicom(espace)
    assert rouvert is not editeur
    espace.onglets.setCurrentWidget(rouvert)
    visu = montree(qtbot, rouvert)
    assert [r.nom for r in visu.rois] == ["insert"]
    assert [p.nom for p in visu.profils] == ["profil_1"]
    assert len(visu.profils[0].valeurs) > 2
    assert not np.isnan(visu.profils[0].valeurs).all()
    assert [a.forme for a in visu.annotations] == ["fleche"]
    assert visu.mesures.table_rois.rowCount() == 1
    # Un nouveau profil ne reprend pas un nom déjà pris.
    assert visu.ajouter_profil((-10.0, -14.0, 105.0), (0.0, -14.0, 105.0)).nom == (
        "profil_2"
    )


def test_relire_une_serie_ne_marque_pas_la_page_modifiee(
    qtbot, espace, editeur, scanner_montre
):
    _tracer_trois_mesures(scanner_montre)
    assert espace.enregistrer_maintenant()
    modifications = []
    editeur.modifie.connect(lambda: modifications.append(1))
    editeur.panneau.liberer()
    editeur.panneau.recharger()
    qtbot.waitUntil(lambda: not editeur.panneau.en_cours, timeout=20000)
    assert [r.nom for r in editeur.panneau.visualiseur.rois] == ["insert"]
    assert modifications == []


def test_une_serie_retiree_emporte_ses_mesures(
    qtbot, espace, editeur, scanner_montre, monkeypatch
):
    _tracer_trois_mesures(scanner_montre)
    monkeypatch.setattr(editeur, "_confirmer_retrait", lambda _nom: True)
    editeur.table.selectRow(0)
    editeur.demander_retrait()
    assert espace.enregistrer_maintenant()
    onglet = next(o for o in relue(espace).onglets if isinstance(o, OngletDicom))
    assert onglet.mesures == ()


def test_les_mesures_de_la_grande_fenetre_restent_dans_l_onglet(
    qtbot, espace, editeur, scanner_montre, monkeypatch
):
    vus = []

    def exec_(dialogue):
        vus.append(dialogue)
        dialogue.show()
        qtbot.waitUntil(lambda: not dialogue.panneau.en_cours, timeout=20000)
        grande = dialogue.panneau.visualiseur
        assert not grande.mesures.bouton_page_rois.isHidden()
        _tracer_trois_mesures(grande)
        return 0

    monkeypatch.setattr(DialogueSeries, "exec", exec_)
    editeur.afficher_en_grand()
    assert len(vus) == 1
    qtbot.waitUntil(lambda: not editeur.panneau.en_cours, timeout=20000)
    visu = editeur.panneau.visualiseur
    assert [r.nom for r in visu.rois] == ["insert"]
    assert [a.forme for a in visu.annotations] == ["fleche"]
    assert espace.enregistrer_maintenant()
    onglet = next(o for o in relue(espace).onglets if isinstance(o, OngletDicom))
    assert [r.nom for r in onglet.mesures[0].rois] == ["insert"]


def test_la_fiche_montre_les_mesures_gardees_sans_les_changer(
    qtbot, espace, editeur, scanner_montre
):
    _tracer_trois_mesures(scanner_montre)
    assert espace.enregistrer_maintenant()
    page = relue(espace)
    dialogue = DialogueSeries(espace.archive, page)
    qtbot.addWidget(dialogue)
    dialogue.show()
    qtbot.waitUntil(lambda: not dialogue.panneau.en_cours, timeout=20000)
    visu = dialogue.panneau.visualiseur
    assert [r.nom for r in visu.rois] == ["insert"]
    assert visu.mesures.bouton_page_rois.isHidden()
    visu.ajouter_roi(ROI("autre", "sphere", centre_mm=visu.position_mm(), rayon_mm=2))
    dialogue.done(0)
    onglet = next(
        o
        for o in espace.archive.lire_page(page.id).onglets
        if isinstance(o, OngletDicom)
    )
    assert [r.nom for r in onglet.mesures[0].rois] == ["insert"]


def test_les_roi_s_exportent_en_rtstruct_sur_les_images_de_la_serie(
    qtbot, espace, editeur, scanner_montre, tmp_path
):
    import pydicom

    visu = scanner_montre
    visu.ajouter_roi(
        ROI("insert", "sphere", centre_mm=visu.position_mm(), rayon_mm=6.0)
    )
    chemin = tmp_path / "rs.dcm"
    visu.choisir_fichier_rtstruct = lambda: str(chemin)
    visu.mesures.bouton_rtstruct.click()
    assert "RTSTRUCT" in visu.mesures.message.text()
    relu = pydicom.dcmread(chemin)
    fichier = editeur.liens[0].fichier
    assert relu.StudyInstanceUID == fichier.dicom.study_instance_uid
    assert relu.FrameOfReferenceUID == fichier.dicom.frame_of_reference_uid
    serie = (
        relu.ReferencedFrameOfReferenceSequence[0]
        .RTReferencedStudySequence[0]
        .RTReferencedSeriesSequence[0]
    )
    assert serie.SeriesInstanceUID == fichier.dicom.series_instance_uid
    assert len(serie.ContourImageSequence) == fichier.dicom.fichiers
    assert relu.StructureSetROISequence[0].ROIName == "insert"
    assert all(
        "ContourImageSequence" in c for c in relu.ROIContourSequence[0].ContourSequence
    )
