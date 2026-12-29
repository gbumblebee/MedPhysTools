"""Bilan de suivi : commentaires, brouillon, et page enregistrée dans le cahier.

Un bilan porte sur une ou plusieurs machines. Le PDF complet peut être exporté ; chaque
cahier, lui, ne reçoit que la section de sa machine. La mise en forme est dans
`bilan_latex.py`, l'écriture dans les cahiers dans `bilan_enregistrement.py`.
"""

import csv
import getpass
import json
import math
import re
from collections.abc import Collection, Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path
from typing import Any

from medphysanalysis.execution import DOSSIER_TRAVAIL, versions_logiciels
from medphystools import Archive
from medphystools.disque import chemin_affichable, ecrire_atomique

from medphyssuivi import __version__
from medphyssuivi.dessin import Periode, etendue, positions_visibles
from medphyssuivi.etat import (
    LIBELLES,
    Niveau,
    etat_des_grandeurs,
    juger,
    niveau_du_point,
)
from medphyssuivi.registre import Machine
from medphyssuivi.reglages import CarteSuivie, ReglagesEnregistres, vers_json
from medphyssuivi.series import SeriesMachine, SerieSuivie

FORMAT_BROUILLON = 1


class BilanImpossible(ValueError):
    """Le bilan n'a pas pu être composé : rien n'a été enregistré."""


@dataclass(frozen=True)
class Commentaire:
    """Un commentaire écrit par quelqu'un, à une date."""

    texte: str
    auteur: str
    date: datetime


@dataclass(frozen=True)
class GrandeurDuBilan:
    """Une grandeur retenue : sa carte, la décision en vigueur et ce qu'on en dit."""

    serie: SerieSuivie
    suivie: CarteSuivie
    decision: ReglagesEnregistres
    commentaire: Commentaire | None = None

    @property
    def libelle(self) -> str:
        return self.serie.libelle or self.serie.nom


@dataclass(frozen=True)
class SectionBilan:
    """La partie d'un bilan qui concerne une machine.

    `a_signaler` liste ce que le bilan ne montre pas ou n'a pas pu lire.
    """

    machine: Machine
    archive: Archive
    grandeurs: tuple[GrandeurDuBilan, ...]
    a_signaler: tuple[str, ...] = ()


@dataclass(frozen=True)
class Bilan:
    """Un bilan prêt à composer. `periode` à None : toutes les mesures."""

    site: str
    auteur: str
    sections: tuple[SectionBilan, ...]
    periode: Periode | None = None
    date: datetime = field(default_factory=lambda: datetime.now().astimezone())

    @property
    def titre(self) -> str:
        return f"Bilan de suivi du {self.date:%d/%m/%Y}"

    @property
    def sans_commentaire(self) -> list[str]:
        """Les grandeurs laissées sans commentaire : à signaler, sans rien empêcher."""
        plusieurs = len(self.sections) > 1
        return [
            f"{s.machine.nom} : {g.libelle}" if plusieurs else g.libelle
            for s in self.sections
            for g in s.grandeurs
            if g.commentaire is None
        ]


def preparer_section(
    machine: Machine,
    archive: Archive,
    series: SeriesMachine,
    commentaires: Mapping[str, Commentaire] | None = None,
    non_retenues: Collection[str] = (),
    probleme: str = "",
) -> SectionBilan:
    """Réunit les grandeurs affichées d'une machine, sauf celles qu'on n'a pas retenues.

    Ce qui manque au bilan y est écrit : grandeur non retenue, impossible à tracer, ou page
    illisible.
    """
    commentaires = commentaires or {}
    _, avertissements = etat_des_grandeurs(series)
    grandeurs = []
    ecartees = []
    for nom, serie in series.series.items():
        decision = series.en_vigueur(nom)
        if decision is None or not decision.reglages.affichee:
            continue
        if nom in non_retenues:
            ecartees.append(serie.libelle or nom)
            continue
        try:
            suivie = series.carte(nom)
        except ValueError:
            continue  # expliqué par `avertissements`
        grandeurs.append(
            GrandeurDuBilan(serie, suivie, decision, commentaires.get(nom))
        )
    a_signaler = [probleme] if probleme else []
    if ecartees:
        a_signaler.append(
            "Grandeurs suivies mais non retenues dans ce bilan : "
            + ", ".join(ecartees)
            + "."
        )
    a_signaler += [*avertissements, *series.problemes]
    return SectionBilan(machine, archive, tuple(grandeurs), tuple(a_signaler))


