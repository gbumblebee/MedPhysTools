"""Vérifie `medphystools.visualiser` : lecture des sources, fenêtre, et lecture de l'état."""

import subprocess
import sys
import types
from datetime import date

import numpy as np
import pytest
from fabrique_dicom import dose_rt, ecrire, serie_ct, serie_tep, structures_rt
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

import medphystools
from medphystools import Archive
from medphystools.dicom import ErreurDicom, importer_series
from medphystools.interface.fenetre_visualiseur import FenetreVisualiseur, Visualisation
from medphystools.outils_image import ROI
from medphystools.visualisation import _boucle_qt_branchee, lire_series, preparer


@pytest.fixture
def dossier_rt(tmp_path):
    """Un scanner, sa dose et ses structures, de même repère, dans un seul dossier."""
    dossier = tmp_path / "plan"
    ecrire(serie_ct(melanger=False) + [dose_rt(), structures_rt()], dossier)
    return dossier


def fermer_partout(qtbot):
    for fenetre in QApplication.topLevelWidgets():
        if isinstance(fenetre, FenetreVisualiseur):
            fenetre.close()


# --- Lecture des sources ------------------------------------------------------------------


def test_un_dossier_donne_ses_series_sans_lire_les_pixels(dossier_rt):
    series = lire_series(dossier_rt)
    assert sorted(s.modalite for s in series) == ["CT", "RTDOSE", "RTSTRUCT"]
    assert all(s._volume is None for s in series)


def test_un_dossier_rt_montre_le_scanner_avec_sa_dose_et_ses_structures(dossier_rt):
    contenu = preparer(dossier_rt)
    assert contenu.volume.modalite == "CT"
    assert contenu.superposition.modalite == "RTDOSE"
    assert contenu.nom_superposition == "dose"
    assert sorted(s.nom for s in contenu.structures) == ["Coeur", "PTV"]
    assert any("Superposée" in r for r in contenu.remarques)


def test_une_tep_de_meme_repere_se_superpose_au_scanner(tmp_path):
    ecrire(serie_ct() + serie_tep(), tmp_path / "tepct")
    contenu = preparer(tmp_path / "tepct")
    assert contenu.volume.modalite == "CT"
    assert contenu.superposition.modalite == "PT"


def test_une_superposition_explicite_remplace_le_choix_automatique(
    tmp_path, dossier_rt
):
    ecrire(serie_tep(), tmp_path / "tep")
    contenu = preparer(dossier_rt, superposition=tmp_path / "tep")
    assert contenu.superposition.modalite == "PT"


def test_une_serie_de_l_archive_se_lit_par_son_zip(tmp_path):
    arc = Archive.creer(tmp_path / "A", "CHU X", "Resp.", date(2026, 11, 1))
    fichier = importer_series(arc, ecrire(serie_ct(), tmp_path / "s")).fichiers[0]
    chemin = arc.emplacement_fichier(fichier)
    (serie,) = lire_series(chemin)
    assert serie.modalite == "CT" and serie.nombre_fichiers == 4
    assert preparer(chemin).volume.donnees.shape == (1, 4, 8, 10)


def test_un_tableau_numpy_s_affiche_avec_son_pas():
    contenu = preparer(np.zeros((5, 6, 7)), pas_mm=(0.5, 0.5, 2.0))
    assert contenu.volume.espacement == (0.5, 0.5, 2.0)
    assert contenu.volume.donnees.shape == (1, 5, 6, 7)


def test_une_source_sans_dicom_s_explique(tmp_path):
    (tmp_path / "x.txt").write_text("rien", encoding="utf-8")
    with pytest.raises(ErreurDicom, match="Aucune série"):
        preparer(tmp_path)


# --- Fenêtre et état ----------------------------------------------------------------------


def test_visualiser_sans_attendre_rend_un_objet_qui_lit_l_etat(
    qtbot, dossier_rt, tmp_path
):
    v = medphystools.visualiser(dossier_rt, bloquer=False, titre="Plan")
    try:
        assert isinstance(v, Visualisation)
        assert v.fenetre.isVisible()
        assert v.fenetre.windowTitle() == "Plan"
        assert v.superposition.modalite == "RTDOSE"
        v.aller_au_voxel((1, 4, 5))
        assert v.voxel == (1, 4, 5)
        assert v.coupes["axial"] == 1
        assert v.position_mm == pytest.approx(
            tuple(v.volume.vers_patient(5, 4, 1)), abs=1e-6
        )
        assert v.valeur == v.volume.donnees[0, 1, 4, 5]
        assert v.coupe("axial").shape == (8, 10)

        v.ajouter_sphere(v.position_mm, 6.0, nom="centre")
        statistiques = v.statistiques()
        assert list(statistiques["roi"]) == ["centre", "centre"]
        assert list(statistiques["source"]) == ["CT", "RTDOSE"]
        assert v.masque("centre").shape == v.volume.donnees.shape[1:]
        v.ajouter_profil((-10.0, -20.0, 105.0), (8.0, -20.0, 105.0), nom="ligne")
        assert list(v.tableau_profils().columns) == ["ligne_distance", "ligne_valeur"]
        assert "1 ROI, 1 profil" in repr(v)
        chemin = v.capturer_svg(tmp_path / "plan.svg", "axial")
        assert chemin.read_text(encoding="utf-8").startswith("<?xml")
        with pytest.raises(KeyError, match="centre"):
            v.roi("absente")
    finally:
        v.fermer()
    assert not v.fenetre.isVisible()
    # Fermée, la fenêtre garde ce qui a été tracé.
    assert [r.nom for r in v.rois] == ["centre"]


