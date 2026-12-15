"""Vérifie les outils du visualiseur sans interface : profils, ROI, superposition, SVG."""

import math
import xml.etree.ElementTree as ET

import numpy as np
import pytest

from medphystools.outils_image import (
    AVERTISSEMENT_FORCE,
    ROI,
    AnnotationImage,
    Superposition,
    capturer_coupe,
    capturer_rendu_3d,
    composer,
    couleurs_superposees,
    coupe_de_masque,
    ecrire_svg,
    ecrire_svg_vues,
    masque_de_coupe,
    pixel_du_point,
    point_du_pixel,
    profil,
    profils_sur_distance_commune,
    profils_vers_tableau,
    statistiques,
    valeurs_dans,
)
from medphystools.volumes import PLANS, Volume, coupe, nombre_de_coupes

CADRE = "1.2.3.4"


def volume(
    forme=(20, 30, 40),
    pas=(1.0, 1.0, 2.0),
    origine=(0.0, 0.0, 0.0),
    valeurs=None,
    cadre=CADRE,
    modalite="CT",
    unite="HU",
    directions=None,
):
    """Un volume (z, y, x) de géométrie choisie : `pas` donne l'écart en x, y, z en mm."""
    affine = np.eye(4)
    axes = np.eye(3) if directions is None else np.asarray(directions, dtype=float)
    for k in range(3):
        affine[:3, k] = axes[:, k] * pas[k]
    affine[:3, 3] = origine
    if valeurs is None:
        valeurs = np.zeros(forme, dtype=np.float32)
    return Volume(valeurs[None].astype(np.float32), affine, unite, modalite, cadre)


def rampe_en_x(**options):
    """Chaque voxel vaut sa position x en mm : une lecture se vérifie de tête."""
    forme = options.pop("forme", (20, 30, 40))
    vide = volume(forme=forme, **options)
    z, y, x = np.mgrid[0 : forme[0], 0 : forme[1], 0 : forme[2]]
    points = vide.affine @ np.stack((x.ravel(), y.ravel(), z.ravel(), np.ones(x.size)))
    vide.donnees[0] = points[0].reshape(forme)
    return vide


# --- Profils ------------------------------------------------------------------------------


def test_un_profil_lit_les_valeurs_le_long_du_segment():
    rampe = rampe_en_x()
    un = profil(rampe, (2.0, 10.0, 8.0), (32.0, 10.0, 8.0), pas_mm=0.5, nom="p1")
    assert un.longueur_mm == pytest.approx(30.0)
    assert un.distance_mm[0] == 0.0 and un.distance_mm[-1] == pytest.approx(30.0)
    assert len(un.valeurs) == 61
    np.testing.assert_allclose(un.valeurs, 2.0 + un.distance_mm, atol=1e-5)
    tableau = un.vers_dataframe()
    assert list(tableau.columns) == ["distance", "x", "y", "z", "valeur"]
    assert tableau.attrs["unites"]["valeur"] == "HU"


def test_un_profil_qui_sort_du_volume_donne_nan_au_dehors():
    un = profil(rampe_en_x(), (30.0, 5.0, 4.0), (50.0, 5.0, 4.0), pas_mm=1.0)
    assert not math.isnan(un.valeurs[0])
    assert math.isnan(un.valeurs[-1])


def test_le_plus_proche_ne_melange_pas_les_voxels():
    marches = volume(forme=(1, 1, 4), valeurs=np.array([[[0.0, 10.0, 20.0, 30.0]]]))
    un = profil(
        marches,
        (0.0, 0.0, 0.0),
        (3.0, 0.0, 0.0),
        pas_mm=0.25,
        interpolation="plus_proche",
    )
    assert set(un.valeurs) == {0.0, 10.0, 20.0, 30.0}


def test_plusieurs_profils_de_longueurs_differentes_forment_un_tableau():
    rampe = rampe_en_x()
    court = profil(rampe, (0.0, 0.0, 0.0), (5.0, 0.0, 0.0), pas_mm=1.0, nom="court")
    long = profil(rampe, (0.0, 0.0, 0.0), (10.0, 0.0, 0.0), pas_mm=1.0, nom="long")
    tableau = profils_vers_tableau([court, long])
    assert list(tableau.columns) == [
        "court_distance",
        "court_valeur",
        "long_distance",
        "long_valeur",
    ]
    assert len(tableau) == 11
    assert tableau["court_valeur"].isna().sum() == 5
    assert tableau.attrs["unites"]["long_distance"] == "mm"