# --- Ce que disent les mesures ------------------------------------------------------------------


@dataclass(frozen=True)
class Constat:
    """Ce que montrent les mesures d'une grandeur pendant la période du bilan.

    L'état est celui de la dernière mesure non exclue de la période ; `position` est None s'il
    n'y en a pas. Les limites, elles, viennent toujours de toute la série.
    """

    niveau: Niveau
    position: int | None
    niveaux: Mapping[Niveau, int]
    exclus: int
    brouillons: int

    @property
    def mesures(self) -> int:
        return sum(self.niveaux.values()) + self.exclus


def constater(grandeur: GrandeurDuBilan, periode: Periode | None) -> Constat:
    """Compte les mesures de la période, par état."""
    serie, suivie = grandeur.serie, grandeur.suivie
    visibles = positions_visibles(serie, periode)
    niveau, position = juger(suivie, visibles)
    juges = [
        niveau_du_point(suivie, i)
        for i in visibles
        if i not in suivie.positions_exclues
    ]
    return Constat(
        niveau=niveau,
        position=position,
        niveaux={n: juges.count(n) for n in sorted(set(juges))},
        exclus=len(visibles) - len(juges),
        brouillons=sum(serie.points[i].brouillon for i in visibles),
    )


def ecrire_nombre(valeur: float, ecart: float = math.nan) -> str:
    """Un nombre à la française, arrondi au deuxième chiffre significatif de `ecart`."""
    if not math.isfinite(valeur):
        return "—"
    if not math.isfinite(ecart) or ecart <= 0:
        texte = f"{valeur:.6g}"
    else:
        rang = math.floor(math.log10(ecart))
        if rang < -5 or max(abs(valeur), ecart) >= 1e6:
            chiffres = 1
            if valeur:
                chiffres = max(math.floor(math.log10(abs(valeur))) - rang + 1, 1)
            texte = f"{valeur:.{min(chiffres, 15)}e}"
        else:
            texte = f"{round(valeur, 1 - rang):.{max(1 - rang, 0)}f}"
    return texte.replace(".", ",").replace("-", "−")


def ecrire_mesure(valeur: float, u: float, k: float = 2.0) -> str:
    """Une valeur avec U = k·u, si l'incertitude est connue."""
    elargie = k * u
    if not math.isfinite(elargie) or elargie <= 0:
        return ecrire_nombre(valeur)
    return f"{ecrire_nombre(valeur, elargie)} ± {ecrire_nombre(elargie, elargie)}"


def ecrire_periode(bilan: Bilan) -> str:
    if bilan.periode is not None:
        debut, fin = bilan.periode
        return f"du {debut:%d/%m/%Y} au {fin:%d/%m/%Y}"
    dates = [
        p.date for s in bilan.sections for g in s.grandeurs for p in g.serie.points
    ]
    if not dates:
        return "toutes les mesures"
    return f"toutes les mesures, du {min(dates):%d/%m/%Y} au {max(dates):%d/%m/%Y}"


def periode_tracee(bilan: Bilan) -> Periode | None:
    """La période de l'axe des dates, la même pour toutes les cartes du bilan."""
    return bilan.periode or etendue(
        [g.serie for s in bilan.sections for g in s.grandeurs]
    )


