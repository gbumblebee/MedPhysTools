"""Fabrique la démonstration de MedPhysSuivi : un registre de trois machines fictives.

L'activimètre a dix mesures historiques puis trois contrôles analysés, dont le premier est
validé et les autres en brouillon. Le scanner a un cahier encore vide, et le cahier
de l'accélérateur manque, comme si son partage réseau était débranché.

Usage, depuis le dossier Suivi :

    uv run python exemples/creer_demo.py                  # crée ~/Demo_MedPhysSuivi
    uv run python exemples/creer_demo.py /chemin/Demo     # ou là où l'on veut
"""

import importlib.util
import shutil
import sys
from datetime import date, datetime
from pathlib import Path
from types import ModuleType

from medphystools import Archive
from medphystools.donnees_historiques import creer_page_historique, lire_historique

from medphyssuivi.registre import Machine, ajouter_machine, creer_registre

SITE = "CHU de démonstration"
AUTEUR = "G. Démo"
EXEMPLES_ANALYSIS = Path(__file__).parents[2] / "Analysis" / "exemples"
HISTORIQUE = EXEMPLES_ANALYSIS / "historique_activimetre.csv"
ACTIVIMETRE = Machine(
    nom="Activimètre 1",
    service="Médecine nucléaire",
    cahier="archives/activimetre_1",
    identifiant="chu-demo.medecine-nucleaire.activimetre.fictif-a1.0001",
)
SCANNER = Machine(
    nom="Scanner 1",
    service="Radiologie",
    cahier="archives/scanner_1",
    identifiant="chu-demo.radiologie.scanner.fictif-ct.0002",
)
ACCELERATEUR = Machine(
    nom="Accélérateur 1",
    service="Radiothérapie",
    cahier="archives/accelerateur_1",
    identifiant="chu-demo.radiotherapie.accelerateur.fictif-l1.0003",
)


def _demo_analysis() -> ModuleType:
    """La démonstration de MedPhysAnalysis, qui sait fabriquer des contrôles d'activimètre."""
    description = importlib.util.spec_from_file_location(
        "creer_demo_analysis", EXEMPLES_ANALYSIS / "creer_demo.py"
    )
    module = importlib.util.module_from_spec(description)
    description.loader.exec_module(module)
    return module


def _controles_activimetre(archive: Archive, scripts: Path) -> None:
    """Trois contrôles de linéarité, analysés et enregistrés comme par l'utilisateur."""
    demo = _demo_analysis()
    shutil.copytree(demo.SCRIPTS, scripts, ignore=shutil.ignore_patterns("__pycache__"))
    pages = [
        demo._page_linearite(
            archive,
            datetime(2026, mois, jour, 9, 0, tzinfo=demo.PARIS),
            graine,
            activite,
            aberrant,
            fond=graine == 1,
        )
        for mois, jour, graine, activite, aberrant in (
            (10, 15, 1, 98.4, None),
            (11, 14, 2, 102.1, None),
            (12, 12, 3, 100.7, 4),
        )
    ]
    demo._enregistrer_linearites(archive, scripts, pages, rapports=False)
    archive.valider_page(pages[0])


def creer_demo(destination: str | Path) -> Path:
    """Crée le registre et les cahiers ; renvoie le chemin du registre."""
    destination = Path(destination).expanduser()
    if destination.exists() and any(destination.iterdir()):
        raise FileExistsError(f"« {destination} » existe déjà et n'est pas vide.")
    destination.mkdir(parents=True, exist_ok=True)
    registre = destination / "machines.toml"
    creer_registre(registre, SITE)
    for machine in (ACTIVIMETRE, SCANNER, ACCELERATEUR):
        ajouter_machine(registre, machine)
        if machine == ACCELERATEUR:
            continue
        archive = Archive.creer(
            destination / machine.cahier, SITE, AUTEUR, date(2025, 1, 1)
        )
        archive.declarer_machine(machine.identifiant)
        if machine == ACTIVIMETRE:
            donnees = lire_historique(HISTORIQUE)
            creer_page_historique(archive, donnees, AUTEUR, machine.identifiant)
            _controles_activimetre(archive, destination / "analysis_scripts")
    return registre


if __name__ == "__main__":
    cible = (
        Path(sys.argv[1]) if len(sys.argv) > 1 else Path.home() / "Demo_MedPhysSuivi"
    )
    print(f"Registre : {creer_demo(cible)}")  # noqa: T201
