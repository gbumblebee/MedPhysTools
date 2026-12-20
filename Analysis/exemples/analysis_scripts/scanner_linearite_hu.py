"""Scanner — linéarité des nombres CT et courbe HU → densité électronique.

Méthode : sur la coupe choisie, une ROI circulaire au centre de chaque insert du module de
linéarité (matériau, position, nombre CT nominal et densité électronique lus dans le
tableau « inserts » de la page, recopié du certificat du fantôme). Le nombre CT moyen de chaque insert est
comparé à sa valeur nominale, puis la courbe HU = f(densité électronique) est ajustée,
droite unique ou bilinéaire (deux droites qui se rejoignent à l'eau), comme pour la courbe
d'étalonnage d'un système de planification.

Ce script d'exemple montre : une série DICOM et un tableau de la même page, un module perso
(`outils/materiaux.py`), le choix de coupe, des ROI
calculées par le script et montrées dans le visualiseur DICOM, deux méthodes d'ajustement
au choix avec leur incertitude (bande ± k·u), les résidus, l'exclusion d'inserts, et une
conformité insert par insert.

Les résidus montrent que la relation HU → densité électronique n'est pas tout à fait
linéaire, même par morceaux : c'est pourquoi les systèmes de planification utilisent une
table interpolée. Exclure l'air (premier insert) change nettement la branche basse.
"""

from typing import Annotated, Literal

import numpy as np
import pandas as pd
from matplotlib.figure import Figure
from outils.materiaux import (
    DIAMETRE_INSERT_MM,
    RAYON_INSERTS_MM,
    ajuster_droite,
    evaluer_droite,
)

from medphysanalysis.script import (
    Cahier,
    Coupe,
    Courbe,
    Exclusion,
    Grandeur,
    Graphe,
    Image,
    Parametre,
    Repere,
    Resultats,
    RoiDicom,
    Serie,
    SerieDICOM,
    Tableau,
    VueDicom,
)

TITRE = "Scanner — linéarité des nombres CT (HU → densité électronique)"
VERSION = "1.0.0"
AUTEUR = "G. Démo"
# Rangement dans la liste des scripts (dossiers séparés par /).
CATEGORIE = "Radiologie/Scanner"


