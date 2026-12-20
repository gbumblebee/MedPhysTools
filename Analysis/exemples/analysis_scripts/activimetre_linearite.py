"""Activimètre — linéarité par décroissance du Tc-99m.

Méthode : ajustement exponentiel des activités relevées pendant la décroissance d'une
source de Tc-99m. La période ajustée est comparée à la période de référence (DDEP), et
l'écart relatif de chaque point à la décroissance théorique, recalée sur le premier point,
donne la linéarité de la réponse de l'activimètre.

Ce script d'exemple montre : des entrées du cahier (tableau, mesures, identifiant, mesure
facultative), des paramètres (liste de choix, nombre borné, case à cocher, exclusion de
points), un module perso (`outils/decroissance.py`) et des résultats de toutes natures
(grandeurs, tableau, graphes 2D, figure matplotlib libre, contrôles à cocher).
"""

from typing import Annotated, Literal

import numpy as np
import pandas as pd
from matplotlib.figure import Figure
from outils.decroissance import ajuster_exponentielle

from medphysanalysis.script import (
    Cahier,
    Courbe,
    Exclusion,
    Grandeur,
    Graphe,
    Mesure,
    Parametre,
    Repere,
    Resultats,
    Serie,
    Tableau,
)

TITRE = "Activimètre — linéarité (décroissance Tc-99m)"
VERSION = "1.0.0"
AUTEUR = "G. Démo"
# Rangement dans la liste des scripts (dossiers séparés par /).
CATEGORIE = "Médecine nucléaire/Activimètre"


