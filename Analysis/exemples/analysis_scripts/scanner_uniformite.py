"""Scanner — uniformité et bruit sur fantôme d'eau.

Méthode : sur la coupe choisie, une ROI centrale et des ROI périphériques (4 ou 8) à
distance fixe du bord du fantôme. L'uniformité est l'écart maximal entre la moyenne d'une
ROI périphérique et celle du centre ; le bruit est l'écart type dans la ROI centrale.
Plusieurs coupes voisines peuvent être moyennées.

Ce script d'exemple montre : une série DICOM du cahier, une mesure facultative, le choix
d'une coupe dans le visualiseur, et des résultats en vue DICOM avec ROI, image 2D avec
superposition, volume 3D, graphes 2D et 3D, figure matplotlib libre.
"""

from typing import Annotated, Literal

import numpy as np
import pandas as pd
from matplotlib.figure import Figure
from scipy.ndimage import uniform_filter

from medphysanalysis.script import (
    Cahier,
    Coupe,
    Grandeur,
    Graphe,
    Image,
    Mesure,
    Parametre,
    Repere,
    Resultats,
    RoiDicom,
    Serie,
    SerieDICOM,
    VueDicom,
)

TITRE = "Scanner — uniformité et bruit (fantôme d'eau)"
VERSION = "1.0.0"
AUTEUR = "G. Démo"
# Rangement dans la liste des scripts (dossiers séparés par /).
CATEGORIE = "Radiologie/Scanner"


def _disque(
    forme: tuple[int, int], centre: tuple[float, float], rayon: float
) -> np.ndarray:
    lignes, colonnes = np.indices(forme)
    return np.hypot(colonnes - centre[0], lignes - centre[1]) <= rayon