# --- Coupes et masques --------------------------------------------------------------------

ORIENTATIONS = {
    "standard": None,
    # Coupes rangées de la tête vers les pieds, y inversé : les coupes se lisent retournées.
    "retournee": [[1, 0, 0], [0, -1, 0], [0, 0, -1]],
}


@pytest.mark.parametrize("orientation", list(ORIENTATIONS))
@pytest.mark.parametrize("plan", PLANS)
def test_un_masque_de_coupe_retrouve_les_pixels_de_la_coupe(plan, orientation):
    aleatoire = np.random.default_rng(1).normal(size=(6, 7, 8))
    vol = volume(
        forme=(6, 7, 8), valeurs=aleatoire, directions=ORIENTATIONS[orientation]
    )
    indice = nombre_de_coupes(vol, plan) // 2
    image = coupe(vol, plan, indice)
    choix = np.zeros(image.shape, dtype=bool)
    choix[1, 2] = choix[-1, 0] = True
    masque = masque_de_coupe(vol, plan, indice, choix)
    assert masque.sum() == 2
    assert np.array_equal(coupe_de_masque(vol, plan, indice, masque), choix)
    assert sorted(vol.donnees[0][masque]) == pytest.approx(sorted(image[choix]))


@pytest.mark.parametrize("plan", PLANS)
def test_un_point_et_son_pixel_se_correspondent(plan):
    vol = volume(directions=ORIENTATIONS["retournee"], origine=(5.0, -3.0, 40.0))
    point = point_du_pixel(vol, plan, 4, 6.0, 9.0)
    indice, ligne, colonne = pixel_du_point(vol, plan, point)
    assert (indice, ligne, colonne) == pytest.approx((4.0, 6.0, 9.0))


# --- ROI ----------------------------------------------------------------------------------


def coins_axiaux(vol, indice, haut_gauche, bas_droite):
    return np.array(
        [
            point_du_pixel(vol, "axial", indice, *haut_gauche),
            point_du_pixel(vol, "axial", indice, *bas_droite),
        ]
    )


def test_un_rectangle_compte_ses_pixels_et_lit_moyenne_et_ecart_type():
    rampe = rampe_en_x()
    roi = ROI(
        "carre", "rectangle", "axial", 3, coins_axiaux(rampe, 3, (5, 10), (9, 14))
    )
    resultat = statistiques(roi, rampe)
    assert resultat.nombre_voxels == 25
    assert resultat.volume_mm3 == pytest.approx(25 * 1.0 * 1.0 * 2.0)
    assert resultat.surface_mm2 == pytest.approx(25.0)
    valeurs = np.repeat(np.arange(10.0, 15.0), 5)
    assert resultat.moyenne == pytest.approx(valeurs.mean())
    assert resultat.ecart_type == pytest.approx(valeurs.std(ddof=1))
    assert (resultat.minimum, resultat.maximum) == (10.0, 14.0)
    assert resultat.unite == "HU"


def test_une_ellipse_a_l_aire_attendue():
    vol = volume(forme=(1, 200, 200))
    roi = ROI("e", "ellipse", "axial", 0, coins_axiaux(vol, 0, (20, 40), (180, 120)))
    surface = statistiques(roi, vol).surface_mm2
    assert surface == pytest.approx(math.pi * 80 * 40, rel=0.02)


def test_un_polygone_a_l_aire_d_un_triangle():
    vol = volume(forme=(1, 120, 120))
    sommets = np.array(
        [point_du_pixel(vol, "axial", 0, *p) for p in ((10, 10), (10, 110), (110, 10))]
    )
    surface = statistiques(ROI("t", "polygone", "axial", 0, sommets), vol).surface_mm2
    assert surface == pytest.approx(100 * 100 / 2, rel=0.03)


def test_une_roi_2d_d_un_autre_plan_ne_se_dessine_pas_ailleurs():
    vol = volume()
    roi = ROI("r", "rectangle", "axial", 3, coins_axiaux(vol, 3, (1, 1), (4, 4)))
    assert len(roi.contours_sur_coupe(vol, "axial", 3)) == 1
    assert roi.contours_sur_coupe(vol, "axial", 4) == []
    assert roi.contours_sur_coupe(vol, "coronal", 3) == []


