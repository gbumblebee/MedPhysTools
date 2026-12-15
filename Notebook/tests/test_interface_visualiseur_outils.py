"""Vérifie les outils du visualiseur à la souris : ROI, profils, seuil, annotations, capture."""

import math
import xml.etree.ElementTree as ET

import numpy as np
import pytest
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeyEvent, QMouseEvent
from PySide6.QtWidgets import QApplication

from medphystools.interface.visualiseur import VisualiseurVolume
from medphystools.outils_image import (
    AVERTISSEMENT_FORCE,
    ROI,
    AnnotationImage,
    point_du_pixel,
)
from medphystools.volumes import Volume, pixel_du_voxel

CADRE = "1.2.3.4"


def volume(valeurs, pas=(1.0, 1.0, 1.0), cadre=CADRE, modalite="CT", unite="HU"):
    affine = np.diag([*pas, 1.0])
    return Volume(
        np.asarray(valeurs, dtype=np.float32)[None], affine, unite, modalite, cadre
    )


def scanner():
    """Une rampe : chaque voxel vaut sa position x en mm."""
    return volume(np.broadcast_to(np.arange(40.0), (20, 30, 40)).copy())


def taches():
    valeurs = np.zeros((20, 30, 40))
    valeurs[8:12, 5:9, 5:9] = 100.0
    valeurs[8:12, 20:25, 30:35] = 60.0
    return volume(valeurs, modalite="NM", unite="coups")


@pytest.fixture
def visu(qtbot):
    resultat = VisualiseurVolume()
    qtbot.addWidget(resultat)
    resultat.resize(1300, 900)
    resultat.show()
    qtbot.waitExposed(resultat)
    return resultat


def evenement(nature, vue, pixel, boutons=Qt.MouseButton.LeftButton):
    position = vue.ecran_du_pixel(*pixel)
    bouton = Qt.MouseButton.LeftButton
    if nature == QEvent.Type.MouseMove:
        bouton = Qt.MouseButton.NoButton
    return QMouseEvent(
        nature,
        position,
        vue.mapToGlobal(position),
        bouton,
        boutons,
        Qt.KeyboardModifier.NoModifier,
    )


def glisser(vue, debut, fin, etapes=5):
    vue.mousePressEvent(evenement(QEvent.Type.MouseButtonPress, vue, debut))
    for fraction in np.linspace(0, 1, etapes):
        point = tuple(np.add(debut, fraction * np.subtract(fin, debut)))
        vue.mouseMoveEvent(evenement(QEvent.Type.MouseMove, vue, point))
    vue.mouseReleaseEvent(evenement(QEvent.Type.MouseButtonRelease, vue, fin))


def cliquer(vue, pixel):
    vue.mousePressEvent(evenement(QEvent.Type.MouseButtonPress, vue, pixel))
    vue.mouseReleaseEvent(evenement(QEvent.Type.MouseButtonRelease, vue, pixel))


def cellules(table, rang):
    return [table.item(rang, c).text() for c in range(table.columnCount())]


# --- ROI ----------------------------------------------------------------------------------


def test_un_rectangle_tire_a_la_souris_donne_ses_statistiques(visu):
    visu.afficher(scanner())
    visu.choisir_outil("rectangle")
    vue = visu.vues["axial"]
    glisser(vue, (5, 10), (9, 14))
    assert len(visu.rois) == 1
    roi = visu.rois[0]
    assert (roi.forme, roi.plan, roi.indice) == ("rectangle", "axial", vue.indice)
    ((image, autre),) = visu.statistiques_rois()
    assert autre is None
    assert image.nombre_voxels == 25
    assert image.moyenne == pytest.approx(12.0)
    ligne = cellules(visu.mesures.table_rois, 0)
    assert ligne[0] == "roi_1" and ligne[3] == "25" and ligne[5] == "12"
    assert visu.onglets_droite.currentWidget() is visu.mesures


def test_un_clic_sans_tirer_ne_cree_rien(visu):
    visu.afficher(scanner())
    visu.choisir_outil("rectangle")
    cliquer(visu.vues["axial"], (5, 10))
    assert visu.rois == []