def analyser(
    serie: Annotated[
        SerieDICOM,
        Cahier(
            "serie_linearite", modalite="CT", libelle="Série du module de linéarité"
        ),
    ],
    inserts: Annotated[
        Tableau,
        Cahier(
            "inserts",
            colonnes={
                "insert": "",
                "angle": "deg",
                "hu_nominal": "HU",
                "densite_electronique": "1",
            },
            libelle="Inserts du fantôme (certificat)",
        ),
    ],
    coupe: Annotated[Coupe, Parametre("Coupe analysée", sur="serie")] = Coupe(),
    diametre_roi_mm: Annotated[
        float,
        Parametre(
            "Diamètre des ROI",
            min=2,
            max=DIAMETRE_INSERT_MM,
            pas=1,
            unite="mm",
            aide="Plus petit que l'insert, pour éviter le volume partiel.",
        ),
    ] = 10.0,
    ajustement: Annotated[
        Literal["bilinéaire (coude à l'eau)", "droite unique"],
        Parametre("Ajustement HU → ρe"),
    ] = "bilinéaire (coude à l'eau)",
    tolerance_hu: Annotated[
        float, Parametre("Tolérance sur le nombre CT", min=1, max=100, unite="HU")
    ] = 20.0,
    exclus: Annotated[
        Exclusion,
        Parametre(
            "Inserts exclus de l'ajustement",
            sur="inserts",
            aide="Un insert abîmé ou mal positionné.",
        ),
    ] = Exclusion(),
) -> Resultats:
    volume = serie.volume()
    image = volume.donnees[0][coupe.indice]
    dy, dx = volume.espacement[1], volume.espacement[0]

    # Centre du fantôme : barycentre de ce qui n'est pas de l'air autour.
    lignes, colonnes = np.nonzero(image > -500)
    cx, cy = float(colonnes.mean()), float(lignes.mean())
    indices_l, indices_c = np.indices(image.shape)
    rayon_px = diametre_roi_mm / 2 / dx

    mesures, rois = [], []
    for _, insert in inserts.iterrows():
        rad = np.radians(insert["angle"])
        px = cx + RAYON_INSERTS_MM / dx * np.cos(rad)
        py = cy - RAYON_INSERTS_MM / dy * np.sin(rad)
        masque = np.hypot(indices_c - px, indices_l - py) <= rayon_px
        valeurs = image[masque]
        mesures.append(
            {
                "insert": insert["insert"],
                "densite_electronique": insert["densite_electronique"],
                "hu_nominal": insert["hu_nominal"],
                "hu_mesure": float(valeurs.mean()),
                "u_hu_mesure": float(valeurs.std(ddof=1) / np.sqrt(valeurs.size)),
                "bruit": float(valeurs.std(ddof=1)),
                "pixels": int(valeurs.size),
            }
        )
        rois.append(
            RoiDicom(
                insert["insert"],
                (px - rayon_px, py - rayon_px),
                (px + rayon_px, py + rayon_px),
                "ellipse",
                coupe.indice,
            )
        )
    tableau = pd.DataFrame(mesures)
    tableau["ecart"] = tableau["hu_mesure"] - tableau["hu_nominal"]
    tableau["u_ecart"] = tableau["u_hu_mesure"]
    tableau["conforme"] = np.where(
        np.abs(tableau["ecart"]) <= tolerance_hu, "oui", "NON"
    )

    # L'exclusion porte sur les lignes du tableau des inserts : une ligne par insert.
    garde = ~exclus.masque
    tableau["exclu"] = np.where(garde, "", "oui")
    rho = tableau["densite_electronique"].to_numpy(float)
    hu = tableau["hu_mesure"].to_numpy(float)
    # Incertitude de chaque point : celle de la moyenne, plus 2 HU de reproductibilité.
    u_hu = np.hypot(tableau["u_hu_mesure"].to_numpy(float), 2.0)

    rho_fin = np.linspace(0, rho.max() * 1.05, 300)
    if ajustement == "droite unique":
        coefficients, covariance = ajuster_droite(rho[garde], hu[garde], u_hu[garde])

        def modele(r: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
            return evaluer_droite(coefficients, covariance, r)

        pentes = {"pente": (coefficients[1], np.sqrt(covariance[1, 1]))}
    else:
        bas, haut = garde & (rho <= 1.0), garde & (rho >= 1.0)
        c_bas, v_bas = ajuster_droite(rho[bas], hu[bas], u_hu[bas])
        c_haut, v_haut = ajuster_droite(rho[haut], hu[haut], u_hu[haut])

        def modele(r: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
            r = np.atleast_1d(r)
            y_b, u_b = evaluer_droite(c_bas, v_bas, r)
            y_h, u_h = evaluer_droite(c_haut, v_haut, r)
            return np.where(r <= 1.0, y_b, y_h), np.where(r <= 1.0, u_b, u_h)

        pentes = {
            "pente_basse": (c_bas[1], np.sqrt(v_bas[1, 1])),
            "pente_haute": (c_haut[1], np.sqrt(v_haut[1, 1])),
        }
    hu_fin, u_fin = modele(rho_fin)
    hu_ajuste, _ = modele(rho)
    residus = hu - hu_ajuste
    hu_eau, u_eau = modele(np.array([1.0]))

    rho_mesure = Serie("densité électronique relative", rho, "1")
    courbe = Graphe(
        x=rho_mesure,
        y=Serie("nombre CT mesuré", hu, "HU", 2 * u_hu),
        courbes=[Courbe(ajustement, rho_fin, hu_fin, u_fin)],
        reperes=[Repere("eau", float(hu_eau[0]), 1.0)],
        relier=False,
        titre="Courbe HU → densité électronique",
        exclus=exclus,
        exclusion="exclus",
    )
    graphe_residus = Graphe(
        x=rho_mesure,
        y=Serie("résidu de l'ajustement", residus, "HU", u_hu),
        reperes=[Repere("0", 0.0)],
        relier=False,
        titre="Résidus",
        exclus=exclus,
        exclusion="exclus",
    )
    graphe_ecarts = Graphe(
        x=Serie("nombre CT nominal", tableau["hu_nominal"].to_numpy(float), "HU"),
        y=Serie(
            "écart mesuré − nominal",
            tableau["ecart"].to_numpy(float),
            "HU",
            tableau["u_ecart"].to_numpy(float),
        ),
        reperes=[
            Repere(f"+{tolerance_hu:g} HU", tolerance_hu),
            Repere(f"−{tolerance_hu:g} HU", -tolerance_hu),
        ],
        relier=False,
        titre="Écart au nombre CT nominal",
        exclus=exclus,
        exclusion="exclus",
    )

    # Figure libre : un diagramme en barres annoté, insert par insert.
    figure = Figure(figsize=(7, 3.6), layout="constrained")
    axes = figure.add_subplot()
    couleurs = ["#2e933c" if c == "oui" else "#d1495b" for c in tableau["conforme"]]
    axes.bar(
        tableau["insert"],
        tableau["ecart"],
        yerr=2 * tableau["u_ecart"],
        color=couleurs,
        capsize=3,
    )
    axes.axhspan(-tolerance_hu, tolerance_hu, color="#2e933c", alpha=0.1)
    axes.set_ylabel("écart au nominal (HU)")
    axes.set_title("Conformité insert par insert")
    axes.tick_params(axis="x", rotation=30)

    # Carte des écarts : chaque ROI colorée par son écart au nominal.
    carte = np.zeros_like(image)
    for (_, ligne), roi in zip(tableau.iterrows(), rois, strict=True):
        px, py = (roi.coin1[0] + roi.coin2[0]) / 2, (roi.coin1[1] + roi.coin2[1]) / 2
        carte[np.hypot(indices_c - px, indices_l - py) <= rayon_px] = abs(
            ligne["ecart"]
        )

    tableau.attrs["unites"] = {
        "densite_electronique": "1",
        "hu_nominal": "HU",
        "hu_mesure": "HU",
        "u_hu_mesure": "HU",
        "bruit": "HU",
        "ecart": "HU",
        "u_ecart": "HU",
    }
    # Deux tableaux : l'essentiel pour la conformité, et le détail des ROI.
    conformite = tableau[
        [
            "insert",
            "densite_electronique",
            "hu_nominal",
            "hu_mesure",
            "u_hu_mesure",
            "ecart",
            "u_ecart",
            "conforme",
            "exclu",
        ]
    ].rename(columns={"densite_electronique": "rho_e"})
    conformite.attrs["unites"] = {
        "rho_e": "1",
        "hu_nominal": "HU",
        "hu_mesure": "HU",
        "u_hu_mesure": "HU",
        "ecart": "HU",
        "u_ecart": "HU",
    }
    details = tableau[["insert", "bruit", "pixels"]].copy()
    details.attrs["unites"] = {"bruit": "HU"}
    non_conformes = tableau.loc[tableau["conforme"] == "NON", "insert"].tolist()
    ecart_max = float(np.abs(tableau["ecart"]).max())
    grandeurs = {
        "ecart_max": Grandeur(
            ecart_max,
            float(tableau.loc[np.abs(tableau["ecart"]).idxmax(), "u_ecart"]),
            "HU",
            "Écart maximal au nominal",
        ),
        "hu_eau": Grandeur(
            float(hu_eau[0]), float(u_eau[0]), "HU", "Nombre CT de l'eau (ajusté)"
        ),
        "residu_max": Grandeur(
            float(np.abs(residus[garde]).max()),
            0.0,
            "HU",
            "Résidu maximal de l'ajustement",
        ),
        "inserts_ajustes": Grandeur(int(garde.sum()), 0.0, "1", "Inserts ajustés"),
    }
    for cle, (valeur, u) in pentes.items():
        grandeurs[cle] = Grandeur(
            float(valeur),
            float(u),
            "HU",
            f"Pente HU par unité de ρe ({cle.replace('_', ' ')})",
        )

    return Resultats(
        grandeurs=grandeurs,
        tableaux={"inserts": conformite, "rois": details},
        graphes={
            "courbe_hu": courbe,
            "residus": graphe_residus,
            "ecarts": graphe_ecarts,
        },
        figures={"conformite": figure},
        dicom={
            "inserts_rois": VueDicom(
                serie, coupe.indice, "axial", rois, "ROI sur les inserts"
            )
        },
        images={
            "carte_ecarts": Image(
                image, (dy, dx), "HU", "Écart de chaque insert", carte, "|écart| (HU)"
            )
        },
        textes={
            "methode": ajustement,
            "conclusion": (
                "Tous les inserts sont dans la tolérance."
                if not non_conformes
                else f"Hors tolérance : {', '.join(non_conformes)}."
            ),
        },
        controles=[
            "Chaque ROI est bien au centre de son insert",
            "La coupe analysée passe par le module de linéarité",
        ],
        avertissements=[f"Insert hors tolérance : {nom}" for nom in non_conformes],
    )
