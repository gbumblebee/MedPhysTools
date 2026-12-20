"""Refait les logos à partir de `logo.svg` : uv run python outils/generer_logo.py [dossier].

Sans argument, le dossier est celui des ressources de MedPhysNotebook ; MedPhysAnalysis
donne le sien (`src/medphysanalysis/interface/ressources`).

L'application lit `logo.png`, le raccourci Windows `logo.ico` et l'application Mac
`logo.icns`. Pour changer de logo,
remplacer `logo.svg` puis lancer ce script. Pillow vient avec matplotlib.
"""

import io
import os
import sys
from pathlib import Path

from PIL import Image

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt  # noqa: E402
from PySide6.QtGui import QGuiApplication, QImage, QPainter  # noqa: E402
from PySide6.QtSvg import QSvgRenderer  # noqa: E402

DOSSIER = (
    Path(__file__).parent.parent / "src" / "medphystools" / "interface" / "ressources"
)
TAILLES_ICO = (16, 24, 32, 48, 64, 128, 256)


def rendre(moteur: QSvgRenderer, cote: int) -> Image.Image:
    image = QImage(cote, cote, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    peintre = QPainter(image)
    moteur.render(peintre)
    peintre.end()
    octets = QByteArray()
    tampon = QBuffer(octets)
    tampon.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(tampon, "PNG")
    return Image.open(io.BytesIO(bytes(octets)))


def main() -> None:
    dossier = Path(sys.argv[1]) if len(sys.argv) > 1 else DOSSIER
    _application = QGuiApplication([])
    moteur = QSvgRenderer(str(dossier / "logo.svg"))
    if not moteur.isValid():
        raise SystemExit("logo.svg est illisible.")
    rendre(moteur, 512).save(dossier / "logo.png")
    rendre(moteur, 256).save(dossier / "logo.ico", sizes=[(t, t) for t in TAILLES_ICO])
    # Pillow tire du 1024 px toutes les tailles d'une icône Mac, de 16 à 1024 px.
    rendre(moteur, 1024).save(dossier / "logo.icns")


if __name__ == "__main__":
    main()