# --- Brouillon ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class Brouillon:
    """Un bilan commencé : commentaires par grandeur, et grandeurs qu'on ne retient pas."""

    commentaires: Mapping[str, Commentaire] = field(default_factory=dict)
    non_retenues: frozenset[str] = frozenset()


def chemin_brouillon(archive: Archive) -> Path:
    """Le brouillon de l'utilisateur, dans le dossier du cahier que Git ne suit pas.

    Chacun a le sien : deux personnes ne s'effacent pas leurs commentaires.
    """
    utilisateur = re.sub(r"[^\w-]+", "_", getpass.getuser())
    return archive.racine / DOSSIER_TRAVAIL / f"bilan_suivi_{utilisateur}.json"


def lire_brouillon(archive: Archive) -> Brouillon:
    """Le brouillon gardé, vide s'il n'y en a pas. Lève `ValueError` s'il est abîmé."""
    chemin = chemin_brouillon(archive)
    try:
        texte = chemin.read_text(encoding="utf-8")
    except FileNotFoundError:
        return Brouillon()
    try:
        contenu = json.loads(texte)
        if contenu["format"] != FORMAT_BROUILLON:
            raise ValueError("format inconnu")
        return Brouillon(
            {
                nom: Commentaire(
                    c["texte"], c["auteur"], datetime.fromisoformat(c["date"])
                )
                for nom, c in contenu["commentaires"].items()
            },
            frozenset(contenu["non_retenues"]),
        )
    except (ValueError, KeyError, TypeError, AttributeError) as erreur:
        # Mis de côté : le prochain brouillon ne doit pas l'effacer.
        garde = chemin.with_suffix(".illisible")
        chemin.replace(garde)
        raise ValueError(
            f"Le brouillon du bilan est illisible ; il est gardé dans « "
            f"{chemin_affichable(garde)} »."
        ) from erreur


def garder_brouillon(archive: Archive, brouillon: Brouillon) -> None:
    """Écrit le brouillon ; un brouillon vide n'en laisse pas."""
    if not brouillon.commentaires and not brouillon.non_retenues:
        effacer_brouillon(archive)
        return
    contenu = {
        "format": FORMAT_BROUILLON,
        "commentaires": {
            nom: _commentaire_en_json(c) for nom, c in brouillon.commentaires.items()
        },
        "non_retenues": sorted(brouillon.non_retenues),
    }
    chemin = chemin_brouillon(archive)
    chemin.parent.mkdir(exist_ok=True)
    ecrire_atomique(chemin, json.dumps(contenu, ensure_ascii=False, indent=1))


def effacer_brouillon(archive: Archive) -> None:
    chemin_brouillon(archive).unlink(missing_ok=True)


def _commentaire_en_json(commentaire: Commentaire) -> dict[str, str]:
    return {
        "texte": commentaire.texte,
        "auteur": commentaire.auteur,
        "date": commentaire.date.isoformat(timespec="seconds"),
    }


# --- Fichiers joints ----------------------------------------------------------------------------

_COLONNES = (
    # Les six premières sont celles d'un import de données historiques.
    "date",
    "grandeur",
    "valeur",
    "u",
    "unite",
    "commentaire",
    "statut",
    "dans_la_periode",
    "reference",
    "motif_exclusion",
    "page",
    "statut_page",
    "version_script",
)


