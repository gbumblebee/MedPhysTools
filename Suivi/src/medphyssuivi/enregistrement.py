"""Enregistre dans le cahier les réglages d'un suivi, sans rien y modifier d'autre.

Chaque décision ajoute un dossier de pièces jointes à la page de la première mesure de
référence :

    pieces_jointes/suivis/2026-12-29T10-02-15_activimetre_linearite.ecart_max/suivi.json
"""

import json
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from medphysanalysis.execution import versions_logiciels
from medphysanalysis.suivi import CarteDeControle
from medphystools import Archive

from medphyssuivi import __version__
from medphyssuivi.extraits import CacheExtraits
from medphyssuivi.reglages import (
    DOSSIER_SUIVIS,
    FICHIER_REGLAGES,
    Reglages,
    ReglagesEnregistres,
    dans_l_unite,
    tracer,
    vers_json,
)
from medphyssuivi.series import SeriesMachine, SerieSuivie, lire_series


class ReglagesModifiesAilleurs(ValueError):
    """Un autre PC a enregistré une décision pour cette grandeur entre-temps."""


def _tolerance(reglages: Reglages) -> tuple[object, ...]:
    r = reglages
    return r.tolerance, r.relative, r.cible, r.minimum, r.maximum, r.source


def _decrire_tolerance(r: Reglages) -> str:
    """La tolérance en clair, telle qu'elle a été choisie."""
    if not r.a_tolerance:
        return "sans tolérance"
    source = f" ({r.source})" if r.source else ""
    unite = "" if r.unite in ("", "1") else f" {r.unite}"
    if r.tolerance is None:
        bornes = [
            f"{nom} {borne:g}{unite}"
            for nom, borne in (("minimum", r.minimum), ("maximum", r.maximum))
            if borne is not None
        ]
        return f"tolérance : {', '.join(bornes)}{source}"
    if r.relative:
        autour = (
            "du centre" if r.cible is None else f"de la valeur cible {r.cible:g}{unite}"
        )
        return f"tolérance relative de {r.tolerance:g} % {autour}{source}"
    autour = "du centre" if r.cible is None else f"de {r.cible:g}"
    return f"tolérance de {r.tolerance:g}{unite} autour {autour}{source}"


def decrire_changement(avant: Reglages, apres: Reglages) -> list[str]:
    """Dit en clair ce qui change entre deux réglages, dans la même unité."""
    changements = []
    if avant.affichee != apres.affichee:
        changements.append("affichée" if apres.affichee else "retirée de l'affichage")
    if (avant.reference, avant.nombre_reference) != (
        apres.reference,
        apres.nombre_reference,
    ):
        debut = (
            "à la première mesure"
            if apres.reference is None
            else f"au {apres.reference.date:%d/%m/%Y}"
        )
        changements.append(
            f"référence commençant {debut}, sur {apres.nombre_reference} mesures"
        )
    if _tolerance(avant) != _tolerance(apres):
        changements.append(_decrire_tolerance(apres))
    for exclu in apres.exclus:
        if exclu not in avant.exclus:
            changements.append(
                f"point du {exclu.point.date:%d/%m/%Y} exclu : {exclu.motif}"
            )
    gardes = {e.point for e in apres.exclus}
    for exclu in avant.exclus:
        if exclu.point not in gardes:
            changements.append(f"point du {exclu.point.date:%d/%m/%Y} réintégré")
    return changements


@dataclass(frozen=True)
class Choix:
    """Les réglages voulus pour une série, et la décision que l'utilisateur voyait."""

    serie: SerieSuivie
    reglages: Reglages
    en_vigueur: ReglagesEnregistres | None = None


def enregistrer_reglages(  # noqa: PLR0913 - chaque élément de la décision est nommé
    archive: Archive,
    serie: SerieSuivie,
    reglages: Reglages,
    auteur: str,
    motif: str = "",
    en_vigueur: ReglagesEnregistres | None = None,
    cache: CacheExtraits | None = None,
    confirmer: bool = False,
) -> ReglagesEnregistres | None:
    """Ajoute une décision au cahier et la renvoie ; None si rien ne change.

    Voir `enregistrer_choix`, qui fait de même pour plusieurs séries.
    """
    choix = Choix(serie, reglages, en_vigueur)
    decisions = enregistrer_choix(archive, [choix], auteur, motif, cache, confirmer)
    return decisions[0] if decisions else None


