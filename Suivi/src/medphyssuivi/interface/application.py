"""Point d'entrée de l'application : commande `medphyssuivi [registre]`."""

import ctypes
import sys
from pathlib import Path

from medphystools.interface.theme import appliquer_theme
from medphystools.verrou import nommer_logiciel
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from medphyssuivi.interface import preferences
from medphyssuivi.interface.fenetre import demarrer

# Le logo est refait à partir de logo.svg par ../Notebook/outils/generer_logo.py.
LOGO = Path(__file__).parent / "ressources" / "logo.png"


def main() -> int:
    """Lance l'application sur le registre donné, ou sur le dernier ouvert."""
    nommer_logiciel("MedPhysSuivi")
    application = QApplication(sys.argv)
    application.setApplicationName("MedPhysSuivi")
    application.setDesktopFileName("medphyssuivi")
    application.setWindowIcon(QIcon(str(LOGO)))
    if sys.platform == "win32":
        # Windows regroupe sinon la fenêtre sous l'icône de python.exe.
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("medphyssuivi")
    appliquer_theme(application, preferences.lire("theme") or "clair")
    fenetre = demarrer(application.arguments()[1:])
    fenetre.showMaximized()
    return application.exec()


if __name__ == "__main__":
    sys.exit(main())
