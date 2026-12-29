"""Carte de contrôle : l'évolution d'une grandeur, comparée à une période de référence.

Une carte de contrôle répond à deux questions différentes, jamais mélangées :

- la grandeur a-t-elle **changé** ? Le centre et l'écart-type σ des premières mesures, à
  partir d'un point de référence, donnent les limites à 2σ (alerte) et 3σ (action) ;
- la grandeur est-elle **conforme** ? Une tolérance réglementaire, autour d'une valeur
  cible, ne dépend pas des mesures.

Ce module ne dépend ni de Qt ni de l'archive.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, datetime

import numpy as np
import pandas as pd

from medphysanalysis.script import Exclusion, Grandeur, Graphe, Repere, Serie

ORANGE = "#e08e00"
ROUGE = "#c0392b"
VIOLET = "#7b4fa0"

# En dessous, un écart-type n'a pas de sens : aucune limite n'est tracée.
MINIMUM_REFERENCE = 3

CONFORME = "conforme"
ALERTE = "alerte (> 2σ)"
ACTION = "action (> 3σ)"
EXCLU = "exclu"
SANS_VALEUR = "sans valeur"
SANS_LIMITE = "sans limite"


@dataclass(frozen=True)
class CarteDeControle:
    """Le résultat de `carte_de_controle()`, à ranger dans les `Resultats` du script.

    `centre` et `sigma` valent NaN si la référence est insuffisante. `tableau` a une ligne
    par mesure reçue, dans le même ordre, points exclus compris.
    """

    centre: float
    sigma: float
    nombre_reference: int
    cible: float
    tolerance: float | None
    unite: str
    tableau: pd.DataFrame
    graphe: Graphe
    avertissements: list[str] = field(default_factory=list)

    @property
    def dernier_statut(self) -> str:
        """Le statut de la dernière mesure non exclue : l'état actuel de la machine."""
        statuts = [s for s in self.tableau["statut"] if s not in (EXCLU, SANS_VALEUR)]
        return statuts[-1] if statuts else SANS_VALEUR

    def grandeurs(self, prefixe: str = "carte") -> dict[str, Grandeur]:
        """Le centre, σ et les nombres de points hors limites, prêts pour `Resultats`."""
        statuts = self.tableau["statut"]
        valeurs = {
            "alertes": Grandeur(
                int((statuts == ALERTE).sum()), libelle="Points entre 2σ et 3σ"
            ),
            "actions": Grandeur(
                int((statuts == ACTION).sum()), libelle="Points au-delà de 3σ"
            ),
            "n_reference": Grandeur(
                self.nombre_reference, libelle="Mesures de référence"
            ),
        }
        if np.isfinite(self.sigma):
            u_centre = self.sigma / np.sqrt(self.nombre_reference)
            valeurs["centre"] = Grandeur(
                self.centre, float(u_centre), self.unite, "Centre de la référence"
            )
            valeurs["sigma"] = Grandeur(
                self.sigma, 0.0, self.unite, "Écart-type σ de la référence"
            )
        if self.tolerance is not None:
            valeurs["hors_tolerance"] = Grandeur(
                int(self.tableau["hors_tolerance"].sum()),
                libelle="Points hors tolérance",
            )
        return {f"{prefixe}_{cle}": valeur for cle, valeur in valeurs.items()}