def test_une_sphere_a_le_volume_attendu_et_se_voit_dans_les_trois_plans():
    vol = volume(forme=(60, 60, 60), pas=(1.0, 1.0, 1.0))
    roi = ROI("s", "sphere", centre_mm=np.array([30.0, 30.0, 30.0]), rayon_mm=15.0)
    resultat = statistiques(roi, vol)
    assert resultat.volume_ml == pytest.approx(4 / 3 * math.pi * 15**3 / 1000, rel=0.02)
    assert resultat.surface_mm2 is None
    for plan in PLANS:
        indice = round(pixel_du_point(vol, plan, roi.centre_mm)[0])
        (cercle,) = roi.contours_sur_coupe(vol, plan, indice)
        rayons = np.linalg.norm(cercle - cercle.mean(axis=0), axis=1)
        assert rayons == pytest.approx(15.0, rel=0.02)
    assert roi.contours_sur_coupe(vol, "axial", 50) == []


def deux_taches():
    valeurs = np.zeros((20, 20, 20))
    valeurs[3:6, 3:6, 3:6] = 100.0
    valeurs[12:16, 12:16, 12:16] = 50.0
    return volume(
        forme=(20, 20, 20),
        pas=(1.0, 1.0, 1.0),
        valeurs=valeurs,
        modalite="NM",
        unite="coups",
    )


def test_un_seuil_3d_avec_graine_ne_garde_que_sa_tache():
    taches = deux_taches()
    toutes = ROI("t", "seuil", seuil_bas=40.0)
    assert statistiques(toutes, taches).nombre_voxels == 27 + 64
    une = ROI("t", "seuil", seuil_bas=40.0, graine_mm=np.array([13.0, 13.0, 13.0]))
    resultat = statistiques(une, taches)
    assert resultat.nombre_voxels == 64
    assert resultat.moyenne == 50.0


def test_un_seuil_en_pourcentage_du_max_dans_une_sphere():
    taches = deux_taches()
    sphere = ROI("s", "sphere", centre_mm=np.array([13.5, 13.5, 13.5]), rayon_mm=5.0)
    roi = ROI("p40", "seuil", pourcentage_du_max=40.0, dans=sphere)
    resultat = statistiques(roi, taches)
    # 40 % du maximum local (50) : la tache voisine, plus chaude, n'est pas dans la sphère.
    assert resultat.nombre_voxels == 64
    assert resultat.maximum == 50.0


def test_un_seuil_2d_reste_sur_sa_coupe():
    taches = deux_taches()
    roi = ROI("c", "seuil", "axial", 4, seuil_bas=40.0)
    assert statistiques(roi, taches).nombre_voxels == 9


def test_une_roi_se_relit_a_l_identique():
    taches = deux_taches()
    sphere = ROI("s", "sphere", centre_mm=np.array([13.5, 13.5, 13.5]), rayon_mm=5.0)
    roi = ROI("p40", "seuil", pourcentage_du_max=40.0, dans=sphere, couleur=(1, 2, 3))
    relue = ROI.depuis_dict(roi.vers_dict())
    assert relue.couleur == (1, 2, 3)
    assert np.array_equal(relue.masque(taches), roi.masque(taches))
    rectangle = ROI(
        "r", "rectangle", "axial", 2, coins_axiaux(taches, 2, (1, 1), (8, 5))
    )
    assert np.array_equal(
        ROI.depuis_dict(rectangle.vers_dict()).masque(taches), rectangle.masque(taches)
    )


# --- Superposition ------------------------------------------------------------------------


def test_une_dose_se_lit_dans_une_roi_dessinee_sur_le_scanner():
    scanner = volume(forme=(20, 30, 40))
    # Une dose plus grossière, décalée, qui vaut aussi x : l'interpolation est exacte.
    dose = rampe_en_x(
        forme=(8, 10, 12),
        pas=(4.0, 4.0, 5.0),
        origine=(-2.0, -3.0, -1.0),
        modalite="RTDOSE",
        unite="Gy",
    )
    roi = ROI("r", "rectangle", "axial", 3, coins_axiaux(scanner, 3, (5, 10), (9, 14)))
    resultat = statistiques(roi, scanner, source=dose)
    assert resultat.moyenne == pytest.approx(12.0)
    assert resultat.unite == "Gy"
    assert resultat.source == "RTDOSE"


