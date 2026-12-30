"""Réglages d'un suivi : référence, tolérance et points exclus d'une grandeur.

Chaque choix qui change un jugement est enregistré dans le cahier, en pièce jointe, avec son
auteur, sa date et son motif : voir `enregistrement.py`. Le dernier enregistré fait foi, et
les précédents restent l'historique des décisions.
"""

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import TYPE_CHECKING, Any

from medphysanalysis.script import Exclusion
from medphysanalysis.suivi import CarteDeControle, carte_de_controle
from medphystools.unites import convertir, convertir_ecart

if TYPE_CHECKING:
    from medphyssuivi.series import Point, SerieSuivie

# Le format 2 ajoute la tolérance relative et les bornes. Il ne sert que si elles servent : une
# version antérieure du logiciel relit alors les autres décisions, et refuse celles-ci au lieu
# de mal les juger.
FORMAT_REGLAGES = 2
FORMAT_SANS_BORNES = 1
DOSSIER_SUIVIS = "suivis"
FICHIER_REGLAGES = "suivi.json"
NOMBRE_REFERENCE = 10


@dataclass(frozen=True)
class PointDesigne:
    """Une mesure désignée par sa page, sa date et sa valeur, jamais par son rang."""

    page: str
    date: datetime
    valeur: float


@dataclass(frozen=True)
class PointExclu:
    """Une mesure écartée du calcul, et pourquoi."""

    point: PointDesigne
    motif: str


@dataclass(frozen=True)
class Reglages:
    """Les choix faits pour une grandeur. Sans argument : les réglages par défaut.

    `reference` est la première mesure de référence, None pour la première de la série.
    `tolerance` est l'écart maximal à `cible`, ou au centre de la référence sans cible. Elle
    est en % de cette valeur si `relative` est vrai. `minimum` et `maximum` la remplacent : ce
    sont les valeurs admises, et une seule suffit. Les autres valeurs sont dans `unite`.
    """

    unite: str
    affichee: bool = False
    reference: PointDesigne | None = None
    nombre_reference: int = NOMBRE_REFERENCE
    tolerance: float | None = None
    cible: float | None = None
    source: str = ""
    exclus: tuple[PointExclu, ...] = ()
    relative: bool = False
    minimum: float | None = None
    maximum: float | None = None

    @property
    def a_tolerance(self) -> bool:
        return any(v is not None for v in (self.tolerance, self.minimum, self.maximum))

    def exclure(self, point: "Point", motif: str) -> "Reglages":
        """Écarte un point, avec un motif obligatoire."""
        if not motif.strip():
            raise ValueError("Exclure un point demande un motif.")
        if not math.isfinite(point.valeur):
            raise ValueError("Ce point n'a pas de valeur : il ne compte déjà pas.")
        exclu = PointExclu(designer(point), motif.strip())
        autres = tuple(e for e in self.exclus if e.point != exclu.point)
        return replace(self, exclus=(*autres, exclu))

    def reintegrer(self, point: PointDesigne) -> "Reglages":
        """Remet un point dans le calcul. Le motif se donne à l'enregistrement."""
        return replace(self, exclus=tuple(e for e in self.exclus if e.point != point))

    def commencer_a(self, point: "Point") -> "Reglages":
        """Fait commencer la référence à ce point, qui compte dans le nombre de mesures."""
        if any(e.point == designer(point) for e in self.exclus):
            raise ValueError("La référence ne peut pas commencer à un point exclu.")
        return replace(self, reference=designer(point))


@dataclass(frozen=True)
class ReglagesEnregistres:
    """Une décision enregistrée dans le cahier.

    `rang` ordonne les décisions d'une même grandeur : les horloges de deux PC peuvent être
    décalées. `centre`, `sigma` et `nombre_obtenu` sont ceux de la carte à ce moment-là.
    """

    serie: str
    rang: int
    reglages: Reglages
    auteur: str
    date: datetime
    motif: str
    centre: float = math.nan
    sigma: float = math.nan
    nombre_obtenu: int = 0

    @property
    def identite(self) -> tuple[str, int, datetime, str]:
        """Ce qui distingue une décision d'une autre."""
        return self.serie, self.rang, self.date, self.auteur


@dataclass(frozen=True)
class CarteSuivie:
    """La carte de contrôle d'une série, et ce qu'il faut en dire.

    `positions_exclues` donne, pour chaque point exclu retrouvé, sa position et son motif ;
    `exclus_perdus`, les points exclus qui ne se retrouvent plus. `reference_changee` dit que
    le centre ou σ ont changé sans que personne ne l'ait décidé.
    """

    carte: CarteDeControle
    par_defaut: bool
    avertissements: tuple[str, ...]
    positions_exclues: dict[int, str] = field(default_factory=dict)
    exclus_perdus: tuple[PointExclu, ...] = ()
    reference_changee: bool = False


