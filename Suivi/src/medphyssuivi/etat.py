"""État d'une machine : le plus grave de ses grandeurs affichées, sur leur dernière mesure.

Une grandeur n'est jugée que si quelqu'un a choisi de l'afficher. Ce qui empêche de juger est
toujours dit : un état « conforme » ne cache jamais une grandeur illisible.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from enum import IntEnum

from medphysanalysis.suivi import ACTION, ALERTE, CONFORME, EXCLU, SANS_VALEUR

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


def juger(suivie: CarteSuivie) -> tuple[Niveau, int | None]:
    """L'état d'une carte, et la position de la mesure jugée : la dernière non exclue."""
    tableau = suivie.carte.tableau
    comptees = [
        position
        for position, statut in enumerate(tableau["statut"])
        if statut not in (EXCLU, SANS_VALEUR)
    ]
    if not comptees:
        return Niveau.NON_JUGE, None
    derniere = comptees[-1]
    if tableau["hors_tolerance"].iloc[derniere]:
        return Niveau.HORS_TOLERANCE, derniere
    niveaux = {
        ACTION: Niveau.ACTION,
        ALERTE: Niveau.ALERTE,
        CONFORME: Niveau.CONFORME,
    }
    niveau = niveaux.get(tableau["statut"].iloc[derniere], Niveau.NON_JUGE)
    if niveau is Niveau.NON_JUGE and tolerance_verifiee(suivie):
        niveau = Niveau.CONFORME
    return niveau, derniere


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
        grandeurs, avertissements = etat_des_grandeurs(series)
    except Exception as erreur:  # noqa: BLE001 - une machine ne doit pas bloquer les autres
        return EtatMachine(
            machine, False, f"Lecture impossible : {en_une_ligne(erreur)}"
        )
    dates = [point.date for s in series.series.values() for point in s.points]
    return EtatMachine(
        machine=machine,
        accessible=True,
        probleme=cahier.probleme,
        grandeurs=grandeurs,
        dernier_controle=max(dates, default=None),
        nouvelles=tuple(series.nouvelles),
        avertissements=(*avertissements, *series.problemes),
    )