def analyser(
    serie: Annotated[
        SerieDICOM, Cahier("serie_ct", modalite="CT", libelle="Série du fantôme")
    ],
    diametre_fantome: Annotated[
        Mesure | None,
        Cahier("diametre_fantome", unite="mm", libelle="Diamètre du fantôme"),
    ] = None,
    coupe: Annotated[Coupe, Parametre("Coupe analysée", sur="serie")] = Coupe(),
    diametre_roi_mm: Annotated[
        float, Parametre("Diamètre des ROI", min=5, max=60, pas=1, unite="mm")
    ] = 20.0,
    distance_bord_mm: Annotated[
        float, Parametre("Distance des ROI au bord", min=5, max=60, pas=1, unite="mm")
    ] = 20.0,
    rois_peripheriques: Annotated[
        Literal["4 ROI", "8 ROI"], Parametre("ROI périphériques")
    ] = "4 ROI",
    coupes_moyennees: Annotated[
        int,
        Parametre("Coupes moyennées", min=1, max=5, aide="Nombre impair conseillé."),
    ] = 1,
) -> Resultats:
    volume = serie.volume()
    donnees = volume.donnees[0]  # (z, y, x), en HU
    dz, dy, dx = volume.espacement[2], volume.espacement[1], volume.espacement[0]
    nb_coupes = donnees.shape[0]
    demi = coupes_moyennees // 2
    debut, fin = max(0, coupe.indice - demi), min(nb_coupes, coupe.indice + demi + 1)
    image = donnees[debut:fin].mean(axis=0)

    # Centre du fantôme : barycentre de ce qui n'est pas de l'air.
    dans = image > -500
    lignes, colonnes = np.nonzero(dans)
    centre = (float(colonnes.mean()), float(lignes.mean()))
    rayon_px = (
        diametre_fantome.valeur / 2 / dx
        if diametre_fantome is not None
        else float(np.sqrt(dans.sum() / np.pi))
    )
    rayon_roi = diametre_roi_mm / 2 / dx
    distance = rayon_px - distance_bord_mm / dx - rayon_roi
    angles = np.arange(0, 360, 90 if rois_peripheriques == "4 ROI" else 45)
    positions = {"centre": centre}
    for angle in angles:
        rad = np.radians(angle)
        positions[f"{angle}°"] = (
            centre[0] + distance * np.cos(rad),
            centre[1] - distance * np.sin(rad),
        )

    lignes_tableau = []
    rois = []
    masque_total = np.zeros(image.shape)
    for rang, (nom, (cx, cy)) in enumerate(positions.items(), start=1):
        masque = _disque(image.shape, (cx, cy), rayon_roi)
        masque_total[masque] = rang
        valeurs = image[masque]
        lignes_tableau.append(
            {
                "roi": nom,
                # Arrondi au µm : cos(270°) vaut -1,8e-16, pas 0.
                "x": round((cx - centre[0]) * dx, 3),
                "y": round((cy - centre[1]) * dy, 3),
                "moyenne": float(valeurs.mean()),
                "u_moyenne": float(valeurs.std(ddof=1) / np.sqrt(valeurs.size)),
                "ecart_type": float(valeurs.std(ddof=1)),
                "pixels": int(valeurs.size),
            }
        )
        rois.append(
            RoiDicom(
                nom,
                (cx - rayon_roi, cy - rayon_roi),
                (cx + rayon_roi, cy + rayon_roi),
                "ellipse",
                coupe.indice,
                "axial",
            )
        )
    tableau = pd.DataFrame(lignes_tableau)
    tableau["ecart_au_centre"] = tableau["moyenne"] - tableau["moyenne"].iloc[0]
    tableau.attrs["unites"] = {
        "x": "mm",
        "y": "mm",
        "moyenne": "HU",
        "u_moyenne": "HU",
        "ecart_type": "HU",
        "pixels": "1",
        "ecart_au_centre": "HU",
    }
    centrale = tableau.iloc[0]
    peripheriques = tableau.iloc[1:]
    rang_max = int(np.argmax(np.abs(peripheriques["ecart_au_centre"].to_numpy())))
    uniformite = float(peripheriques["ecart_au_centre"].to_numpy()[rang_max])
    u_uniformite = float(
        np.hypot(peripheriques["u_moyenne"].to_numpy()[rang_max], centrale["u_moyenne"])
    )
    bruit = float(centrale["ecart_type"])
    u_bruit = bruit / np.sqrt(2 * (centrale["pixels"] - 1))

    # Carte du bruit local (écart type glissant), et ROI posées dessus.
    taille = max(3, int(round(rayon_roi)))
    moyenne_locale = uniform_filter(image, taille)
    carte_bruit = np.sqrt(
        np.maximum(uniform_filter(image**2, taille) - moyenne_locale**2, 0)
    )
    carte_bruit[~dans] = 0

    # Profil horizontal par le centre.
    ligne_centre = int(round(centre[1]))
    x_mm = (np.arange(image.shape[1]) - centre[0]) * dx
    profil = Graphe(
        x=Serie("x", x_mm, "mm"),
        y=Serie("HU", image[ligne_centre], "HU"),
        reperes=[Repere("eau (0 HU)", 0.0)],
        barres=False,
        titre=f"Profil horizontal, coupe {coupe.indice}",
    )
    # Moyenne et bruit au centre, coupe par coupe.
    masque_centre = _disque(image.shape, centre, rayon_roi)
    z_mm = np.arange(nb_coupes) * dz
    moyennes_z = np.array([donnees[z][masque_centre].mean() for z in range(nb_coupes)])
    bruits_z = np.array(
        [donnees[z][masque_centre].std(ddof=1) for z in range(nb_coupes)]
    )
    long_z = Graphe(
        x=Serie("z", z_mm, "mm"),
        y=[
            Serie(
                "moyenne au centre",
                moyennes_z,
                "HU",
                bruits_z / np.sqrt(masque_centre.sum()),
            ),
            Serie("bruit au centre", bruits_z, "HU"),
        ],
        reperes=[
            Repere(
                "coupe analysée",
                float(moyennes_z[coupe.indice]),
                float(z_mm[coupe.indice]),
            )
        ],
        titre="Le long de l'axe z",
    )
    # Surface 3D de la moyenne locale sur une grille grossière, dans le fantôme.
    pas = max(1, image.shape[0] // 16)
    yy, xx = np.mgrid[0 : image.shape[0] : pas, 0 : image.shape[1] : pas]
    # Assez loin du bord pour que la fenêtre glissante ne voie pas l'air.
    loin_du_bord = _disque(image.shape, centre, rayon_px - taille)
    garde = loin_du_bord[yy, xx]
    surface = Graphe(
        x=Serie("x", ((xx - centre[0]) * dx)[garde], "mm"),
        y=Serie("y", ((yy - centre[1]) * dy)[garde], "mm"),
        z=Serie("moyenne locale", moyenne_locale[yy, xx][garde], "HU"),
        surface=True,
        relier=False,
        barres=False,
        titre="Moyenne locale (cupping)",
    )

    histogramme = Figure(figsize=(6, 3.6), layout="constrained")
    axes = histogramme.add_subplot()
    axes.hist(image[dans].ravel(), bins=60, color="#1f5fa8")
    axes.axvline(0, color="#d1495b", linestyle="--")
    axes.set_xlabel("HU")
    axes.set_ylabel("pixels")
    axes.set_title("Histogramme dans le fantôme")

    return Resultats(
        grandeurs={
            "hu_centre": Grandeur(
                float(centrale["moyenne"]),
                float(centrale["u_moyenne"]),
                "HU",
                "Moyenne au centre",
            ),
            "uniformite": Grandeur(
                uniformite, u_uniformite, "HU", "Uniformité (écart max au centre)"
            ),
            "bruit": Grandeur(bruit, u_bruit, "HU", "Bruit (écart type au centre)"),
            "diametre_mesure": Grandeur(
                2 * rayon_px * dx, dx, "mm", "Diamètre du fantôme utilisé"
            ),
        },
        tableaux={"rois": tableau},
        dicom={
            "coupe_rois": VueDicom(
                serie, coupe.indice, "axial", rois, "ROI sur la coupe analysée"
            )
        },
        images={
            "carte_bruit": Image(
                carte_bruit, (dy, dx), "HU", "Bruit local", masque_total, "ROI"
            ),
            "volume": Image(
                donnees,
                (dz, dy, dx),
                "HU",
                "Volume du fantôme",
                (donnees > -500).astype(float),
                "fantôme",
            ),
        },
        graphes={"profil": profil, "axe_z": long_z, "surface": surface},
        figures={"histogramme": histogramme},
        controles=[
            "Les ROI sont bien placées dans le fantôme",
            "Aucun artefact visible sur la coupe analysée",
        ],
        avertissements=[]
        if diametre_fantome is not None
        else ["Diamètre du fantôme estimé depuis l'image."],
    )
