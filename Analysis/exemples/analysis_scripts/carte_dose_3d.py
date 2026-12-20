"""Carte de dose — homogénéité d'un champ mesuré sur film.

Méthode : la dose relevée sur une grille est normalisée à sa valeur au centre.
L'homogénéité est l'écart entre dose maximale et minimale dans la zone centrale (80 % du
champ), rapporté à la dose au centre. Une interpolation donne une carte continue, et un
volume fictif montre la dose en profondeur.

Ce script d'exemple montre : un tableau de points (x, y, dose), un graphe 3D en surface,
une image 2D interpolée avec isodoses superposées, un volume 3D et des contours matplotlib.
"""

from typing import Annotated, Literal

import numpy as np
import pandas as pd
from matplotlib.figure import Figure
from scipy.interpolate import griddata

from medphysanalysis.script import (
    Cahier,
    Grandeur,
    Graphe,
    Image,
    Parametre,
    Resultats,
    Serie,
    Tableau,
)

TITRE = "Carte de dose — homogénéité du champ"
VERSION = "1.0.0"
AUTEUR = "G. Démo"
# Rangement dans la liste des scripts (dossiers séparés par /).
CATEGORIE = "Radiothérapie/Accélérateur"


def analyser(
    carte: Annotated[
        Tableau,
        Cahier(
            "carte",
            colonnes={"x": "mm", "y": "mm", "dose": "Gy"},
            libelle="Carte de dose",
        ),
    ],
    zone_centrale_pct: Annotated[
        float, Parametre("Zone centrale", min=50, max=100, pas=5, unite="%")
    ] = 80.0,
    interpolation: Annotated[
        Literal["linear", "cubic", "nearest"], Parametre("Interpolation de la carte")
    ] = "cubic",
    pas_mm: Annotated[
        float, Parametre("Pas de la carte", min=0.5, max=10, unite="mm")
    ] = 2.0,
    attenuation_par_cm: Annotated[
        float,
        Parametre(
            "Atténuation du volume fictif", min=0, max=0.2, pas=0.01, unite="1/cm"
        ),
    ] = 0.05,
) -> Resultats:
    x = carte["x"].to_numpy(float)
    y = carte["y"].to_numpy(float)
    dose = carte["dose"].to_numpy(float)
    u_dose = carte["u_dose"].to_numpy(float)
    centre = int(np.argmin(np.hypot(x, y)))
    dose_centre, u_centre = dose[centre], u_dose[centre]

    demi_largeur = (x.max() - x.min()) / 2 * zone_centrale_pct / 100
    zone = (np.abs(x) <= demi_largeur) & (np.abs(y) <= demi_largeur)
    homogeneite = 100 * (dose[zone].max() - dose[zone].min()) / dose_centre
    u_homogeneite = (
        100
        * np.hypot(
            u_dose[zone][np.argmax(dose[zone])], u_dose[zone][np.argmin(dose[zone])]
        )
        / dose_centre
    )

    relative = pd.DataFrame(
        {
            "x": x,
            "y": y,
            "dose_relative": 100 * dose / dose_centre,
            "u_dose_relative": 100 * u_dose / dose_centre,
            "zone_centrale": np.where(zone, "oui", ""),
        }
    )
    relative.attrs["unites"] = {
        "x": "mm",
        "y": "mm",
        "dose_relative": "%",
        "u_dose_relative": "%",
    }

    surface = Graphe(
        x=Serie("x", x, "mm"),
        y=Serie("y", y, "mm"),
        z=Serie("dose", dose, "Gy", u_dose),
        surface=True,
        relier=False,
        barres=False,
        titre="Dose mesurée (surface)",
    )
    ligne = np.isclose(y, 0)
    ordre = np.argsort(x[ligne])
    profil = Graphe(
        x=Serie("x", x[ligne][ordre], "mm"),
        y=[
            Serie("dose (y = 0)", dose[ligne][ordre], "Gy", u_dose[ligne][ordre]),
            Serie(
                "dose (x = 0)",
                dose[np.isclose(x, 0)][np.argsort(y[np.isclose(x, 0)])],
                "Gy",
                u_dose[np.isclose(x, 0)][np.argsort(y[np.isclose(x, 0)])],
            ),
        ],
        titre="Profils dans les deux axes",
    )

    axe = np.arange(x.min(), x.max() + pas_mm / 2, pas_mm)
    gx, gy = np.meshgrid(axe, axe)
    carte_continue = griddata((x, y), dose, (gx, gy), method=interpolation)
    carte_continue = np.nan_to_num(carte_continue, nan=0.0)
    isodoses = np.zeros_like(carte_continue)
    for niveau, valeur in ((95, 3), (80, 2), (50, 1)):
        isodoses[(carte_continue >= niveau / 100 * dose_centre) & (isodoses == 0)] = (
            valeur
        )

    profondeurs = np.arange(0, 100, 5.0)
    volume = carte_continue[None, :, :] * np.exp(
        -attenuation_par_cm * profondeurs[:, None, None] / 10
    )

    contours = Figure(figsize=(5.5, 4.6), layout="constrained")
    axes = contours.add_subplot()
    remplissage = axes.contourf(
        gx, gy, 100 * carte_continue / dose_centre, levels=20, cmap="viridis"
    )
    lignes = axes.contour(
        gx, gy, 100 * carte_continue / dose_centre, levels=[50, 80, 95], colors="white"
    )
    axes.clabel(lignes, fmt="%d %%")
    contours.colorbar(remplissage, ax=axes, label="dose relative (%)")
    axes.set_aspect("equal")
    axes.set_xlabel("x (mm)")
    axes.set_ylabel("y (mm)")
    axes.set_title("Isodoses")

    return Resultats(
        grandeurs={
            "dose_centre": Grandeur(dose_centre, u_centre, "Gy", "Dose au centre"),
            "dose_max": Grandeur(
                float(dose.max()), float(u_dose[np.argmax(dose)]), "Gy", "Dose maximale"
            ),
            "homogeneite": Grandeur(
                homogeneite, u_homogeneite, "%", "Homogénéité dans la zone centrale"
            ),
        },
        tableaux={"dose_relative": relative},
        graphes={"surface": surface, "profils": profil},
        images={
            "carte": Image(
                carte_continue,
                (pas_mm, pas_mm),
                "Gy",
                "Carte interpolée",
                isodoses,
                "isodoses 50/80/95 %",
            ),
            "volume": Image(
                volume, (5.0, pas_mm, pas_mm), "Gy", "Volume fictif en profondeur"
            ),
        },
        figures={"isodoses": contours},
        controles=["La carte ne présente pas de point aberrant"],
    )
