"""Accélérateur — rendement en profondeur d'un faisceau de photons (PDD).

Méthode :
- la profondeur du maximum d_max est tirée d'un ajustement autour du maximum : une
  parabole pondérée (avec son incertitude) ou une spline lissante, au choix ;
- la courbe est normalisée au maximum ajusté ;
- PDD10, PDD20 et R50 sont interpolés ;
- l'indice de qualité TPR20,10 est déduit de PDD20/PDD10 (TRS-398 : 1,2661·PDD20/PDD10 −
  0,0595) ;
- au-delà d'une profondeur choisie, une exponentielle donne le coefficient d'atténuation
  effectif.

Les indices sont comparés aux valeurs de référence de la recette, si la page les donne.

Ce script d'exemple montre : un tableau de mesures, un identifiant et des mesures
facultatives, plusieurs ajustements (parabole, spline, exponentielle) avec leur bande
d'incertitude, des résidus, l'exclusion d'un point aberrant, un tableau de synthèse avec
conformité, et une figure matplotlib libre (gradient de dose).
"""

from typing import Annotated, Literal

import numpy as np
import pandas as pd
from matplotlib.figure import Figure
from scipy.interpolate import UnivariateSpline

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

TITRE = "Accélérateur — rendement en profondeur (PDD)"
VERSION = "1.0.0"
AUTEUR = "G. Démo"
# Rangement dans la liste des scripts (dossiers séparés par /).
CATEGORIE = "Radiothérapie/Accélérateur"


def _parabole(
    d: np.ndarray, dose: np.ndarray, u: np.ndarray
) -> tuple[float, float, float, float, np.ndarray, np.ndarray]:
    """Parabole pondérée : sommet (d_max, u), dose au sommet (D, u), coefficients, covariance."""
    coefficients, covariance = np.polyfit(d, dose, 2, w=1 / u, cov="unscaled")
    a, b, c = coefficients
    d_max = -b / (2 * a)
    # Propagation au premier ordre : dérivées du sommet et de la dose au sommet.
    grad_d = np.array([b / (2 * a**2), -1 / (2 * a), 0.0])
    dose_max = c - b**2 / (4 * a)
    grad_dose = np.array([b**2 / (4 * a**2), -b / (2 * a), 1.0])
    return (
        float(d_max),
        float(np.sqrt(grad_d @ covariance @ grad_d)),
        float(dose_max),
        float(np.sqrt(grad_dose @ covariance @ grad_dose)),
        coefficients,
        covariance,
    )


def _profondeur_a(
    dose_cible: float, d: np.ndarray, dose: np.ndarray, apres: float
) -> float:
    """Profondeur, après `apres`, où la dose descend à `dose_cible` (interpolation linéaire)."""
    gardes = d > apres
    d, dose = d[gardes], dose[gardes]
    rang = int(np.argmax(dose < dose_cible))
    d1, d2, v1, v2 = d[rang - 1], d[rang], dose[rang - 1], dose[rang]
    return float(d1 + (dose_cible - v1) * (d2 - d1) / (v2 - v1))