def test_un_polygone_se_ferme_au_double_clic(visu):
    visu.afficher(scanner())
    visu.choisir_outil("polygone")
    vue = visu.vues["axial"]
    for sommet in ((2, 2), (2, 22), (22, 2)):
        cliquer(vue, sommet)
    assert visu.rois == []
    vue.mouseDoubleClickEvent(evenement(QEvent.Type.MouseButtonDblClick, vue, (22, 2)))
    assert len(visu.rois) == 1
    assert visu.rois[0].forme == "polygone"
    assert len(visu.rois[0].points_mm) == 3
    surface = visu.statistiques_rois()[0][0].surface_mm2
    assert surface == pytest.approx(20 * 20 / 2, rel=0.15)


def test_echap_annule_un_polygone_en_cours(visu, qtbot):
    visu.afficher(scanner())
    visu.choisir_outil("polygone")
    vue = visu.vues["axial"]
    cliquer(vue, (2, 2))
    cliquer(vue, (2, 12))
    vue.setFocus()
    qtbot.keyClick(vue, Qt.Key.Key_Escape)
    vue.mouseDoubleClickEvent(evenement(QEvent.Type.MouseButtonDblClick, vue, (12, 2)))
    assert visu.rois == []


def test_une_sphere_tiree_est_une_roi_3d_vue_dans_les_autres_plans(visu):
    visu.afficher(scanner())
    visu.choisir_outil("sphere")
    vue = visu.vues["axial"]
    centre = (15, 20)
    glisser(vue, centre, (15, 26))
    (roi,) = visu.rois
    assert roi.forme == "sphere" and not roi.est_2d
    assert roi.rayon_mm == pytest.approx(6.0)
    image = visu.statistiques_rois()[0][0]
    assert image.volume_ml == pytest.approx(4 / 3 * math.pi * 6**3 / 1000, rel=0.1)
    coronale = visu.vues["coronal"]
    contours = roi.contours_sur_coupe(visu.volume, "coronal", coronale.indice)
    assert len(contours) == 1


def test_le_seuil_clique_garde_la_tache_et_se_voit_sur_l_image(visu):
    visu.afficher(taches())
    visu.aller_au_voxel((10, 7, 7))
    visu.mesures.case_pourcentage.setChecked(True)
    visu.mesures.pourcentage.setValue(50.0)
    visu.mesures.portee.setCurrentIndex(1)  # tout le volume
    visu.choisir_outil("seuil")
    vue = visu.vues["axial"]
    assert visu.onglets_droite.currentWidget() is visu.mesures
    cliquer(vue, (22, 32))
    (roi,) = visu.rois
    assert not roi.est_2d
    image = visu.statistiques_rois()[0][0]
    # 50 % du maximum (100) : la tache à 60 est gardée, seule car on a cliqué dessus.
    assert image.nombre_voxels == 4 * 5 * 5
    assert image.moyenne == 60.0
    assert id(roi) in vue.masques_rois
    visu.aller_au_voxel((10, 22, 32))
    capture = vue.grab().toImage()
    point = vue.ecran_du_pixel(23, 33).toPoint()  # à côté de la croix de visée
    couleur = capture.pixelColor(point)
    assert (
        couleur.blue() > couleur.red()
    )  # la couleur de la ROI, pas le gris de l'image


def test_renommer_et_retirer_une_roi(visu):
    visu.afficher(scanner())
    visu.ajouter_roi(
        ROI("a", "sphere", centre_mm=np.array([20.0, 15, 10]), rayon_mm=3.0)
    )
    visu.ajouter_roi(
        ROI("b", "sphere", centre_mm=np.array([10.0, 15, 10]), rayon_mm=3.0)
    )
    visu.mesures.table_rois.item(0, 0).setText("fond")
    assert [r.nom for r in visu.rois] == ["fond", "b"]
    visu.mesures.table_rois.selectRow(1)
    visu.mesures.bouton_retirer_roi.click()
    assert [r.nom for r in visu.rois] == ["fond"]
    assert visu.mesures.table_rois.rowCount() == 1


# --- Profils ------------------------------------------------------------------------------