def analyser(
    # --- Entrées lues dans le cahier, par leur nom normalisé ---
    decroissance: Annotated[
        Tableau,
        Cahier(
            "decroissance",
            colonnes={"heure": "h", "activite": "MBq"},
            libelle="Relevés de décroissance",
        ),
    ],
    periode_ref: Annotated[
        Mesure, Cahier("T12_Tc99m", unite="h", libelle="Période de référence")
    ],
    lot: Annotated[str, Cahier("lot", libelle="Lot de la source")],
    fond: Annotated[
        Mesure | None, Cahier("bruit_de_fond", unite="MBq", libelle="Bruit de fond")
    ] = None,
    # --- Paramètres du post-traitement ---
    methode: Annotated[
        Literal["pondérée", "moindres carrés"],
        Parametre(
            "Méthode d'ajustement", aide="Pondérée : par l'incertitude de chaque point."
        ),
    ] = "pondérée",
    tolerance_pct: Annotated[
        float,
        Parametre("Tolérance de linéarité", min=0.5, max=20, pas=0.5, unite="%"),
    ] = 5.0,
    soustraire_fond: Annotated[bool, Parametre("Soustraire le bruit de fond")] = True,
    exclus: Annotated[
        Exclusion, Parametre("Points exclus de l'ajustement", sur="decroissance")
    ] = Exclusion(),
) -> Resultats:
    gardes = exclus.garder(decroissance)
    t = gardes["heure"].to_numpy(float)
    a = gardes["activite"].to_numpy(float)
    u_a = gardes["u_activite"].to_numpy(float)
    avertissements = []
    if fond is not None and soustraire_fond:
        a = a - fond.valeur
    elif fond is None and soustraire_fond:
        avertissements.append(
            "Pas de bruit de fond dans la page : rien n'a été soustrait."
        )

    ajustement = ajuster_exponentielle(t, a, u_a if methode == "pondérée" else None)
    ecart_periode = 100 * (ajustement.periode / periode_ref.valeur - 1)

    # Écart de chaque point (exclus compris, pour les montrer) à la décroissance théorique.
    tous_t = decroissance["heure"].to_numpy(float)
    tous_a = decroissance["activite"].to_numpy(float)
    theorique = a[0] * 2 ** (-(tous_t - t[0]) / periode_ref.valeur)
    ecarts = 100 * (tous_a / theorique - 1)
    u_ecarts = 100 * decroissance["u_activite"].to_numpy(float) / theorique
    gardes_masque = ~exclus.masque
    ecart_max = float(np.max(np.abs(ecarts[gardes_masque])))
    rang_max = int(
        np.flatnonzero(gardes_masque)[np.argmax(np.abs(ecarts[gardes_masque]))]
    )

    residus = pd.DataFrame(
        {
            "heure": tous_t,
            "activite": tous_a,
            "theorique": theorique,
            "ecart": ecarts,
            "u_ecart": u_ecarts,
            "exclu": ["oui" if e else "" for e in exclus.masque],
        }
    )
    residus.attrs["unites"] = {
        "heure": "h",
        "activite": "MBq",
        "theorique": "MBq",
        "ecart": "%",
        "u_ecart": "%",
    }

    t_fin = np.linspace(0, tous_t.max(), 200)
    valeurs_fin, u_fin = ajustement.evaluer(t_fin)
    graphe_decroissance = Graphe(
        x=Serie("heure", tous_t, "h"),
        y=Serie("activite", tous_a, "MBq", decroissance["u_activite"].to_numpy(float)),
        courbes=[Courbe(f"exponentiel ({methode})", t_fin, valeurs_fin, u_fin)],
        echelle_y="log",
        relier=False,
        titre="Décroissance et ajustement exponentiel",
        # Les points exclus restent tracés, marqués « exclu » ; un clic exclut ou réintègre.
        exclus=exclus,
        exclusion="exclus",
    )
    graphe_ecarts = Graphe(
        x=Serie("heure", tous_t, "h"),
        y=Serie("écart à la théorie", ecarts, "%", u_ecarts),
        reperes=[
            Repere(f"+{tolerance_pct:g} %", tolerance_pct),
            Repere(f"−{tolerance_pct:g} %", -tolerance_pct),
            Repere("écart max", float(ecarts[rang_max]), float(tous_t[rang_max])),
        ],
        relier=False,
        titre="Linéarité : écart de chaque point",
        exclus=exclus,
        exclusion="exclus",
    )

    # Une figure matplotlib libre, pour ce que le format Graphe ne fait pas.
    figure = Figure(figsize=(6, 3.6), layout="constrained")
    axes = figure.add_subplot()
    couleurs = ["#d1495b" if e else "#1f5fa8" for e in exclus.masque]
    axes.bar(np.arange(len(ecarts)) + 1, ecarts, color=couleurs)
    axes.axhspan(-tolerance_pct, tolerance_pct, color="#2e933c", alpha=0.12)
    axes.set_xlabel("point")
    axes.set_ylabel("écart (%)")
    axes.set_title("Écarts par point (rouge : exclu)")

    conforme = ecart_max <= tolerance_pct
    return Resultats(
        grandeurs={
            "periode": Grandeur(
                ajustement.periode, ajustement.u_periode, "h", "Période ajustée"
            ),
            "ecart_periode": Grandeur(
                ecart_periode,
                100 * ajustement.u_periode / periode_ref.valeur,
                "%",
                "Écart à la période de référence",
            ),
            "ecart_max": Grandeur(
                ecart_max, float(u_ecarts[rang_max]), "%", "Écart de linéarité maximal"
            ),
            "a0": Grandeur(
                ajustement.a0, ajustement.u_a0, "MBq", "Activité initiale ajustée"
            ),
            "points": Grandeur(len(t), 0.0, "1", "Points ajustés"),
        },
        tableaux={"residus": residus},
        graphes={"decroissance": graphe_decroissance, "ecarts": graphe_ecarts},
        figures={"barres_ecarts": figure},
        textes={
            "lot": lot,
            "conclusion": (
                f"Linéarité {'conforme' if conforme else 'NON conforme'} : écart maximal "
                f"{ecart_max:.2f} % pour une tolérance de {tolerance_pct:g} %."
            ),
        },
        controles=[
            "Les points exclus ont un motif justifié",
            "Les écarts ne montrent pas de tendance avec l'activité",
        ],
        avertissements=avertissements
        + (
            []
            if conforme
            else [f"Écart maximal {ecart_max:.2f} % > {tolerance_pct:g} %."]
        ),
    )