def designer(point: "Point") -> PointDesigne:
    return PointDesigne(point.page, point.date, point.valeur)


# --- Fichier suivi.json -----------------------------------------------------------------------


def _nombre(valeur: float | None) -> float | None:
    return None if valeur is None or not math.isfinite(valeur) else float(valeur)


def _point_vers_json(point: PointDesigne) -> dict[str, Any]:
    return {
        "page": point.page,
        "date": point.date.isoformat(),
        "valeur": _nombre(point.valeur),
    }


def _point_depuis_json(contenu: Mapping[str, Any]) -> PointDesigne:
    valeur = contenu["valeur"]
    return PointDesigne(
        contenu["page"],
        datetime.fromisoformat(contenu["date"]),
        math.nan if valeur is None else float(valeur),
    )


def vers_json(enregistres: ReglagesEnregistres) -> dict[str, Any]:
    """Le contenu de `suivi.json` : l'état complet, et non le seul changement."""
    r = enregistres.reglages
    nouveautes = {
        "relative": r.relative,
        "minimum": r.minimum,
        "maximum": r.maximum,
    }
    if (r.relative, r.minimum, r.maximum) == (False, None, None):
        nouveautes = {}
    return {
        "format": FORMAT_REGLAGES if nouveautes else FORMAT_SANS_BORNES,
        "serie": enregistres.serie,
        "rang": enregistres.rang,
        "auteur": enregistres.auteur,
        "date": enregistres.date.isoformat(),
        "motif": enregistres.motif,
        "unite": r.unite,
        "affichee": r.affichee,
        "reference": None if r.reference is None else _point_vers_json(r.reference),
        "nombre_reference": r.nombre_reference,
        "tolerance": r.tolerance,
        "cible": r.cible,
        "source": r.source,
        "exclus": [_point_vers_json(e.point) | {"motif": e.motif} for e in r.exclus],
        "centre": _nombre(enregistres.centre),
        "sigma": _nombre(enregistres.sigma),
        "nombre_obtenu": enregistres.nombre_obtenu,
    } | nouveautes


def depuis_json(contenu: Mapping[str, Any]) -> ReglagesEnregistres:
    """Relit un `suivi.json`. Lève `ValueError`, `KeyError` ou `TypeError` s'il est abîmé."""
    if contenu["format"] not in (FORMAT_SANS_BORNES, FORMAT_REGLAGES):
        raise ValueError(
            f"réglages au format {contenu['format']} : mettre à jour MedPhysSuivi"
        )
    avec_bornes = contenu["format"] == FORMAT_REGLAGES
    reference = contenu["reference"]
    centre, sigma = contenu["centre"], contenu["sigma"]
    return ReglagesEnregistres(
        serie=contenu["serie"],
        rang=int(contenu["rang"]),
        reglages=Reglages(
            unite=contenu["unite"],
            affichee=bool(contenu["affichee"]),
            reference=None if reference is None else _point_depuis_json(reference),
            nombre_reference=int(contenu["nombre_reference"]),
            tolerance=contenu["tolerance"],
            cible=contenu["cible"],
            source=contenu["source"],
            exclus=tuple(
                PointExclu(_point_depuis_json(e), e["motif"]) for e in contenu["exclus"]
            ),
            relative=bool(contenu["relative"]) if avec_bornes else False,
            minimum=contenu["minimum"] if avec_bornes else None,
            maximum=contenu["maximum"] if avec_bornes else None,
        ),
        auteur=contenu["auteur"],
        date=datetime.fromisoformat(contenu["date"]),
        motif=contenu["motif"],
        centre=math.nan if centre is None else centre,
        sigma=math.nan if sigma is None else sigma,
        nombre_obtenu=int(contenu["nombre_obtenu"]),
    )


# --- Application à une série --------------------------------------------------------------------


def _proches(a: float, b: float) -> bool:
    if math.isnan(a) or math.isnan(b):
        return math.isnan(a) and math.isnan(b)
    return math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-300)


def dans_l_unite(reglages: Reglages, unite: str) -> Reglages:
    """Convertit des réglages : le script a pu changer d'unité depuis. Lève `ValueError`."""
    if reglages.unite == unite:
        return reglages

    def valeur(v: float | None) -> float | None:
        return None if v is None else convertir(v, reglages.unite, unite)

    def point(p: PointDesigne) -> PointDesigne:
        return replace(p, valeur=valeur(p.valeur))

    tolerance = reglages.tolerance
    if reglages.relative:
        if convertir(0.0, reglages.unite, unite) != 0:
            raise ValueError(
                f"une tolérance en % ne se convertit pas de « {reglages.unite} » en "
                f"« {unite} », dont les zéros diffèrent"
            )
    elif tolerance is not None:
        tolerance = convertir_ecart(tolerance, reglages.unite, unite)
    return replace(
        reglages,
        unite=unite,
        reference=None if reglages.reference is None else point(reglages.reference),
        tolerance=tolerance,
        cible=valeur(reglages.cible),
        minimum=valeur(reglages.minimum),
        maximum=valeur(reglages.maximum),
        exclus=tuple(replace(e, point=point(e.point)) for e in reglages.exclus),
    )


