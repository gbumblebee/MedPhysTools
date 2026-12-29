"""Enregistre dans le cahier les réglages d'un suivi, sans rien y modifier d'autre.

Chaque décision ajoute un dossier de pièces jointes à la page de la première mesure de
référence :

    pieces_jointes/suivis/2026-12-29T10-02-15_activimetre_linearite.ecart_max/suivi.json
"""

import json
import tempfile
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
from medphyssuivi.series import SerieSuivie, lire_series


class ReglagesModifiesAilleurs(ValueError):
    """Un autre PC a enregistré une décision pour cette grandeur entre-temps."""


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
    if (avant.tolerance, avant.cible, avant.source) != (
        apres.tolerance,
        apres.cible,
        apres.source,
    ):
        if apres.tolerance is None:
            changements.append("sans tolérance")
        else:
            autour = "du centre" if apres.cible is None else f"de {apres.cible:g}"
            source = f" ({apres.source})" if apres.source else ""
            changements.append(
                f"tolérance de {apres.tolerance:g} {apres.unite} autour {autour}{source}"
            )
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


def enregistrer_reglages(  # noqa: PLR0913 - chaque élément de la décision est nommé
    archive: Archive,
    serie: SerieSuivie,
    reglages: Reglages,
    auteur: str,
    motif: str = "",
    en_vigueur: ReglagesEnregistres | None = None,
    cache: CacheExtraits | None = None,
) -> ReglagesEnregistres | None:
    """Ajoute une décision au cahier et la renvoie ; None si rien ne change.

    `motif` complète la description écrite par le logiciel ; il est obligatoire pour
    réintégrer un point. `en_vigueur` est la décision que l'utilisateur voyait : si un autre
    PC en a enregistré une depuis, lève `ReglagesModifiesAilleurs` sans rien écrire.
    """
    auteur, motif = auteur.strip(), " ".join(motif.split())
    if not auteur:
        raise ValueError("Une décision porte le nom de son auteur.")
    reglages = dans_l_unite(reglages, serie.unite)
    avant = (
        Reglages(serie.unite)
        if en_vigueur is None
        else dans_l_unite(en_vigueur.reglages, serie.unite)
    )
    changements = decrire_changement(avant, reglages)
    if not changements:
        return None
    if {e.point for e in avant.exclus} - {e.point for e in reglages.exclus}:
        if not motif:
            raise ValueError("Réintégrer un point demande un motif.")

    with archive.reserver_ecriture():
        # Relu une fois l'archive réservée : personne d'autre ne peut plus décider.
        actuelles = lire_series(archive, cache)
        decisions = actuelles.reglages.get(serie.nom, ())
        derniere = decisions[-1] if decisions else None
        if _identite(derniere) != _identite(en_vigueur):
            raise ReglagesModifiesAilleurs(
                f"Les réglages de « {serie.nom} » ont été changés"
                + (f" par {derniere.auteur}" if derniere is not None else "")
                + " depuis leur affichage. Rien n'a été enregistré : relire la machine, "
                "puis refaire ce choix."
            )
        serie = actuelles.series.get(serie.nom, serie)
        carte = tracer(serie, reglages, None).carte
        maintenant = datetime.now().astimezone()
        decision = ReglagesEnregistres(
            serie=serie.nom,
            rang=1 if derniere is None else derniere.rang + 1,
            reglages=reglages,
            auteur=auteur,
            date=maintenant,
            motif=" ; ".join(changements) + (f". {motif}" if motif else ""),
            centre=carte.centre,
            sigma=carte.sigma,
            nombre_obtenu=carte.nombre_reference,
        )
        _joindre(archive, _page_de_reference(serie, carte), decision)
    return decision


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
