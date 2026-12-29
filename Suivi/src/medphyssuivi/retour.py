"""Retour d'un point au contrôle : son rapport PDF, et sa page dans MedPhysNotebook."""

import contextlib
import os
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from medphysanalysis.archivage import DOSSIER_ANALYSES
from medphystools import Archive
from medphystools.disque import chemin_affichable

from medphyssuivi.reglages import DOSSIER_SUIVIS
from medphyssuivi.series import Point

NOTEBOOK = "medphystools.interface.application"
_JOURNAL = "medphyssuivi_notebook_"
_LIGNES_JOURNAL = 6


@dataclass(frozen=True)
class Rapports:
    """Les PDF à proposer pour un point ; `raison` dit pourquoi il n'y en a pas."""

    fichiers: tuple[Path, ...] = ()
    raison: str = ""


def rapports_du_point(archive: Archive, point: Point) -> Rapports:
    """Le PDF du rapport de l'analyse ; à défaut, les PDF joints à la page."""
    if point.historique:
        return Rapports(raison="donnée historique, sans rapport")
    try:
        # Les figures du rapport, en PDF elles aussi, sont dans un sous-dossier.
        du_rapport = sorted((point.dossier / "rapport").glob("*.pdf"))
        if du_rapport:
            return Rapports(tuple(du_rapport))
        page = archive.lire_page(point.page)
    except (OSError, ValueError, KeyError):
        return Rapports(raison="page illisible")
    joints = [
        archive.emplacement_piece_jointe(page.id, piece.chemin)
        for piece in page.pieces_jointes
        if piece.chemin.lower().endswith(".pdf")
        # Les fichiers des analyses et du suivi ne sont pas des rapports joints à la page.
        and PurePosixPath(piece.chemin).parts[1]
        not in (DOSSIER_ANALYSES, DOSSIER_SUIVIS)
    ]
    presents = tuple(fichier for fichier in joints if fichier.is_file())
    if presents:
        return Rapports(presents)
    if joints:
        return Rapports(raison="PDF joint introuvable")
    return Rapports(raison="aucun PDF dans l'analyse ni dans la page")


def commande_notebook(archive: Archive, id_page: str) -> list[str]:
    """La commande qui ouvre MedPhysNotebook sur une page.

    Le Notebook est installé avec MedPhysSuivi : son Python est celui-ci.
    """
    python = Path(sys.executable)
    sans_console = python.with_name("pythonw.exe")
    if sys.platform == "win32" and sans_console.is_file():
        python = sans_console
    racine = os.path.abspath(chemin_affichable(archive.racine))
    return [str(python), "-m", NOTEBOOK, racine, "--page", id_page]


def _effacer_journaux() -> None:
    """Efface les journaux des lancements passés ; Windows garde ceux encore ouverts."""
    for journal in Path(tempfile.gettempdir()).glob(f"{_JOURNAL}*.txt"):
        with contextlib.suppress(OSError):
            journal.unlink()


class NotebookLance:
    """MedPhysNotebook lancé à part : il reste ouvert si MedPhysSuivi se ferme."""

    def __init__(self, commande: list[str]) -> None:
        _effacer_journaux()
        descripteur, journal = tempfile.mkstemp(prefix=_JOURNAL, suffix=".txt")
        self.journal = Path(journal)
        try:
            self.processus = subprocess.Popen(  # noqa: S603 - notre propre commande
                commande,
                stdin=subprocess.DEVNULL,
                stdout=descripteur,
                stderr=descripteur,
                # `python -m` cherche d'abord dans le dossier courant : on en donne un sûr.
                cwd=Path(commande[0]).parent,
                start_new_session=True,
            )
        finally:
            os.close(descripteur)

    def erreur(self) -> str:
        """Ce qui a arrêté le Notebook ; vide s'il tourne ou s'est fermé normalement."""
        if not self.processus.poll():
            return ""
        try:
            lignes = self.journal.read_text("utf-8", errors="replace").splitlines()
        except OSError:
            lignes = []
        return "MedPhysNotebook s'est arrêté sur une erreur.\n\n" + "\n".join(
            lignes[-_LIGNES_JOURNAL:]
        )