def analyser(
    rendement: Annotated[
        Tableau,
        Cahier(
            "rendement",
            colonnes={"profondeur": "mm", "dose": "%"},
            libelle="Rendement mesuré",
        ),
    ],
    energie: Annotated[str, Cahier("energie", libelle="Énergie du faisceau")],
    pdd10_ref: Annotated[
        Mesure | None,
        Cahier("pdd10_reference", unite="%", libelle="PDD10 de référence (recette)"),
    ] = None,
    tpr_ref: Annotated[
        Mesure | None,
        Cahier("tpr2010_reference", unite="1", libelle="TPR20,10 de référence"),
    ] = None,
    methode_dmax: Annotated[
        Literal["parabole autour du maximum", "spline lissante"],
        Parametre("Recherche de d_max"),
    ] = "parabole autour du maximum",
    fenetre_dmax_mm: Annotated[
        float, Parametre("Fenêtre autour du maximum", min=4, max=30, pas=1, unite="mm")
    ] = 12.0,
    debut_exponentielle_mm: Annotated[
        float,
        Parametre(
            "Début de l'ajustement exponentiel", min=30, max=200, pas=5, unite="mm"
        ),
    ] = 50.0,
    tolerance_pdd: Annotated[
        float,
        Parametre(
            "Tolérance sur PDD10",
            min=0.1,
            max=5,
            pas=0.1,
            unite="%",
            aide="En points de pourcentage.",
        ),
    ] = 1.0,
    tolerance_tpr: Annotated[
        float,
        Parametre(
            "Tolérance sur TPR20,10", min=0.001, max=0.05, pas=0.001, decimales=3
        ),
    ] = 0.01,
    exclus: Annotated[
        Exclusion, Parametre("Points exclus", sur="rendement")
    ] = Exclusion(),
) -> Resultats:
    gardes = exclus.garder(rendement)
    d = gardes["profondeur"].to_numpy(float)
    dose = gardes["dose"].to_numpy(float)
    u = np.maximum(gardes["u_dose"].to_numpy(float), 1e-3)
    tous_d = rendement["profondeur"].to_numpy(float)
    toute_dose = rendement["dose"].to_numpy(float)
    avertissements = []

    # --- d_max ---------------------------------------------------------------------------
    rang_max = int(np.argmax(dose))
    fenetre = np.abs(d - d[rang_max]) <= fenetre_dmax_mm / 2
    d_fin = np.linspace(0, d.max(), 600)
    if methode_dmax == "parabole autour du maximum":
        if fenetre.sum() < 4:
            avertissements.append(
                "Moins de 4 points dans la fenêtre : élargir la fenêtre."
            )
        d_max, u_dmax, dose_max, u_dose_max, coefficients, covariance = _parabole(
            d[fenetre], dose[fenetre], u[fenetre]
        )
        d_zoom = np.linspace(d[fenetre].min(), d[fenetre].max(), 100)
        matrice = np.column_stack([d_zoom**2, d_zoom, np.ones_like(d_zoom)])
        courbe_zoom = Courbe(
            "parabole pondérée",
            d_zoom,
            matrice @ coefficients,
            np.sqrt(np.einsum("ij,jk,ik->i", matrice, covariance, matrice)),
        )
    else:
        spline = UnivariateSpline(d, dose, w=1 / u, k=4, s=len(d))
        valeurs = spline(d_fin)
        d_max = float(d_fin[np.argmax(valeurs)])
        dose_max = float(valeurs.max())
        # La spline ne donne pas d'incertitude : on prend le pas de mesure local / √12.
        pas_local = float(np.diff(d[fenetre]).mean()) if fenetre.sum() > 1 else 1.0
        u_dmax, u_dose_max = pas_local / np.sqrt(12), float(u[rang_max])
        dans_zoom = np.abs(d_fin - d_max) <= fenetre_dmax_mm / 2
        courbe_zoom = Courbe("spline lissante", d_fin[dans_zoom], valeurs[dans_zoom])

    # --- Normalisation et indices ----------------------------------------------------------
    pdd = 100 * dose / dose_max
    u_pdd = 100 * np.hypot(u / dose_max, dose * u_dose_max / dose_max**2)
    pdd10 = float(np.interp(100.0, d, pdd))
    pdd20 = float(np.interp(200.0, d, pdd))
    u_pdd10 = float(np.interp(100.0, d, u_pdd))
    u_pdd20 = float(np.interp(200.0, d, u_pdd))
    rapport = pdd20 / pdd10
    u_rapport = rapport * np.hypot(u_pdd10 / pdd10, u_pdd20 / pdd20)
    tpr = 1.2661 * rapport - 0.0595
    u_tpr = 1.2661 * u_rapport
    r50 = _profondeur_a(50.0, d, pdd, d_max)
    r80 = _profondeur_a(80.0, d, pdd, d_max)

    # --- Exponentielle au-delà du maximum -------------------------------------------------
    profond = d >= debut_exponentielle_mm
    coefficients_exp, covariance_exp = np.polyfit(
        d[profond],
        np.log(pdd[profond]),
        1,
        w=pdd[profond] / u_pdd[profond],
        cov="unscaled",
    )
    mu = -coefficients_exp[0]
    u_mu = float(np.sqrt(covariance_exp[0, 0]))
    d_exp = np.linspace(debut_exponentielle_mm, d.max(), 200)
    matrice = np.column_stack([d_exp, np.ones_like(d_exp)])
    log_exp = matrice @ coefficients_exp
    u_log = np.sqrt(np.einsum("ij,jk,ik->i", matrice, covariance_exp, matrice))
    pdd_exp = np.exp(log_exp)

    # --- Tableaux ---------------------------------------------------------------------------
    points = pd.DataFrame(
        {
            "profondeur": tous_d,
            "dose": toute_dose,
            "pdd": 100 * toute_dose / dose_max,
            "u_pdd": 100 * rendement["u_dose"].to_numpy(float) / dose_max,
            "exclu": np.where(exclus.masque, "oui", ""),
        }
    )
    points.attrs["unites"] = {"profondeur": "mm", "dose": "%", "pdd": "%", "u_pdd": "%"}

    lignes = []
    conforme = True
    for nom, valeur, reference, tolerance, decimales in (
        ("PDD10 (%)", pdd10, pdd10_ref, tolerance_pdd, 2),
        ("TPR20,10", tpr, tpr_ref, tolerance_tpr, 4),
    ):
        if reference is None:
            lignes.append(
                {
                    "indice": nom,
                    "mesure": round(valeur, decimales),
                    "reference": np.nan,
                    "ecart": np.nan,
                    "conforme": "sans référence",
                }
            )
            continue
        ecart = valeur - reference.valeur
        ok = abs(ecart) <= tolerance
        conforme &= ok
        lignes.append(
            {
                "indice": nom,
                "mesure": round(valeur, decimales),
                "reference": reference.valeur,
                "ecart": round(ecart, decimales),
                "tolerance": tolerance,
                "conforme": "oui" if ok else "NON",
            }
        )
    synthese = pd.DataFrame(lignes)
    if pdd10_ref is None or tpr_ref is None:
        avertissements.append(
            "Pas de valeur de référence dans la page pour au moins un indice."
        )
    if not conforme:
        avertissements.append("Un indice de qualité sort de sa tolérance.")

    # --- Graphes ----------------------------------------------------------------------------
    # Tous les points restent tracés, exclus compris (marqués « exclu ») : un clic sur un
    # point l'exclut ou le réintègre (paramètre `exclus`). Pour un graphe qui ne montre qu'une
    # partie des lignes, `lignes` dit à quelle ligne du tableau correspond chaque point.
    tous_pdd = points["pdd"].to_numpy(float)
    tous_u_pdd = points["u_pdd"].to_numpy(float)
    autour = np.flatnonzero(np.abs(tous_d - d_max) <= fenetre_dmax_mm / 2)
    profondes = np.flatnonzero(tous_d >= debut_exponentielle_mm)
    exponentielle = np.exp(np.polyval(coefficients_exp, tous_d[profondes]))
    graphe_pdd = Graphe(
        x=Serie("profondeur", tous_d, "mm"),
        y=Serie("rendement", tous_pdd, "%", tous_u_pdd),
        courbes=[Courbe("exponentielle", d_exp, pdd_exp, pdd_exp * u_log)],
        reperes=[
            Repere("d_max", 100.0, d_max),
            Repere("PDD10", pdd10, 100.0),
            Repere("PDD20", pdd20, 200.0),
            Repere("R50", 50.0, r50),
        ],
        relier=False,
        titre=f"Rendement en profondeur, {energie}",
        exclus=exclus,
        exclusion="exclus",
    )
    graphe_zoom = Graphe(
        x=Serie("profondeur", tous_d[autour], "mm"),
        y=Serie(
            "dose",
            toute_dose[autour],
            "%",
            np.maximum(rendement["u_dose"].to_numpy(float), 1e-3)[autour],
        ),
        courbes=[courbe_zoom],
        reperes=[Repere("d_max", dose_max, d_max)],
        relier=False,
        titre=f"Autour du maximum : {methode_dmax}",
        exclus=exclus,
        exclusion="exclus",
        lignes=autour,
    )
    graphe_residus = Graphe(
        x=Serie("profondeur", tous_d[profondes], "mm"),
        y=Serie(
            "résidu de l'exponentielle",
            tous_pdd[profondes] - exponentielle,
            "%",
            tous_u_pdd[profondes],
        ),
        reperes=[Repere("0", 0.0)],
        relier=False,
        titre="Résidus de l'ajustement exponentiel",
        exclus=exclus,
        exclusion="exclus",
        lignes=profondes,
    )
    graphe_log = Graphe(
        x=Serie("profondeur", tous_d[profondes], "mm"),
        y=Serie("rendement", tous_pdd[profondes], "%", tous_u_pdd[profondes]),
        courbes=[Courbe("exponentielle", d_exp, pdd_exp, pdd_exp * u_log)],
        echelle_y="log",
        relier=False,
        titre="Décroissance en échelle logarithmique",
        exclus=exclus,
        exclusion="exclus",
        lignes=profondes,
    )

    gradient = Figure(figsize=(6.5, 3.6), layout="constrained")
    axes = gradient.add_subplot()
    pente = np.gradient(pdd, d)
    axes.plot(d, pente, color="#1f5fa8", marker=".")
    axes.axvline(
        d_max, color="#e36414", linestyle="--", label=f"d_max = {d_max:.1f} mm"
    )
    axes.axhline(0, color="0.5", linewidth=0.8)
    axes.set_xlabel("profondeur (mm)")
    axes.set_ylabel("gradient (%/mm)")
    axes.set_title("Gradient de dose")
    axes.legend()

    return Resultats(
        grandeurs={
            "d_max": Grandeur(d_max, u_dmax, "mm", "Profondeur du maximum"),
            "pdd10": Grandeur(pdd10, u_pdd10, "%", "PDD10"),
            "pdd20": Grandeur(pdd20, u_pdd20, "%", "PDD20"),
            "rapport_20_10": Grandeur(rapport, u_rapport, "1", "PDD20/PDD10"),
            "tpr2010": Grandeur(tpr, u_tpr, "1", "TPR20,10 (TRS-398)"),
            "r50": Grandeur(r50, float(np.diff(d).max()) / np.sqrt(12), "mm", "R50"),
            "r80": Grandeur(r80, float(np.diff(d).max()) / np.sqrt(12), "mm", "R80"),
            "mu_eff": Grandeur(10 * mu, 10 * u_mu, "1/cm", "Atténuation effective"),
        },
        tableaux={"indices": synthese, "points": points},
        graphes={
            "pdd": graphe_pdd,
            "maximum": graphe_zoom,
            "log": graphe_log,
            "residus": graphe_residus,
        },
        figures={"gradient": gradient},
        textes={
            "energie": energie,
            "conclusion": (
                "Indices de qualité dans leurs tolérances."
                if conforme
                else "Au moins un indice de qualité hors tolérance : voir le tableau."
            ),
        },
        controles=[
            "La courbe ne présente pas de point aberrant non exclu",
            "La fenêtre autour du maximum encadre bien le pic",
        ],
        avertissements=avertissements,
    )
