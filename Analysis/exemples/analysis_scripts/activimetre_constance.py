"""Activimètre — suivi de constance sur plusieurs contrôles.

Méthode : l'activité de référence relevée à chaque contrôle est comparée à la première, ou
à la moyenne de toutes. Les résultats déjà enregistrés de l'analyse de linéarité sont
relus sans recalcul, pour suivre l'écart de linéarité au fil des contrôles, avec les mesures
antérieures au cahier si elles ont été importées (MedPhysNotebook, menu Fichier).

Ce script d'exemple montre : une entrée lue dans chaque page choisie (`ParPage`), les
résultats d'analyses déjà enregistrées (`Precedents`), un graphe temporel avec tolérances,
et l'exclusion d'un contrôle entier (un clic sur son point, avec un motif) : il reste sur
le graphe, marqué « exclu », mais ne compte plus dans la référence ni dans la dérive.
La carte de contrôle compare chaque activité au centre et à l'écart-type σ des premières
mesures, à partir d'une date de référence : alerte à 2σ, action à 3σ.
Choisir plusieurs pages « linéarité » avant de l'exécuter.
"""

from typing import Annotated, Literal

import numpy as np
import pandas as pd

from medphysanalysis.script import (
    Cahier,
    Exclusion,
    Grandeur,
    Graphe,
    Mesure,
    Parametre,
    ParPage,
    Precedents,
    Repere,
    Resultats,
    ResultatsPrecedents,
    Serie,
)
from medphysanalysis.suivi import carte_de_controle

TITRE = "Activimètre — suivi de constance"
VERSION = "1.2.0"
AUTEUR = "G. Démo"
# Rangement dans la liste des scripts (dossiers séparés par /).
CATEGORIE = "Médecine nucléaire/Activimètre"


def analyser(
    activites: Annotated[
        ParPage[Mesure],
        Cahier(
            "activite_ref", unite="MBq", libelle="Activité de la source de contrôle"
        ),
    ],
    linearite: Annotated[
        ResultatsPrecedents,
        Precedents(
            "activimetre_linearite",
            historique=True,
            libelle="Analyses de linéarité enregistrées",
        ),
    ],
    reference: Annotated[
        Literal["première mesure", "moyenne"], Parametre("Référence de la constance")
    ] = "première mesure",
    tolerance_pct: Annotated[
        float, Parametre("Tolérance de constance", min=0.5, max=20, pas=0.5, unite="%")
    ] = 5.0,
    debut_reference: Annotated[
        str,
        Parametre(
            "Début de la référence σ",
            aide="Date (14/11/2026) ; vide : le premier contrôle.",
        ),
    ] = "",
    nombre_reference: Annotated[
        int, Parametre("Mesures de référence pour σ", min=3, max=50)
    ] = 10,
    exclus: Annotated[
        Exclusion, Parametre("Contrôles exclus du suivi", sur="activites")
    ] = Exclusion(),
) -> Resultats:
    if len(activites.garder(exclus)) < 2:
        return Resultats(
            avertissements=[
                "Choisir au moins deux pages (non exclues) pour suivre la constance."
            ]
        )
    # Tous les contrôles sont tracés ; seuls les contrôles gardés font la référence.
    garde = ~exclus.masque
    valeurs = np.array([m.valeur for m in activites.valeurs])
    incertitudes = np.array([m.elargie(1.0) for m in activites.valeurs])
    dates = activites.dates
    jours = np.array([(d - dates[0]).total_seconds() / 86400 for d in dates])
    gardees = valeurs[garde]
    ref = gardees[0] if reference == "première mesure" else gardees.mean()
    ecarts = 100 * (valeurs / ref - 1)
    u_ecarts = 100 * incertitudes / ref

    suivi = pd.DataFrame(
        {
            "date": [d.strftime("%d/%m/%Y") for d in dates],
            "page": [p.id for p in activites.pages],
            "jours": jours,
            "activite": valeurs,
            "u_activite": incertitudes,
            "ecart": ecarts,
            "u_ecart": u_ecarts,
            "exclu": [exclus.motifs.get(i, "") for i in range(len(valeurs))],
        }
    )
    suivi.attrs["unites"] = {
        "jours": "d",
        "activite": "MBq",
        "u_activite": "MBq",
        "ecart": "%",
        "u_ecart": "%",
    }
    rang = int(np.flatnonzero(garde)[np.argmax(np.abs(ecarts[garde]))])
    graphes = {
        "constance": Graphe(
            x=Serie("jours depuis le premier contrôle", jours, "d"),
            y=Serie("écart à la référence", ecarts, "%", u_ecarts),
            reperes=[
                Repere(f"+{tolerance_pct:g} %", tolerance_pct),
                Repere(f"−{tolerance_pct:g} %", -tolerance_pct),
            ],
            titre=f"Constance (référence : {reference})",
            exclus=exclus,
            exclusion="exclus",
        )
    }
    carte = carte_de_controle(
        dates,
        valeurs,
        incertitudes,
        nom="activité",
        unite="MBq",
        reference=debut_reference,
        nombre_reference=nombre_reference,
        tolerance=ref * tolerance_pct / 100,
        cible=ref,
        exclus=exclus,
        exclusion="exclus",
    )
    graphes["carte"] = carte.graphe
    avertissements = list(carte.avertissements)
    serie_linearite = linearite.serie("ecart_max")
    if len(serie_linearite):
        carte_linearite = carte_de_controle(
            serie_linearite["date"],
            serie_linearite["valeur"],
            serie_linearite["u"],
            nom="écart de linéarité max",
            unite="%",
            reference=debut_reference,
            nombre_reference=nombre_reference,
            titre="Linéarité enregistrée à chaque contrôle (relue, sans recalcul)",
        )
        graphes["linearite"] = carte_linearite.graphe
        avertissements += carte_linearite.avertissements
    else:
        avertissements.append(
            "Aucune analyse de linéarité enregistrée : enregistrer d'abord "
            "activimetre_linearite sur ces pages pour suivre aussi la linéarité."
        )
    return Resultats(
        grandeurs={
            "derive_max": Grandeur(
                float(ecarts[rang]),
                float(u_ecarts[rang]),
                "%",
                "Écart maximal à la référence",
            ),
            # En valeur absolue, pour comparer à la tolérance dans le rapport.
            "ecart_abs_max": Grandeur(
                abs(float(ecarts[rang])), float(u_ecarts[rang]), "%", "|Écart| maximal"
            ),
            "controles": Grandeur(int(garde.sum()), 0.0, "1", "Contrôles suivis"),
            "analyses_relues": Grandeur(
                len(linearite), 0.0, "1", "Analyses de linéarité relues"
            ),
            **carte.grandeurs("carte"),
        },
        tableaux={"suivi": suivi, "carte_points": carte.tableau},
        graphes=graphes,
        controles=["Les pages choisies sont bien des contrôles de la même source"],
        avertissements=avertissements,
    )