def _depart(
    points: Sequence["Point"], reference: PointDesigne | None, avertissements: list[str]
) -> int:
    """La position de la première mesure de référence."""
    if reference is None:
        return 0
    memes = [
        i
        for i, p in enumerate(points)
        if (p.page, p.date) == (reference.page, reference.date)
    ]
    if memes:
        # Plusieurs mesures à la même date dans une page historique : la valeur départage.
        exactes = [i for i in memes if _proches(points[i].valeur, reference.valeur)]
        return (exactes or memes)[0]
    avertissements.append(
        f"La mesure de référence du {reference.date:%d/%m/%Y} est introuvable : la "
        "référence commence à la mesure suivante. La choisir de nouveau."
    )
    return next((i for i, p in enumerate(points) if p.date >= reference.date), 0)


def _positions_exclues(
    points: Sequence["Point"],
    exclus: Sequence[PointExclu],
    avertissements: list[str],
) -> tuple[dict[int, str], tuple[PointExclu, ...]]:
    positions: dict[int, str] = {}
    perdus: list[PointExclu] = []
    for exclu in exclus:
        voulu = exclu.point
        memes = [
            i
            for i, p in enumerate(points)
            if (p.page, p.date) == (voulu.page, voulu.date) and i not in positions
        ]
        exactes = [i for i in memes if _proches(points[i].valeur, voulu.valeur)]
        if exactes:
            positions[exactes[0]] = exclu.motif
            continue
        perdus.append(exclu)
        raison = "a changé de valeur" if memes else "est introuvable"
        avertissements.append(
            f"Le point exclu du {voulu.date:%d/%m/%Y} ({exclu.motif}) {raison} : il n'est "
            "plus exclu."
        )
    return positions, tuple(perdus)


def tracer(
    serie: "SerieSuivie", reglages: Reglages, enregistres: ReglagesEnregistres | None
) -> CarteSuivie:
    """Calcule la carte de contrôle d'une série avec ces réglages.

    `enregistres` est la décision en vigueur : si la période de référence ne donne plus le
    même centre ou le même σ, c'est signalé. Lève `ValueError` si un réglage est invalide.
    """
    avertissements: list[str] = []
    reglages = dans_l_unite(reglages, serie.unite)
    exclues, perdus = _positions_exclues(serie.points, reglages.exclus, avertissements)
    carte = carte_de_controle(
        [p.date for p in serie.points],
        [p.valeur for p in serie.points],
        [p.u for p in serie.points],
        nom=serie.libelle or serie.nom,
        unite=serie.unite,
        depart=_depart(serie.points, reglages.reference, avertissements),
        nombre_reference=reglages.nombre_reference,
        tolerance=reglages.tolerance,
        tolerance_relative=reglages.relative,
        cible=reglages.cible,
        minimum=reglages.minimum,
        maximum=reglages.maximum,
        exclus=Exclusion(exclues, len(serie.points)),
        exclusion=serie.nom,
    )
    changee = enregistres is not None and _reference_changee(
        enregistres, reglages, carte, serie.unite
    )
    if changee:
        avertissements.append(
            "Le centre ou σ ont changé depuis le "
            f"{enregistres.date:%d/%m/%Y}, sans changement de réglage : une mesure de la "
            "période de référence a été refaite, ajoutée ou retirée."
        )
    return CarteSuivie(
        carte,
        enregistres is None,
        (*avertissements, *carte.avertissements),
        exclues,
        perdus,
        changee,
    )


def _reference_changee(
    enregistres: ReglagesEnregistres,
    reglages: Reglages,
    carte: CarteDeControle,
    unite: str,
) -> bool:
    anciens = dans_l_unite(enregistres.reglages, unite)
    memes_choix = (
        anciens.reference == reglages.reference
        and anciens.nombre_reference == reglages.nombre_reference
        and anciens.exclus == reglages.exclus
    )
    # Une référence encore incomplète change à chaque contrôle : c'est normal.
    if not memes_choix or enregistres.nombre_obtenu < anciens.nombre_reference:
        return False
    depuis = enregistres.reglages.unite
    centre, sigma = enregistres.centre, enregistres.sigma
    if depuis != unite:
        centre = convertir(centre, depuis, unite)
        sigma = convertir_ecart(sigma, depuis, unite)
    return not (_proches(centre, carte.centre) and _proches(sigma, carte.sigma))
