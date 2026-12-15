"""Petits logos de l'interface, dessinés en code plutôt que lus dans des fichiers.

Chaque logo est tracé dans un carré de 24 × 24 unités, de la couleur demandée : il suit donc
le thème de l'application sans fichier d'image à maintenir.
"""

from collections.abc import Callable

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QIcon,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)

_COTE = 24.0


def _texte(peintre: QPainter, texte: str, taille: float, italique: bool) -> None:
    police = QFont(peintre.font())
    police.setPixelSize(round(taille))
    police.setItalic(italique)
    police.setBold(True)
    peintre.setFont(police)
    peintre.drawText(QRectF(0, 0, _COTE, _COTE), Qt.AlignmentFlag.AlignCenter, texte)


def _infos(p: QPainter) -> None:
    p.drawEllipse(QRectF(3, 3, 18, 18))
    p.drawLine(QPointF(12, 10.5), QPointF(12, 17))
    p.drawPoint(QPointF(12, 7.3))


def _notes(p: QPainter) -> None:
    p.drawRoundedRect(QRectF(5, 3, 14, 18), 2, 2)
    for y, fin in ((8, 16), (12, 16), (16, 13)):
        p.drawLine(QPointF(8, y), QPointF(fin, y))


def _scalaires(p: QPainter) -> None:
    _texte(p, "x=", 17, italique=True)


def _tableau(p: QPainter) -> None:
    p.drawRoundedRect(QRectF(3, 4, 18, 16), 1.5, 1.5)
    for y in (9.3, 14.6):
        p.drawLine(QPointF(3, y), QPointF(21, y))
    for x in (9, 15):
        p.drawLine(QPointF(x, 4), QPointF(x, 20))


def _graphes(p: QPainter) -> None:
    p.drawPolyline([QPointF(4, 3), QPointF(4, 20), QPointF(21, 20)])
    p.drawPolyline([QPointF(6, 16), QPointF(10, 11), QPointF(14, 13), QPointF(20, 6)])


def _calculs(p: QPainter) -> None:
    _texte(p, "f(x)", 14, italique=True)


def _ajustements(p: QPainter) -> None:
    courbe = QPainterPath(QPointF(3, 20))
    courbe.quadTo(QPointF(8, 7), QPointF(21, 5))
    p.drawPath(courbe)
    for x, y in ((6, 16), (9, 10), (13, 9.5), (17, 5.5)):
        p.drawEllipse(QPointF(x, y), 1.2, 1.2)


def _fichiers(p: QPainter) -> None:
    dossier = QPainterPath(QPointF(3, 6))
    for x, y in ((9, 6), (11, 8.5), (21, 8.5), (21, 19), (3, 19)):
        dossier.lineTo(QPointF(x, y))
    dossier.closeSubpath()
    p.drawPath(dossier)


def _dicom(p: QPainter) -> None:
    p.drawRect(QRectF(3, 9, 12, 12))
    p.drawPolyline([QPointF(6, 9), QPointF(6, 6), QPointF(18, 6), QPointF(18, 18)])
    p.drawLine(QPointF(18, 18), QPointF(15, 18))
    p.drawPolyline([QPointF(9, 6), QPointF(9, 3), QPointF(21, 3), QPointF(21, 15)])
    p.drawLine(QPointF(21, 15), QPointF(18, 15))


def _inconnu(p: QPainter) -> None:
    _texte(p, "?", 18, italique=False)


def _fiche(p: QPainter) -> None:
    oeil = QPainterPath(QPointF(2, 12))
    oeil.quadTo(QPointF(12, 2), QPointF(22, 12))
    oeil.quadTo(QPointF(12, 22), QPointF(2, 12))
    p.drawPath(oeil)
    p.drawEllipse(QPointF(12, 12), 3, 3)


def _nouvelle(p: QPainter) -> None:
    p.drawRoundedRect(QRectF(5, 3, 14, 18), 2, 2)
    p.drawLine(QPointF(12, 8.5), QPointF(12, 15.5))
    p.drawLine(QPointF(8.5, 12), QPointF(15.5, 12))


def _annuler(p: QPainter) -> None:
    fleche = QPainterPath(QPointF(6, 10))
    fleche.cubicTo(QPointF(9, 4), QPointF(19, 5), QPointF(19, 12.5))
    fleche.cubicTo(QPointF(19, 17), QPointF(15, 19.5), QPointF(10, 19.5))
    p.drawPath(fleche)
    p.drawPolyline([QPointF(6.5, 4.5), QPointF(6, 10), QPointF(11.5, 10.5)])


def _plus(p: QPainter) -> None:
    p.drawLine(QPointF(12, 5), QPointF(12, 19))
    p.drawLine(QPointF(5, 12), QPointF(19, 12))


def _menu(p: QPainter) -> None:
    p.setBrush(p.pen().color())
    for x in (6, 12, 18):
        p.drawEllipse(QPointF(x, 12), 1.6, 1.6)


_DESSINS: dict[str, Callable[[QPainter], None]] = {
    "infos": _infos,
    "notes": _notes,
    "scalaires": _scalaires,
    "tableau": _tableau,
    "graphes": _graphes,
    "calculs": _calculs,
    "ajustements": _ajustements,
    "fichiers": _fichiers,
    "dicom": _dicom,
    "inconnu": _inconnu,
    "fiche": _fiche,
    "nouvelle": _nouvelle,
    "annuler": _annuler,
    "plus": _plus,
    "menu": _menu,
}


def noms_icones() -> list[str]:
    """Les logos disponibles."""
    return list(_DESSINS)


def dessiner_icone(
    peintre: QPainter, nom: str, couleur: QColor | str, rectangle: QRectF
) -> None:
    """Trace un logo dans un rectangle carré. Un nom inconnu donne un point d'interrogation."""
    dessin = _DESSINS.get(nom, _inconnu)
    peintre.save()
    peintre.setRenderHint(QPainter.RenderHint.Antialiasing)
    peintre.translate(rectangle.topLeft())
    peintre.scale(rectangle.width() / _COTE, rectangle.height() / _COTE)
    crayon = QPen(QColor(couleur), 1.7)
    crayon.setCapStyle(Qt.PenCapStyle.RoundCap)
    crayon.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    peintre.setPen(crayon)
    peintre.setBrush(Qt.BrushStyle.NoBrush)
    dessin(peintre)
    peintre.restore()


def image_icone(nom: str, couleur: QColor | str, taille: int = 24) -> QPixmap:
    """Le logo en image, nette aussi sur un écran à haute résolution."""
    echelle = 2
    image = QPixmap(taille * echelle, taille * echelle)
    image.fill(Qt.GlobalColor.transparent)
    peintre = QPainter(image)
    dessiner_icone(
        peintre, nom, couleur, QRectF(0, 0, taille * echelle, taille * echelle)
    )
    peintre.end()
    image.setDevicePixelRatio(echelle)
    return image


def icone(nom: str, couleur: QColor | str, taille: int = 24) -> QIcon:
    """Le logo pour un bouton."""
    return QIcon(image_icone(nom, couleur, taille))