def test_ce_qui_est_trace_dans_la_fenetre_se_lit_dans_le_script(qtbot, dossier_rt):
    v = medphystools.visualiser(dossier_rt, bloquer=False)
    try:
        v.visualiseur.ajouter_roi(
            ROI("dessinee", "sphere", centre_mm=np.array(v.position_mm), rayon_mm=5.0)
        )
        assert [r.nom for r in v.rois] == ["dessinee"]
    finally:
        v.fermer()


def test_changer_de_superposition_dans_la_fenetre(qtbot, tmp_path):
    ecrire(serie_ct() + serie_tep() + [dose_rt()], tmp_path / "trois")
    v = medphystools.visualiser(tmp_path / "trois", bloquer=False)
    try:
        fenetre = v.fenetre
        assert fenetre.zone_series.isVisible()
        assert v.superposition.modalite == "RTDOSE"
        noms = [
            fenetre.choix_superposition.itemText(i)
            for i in range(fenetre.choix_superposition.count())
        ]
        rang_tep = next(i for i, n in enumerate(noms) if n.startswith("PT"))
        fenetre.choix_superposition.setCurrentIndex(rang_tep)
        fenetre._series_choisies(rang_tep)
        assert v.superposition.modalite == "PT"
        fenetre.choix_superposition.setCurrentIndex(0)
        fenetre._series_choisies(0)
        assert v.superposition is None
    finally:
        v.fermer()


def test_dans_un_script_visualiser_attend_la_fermeture(qtbot, dossier_rt):
    QTimer.singleShot(200, lambda: fermer_partout(qtbot))
    v = medphystools.visualiser(dossier_rt, bloquer=True)
    assert not v.fenetre.isVisible()
    assert v.volume.modalite == "CT"


# --- Jupyter ------------------------------------------------------------------------------


def faux_ipython(monkeypatch, noyau=None, active=None, magie=None):
    ipython = types.SimpleNamespace(active_eventloop=active)
    if noyau is not None:
        ipython.kernel = noyau
    ipython.run_line_magic = magie or (lambda *_: None)
    module = types.ModuleType("IPython")
    module.get_ipython = lambda: ipython
    monkeypatch.setitem(sys.modules, "IPython", module)
    return ipython


def test_hors_de_jupyter_la_fenetre_attend(monkeypatch):
    module = types.ModuleType("IPython")
    module.get_ipython = lambda: None
    monkeypatch.setitem(sys.modules, "IPython", module)
    assert not _boucle_qt_branchee()


def test_jupyter_avec_gui_qt_ne_bloque_pas(monkeypatch):
    faux_ipython(monkeypatch, noyau=types.SimpleNamespace(eventloop=object()))
    assert _boucle_qt_branchee()


def test_jupyter_branche_la_boucle_qt_tout_seul(monkeypatch):
    noyau = types.SimpleNamespace(eventloop=None)
    appels = []

    def magie(nom, valeur):
        appels.append((nom, valeur))
        noyau.eventloop = object()

    faux_ipython(monkeypatch, noyau=noyau, magie=magie)
    assert _boucle_qt_branchee()
    assert appels == [("gui", "qt")]


def test_si_la_boucle_ne_se_branche_pas_la_fenetre_attend(monkeypatch):
    def magie(*_):
        raise RuntimeError("pas de Qt ici")

    faux_ipython(monkeypatch, noyau=types.SimpleNamespace(eventloop=None), magie=magie)
    assert not _boucle_qt_branchee()


def test_importer_medphystools_ne_charge_ni_qt_ni_le_visualiseur():
    code = (
        "import sys, medphystools; f = medphystools.Archive; "
        "print(' '.join(sys.modules))"
    )
    resultat = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    )
    modules = set(resultat.stdout.split())
    assert "PySide6" not in modules
    assert "medphystools.visualisation" not in modules
    code = "import sys, medphystools; medphystools.visualiser; print(' '.join(sys.modules))"
    resultat = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    )
    assert "PySide6" not in resultat.stdout.split()
