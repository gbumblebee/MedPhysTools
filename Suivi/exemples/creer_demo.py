"""Fabrique la démonstration de MedPhysSuivi : un registre de trois machines fictives.

L'activimètre a des mesures historiques, le scanner un cahier encore vide, et le cahier de
l'accélérateur manque, comme si son partage réseau était débranché.

Usage, depuis le dossier Suivi :

    uv run python exemples/creer_demo.py                  # crée ~/Demo_MedPhysSuivi
    uv run python exemples/creer_demo.py /chemin/Demo     # ou là où l'on veut
"""

import sys
from datetime import date
from pathlib import Path

from medphystools import Archive
from medphystools.donnees_historiques import creer_page_historique, lire_historique

from medphyssuivi.registre import Machine, ajouter_machine, creer_registre

SITE = "CHU de démonstration"
AUTEUR = "G. Démo"
HISTORIQUE = (
    Path(__file__).parents[2] / "Analysis" / "exemples" / "historique_activimetre.csv"
)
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
    return registre


if __name__ == "__main__":
    cible = (
        Path(sys.argv[1]) if len(sys.argv) > 1 else Path.home() / "Demo_MedPhysSuivi"
    )
    print(f"Registre : {creer_demo(cible)}")  # noqa: T201