def test_un_profil_tire_a_la_souris_se_trace_dans_le_graphe(visu):
    visu.afficher(scanner())
    visu.choisir_outil("profil")
    glisser(visu.vues["axial"], (10, 5), (10, 35))
    (un,) = visu.profils
    assert un.longueur_mm == pytest.approx(30.0)
    np.testing.assert_allclose(un.valeurs, 5.0 + un.distance_mm, atol=1e-4)
    (axe,) = visu.mesures.graphe.figure.axes
    assert len(axe.get_lines()) == 1
    assert cellules(visu.mesures.table_profils, 0)[:2] == ["profil_1", "30"]
    assert visu.mesures.onglets.currentIndex() == 1


def test_les_profils_s_exportent_en_csv(visu, tmp_path):
    visu.afficher(scanner())
    visu.ajouter_profil((0.0, 10, 10), (10.0, 10, 10))
    visu.ajouter_profil((0.0, 5, 10), (20.0, 5, 10))
    chemin = tmp_path / "profils.csv"
    visu.mesures.choisir_fichier = lambda *_: str(chemin)
    visu.mesures.bouton_csv_profils.click()
    entete = chemin.read_text(encoding="utf-8").splitlines()[0]
    assert (
        entete == "profil_1_distance,profil_1_valeur,profil_2_distance,profil_2_valeur"
    )
    assert not visu.mesures.bouton_page_profils.isVisible()


# --- Superposition ------------------------------------------------------------------------


def test_une_tep_de_meme_repere_se_superpose_en_couleurs_chaudes(visu):
    tep = volume(np.full((20, 30, 40), 5000.0), modalite="PT", unite="Bq/mL")
    visu.afficher(scanner(), superposition=tep)
    assert visu.superposition is not None and not visu.superposition.forcee
    assert visu.choix_palette.currentData() == "chaud"
    assert visu.titre_dose.text() == "Superposition : PT"
    assert "PT : 5000 Bq/mL" in visu.lecture.text()
    assert not visu.case_forcer.isVisible()


def test_un_autre_repere_se_superpose_seulement_si_l_on_force(visu):
    tep = volume(
        np.full((20, 30, 40), 5000.0), cadre="9.9", modalite="PT", unite="Bq/mL"
    )
    visu.afficher(scanner(), superposition=tep)
    assert visu.superposition is None
    assert visu.case_forcer.isVisible()
    assert "Série non superposée" in visu.remarques.text()
    visu.case_forcer.setChecked(True)
    assert visu.superposition is not None and visu.superposition.forcee
    assert AVERTISSEMENT_FORCE in visu.remarques.text()
    assert "PT : 5000" in visu.lecture.text()
    visu.case_forcer.setChecked(False)
    assert visu.superposition is None


def test_une_roi_lit_aussi_la_superposition(visu):
    dose = volume(np.full((20, 30, 40), 2.0), modalite="RTDOSE", unite="Gy")
    visu.afficher(scanner(), dose=dose)
    visu.ajouter_roi(
        ROI("r", "sphere", centre_mm=np.array([20.0, 15, 10]), rayon_mm=3.0)
    )
    ((image, autre),) = visu.statistiques_rois()
    assert autre.moyenne == pytest.approx(2.0)
    assert autre.unite == "Gy"
    entetes = [
        visu.mesures.table_rois.horizontalHeaderItem(c).text()
        for c in range(visu.mesures.table_rois.columnCount())
    ]
    assert "Moyenne RTDOSE" in entetes


def test_le_seuil_haut_de_la_superposition_sature_la_couleur(visu):
    dose = volume(
        np.linspace(0, 10, 20 * 30 * 40).reshape(20, 30, 40),
        modalite="RTDOSE",
        unite="Gy",
    )
    visu.afficher(scanner(), dose=dose)
    visu.champ_sature.setValue(50)
    assert visu.superposition.haut == pytest.approx(5.0)
    assert "à 5 Gy" in visu.echelle_dose.text()


# --- Mesures gardées ----------------------------------------------------------------------


def test_les_mesures_restent_quand_la_meme_serie_est_relue(visu):
    visu.afficher(scanner())
    visu.ajouter_roi(
        ROI("r", "sphere", centre_mm=np.array([20.0, 15, 10]), rayon_mm=3.0)
    )
    visu.ajouter_profil((0.0, 10, 10), (10.0, 10, 10))
    visu.vider()
    visu.afficher(scanner())
    assert [r.nom for r in visu.rois] == ["r"]
    assert len(visu.profils) == 1
    assert visu.mesures.table_rois.rowCount() == 1
    visu.afficher(volume(np.zeros((20, 30, 40)), cadre="autre"))
    assert visu.rois == [] and visu.profils == []


