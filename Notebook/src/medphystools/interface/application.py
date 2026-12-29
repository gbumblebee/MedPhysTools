"""Point d'entrée de l'application : commande `medphysnotebook [archive] [--page id]`."""

import argparse
import ctypes
import sys
from pathlib import Path

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from medphystools.interface.fenetre import FenetrePrincipale
from medphystools.interface.ramasse_miettes import assurer_ramasse_miettes_principal
from medphystools.interface.theme import appliquer_theme
from medphystools.verrou import nommer_logiciel

DOSSIER_RESSOURCES = Path(__file__).parent / "ressources"
LOGO = DOSSIER_RESSOURCES / "logo.png"


def donner_son_identite(application: QApplication) -> None:
    """Donne au logiciel son logo, dans sa fenêtre et dans la liste des applications.

    Sans son propre identifiant, Windows le rangerait sous l'icône de Python.
    """
    application.setApplicationName("MedPhysNotebook")
    application.setDesktopFileName("medphysnotebook")
    application.setWindowIcon(QIcon(str(LOGO)))
    if sys.platform == "win32":
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("medphysnotebook")


def lire_arguments(arguments: list[str]) -> argparse.Namespace:
    """L'archive à ouvrir et la page à montrer, toutes deux facultatives."""
    lecteur = argparse.ArgumentParser(prog="medphysnotebook")
    lecteur.add_argument(
        "archive", nargs="?", help="dossier de l'archive ; sinon, la dernière ouverte"
    )
    lecteur.add_argument("--page", help="identifiant de la page à montrer")
    return lecteur.parse_args(arguments)


def main() -> int:
    """Lance l'application, sur l'archive passée en argument ou sur la dernière ouverte."""
    nommer_logiciel("MedPhysNotebook")
    application = QApplication(sys.argv)
    donner_son_identite(application)
    appliquer_theme(application)
    assurer_ramasse_miettes_principal()

    fenetre = FenetrePrincipale()
    arguments = lire_arguments(application.arguments()[1:])
    if arguments.archive:
        # PowerShell ne remplace pas `~` par le dossier personnel : on le fait ici.
        ouverte = fenetre.ouvrir_archive(str(Path(arguments.archive).expanduser()))
    else:
        ouverte = fenetre.ouvrir_derniere_archive()
    fenetre.showMaximized()
    if ouverte and arguments.page:
        fenetre.montrer_page(arguments.page)
    return application.exec()


if __name__ == "__main__":
    sys.exit(main())