def test_hors_de_la_dose_les_voxels_ne_comptent_pas():
    scanner = volume(forme=(4, 4, 40))
    dose = rampe_en_x(forme=(4, 4, 10), modalite="RTDOSE", unite="Gy")
    roi = ROI("r", "seuil", seuil_bas=-1.0)
    valeurs = valeurs_dans(dose, scanner, roi.masque(scanner))
    assert np.isnan(valeurs).sum() == 4 * 4 * 30
    assert statistiques(roi, scanner, source=dose).nombre_voxels == 4 * 4 * 40


def test_deux_reperes_differents_ne_se_superposent_que_si_l_on_force():
    scanner = volume()
    tep = volume(
        cadre="9.9.9",
        modalite="PT",
        unite="Bq/mL",
        valeurs=np.full((20, 30, 40), 1000.0),
    )
    with pytest.raises(ValueError, match="même repère"):
        Superposition.automatique(scanner, tep)
    forcee = Superposition.automatique(scanner, tep, forcer=True)
    assert forcee.forcee
    assert forcee.palette == "chaud"
    assert forcee.bas == pytest.approx(100.0)
    assert not Superposition.automatique(scanner, volume(modalite="RTDOSE")).forcee


def test_la_superposition_est_transparente_sous_le_seuil_et_hors_grille():
    valeurs = np.array([[np.nan, 0.0, 5.0, 10.0]])
    couleurs = couleurs_superposees(valeurs, "dose", 1.0, 10.0, 0.5)
    assert list(couleurs[0, :, 3]) == [0, 0, 128, 128]
    gris = np.full((1, 4), 100, dtype=np.uint8)
    rgb = composer(gris, couleurs)
    assert list(rgb[0, 1]) == [100, 100, 100]
    assert list(rgb[0, 3]) != [100, 100, 100]


# --- Capture SVG --------------------------------------------------------------------------


def test_une_capture_svg_garde_ses_elements_modifiables(tmp_path):
    scanner = rampe_en_x()
    tep = volume(
        cadre="9.9.9",
        modalite="PT",
        unite="Bq/mL",
        valeurs=np.full((20, 30, 40), 1000.0),
    )
    roi = ROI(
        "tumeur <1>",
        "rectangle",
        "axial",
        3,
        coins_axiaux(scanner, 3, (5, 10), (9, 14)),
    )
    un = profil(scanner, (0.0, 10.0, 6.0), (30.0, 10.0, 6.0), nom="p1")
    fleche = AnnotationImage(
        "fleche", "axial", 3, coins_axiaux(scanner, 3, (2, 2), (6, 6)), "lésion & co"
    )
    ailleurs = AnnotationImage(
        "texte", "axial", 4, coins_axiaux(scanner, 4, (2, 2), (2, 2)), "autre coupe"
    )
    vue = capturer_coupe(
        scanner,
        "axial",
        3,
        (0.0, 40.0),
        superposition=Superposition.automatique(scanner, tep, forcer=True),
        rois=[roi],
        profils=[un],
        annotations=[fleche, ailleurs],
    )
    chemin = ecrire_svg(vue, tmp_path / "capture.svg")
    arbre = ET.parse(chemin)
    espace = {"svg": "http://www.w3.org/2000/svg"}
    groupes = {g.get("id"): g for g in arbre.getroot().iterfind("svg:g", espace)}
    assert set(groupes) == {"image", "roi", "profils", "annotations", "legende"}
    image = groupes["image"].find("svg:image", espace)
    assert image.get("{http://www.w3.org/1999/xlink}href").startswith(
        "data:image/png;base64,"
    )
    assert groupes["roi"].find("svg:polygon", espace) is not None
    textes = [t.text for t in arbre.getroot().iter("{http://www.w3.org/2000/svg}text")]
    assert "tumeur <1>" in textes
    assert "lésion & co" in textes
    assert "autre coupe" not in textes
    assert AVERTISSEMENT_FORCE in textes
    assert groupes["annotations"].find("svg:polyline", espace) is not None
    pointe = groupes["annotations"].find("svg:polygon", espace)
    assert pointe.get("class") == "pointe"
    # L'image garde les proportions du patient : 40 mm de large pour 30 mm de haut.
    assert float(image.get("width")) / float(image.get("height")) == pytest.approx(
        40 / 30
    )


