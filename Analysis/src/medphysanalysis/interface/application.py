"""Point d'entrée de l'application : commande `medphysanalysis [archive] [dossier des scripts]`."""

import ctypes
import sys
from pathlib import Path

from medphystools.interface.ramasse_miettes import assurer_ramasse_miettes_principal
from medphystools.interface.theme import appliquer_theme
from medphystools.verrou import nommer_logiciel
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from medphysanalysis.interface import preferences
from medphysanalysis.interface.fenetre import demarrer

# Le logo est refait à partir de logo.svg par ../Notebook/outils/generer_logo.py.
DOSSIER_RESSOURCES = Path(__file__).parent / "ressources"
LOGO = DOSSIER_RESSOURCES / "logo.png"


def main() -> int:
    """Lance l'application sur l'archive et le dossier des scripts donnés, ou retenus."""
    nommer_logiciel("MedPhysAnalysis")
    application = QApplication(sys.argv)
    application.setApplicationName("MedPhysAnalysis")
    application.setDesktopFileName("medphysanalysis")
    application.setWindowIcon(QIcon(str(LOGO)))
    if sys.platform == "win32":
        # Windows regroupe sinon la fenêtre sous l'icône de python.exe dans la barre des tâches.
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("medphysanalysis")
    appliquer_theme(application, preferences.lire("theme") or "clair")
    assurer_ramasse_miettes_principal()
    fenetre = demarrer(application.arguments()[1:])
    fenetre.showMaximized()
    return application.exec()


if __name__ == "__main__":
    sys.exit(main())