def lire_date(texte: str) -> date | None:
    """Une date écrite `14/11/2026` ou `2026-11-14` ; None si le texte est vide."""
    texte = texte.strip()
    if not texte:
        return None
    for forme in ("%d/%m/%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(texte, forme).date()  # noqa: DTZ007 - un jour seul
        except ValueError:
            continue
    raise ValueError(f"Date « {texte} » illisible : écrire 14/11/2026 ou 2026-11-14.")


def carte_de_controle(  # noqa: PLR0913 - chaque réglage est nommé
    dates: Sequence[datetime],
    valeurs: Sequence[float],
    u: Sequence[float] | None = None,
    *,
    nom: str = "valeur",
    unite: str = "1",
    reference: date | str | None = None,
    nombre_reference: int = 10,
    tolerance: float | None = None,
    cible: float | None = None,
    exclus: Exclusion | None = None,
    exclusion: str = "",
    titre: str = "",
    depart: int | None = None,
) -> CarteDeControle:
    """Compare chaque mesure au centre et à l'écart-type d'une période de référence.

    - `dates`, `valeurs`, `u` : les mesures, de la plus ancienne à la plus récente ; `u` est
      l'incertitude-type (k = 1), pour les barres d'erreur seulement.
    - `reference` : la référence commence à la première mesure faite ce jour-là ou après
      (vide : à la première mesure). À avancer après un étalonnage ou une réparation.
    - `depart` : à la place de `reference`, la position (à partir de 0) de la première mesure
      de référence, pour distinguer deux mesures du même jour.
    - `nombre_reference` : combien de mesures, celle de départ comprise, donnent le centre
      (moyenne) et σ (écart-type expérimental, n − 1). Les points exclus et les valeurs
      absentes ne comptent pas : la mesure suivante prend leur place.
    - `tolerance` : écart maximal admis autour de `cible`, dans l'unité des valeurs. Sans
      `cible`, la tolérance est prise autour du centre.
    - `exclus`, `exclusion` : comme dans `Graphe` ; les points exclus restent tracés.

    Les mesures antérieures à la référence restent tracées mais ne sont pas jugées à 2σ et 3σ.
    """
    dates = list(dates)
    y = np.asarray(list(valeurs), dtype=float)
    exclus = exclus or Exclusion()
    _verifier(dates, y, u, nombre_reference, tolerance, exclus)
    if depart is not None and reference is not None:
        raise ValueError("Donner `reference` ou `depart`, pas les deux.")
    if depart is not None and not 0 <= depart < max(len(y), 1):
        raise ValueError("Le départ de la référence ne correspond à aucune mesure.")
    jour = lire_date(reference) if isinstance(reference, str) else reference
    if isinstance(jour, datetime):
        jour = jour.date()

    numeros = np.arange(len(y))
    exclu = np.isin(numeros, exclus.lignes)
    compte = np.isfinite(y) & ~exclu
    if depart is not None:
        apres = numeros >= depart
    else:
        apres = np.array([jour is None or _jour(d) >= jour for d in dates], dtype=bool)
    lignes_reference = np.flatnonzero(compte & apres)[:nombre_reference]
    apres_depart = apres & (
        numeros >= (lignes_reference[0] if len(lignes_reference) else len(y))
    )

    centre, sigma, avertissements = _reference(
        y[lignes_reference], nombre_reference, nom
    )
    if cible is None:
        cible = centre
    ecarts = np.abs(y - centre)
    statuts = []
    for i in numeros:
        if exclu[i]:
            statuts.append(EXCLU)
        elif not np.isfinite(y[i]):
            statuts.append(SANS_VALEUR)
        elif not np.isfinite(sigma) or not apres_depart[i]:
            statuts.append(SANS_LIMITE)
        elif ecarts[i] > 3 * sigma:
            statuts.append(ACTION)
        elif ecarts[i] > 2 * sigma:
            statuts.append(ALERTE)
        else:
            statuts.append(CONFORME)
    hors_tolerance = np.zeros(len(y), dtype=bool)
    if tolerance is not None:
        if np.isfinite(cible):
            hors_tolerance = compte & (np.abs(y - cible) > tolerance)
        else:
            avertissements.append(
                f"« {nom} » : tolérance non vérifiée, faute de centre de référence. "
                "Donner une valeur cible."
            )

    jours = np.array([(d - dates[0]).total_seconds() / 86400 for d in dates])
    tableau = pd.DataFrame(
        {
            "date": [_jour(d).strftime("%d/%m/%Y") for d in dates],
            "jours": jours,
            "valeur": y,
            "u_valeur": np.zeros(len(y)) if u is None else np.asarray(u, dtype=float),
            "ecart_sigma": (y - centre) / sigma,
            "reference": np.isin(numeros, lignes_reference),
            "statut": statuts,
            "hors_tolerance": hors_tolerance,
        }
    )
    tableau.attrs["unites"] = {"jours": "d", "valeur": unite, "u_valeur": unite}
    graphe = Graphe(
        x=Serie(_nom_abscisse(dates), jours, "d"),
        y=Serie(nom, y, unite, u),
        titre=titre or f"Carte de contrôle : {nom}",
        reperes=[
            *_limites(centre, sigma, cible, tolerance),
            *(
                Repere("", float(y[i]), float(jours[i]), couleur)
                for i in numeros
                if (couleur := _couleur(statuts[i], hors_tolerance[i]))
            ),
        ],
        exclus=exclus,
        exclusion=exclusion,
    )
    return CarteDeControle(
        centre=centre,
        sigma=sigma,
        nombre_reference=len(lignes_reference),
        cible=cible,
        tolerance=tolerance,
        unite=unite,
        tableau=tableau,
        graphe=graphe,
        avertissements=avertissements,
    )


def _jour(instant: date) -> date:
    return instant.date() if isinstance(instant, datetime) else instant


def _nom_abscisse(dates: list[datetime]) -> str:
    if not dates:
        return "jours"
    return f"jours depuis le {_jour(dates[0]).strftime('%d/%m/%Y')}"


def _verifier(
    dates: list[datetime],
    y: np.ndarray,
    u: Sequence[float] | None,
    nombre_reference: int,
    tolerance: float | None,
    exclus: Exclusion,
) -> None:
    if len(dates) != len(y) or (u is not None and len(u) != len(y)):
        raise ValueError("Il faut autant de dates, de valeurs et d'incertitudes.")
    if any(apres < avant for avant, apres in zip(dates, dates[1:])):
        raise ValueError("Les mesures doivent aller de la plus ancienne à la récente.")
    if nombre_reference < MINIMUM_REFERENCE:
        raise ValueError(
            f"La référence demande au moins {MINIMUM_REFERENCE} mesures, "
            f"pas {nombre_reference}."
        )
    if tolerance is not None and not tolerance > 0:
        raise ValueError("La tolérance doit être positive.")
    if any(not 0 <= ligne < len(y) for ligne in exclus.lignes):
        raise ValueError("Un point exclu ne correspond à aucune mesure.")


def _reference(
    mesures: np.ndarray, demandees: int, nom: str
) -> tuple[float, float, list[str]]:
    """Centre, σ et avertissements ; NaN quand les mesures ne permettent pas de limites."""
    nombre = len(mesures)
    if nombre < MINIMUM_REFERENCE:
        return (
            np.nan,
            np.nan,
            [
                f"« {nom} » : {nombre} mesure(s) de référence, il en faut au moins "
                f"{MINIMUM_REFERENCE} pour tracer les limites à 2σ et 3σ."
            ],
        )
    centre, sigma = float(mesures.mean()), float(mesures.std(ddof=1))
    if sigma <= 1e-12 * max(abs(centre), 1e-300):
        return (
            centre,
            np.nan,
            [
                f"« {nom} » : les mesures de référence sont toutes égales, σ est nul : "
                "aucune limite à 2σ et 3σ."
            ],
        )
    if nombre < demandees:
        return (
            centre,
            sigma,
            [
                f"« {nom} » : limites provisoires, sur {nombre} mesures de référence "
                f"au lieu de {demandees}."
            ],
        )
    return centre, sigma, []


def _limites(
    centre: float, sigma: float, cible: float, tolerance: float | None
) -> list[Repere]:
    reperes = []
    if np.isfinite(centre):
        reperes.append(Repere("centre", centre))
    if np.isfinite(sigma):
        for k, couleur in ((2, ORANGE), (3, ROUGE)):
            reperes.append(Repere(f"+{k}σ", centre + k * sigma, couleur=couleur))
            reperes.append(Repere(f"−{k}σ", centre - k * sigma, couleur=couleur))
    if tolerance is not None and np.isfinite(cible):
        reperes.append(Repere("tolérance", cible + tolerance, couleur=VIOLET))
        reperes.append(Repere("tolérance", cible - tolerance, couleur=VIOLET))
    return reperes


def _couleur(statut: str, hors_tolerance: bool) -> str:
    """La couleur du cercle autour d'un point ; vide s'il n'y a rien à signaler."""
    if statut == ACTION:
        return ROUGE
    if statut == ALERTE:
        return ORANGE
    return VIOLET if hors_tolerance else ""