def enregistrer_choix(
    archive: Archive,
    choix: Sequence[Choix],
    auteur: str,
    motif: str = "",
    cache: CacheExtraits | None = None,
    confirmer: bool = False,
) -> list[ReglagesEnregistres]:
    """Ajoute au cahier une décision par série dont les réglages changent.

    `motif` complète la description écrite par le logiciel ; il est obligatoire pour
    réintégrer un point. La première décision d'une série s'enregistre toujours, même pour
    ne pas l'afficher : elle cesse alors d'être signalée comme nouvelle. `confirmer`
    enregistre aussi sans changement, pour accepter un centre et un σ recalculés.

    Tout est vérifié avant d'écrire. Si un autre PC a pris une décision depuis l'affichage,
    lève `ReglagesModifiesAilleurs` sans rien écrire.
    """
    auteur, motif = auteur.strip(), " ".join(motif.split())
    if not auteur:
        raise ValueError("Une décision porte le nom de son auteur.")
    a_ecrire = [
        (un_choix, changements)
        for un_choix in choix
        if (changements := _changements(un_choix, motif)) or confirmer
    ]
    if not a_ecrire:
        return []
    with archive.reserver_ecriture():
        # Relu une fois l'archive réservée : personne d'autre ne peut plus décider.
        actuelles = lire_series(archive, cache)
        decisions = [
            _decider(actuelles, un_choix, changements, auteur, motif)
            for un_choix, changements in a_ecrire
        ]
        for id_page, decision in decisions:
            _joindre(archive, id_page, decision)
    return [decision for _, decision in decisions]


def _changements(choix: Choix, motif: str) -> list[str]:
    """Ce qui change, en clair ; vide si rien ne change."""
    unite = choix.serie.unite
    reglages = dans_l_unite(choix.reglages, unite)
    if choix.en_vigueur is None:
        return decrire_changement(Reglages(unite), reglages) or ["non affichée"]
    avant = dans_l_unite(choix.en_vigueur.reglages, unite)
    reintegres = {e.point for e in avant.exclus} - {e.point for e in reglages.exclus}
    if reintegres and not motif:
        raise ValueError("Réintégrer un point demande un motif.")
    return decrire_changement(avant, reglages)


def _decider(
    actuelles: SeriesMachine,
    choix: Choix,
    changements: list[str],
    auteur: str,
    motif: str,
) -> tuple[str, ReglagesEnregistres]:
    """Prépare une décision, et donne la page où la joindre. N'écrit rien."""
    nom, en_vigueur = choix.serie.nom, choix.en_vigueur
    derniere = actuelles.en_vigueur(nom)
    if _identite(derniere) != _identite(en_vigueur):
        raise ReglagesModifiesAilleurs(
            f"Les réglages de « {nom} » ont été changés"
            + (f" par {derniere.auteur}" if derniere is not None else "")
            + " depuis leur affichage. Rien n'a été enregistré : refaire ce choix sur les "
            "réglages relus."
        )
    serie = actuelles.series.get(nom, choix.serie)
    reglages = dans_l_unite(choix.reglages, serie.unite)
    if en_vigueur is not None:
        # La nouvelle décision enregistre le centre d'aujourd'hui : s'il avait changé tout
        # seul, l'avertissement va disparaître, et l'historique doit le dire.
        if tracer(serie, en_vigueur.reglages, en_vigueur).reference_changee:
            changements = [
                *changements,
                f"centre et σ recalculés depuis le {en_vigueur.date:%d/%m/%Y} acceptés",
            ]
    carte = tracer(serie, reglages, None).carte
    decision = ReglagesEnregistres(
        serie=nom,
        rang=1 if derniere is None else derniere.rang + 1,
        reglages=reglages,
        auteur=auteur,
        date=datetime.now().astimezone(),
        motif=" ; ".join(changements or ["réglages confirmés"])
        + (f". {motif}" if motif else ""),
        centre=carte.centre,
        sigma=carte.sigma,
        nombre_obtenu=carte.nombre_reference,
    )
    return _page_de_reference(serie, carte), decision


def _identite(decision: ReglagesEnregistres | None) -> object:
    return None if decision is None else decision.identite


def _page_de_reference(serie: SerieSuivie, carte: CarteDeControle) -> str:
    """La page de la première mesure de référence ; à défaut, celle du premier point."""
    references = [
        point.page
        for point, retenu in zip(serie.points, carte.tableau["reference"], strict=True)
        if retenu
    ]
    return references[0] if references else serie.points[0].page


def _joindre(archive: Archive, id_page: str, decision: ReglagesEnregistres) -> None:
    contenu = vers_json(decision) | {
        "versions": versions_logiciels() | {"medphyssuivi": __version__}
    }
    base = f"{decision.date:%Y-%m-%dT%H-%M-%S}_{decision.serie}"
    suivis = archive.emplacement_page(id_page) / "pieces_jointes" / DOSSIER_SUIVIS
    nom, numero = base, 1
    while (suivis / nom).exists():  # deux décisions dans la même seconde
        numero += 1
        nom = f"{base}_{numero}"
    with tempfile.TemporaryDirectory(prefix="medphyssuivi_") as temporaire:
        fichier = Path(temporaire) / FICHIER_REGLAGES
        fichier.write_text(
            json.dumps(contenu, ensure_ascii=False, indent=1), encoding="utf-8"
        )
        archive.joindre_dossier(
            id_page,
            temporaire,
            f"{DOSSIER_SUIVIS}/{nom}",
            motif=f"Suivi de {decision.serie} : {decision.motif}",
            auteur=decision.auteur,
        )