# --- Annotations, position et capture -----------------------------------------------------


def test_une_annotation_texte_et_une_fleche(visu):
    visu.afficher(scanner())
    visu.demander_texte = lambda _titre: "fantôme décalé"
    visu.choisir_outil("texte")
    vue = visu.vues["axial"]
    cliquer(vue, (5, 5))
    visu.choisir_outil("fleche")
    glisser(vue, (20, 20), (10, 10))
    assert [a.forme for a in visu.annotations] == ["texte", "fleche"]
    assert visu.annotations[0].texte == "fantôme décalé"
    visu.mesures.table_annotations.item(1, 2).setText("pointe ici")
    assert visu.annotations[1].texte == "pointe ici"
    # Une annotation ne se voit que sur sa coupe.
    visu.aller_a_la_coupe("axial", vue.indice + 1)
    assert visu.capturer("axial").traits == []


def test_la_capture_svg_va_dans_le_fichier_choisi(visu, tmp_path):
    visu.afficher(scanner())
    visu.ajouter_roi(
        ROI(
            "roi_a",
            "rectangle",
            "axial",
            visu.vues["axial"].indice,
            np.array([[5.0, 5, 10], [10.0, 10, 10]]),
        )
    )
    chemin = tmp_path / "coupe.svg"
    visu.choisir_fichier_svg = lambda: str(chemin)
    visu.bouton_capture.click()
    racine = ET.parse(chemin).getroot()
    textes = [t.text for t in racine.iter("{http://www.w3.org/2000/svg}text")]
    assert "roi_a" in textes
    assert "coupe.svg" in visu.mesures.message.text()


def test_la_capture_prend_les_quatre_vues(visu, qtbot, tmp_path):
    visu.afficher(scanner())
    qtbot.waitUntil(lambda: visu.vue_3d.image is not None, timeout=20000)
    chemin = tmp_path / "vues.svg"
    visu.choisir_fichier_svg = lambda: str(chemin)
    visu.bouton_capture.click()
    racine = ET.parse(chemin).getroot()
    vues = racine.findall("{http://www.w3.org/2000/svg}g")
    libelles = [
        v.get("{http://www.inkscape.org/namespaces/inkscape}label") for v in vues
    ]
    assert len(vues) == 4
    assert "axial" in libelles[0]
    assert "sagittal" in libelles[1]
    assert "coronal" in libelles[2]
    assert libelles[3].startswith("Vue 3D")


def test_le_bouton_de_capture_est_dans_la_barre_d_outils(visu):
    visu.afficher(scanner())
    assert visu.bouton_capture.isVisible()


def test_copier_la_position_donne_une_ligne_de_python(visu):
    visu.afficher(scanner())
    visu.aller_au_voxel((3, 4, 5))
    visu.bouton_copier.click()
    texte = QApplication.clipboard().text()
    assert texte.startswith("position_mm = (5.00, 4.00, 3.00)")
    assert "voxel (z, y, x) = (3, 4, 5)" in texte
    espace = {}
    exec(texte, espace)
    assert espace["position_mm"] == (5.0, 4.0, 3.0)
    visu.aller_au_point(espace["position_mm"])
    assert visu.voxel == [3, 4, 5]


# --- Reprendre une annotation, aller sur la coupe d'une mesure ------------------------------


def _en_mm(visu, plan, indice, pixel):
    return point_du_pixel(visu.volume, plan, indice, *pixel)


