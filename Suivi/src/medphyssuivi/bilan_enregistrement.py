"""Enregistre un bilan de suivi : une page en brouillon par cahier, et le PDF complet exporté.

pieces_jointes/bilan/
  bilan.pdf, bilan.tex, figures/    le document, ses sources et ses graphes
  points.csv                        toutes les mesures des grandeurs retenues
  reglages.json                     réglages, commentaires, période, versions
"""

import contextlib
import json
import shutil
import tempfile
from dataclasses import dataclass, replace
from pathlib import Path

from medphystools.edition import modifier_champs, nouvelle_page
from medphystools.page import OngletNotes

from medphyssuivi.bilan import (
    Bilan,
    BilanImpossible,
    decrire_bilan,
    ecrire_notes,
    ecrire_periode,
    ecrire_points,
    effacer_brouillon,
    signer,
)
from medphyssuivi.bilan_latex import composer
from medphyssuivi.extraits import en_une_ligne
from medphyssuivi.registre import Machine

TAG_BILAN = "bilan-suivi"
DOSSIER_BILAN = "bilan"
_INUTILES = shutil.ignore_patterns("*.aux", "*.log", "*.out")


@dataclass(frozen=True)
class PageEnregistree:
    """Ce qu'est devenue la section d'une machine : une page, ou une erreur."""

    machine: Machine
    page: str = ""
    erreur: str = ""


@dataclass(frozen=True)
class BilanEnregistre:
    """Le résultat d'un enregistrement, machine par machine."""

    pages: tuple[PageEnregistree, ...]
    export: Path | None = None
    avertissements: tuple[str, ...] = ()


def enregistrer_bilan(
    bilan: Bilan,
    mise_en_page: Path | None = None,
    dossier_export: Path | None = None,
) -> BilanEnregistre:
    """Crée une page de bilan, en brouillon, dans le cahier de chaque machine.

    `dossier_export` reçoit le PDF complet. Tous les PDF sont composés avant la première
    écriture : si l'un échoue, `BilanImpossible` est levée et rien n'est enregistré. Ensuite,
    un cahier qui refuse la page n'empêche pas les autres de la recevoir. Le brouillon d'un
    cahier est effacé une fois sa page créée.
    """
    if not bilan.auteur.strip():
        raise BilanImpossible("Un bilan porte le nom de son auteur.")
    bilan = signer(bilan)
    if not bilan.sections:
        raise BilanImpossible("Aucune machine dans ce bilan.")
    for section in bilan.sections:
        if not section.grandeurs:
            raise BilanImpossible(
                f"« {section.machine.nom} » : aucune grandeur retenue."
            )
    with tempfile.TemporaryDirectory(
        prefix="medphyssuivi_bilan_", ignore_cleanup_errors=True
    ) as temporaire:
        travail = Path(temporaire)
        avertissements: list[str] = []
        seuls = [replace(bilan, sections=(s,)) for s in bilan.sections]
        for rang, seul in enumerate(seuls):
            compose = composer(seul, travail / str(rang), mise_en_page)
            avertissements += compose.avertissements
        export = None
        if dossier_export is not None:
            complet = travail / "0"
            if len(seuls) > 1:
                complet = travail / "complet"
                composer(bilan, complet, mise_en_page)
            export = _exporter(complet / "bilan.pdf", dossier_export, bilan)
        pages = []
        for rang, seul in enumerate(seuls):
            section = seul.sections[0]
            try:
                page = _creer_page(seul, travail / str(rang))
                pages.append(PageEnregistree(section.machine, page))
                # Un brouillon resté là ne fait que se rouvrir au prochain bilan.
                with contextlib.suppress(OSError):
                    effacer_brouillon(section.archive)
            except Exception as erreur:  # noqa: BLE001 - les autres cahiers continuent
                raison = en_une_ligne(erreur)
                pages.append(PageEnregistree(section.machine, erreur=raison))
    return BilanEnregistre(tuple(pages), export, tuple(dict.fromkeys(avertissements)))


def _exporter(pdf: Path, dossier: Path, bilan: Bilan) -> Path:
    """Copie le PDF dans un dossier choisi, sans remplacer un fichier existant."""
    base = f"Bilan_de_suivi_{bilan.date:%Y-%m-%d}"
    nom, numero = f"{base}.pdf", 1
    while (dossier / nom).exists():
        numero += 1
        nom = f"{base}_{numero}.pdf"
    try:
        shutil.copyfile(pdf, dossier / nom)
    except OSError as erreur:
        raise BilanImpossible(
            f"Le PDF ne peut pas être écrit dans « {dossier} » : "
            f"{erreur.strerror or erreur}. Rien n'a été enregistré."
        ) from erreur
    return dossier / nom


def _creer_page(bilan: Bilan, compose: Path) -> str:
    """Crée la page d'une machine, avec le dossier composé en pièces jointes."""
    (section,) = bilan.sections
    archive, identifiant = section.archive, section.machine.identifiant
    joint = compose.with_name(f"{compose.name}_joint")
    shutil.copytree(compose, joint, ignore=_INUTILES)
    ecrire_points(joint / "points.csv", section, bilan.periode)
    (joint / "reglages.json").write_text(
        json.dumps(decrire_bilan(bilan, section), ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    page = nouvelle_page(
        archive,
        bilan.titre,
        bilan.date,
        bilan.auteur,
        identifiant if identifiant in archive.configuration.machines else None,
        (TAG_BILAN,),
        f"Bilan de « {section.machine.nom} », {ecrire_periode(bilan)}. "
        f"PDF : pièce jointe {DOSSIER_BILAN}/bilan.pdf.",
    )
    notes = OngletNotes(
        id="onglet_1",
        type="notes",
        titre="Commentaires",
        texte=ecrire_notes(section, bilan.periode),
    )
    page = modifier_champs(page, onglets=[notes])
    with archive.reserver_ecriture():
        archive.creer_page(page)
        try:
            archive.joindre_dossier(page.id, joint, DOSSIER_BILAN, auteur=bilan.auteur)
        except BaseException:
            # Une page de bilan sans son PDF ferait croire à un bilan complet.
            archive.supprimer_page(page.id, auteur=bilan.auteur)
            raise
    return page.id