def ecrire_points(chemin: Path, section: SectionBilan, periode: Periode | None) -> None:
    """Le CSV des points : toute la série, car les limites en viennent."""
    with chemin.open("w", encoding="utf-8-sig", newline="") as fichier:
        sortie = csv.writer(fichier, delimiter=";")
        sortie.writerow(_COLONNES)
        for grandeur in section.grandeurs:
            serie, suivie = grandeur.serie, grandeur.suivie
            visibles = set(positions_visibles(serie, periode))
            for i, point in enumerate(serie.points):
                exclu = i in suivie.positions_exclues
                sortie.writerow(
                    [
                        point.date.isoformat(),
                        serie.nom,
                        repr(point.valeur) if math.isfinite(point.valeur) else "",
                        repr(point.u) if math.isfinite(point.u) else "",
                        serie.unite,
                        point.commentaire,
                        "exclu" if exclu else niveau_du_point(suivie, i).name.lower(),
                        "oui" if i in visibles else "non",
                        "oui" if suivie.carte.tableau["reference"].iloc[i] else "non",
                        suivie.positions_exclues.get(i, ""),
                        point.page,
                        point.statut,
                        point.version,
                    ]
                )


def decrire_bilan(bilan: Bilan, section: SectionBilan) -> dict[str, Any]:
    """Tout ce qui a servi au bilan d'une machine, pour pouvoir le refaire."""

    def grandeur_en_json(grandeur: GrandeurDuBilan) -> dict[str, Any]:
        carte, commentaire = grandeur.suivie.carte, grandeur.commentaire
        return {
            "decision": vers_json(grandeur.decision),
            "centre": carte.centre if math.isfinite(carte.centre) else None,
            "sigma": carte.sigma if math.isfinite(carte.sigma) else None,
            "commentaire": None
            if commentaire is None
            else _commentaire_en_json(commentaire),
        }

    return {
        "format": 1,
        "date": bilan.date.isoformat(timespec="seconds"),
        "auteur": bilan.auteur,
        "machine": section.machine.nom,
        "periode": None
        if bilan.periode is None
        else [d.isoformat(timespec="seconds") for d in bilan.periode],
        "grandeurs": {g.serie.nom: grandeur_en_json(g) for g in section.grandeurs},
        "a_signaler": list(section.a_signaler),
        "versions": versions_logiciels() | {"medphyssuivi": __version__},
    }


# --- Textes ---------------------------------------------------------------------------------


def signer(bilan: Bilan) -> Bilan:
    """Donne l'auteur du bilan aux commentaires écrits avant que son nom le soit."""

    def signee(grandeur: GrandeurDuBilan) -> GrandeurDuBilan:
        commentaire = grandeur.commentaire
        if commentaire is None or commentaire.auteur:
            return grandeur
        return replace(
            grandeur, commentaire=replace(commentaire, auteur=bilan.auteur.strip())
        )

    return replace(
        bilan,
        auteur=bilan.auteur.strip(),
        sections=tuple(
            replace(s, grandeurs=tuple(signee(g) for g in s.grandeurs))
            for s in bilan.sections
        ),
    )


def ecrire_notes(section: SectionBilan, periode: Periode | None) -> str:
    """Les commentaires en texte simple, pour les lire dans le cahier sans ouvrir le PDF."""
    morceaux = []
    for grandeur in section.grandeurs:
        constat, commentaire = constater(grandeur, periode), grandeur.commentaire
        etat = "aucune mesure jugée dans la période"
        if constat.position is not None:
            point = grandeur.serie.points[constat.position]
            etat = (
                f"{LIBELLES[constat.niveau]}, dernière mesure du {point.date:%d/%m/%Y}"
            )
        texte = "Sans commentaire."
        if commentaire is not None:
            texte = f"{commentaire.texte}\n— {signature(commentaire)}"
        morceaux.append(f"{grandeur.libelle} ({etat})\n{texte}")
    return "\n\n".join([*morceaux, *section.a_signaler])


def signature(commentaire: Commentaire) -> str:
    quand = commentaire.date.astimezone()
    return f"{commentaire.auteur or 'auteur non indiqué'}, le {quand:%d/%m/%Y}"


def nettoyer_commentaire(texte: str, auteur: str) -> Commentaire | None:
    """Un commentaire écrit maintenant ; None si le texte est vide."""
    texte = texte.strip()
    if not texte:
        return None
    return Commentaire(texte, auteur.strip(), datetime.now().astimezone())