def test_une_fleche_se_reprend_par_sa_pointe_puis_en_entier(visu):
    visu.afficher(scanner())
    vue = visu.vues["axial"]
    indice = vue.indice
    fleche = visu.ajouter_annotation(
        AnnotationImage(
            "fleche",
            "axial",
            indice,
            np.array([_en_mm(visu, "axial", indice, p) for p in ((5, 5), (10, 10))]),
        )
    )
    changements = []
    visu.mesures_changees.connect(lambda: changements.append(1))
    croix = list(visu.voxel)

    vue.mouseMoveEvent(
        evenement(QEvent.Type.MouseMove, vue, (10, 10), Qt.MouseButton.NoButton)
    )
    assert vue.cursor().shape() == Qt.CursorShape.OpenHandCursor
    glisser(vue, (10, 10), (12, 15))
    assert np.allclose(fleche.points_mm[0], _en_mm(visu, "axial", indice, (5, 5)))
    assert np.allclose(fleche.points_mm[1], _en_mm(visu, "axial", indice, (12, 15)))
    assert visu.voxel == croix
    assert changements == [1]

    glisser(vue, (8.5, 10.0), (10.5, 11.0))
    attendus = [_en_mm(visu, "axial", indice, p) for p in ((7, 6), (14, 16))]
    assert np.allclose(fleche.points_mm, attendus)
    assert changements == [1, 1]
    # Ailleurs, le clic vise toujours.
    cliquer(vue, (2, 30))
    assert visu.voxel != croix


def test_un_texte_se_deplace_et_echap_annule(visu):
    visu.afficher(scanner())
    visu.choisir_outil("texte")
    vue = visu.vues["axial"]
    indice = vue.indice
    depart = _en_mm(visu, "axial", indice, (20, 20))
    texte = visu.ajouter_annotation(
        AnnotationImage("texte", "axial", indice, np.array([depart]), "note")
    )
    glisser(vue, (20, 20), (22, 25))
    assert len(visu.annotations) == 1, "le clic sur un texte ne doit pas en créer un"
    assert np.allclose(texte.points_mm[0], _en_mm(visu, "axial", indice, (22, 25)))

    avant = texte.points_mm.copy()
    vue.mousePressEvent(evenement(QEvent.Type.MouseButtonPress, vue, (22, 25)))
    vue.mouseMoveEvent(evenement(QEvent.Type.MouseMove, vue, (5, 5)))
    assert not np.allclose(texte.points_mm, avant)
    vue.keyPressEvent(
        QKeyEvent(
            QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier
        )
    )
    assert np.allclose(texte.points_mm, avant)
    vue.mouseReleaseEvent(evenement(QEvent.Type.MouseButtonRelease, vue, (5, 5)))
    assert np.allclose(texte.points_mm, avant)


def _clic_droit_sur(visu, onglet, table, choix):
    visu.onglets_droite.setCurrentWidget(visu.mesures)
    visu.mesures.onglets.setCurrentIndex(onglet)
    QApplication.processEvents()
    visu.mesures.executer_menu = lambda menu, _position: next(
        a for a in menu.actions() if a.text() == choix
    )
    position = table.visualItemRect(table.item(0, 0)).center()
    nature = {0: "roi", 1: "profil", 2: "annotation"}[onglet]
    visu.mesures._menu_ligne(nature, table, position)


def test_le_clic_droit_va_sur_la_coupe_d_une_annotation(visu):
    visu.afficher(scanner())
    autre = 3
    assert visu.vues["axial"].indice != autre
    visu.ajouter_annotation(
        AnnotationImage(
            "texte",
            "axial",
            autre,
            np.array([_en_mm(visu, "axial", autre, (7, 9))]),
            "ici",
        )
    )
    _clic_droit_sur(visu, 2, visu.mesures.table_annotations, "Aller sur la coupe")
    assert visu.vues["axial"].indice == autre
    assert np.allclose(pixel_du_voxel(visu.volume, "axial", visu.voxel)[1:], (7, 9))
    _clic_droit_sur(visu, 2, visu.mesures.table_annotations, "Retirer")
    assert visu.annotations == []


def test_le_clic_droit_va_sur_la_coupe_d_une_roi_et_d_un_profil(visu):
    visu.afficher(scanner())
    coins = np.array([_en_mm(visu, "sagittal", 5, p) for p in ((3, 4), (8, 9))])
    visu.ajouter_roi(ROI("r", "rectangle", "sagittal", 5, coins))
    assert visu.vues["sagittal"].indice != 5
    _clic_droit_sur(visu, 0, visu.mesures.table_rois, "Aller sur la coupe")
    assert visu.vues["sagittal"].indice == 5

    visu.ajouter_profil((2.0, 3.0, 15.0), (12.0, 3.0, 15.0))
    _clic_droit_sur(visu, 1, visu.mesures.table_profils, "Aller sur la coupe")
    assert np.allclose(visu.position_mm(), (7.0, 3.0, 15.0))
