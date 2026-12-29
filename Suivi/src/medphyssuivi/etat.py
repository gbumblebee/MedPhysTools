"""État d'une machine : le plus grave de ses grandeurs affichées, sur leur dernière mesure.

Une grandeur n'est jugée que si quelqu'un a choisi de l'afficher. Ce qui empêche de juger est
toujours dit : un état « conforme » ne cache jamais une grandeur illisible.
"""

from collections.abc import Collection, Mapping
from dataclasses import dataclass
from datetime import datetime
from enum import IntEnum

from medphysanalysis.suivi import (
    ACTION,
    ALERTE,
    CONFORME,
    EXCLU,
    SANS_LIMITE,
    SANS_VALEUR,
)

from medphyssuivi.extraits import CacheExtraits, en_une_ligne
from medphyssuivi.registre import Machine, Registre, examiner_cahier
from medphyssuivi.reglages import CarteSuivie
from medphyssuivi.series import SeriesMachine, lire_series


class Niveau(IntEnum):
    """Les états possibles, du moins grave au plus grave."""

    NON_JUGE = 0
    CONFORME = 1
    ALERTE = 2
    ACTION = 3
    HORS_TOLERANCE = 4


LIBELLES: Mapping[Niveau, str] = {
    Niveau.NON_JUGE: "Non jugé",
    Niveau.CONFORME: "Conforme",
    Niveau.ALERTE: "Alerte (> 2σ)",
    Niveau.ACTION: "Action (> 3σ)",
    Niveau.HORS_TOLERANCE: "Hors tolérance",
}


_NIVEAUX: Mapping[str, Niveau] = {
    ACTION: Niveau.ACTION,
    ALERTE: Niveau.ALERTE,
    CONFORME: Niveau.CONFORME,
}


@dataclass(frozen=True)
class EtatGrandeur:
    """L'état d'une grandeur affichée, à sa dernière mesure non exclue."""

    nom: str
    libelle: str
    niveau: Niveau
    unite: str
    date: datetime | None = None
    valeur: float | None = None
    avertissements: tuple[str, ...] = ()


@dataclass(frozen=True)
class EtatMachine:
    """Ce que montre la liste des machines.

    `probleme` dit pourquoi le cahier est inaccessible ou douteux ; `accessible` est faux s'il
    n'a pas pu être lu. `avertissements` rassemble ce qui n'a pas pu être lu ou jugé.
    """

    machine: Machine
    accessible: bool
    probleme: str = ""
    grandeurs: tuple[EtatGrandeur, ...] = ()
    dernier_controle: datetime | None = None
    nouvelles: tuple[str, ...] = ()
    avertissements: tuple[str, ...] = ()

    @property
    def niveau(self) -> Niveau:
        return max((g.niveau for g in self.grandeurs), default=Niveau.NON_JUGE)

    @property
    def hors_limites(self) -> int:
        """Le nombre de grandeurs au-delà de 2σ, de 3σ ou de leur tolérance."""
        return sum(g.niveau >= Niveau.ALERTE for g in self.grandeurs)


def niveau_du_point(suivie: CarteSuivie, position: int) -> Niveau:
    """L'état d'une mesure. Un point exclu ou sans valeur n'est pas jugé."""
    tableau = suivie.carte.tableau
    statut = tableau["statut"].iloc[position]
    if statut in (EXCLU, SANS_VALEUR):
        return Niveau.NON_JUGE
    if tableau["hors_tolerance"].iloc[position]:
        return Niveau.HORS_TOLERANCE
    if statut == SANS_LIMITE:
        verifiee = tolerance_verifiee(suivie)
        return Niveau.CONFORME if verifiee else Niveau.NON_JUGE
    return _NIVEAUX[statut]


def juger(
    suivie: CarteSuivie, parmi: Collection[int] | None = None
) -> tuple[Niveau, int | None]:
    """L'état d'une carte, et la position de la mesure jugée : la dernière non exclue.

    `parmi` limite la recherche à certaines positions, comme celles d'une période.
    """
    tableau = suivie.carte.tableau
    comptees = [
        position
        for position, statut in enumerate(tableau["statut"])
        if statut not in (EXCLU, SANS_VALEUR) and (parmi is None or position in parmi)
    ]
    if not comptees:
        return Niveau.NON_JUGE, None
    return niveau_du_point(suivie, comptees[-1]), comptees[-1]


def tolerance_verifiee(suivie: CarteSuivie) -> bool:
    """Vrai si la carte a une tolérance et une valeur autour de laquelle la placer."""
    carte = suivie.carte
    return carte.tolerance is not None and carte.cible == carte.cible  # pas NaN


def etat_des_grandeurs(
    series: SeriesMachine,
) -> tuple[tuple[EtatGrandeur, ...], tuple[str, ...]]:
    """L'état de chaque grandeur affichée, et l'explication de celles qu'on ne peut juger."""
    etats: list[EtatGrandeur] = []
    avertissements: list[str] = []
    for nom, decisions in sorted(series.reglages.items()):
        if not decisions[-1].reglages.affichee:
            continue
        serie = series.series.get(nom)
        if serie is None:
            raison = series.retirees.get(nom, "aucune mesure lisible dans le cahier")
            avertissements.append(f"« {nom} » n'est pas jugée : {raison}")
            etats.append(EtatGrandeur(nom, nom, Niveau.NON_JUGE, ""))
            continue
        libelle = serie.libelle or nom
        try:
            suivie = series.carte(nom)
        except ValueError as erreur:
            avertissements.append(f"« {nom} » n'est pas jugée : {en_une_ligne(erreur)}")
            etats.append(EtatGrandeur(nom, libelle, Niveau.NON_JUGE, serie.unite))
            continue
        niveau, position = juger(suivie)
        point = None if position is None else serie.points[position]
        etats.append(
            EtatGrandeur(
                nom,
                libelle,
                niveau,
                serie.unite,
                None if point is None else point.date,
                None if point is None else point.valeur,
                suivie.avertissements,
            )
        )
    return tuple(etats), tuple(avertissements)


def lire_etat(
    registre: Registre, machine: Machine, cache: CacheExtraits | None = None
) -> EtatMachine:
    """Lit le cahier d'une machine et juge ses grandeurs. Ne lève jamais d'erreur.

    La lecture est rapide : elle fait confiance au dernier commit du cahier.
    """
    try:
        cahier = examiner_cahier(registre, machine)
        if cahier.archive is None:
            return EtatMachine(machine, False, cahier.probleme)
        series = lire_series(cahier.archive, cache, rapide=True)
        return etat_de(machine, cahier.probleme, series)
    except Exception as erreur:  # noqa: BLE001 - une machine ne doit pas bloquer les autres
        return EtatMachine(
            machine, False, f"Lecture impossible : {en_une_ligne(erreur)}"
        )


def etat_de(machine: Machine, probleme: str, series: SeriesMachine) -> EtatMachine:
    """L'état d'une machine dont le cahier est déjà lu."""
    grandeurs, avertissements = etat_des_grandeurs(series)
    dates = [point.date for s in series.series.values() for point in s.points]
    return EtatMachine(
        machine=machine,
        accessible=True,
        probleme=probleme,
        grandeurs=grandeurs,
        dernier_controle=max(dates, default=None),
        nouvelles=tuple(series.nouvelles),
        avertissements=(*avertissements, *series.problemes),
    )
