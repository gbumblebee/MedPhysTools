"""Une carte de contrôle à l'écran : survol, clic sur un point, décision en vigueur."""

import html

from matplotlib.backend_bases import MouseEvent
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.figure import Figure
from medphystools.interface import theme
from PySide6.QtCore import QPoint, Qt, Signal
from PySide6.QtGui import QCursor, QResizeEvent, QWheelEvent
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPushButton,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from medphyssuivi.dessin import (
    COULEURS,
    SYMBOLES,
    CouleursDessin,
    Periode,
    decrire_point,
    dessiner_carte,
    instant,
    positions_visibles,
)
from medphyssuivi.etat import LIBELLES, Niveau, juger
from medphyssuivi.reglages import CarteSuivie, ReglagesEnregistres
from medphyssuivi.series import SerieSuivie

HAUTEUR = 270
RAYON_POINT = 14  # en pixels : la cible est plus grande que le point
# Marges fixes, en pixels : les cartes empilées gardent le même axe des dates.
_GAUCHE, _DROITE, _HAUT, _BAS = 78, 62, 10, 26


class _Canevas(FigureCanvasQTAgg):
    """Un canevas aux marges fixes, qui laisse la molette faire défiler les cartes."""

    def __init__(self) -> None:
        self.axes = None
        super().__init__(Figure())
        self.axes = self.figure.add_subplot()
        self.setFixedHeight(HAUTEUR)

    def wheelEvent(self, evenement: QWheelEvent) -> None:  # noqa: N802 - nom imposé par Qt
        evenement.ignore()

    def resizeEvent(self, evenement: QResizeEvent) -> None:  # noqa: N802
        super().resizeEvent(evenement)
        self.placer()

    def placer(self) -> None:
        largeur, hauteur = self.width(), self.height()
        if self.axes is not None and largeur > _GAUCHE + _DROITE + 20:
            self.figure.subplots_adjust(
                left=_GAUCHE / largeur,
                right=1 - _DROITE / largeur,
                bottom=_BAS / hauteur,
                top=1 - _HAUT / hauteur,
            )


class VueCarte(QWidget):
    """La carte d'une grandeur, avec son état et la dernière décision prise."""

    point_clique = Signal(str, int, QPoint)
    reglages_demandes = Signal(str)
    historique_demande = Signal(str)

    def __init__(
        self,
        serie: SerieSuivie,
        suivie: CarteSuivie,
        decision: ReglagesEnregistres | None,
    ) -> None:
        super().__init__()
        self.serie = serie
        self.suivie = suivie
        self.niveau, _ = juger(suivie)
        self._visibles: list[int] = []
        self._survole: int | None = None

        titre = QLabel(serie.libelle or serie.nom)
        titre.setTextFormat(Qt.TextFormat.PlainText)
        titre.setObjectName("titre_page")
        titre.setToolTip(serie.nom)
        self.etat = QLabel()
        self.montrer_niveau(self.niveau)
        self.bouton_reglages = QPushButton("Réglages…")
        self.bouton_reglages.setToolTip(
            "Référence et tolérance : écart absolu, relatif, ou bornes."
        )
        self.bouton_reglages.clicked.connect(
            lambda: self.reglages_demandes.emit(serie.nom)
        )
        self.bouton_historique = QPushButton("Décisions…")
        self.bouton_historique.setToolTip("Qui a décidé quoi, quand et pourquoi.")
        self.bouton_historique.clicked.connect(
            lambda: self.historique_demande.emit(serie.nom)
        )
        entete = QHBoxLayout()
        entete.addWidget(titre)
        entete.addSpacing(12)
        entete.addWidget(self.etat)
        entete.addStretch()
        entete.addWidget(self.bouton_reglages)
        entete.addWidget(self.bouton_historique)

        self.decision = QLabel(_resumer(decision))
        self.decision.setTextFormat(Qt.TextFormat.PlainText)
        self.decision.setObjectName("discret")
        self.decision.setWordWrap(True)
        self.avertissements = QLabel("\n".join(suivie.avertissements))
        self.avertissements.setTextFormat(Qt.TextFormat.PlainText)
        self.avertissements.setObjectName("alerte")
        self.avertissements.setWordWrap(True)
        self.avertissements.setVisible(bool(suivie.avertissements))
        self.canevas = _Canevas()
        self.canevas.mpl_connect("motion_notify_event", self._sur_mouvement)
        self.canevas.mpl_connect("button_press_event", self._sur_clic)
        disposition = QVBoxLayout(self)
        disposition.addLayout(entete)
        disposition.addWidget(self.decision)
        disposition.addWidget(self.avertissements)
        disposition.addWidget(self.canevas)

    def montrer_niveau(self, niveau: Niveau) -> None:
        self.etat.setText(
            f"<font color='{COULEURS[niveau]}'>{SYMBOLES[niveau]}</font> "
            f"{html.escape(LIBELLES[niveau])}"
        )

    def tracer(self, periode: Periode | None) -> None:
        """Redessine la carte sur une période, aux couleurs du thème en cours."""
        couleurs = CouleursDessin(
            fond=theme.SURFACE,
            texte=theme.TEXTE,
            discret=theme.TEXTE_DISCRET,
            grille=theme.BORDURE,
        )
        axes = self.canevas.axes
        axes.clear()
        self.canevas.figure.set_facecolor(theme.SURFACE)
        self.canevas.placer()
        dessiner_carte(axes, self.serie, self.suivie, periode, couleurs)
        self._visibles = positions_visibles(self.serie, periode)
        self.canevas.draw_idle()

    def pixels(self, position: int) -> tuple[float, float]:
        """L'emplacement d'un point dans le canevas, en pixels de matplotlib."""
        axes = self.canevas.axes
        point = self.serie.points[position]
        x = axes.convert_xunits(instant(point))
        return tuple(axes.transData.transform((x, point.valeur)))

    def point_proche(self, x: float, y: float) -> int | None:
        """Le point le plus proche d'un endroit, s'il est à portée."""
        portee = RAYON_POINT * self.canevas.device_pixel_ratio
        distances = {
            i: ((px - x) ** 2 + (py - y) ** 2) ** 0.5
            for i in self._visibles
            for px, py in [self.pixels(i)]
        }
        if not distances:
            return None
        proche = min(distances, key=distances.get)
        return proche if distances[proche] <= portee else None

    def _sur_mouvement(self, evenement: MouseEvent) -> None:
        position = self.point_proche(evenement.x, evenement.y)
        if position == self._survole:
            return
        self._survole = position
        if position is None:
            QToolTip.hideText()
            self.canevas.unsetCursor()
            return
        texte = decrire_point(self.serie, self.suivie, position)
        self.canevas.setCursor(Qt.CursorShape.PointingHandCursor)
        QToolTip.showText(
            QCursor.pos(), html.escape(texte).replace("\n", "<br>"), self.canevas
        )

    def _sur_clic(self, evenement: MouseEvent) -> None:
        position = self.point_proche(evenement.x, evenement.y)
        if position is not None:
            self.point_clique.emit(self.serie.nom, position, QCursor.pos())


def _resumer(decision: ReglagesEnregistres | None) -> str:
    if decision is None:
        return "Réglages par défaut."
    return f"Réglé le {decision.date:%d/%m/%Y} par {decision.auteur} : {decision.motif}"