def test_une_capture_coronale_respecte_l_epaisseur_des_coupes(tmp_path):
    scanner = volume()  # 2 mm entre coupes : 20 coupes font 40 mm de haut.
    vue = capturer_coupe(scanner, "coronal", 10, (0.0, 1.0))
    image = (
        ET.parse(ecrire_svg(vue, tmp_path / "c.svg"))
        .getroot()
        .find(".//{http://www.w3.org/2000/svg}image")
    )
    assert float(image.get("width")) / float(image.get("height")) == pytest.approx(
        40 / 40
    )


def test_les_quatre_vues_tiennent_dans_un_seul_svg(tmp_path):
    scanner = volume()
    roi = ROI(
        "insert", "rectangle", "axial", 3, coins_axiaux(scanner, 3, (5, 10), (9, 14))
    )
    coupes = [
        capturer_coupe(scanner, plan, 3, (0.0, 1.0), rois=[roi])
        for plan in ("axial", "sagittal", "coronal")
    ]
    rendu = np.linspace(0.0, 1.0, 64 * 64).reshape(64, 64)
    contour = np.array([[10.0, 10.0], [10.0, 50.0], [50.0, 50.0]])
    vue_3d = capturer_rendu_3d(rendu, contours=[((255, 0, 0), contour)])
    chemin = ecrire_svg_vues([*coupes, vue_3d], tmp_path / "vues.svg")
    racine = ET.parse(chemin).getroot()
    espace = {"svg": "http://www.w3.org/2000/svg"}
    groupes = racine.findall("svg:g", espace)
    assert [g.get("id") for g in groupes] == ["vue1", "vue2", "vue3", "vue4"]
    # Deux colonnes : la 2e vue à droite de la 1re, la 3e en dessous.
    assert groupes[0].get("transform") == "translate(0.0,0.0)"
    assert groupes[1].get("transform").startswith("translate(508.0,0.0")
    assert groupes[2].get("transform").startswith("translate(0.0,")
    assert groupes[2].get("transform") != "translate(0.0,0.0)"
    assert len(racine.findall(".//svg:image", espace)) == 4
    # Les calques restent distincts d'une vue à l'autre.
    identifiants = [g.get("id") for g in racine.iter("{http://www.w3.org/2000/svg}g")]
    assert len(identifiants) == len(set(identifiants))
    assert "vue1_roi" in identifiants
    assert "vue4_structures" in identifiants
    textes = [t.text for t in racine.iter("{http://www.w3.org/2000/svg}text")]
    assert "insert" in textes
    assert "Vue 3D" in textes
    assert float(racine.get("width")) == pytest.approx(1008.0)


def test_une_capture_sans_vue_est_refusee(tmp_path):
    with pytest.raises(ValueError):
        ecrire_svg_vues([], tmp_path / "vide.svg")


def test_des_profils_de_meme_pas_partagent_leurs_distances():
    rampe = rampe_en_x()
    court = profil(rampe, (0.0, 0.0, 0.0), (5.2, 0.0, 0.0), pas_mm=1.0, nom="court")
    long = profil(rampe, (0.0, 1.0, 0.0), (0.0, 11.0, 0.0), pas_mm=1.0, nom="long")
    assert list(court.distance_mm) == [0.0, 1.0, 2.0, 3.0, 4.0, 5.0]
    tableau = profils_sur_distance_commune([court, long])
    assert list(tableau.columns) == ["distance", "court", "long"]
    assert list(tableau["distance"]) == [float(i) for i in range(11)]
    assert tableau["court"].isna().sum() == 5
    assert tableau.attrs["unites"] == {"distance": "mm", "court": "HU", "long": "HU"}
    fin = profil(rampe, (0.0, 0.0, 0.0), (5.0, 0.0, 0.0), pas_mm=0.5, nom="fin")
    with pytest.raises(ValueError, match="même pas"):
        profils_sur_distance_commune([court, fin])


def test_un_profil_sans_longueur_est_refuse():
    with pytest.raises(ValueError, match="confondus"):
        profil(rampe_en_x(), (1.0, 1.0, 1.0), (1.0, 1.0, 1.0))
