"""Onglets de la saisie, rangés dans une barre étroite à gauche.

Chaque onglet montre le logo de son type et son nom en petit dessous ; le nom complet
s'affiche au survol. Une entrée « Infos », toujours en tête et séparée par un trait, montre
les informations de la page. Elle ne se déplace pas et ne se retire pas.

`OngletsLateraux` reprend les méthodes de `QTabWidget` dont l'espace Saisie se sert, pour
que le reste du code n'ait pas à changer.
"""

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QContextMenuEvent,
    QEnterEvent,
    QFont,
    QMouseEvent,
    QPainter,
    QPaintEvent,
)
from PySide6.QtWidgets import (
    QAbstractButton,
    QApplication,
    QFrame,
    QHBoxLayout,
    QMenu,
    QSizePolicy,
    QStackedWidget,
    QTabBar,
    QVBoxLayout,
    QWidget,
)

from medphystools.interface import theme
from medphystools.interface.icones import dessiner_icone

LARGEUR_ENTREE = 72
HAUTEUR_ENTREE = 58
_TAILLE_LOGO = 22
ACTION_RENOMMER = "Renommer l'onglet…"
ACTION_RETIRER = "Retirer l'onglet…"


def dessiner_entree(
    peintre: QPainter,
    rectangle: QRect,
    logo: str,
    texte: str,
    choisie: bool,
    survolee: bool,
    alerte: bool,
) -> None:
    """Dessine une entrée de la barre : le logo, et le nom en petit dessous."""
    peintre.save()
    peintre.setRenderHint(QPainter.RenderHint.Antialiasing)
    cadre = QRectF(rectangle).adjusted(3, 2, -3, -2)
    if choisie:
        fond = QColor(theme.ACCENT)
        fond.setAlpha(36)
        peintre.setPen(Qt.PenStyle.NoPen)
        peintre.setBrush(fond)
        peintre.drawRoundedRect(cadre, 6, 6)
        peintre.setBrush(QColor(theme.ACCENT))
        peintre.drawRoundedRect(
            QRectF(cadre.left(), cadre.top() + 8, 3, cadre.height() - 16), 1.5, 1.5
        )
    elif survolee:
        peintre.setPen(Qt.PenStyle.NoPen)
        peintre.setBrush(QColor(theme.BORDURE))
        peintre.drawRoundedRect(cadre, 6, 6)

    couleur = theme.ACCENT if choisie else theme.TEXTE_DISCRET
    zone_logo = QRectF(
        cadre.center().x() - _TAILLE_LOGO / 2,
        cadre.top() + 6,
        _TAILLE_LOGO,
        _TAILLE_LOGO,
    )
    dessiner_icone(peintre, logo, couleur, zone_logo)
    if alerte:
        peintre.setPen(Qt.PenStyle.NoPen)
        peintre.setBrush(QColor(theme.ALERTE))
        peintre.drawEllipse(QPointF(zone_logo.right() + 1, zone_logo.top() + 2), 4, 4)

    police = QFont(peintre.font())
    police.setPointSizeF(max(police.pointSizeF() - 1.5, 7.0))
    police.setBold(choisie)
    peintre.setFont(police)
    peintre.setPen(QColor(theme.TEXTE if choisie else theme.TEXTE_DISCRET))
    zone_texte = QRectF(cadre.left() + 3, zone_logo.bottom() + 3, cadre.width() - 6, 16)
    court = peintre.fontMetrics().elidedText(
        texte, Qt.TextElideMode.ElideRight, round(zone_texte.width())
    )
    peintre.drawText(zone_texte, Qt.AlignmentFlag.AlignCenter, court)
    peintre.restore()


class BarreOnglets(QTabBar):
    """La barre verticale des onglets : logo, nom en petit, point d'alerte.

    Le déplacement à la souris est fait ici, pour que l'onglet déplacé garde son dessin.
    """

    retrait_demande = Signal(int)
    renommage_demande = Signal(int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setShape(QTabBar.Shape.RoundedWest)
        self.setExpanding(False)
        self.setDrawBase(False)
        self.setUsesScrollButtons(True)
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)
        self.sans_selection = False
        self._survolee = -1
        self._deplacee = -1
        self._depart = QPoint()

    # --- Données de chaque onglet : son logo et son alerte ------------------------------

    def logo(self, position: int) -> str:
        """Le logo de l'onglet, d'après le type de son contenu."""
        donnees = self.tabData(position)
        return donnees[0] if isinstance(donnees, tuple) else "inconnu"

    def en_alerte(self, position: int) -> bool:
        """Indique si l'onglet contient une saisie incomplète."""
        donnees = self.tabData(position)
        return bool(donnees[1]) if isinstance(donnees, tuple) else False

    def definir(self, position: int, logo: str, alerte: bool) -> None:
        """Change le logo et l'alerte d'un onglet ; ils le suivent quand il se déplace."""
        if self.tabData(position) != (logo, alerte):
            self.setTabData(position, (logo, alerte))
            self.update()

    # --- Dimensions et dessin -----------------------------------------------------------

    def tabSizeHint(self, position: int) -> QSize:  # noqa: N802
        return QSize(LARGEUR_ENTREE, HAUTEUR_ENTREE)

    def minimumTabSizeHint(self, position: int) -> QSize:  # noqa: N802
        return QSize(LARGEUR_ENTREE, HAUTEUR_ENTREE)

    def paintEvent(self, evenement: QPaintEvent) -> None:  # noqa: N802
        peintre = QPainter(self)
        for position in range(self.count()):
            rectangle = self.tabRect(position)
            if not rectangle.intersects(evenement.rect()):
                continue
            dessiner_entree(
                peintre,
                rectangle,
                self.logo(position),
                self.tabText(position),
                choisie=position == self.currentIndex() and not self.sans_selection,
                survolee=position == self._survolee,
                alerte=self.en_alerte(position),
            )
        peintre.end()

    # --- Souris : survol, déplacement, clic droit ---------------------------------------

    def mousePressEvent(self, evenement: QMouseEvent) -> None:  # noqa: N802
        super().mousePressEvent(evenement)
        if evenement.button() == Qt.MouseButton.LeftButton:
            self._deplacee = self.tabAt(evenement.position().toPoint())
            self._depart = evenement.position().toPoint()

    def mouseMoveEvent(self, evenement: QMouseEvent) -> None:  # noqa: N802
        point = evenement.position().toPoint()
        survolee = self.tabAt(point)
        if survolee != self._survolee:
            self._survolee = survolee
            self.update()
        distance = (point - self._depart).manhattanLength()
        if (
            self._deplacee >= 0
            and evenement.buttons() & Qt.MouseButton.LeftButton
            and distance >= QApplication.startDragDistance()
            and survolee >= 0
            and survolee != self._deplacee
        ):
            self.moveTab(self._deplacee, survolee)
            self._deplacee = survolee
        super().mouseMoveEvent(evenement)

    def mouseReleaseEvent(self, evenement: QMouseEvent) -> None:  # noqa: N802
        self._deplacee = -1
        super().mouseReleaseEvent(evenement)

    def leaveEvent(self, evenement: QEnterEvent) -> None:  # noqa: N802
        self._survolee = -1
        self.update()
        super().leaveEvent(evenement)

    def menu_onglet(self, position: int) -> QMenu:
        """Le menu du clic droit sur un onglet : le renommer ou le retirer."""
        menu = QMenu(self)
        renommer = menu.addAction(ACTION_RENOMMER)
        renommer.triggered.connect(lambda: self.renommage_demande.emit(position))
        menu.addSeparator()
        retirer = menu.addAction(ACTION_RETIRER)
        retirer.triggered.connect(lambda: self.retrait_demande.emit(position))
        return menu

    def contextMenuEvent(self, evenement: QContextMenuEvent) -> None:  # noqa: N802
        position = self.tabAt(evenement.pos())
        if position >= 0:
            self.menu_onglet(position).exec(evenement.globalPos())


class EntreeInfos(QAbstractButton):
    """L'entrée « Infos », dessinée comme un onglet de la barre."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setText("Infos")
        self.setCheckable(True)
        self.setToolTip("Informations de la page : titre, date, machine, tags (Ctrl+I)")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(LARGEUR_ENTREE, HAUTEUR_ENTREE)

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(LARGEUR_ENTREE, HAUTEUR_ENTREE)

    def paintEvent(self, evenement: QPaintEvent) -> None:  # noqa: N802
        peintre = QPainter(self)
        dessiner_entree(
            peintre,
            self.rect(),
            "infos",
            self.text(),
            choisie=self.isChecked(),
            survolee=self.underMouse(),
            alerte=False,
        )
        peintre.end()


class OngletsLateraux(QWidget):
    """Les onglets de la page avec leur barre à gauche, et l'entrée « Infos » en tête.

    Les positions ne comptent que les onglets de contenu : l'entrée « Infos » n'en a pas.
    """

    currentChanged = Signal(int)  # noqa: N815 - mêmes noms que QTabWidget
    tabCloseRequested = Signal(int)  # noqa: N815
    tabBarDoubleClicked = Signal(int)  # noqa: N815

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._pages: list[QWidget] = []
        self.infos = QWidget()
        self.entree_infos = EntreeInfos()
        self.entree_infos.clicked.connect(self.afficher_infos)
        self.barre = BarreOnglets()
        self.barre.currentChanged.connect(self._sur_changement)
        self.barre.tabBarClicked.connect(self._sur_clic)
        self.barre.tabMoved.connect(self._sur_deplacement)
        self.barre.tabBarDoubleClicked.connect(self.tabBarDoubleClicked)
        self.barre.retrait_demande.connect(self.tabCloseRequested)
        self.barre.renommage_demande.connect(self.tabBarDoubleClicked)
        self.pile = QStackedWidget()
        self.pile.setObjectName("contenu_onglets")
        self.pile.addWidget(self.infos)

        trait = QFrame()
        trait.setFrameShape(QFrame.Shape.HLine)
        trait.setObjectName("trait")
        self.colonne = QVBoxLayout()
        self.colonne.setContentsMargins(0, 0, 0, 0)
        self.colonne.setSpacing(2)
        self.colonne.addWidget(self.entree_infos)
        self.colonne.addWidget(trait)
        self.colonne.addWidget(self.barre)
        self.colonne.addStretch()
        cote = QWidget()
        cote.setObjectName("barre_laterale")
        cote.setLayout(self.colonne)
        cote.setFixedWidth(LARGEUR_ENTREE + 2)

        disposition = QHBoxLayout(self)
        disposition.setContentsMargins(0, 0, 0, 0)
        disposition.setSpacing(4)
        disposition.addWidget(cote)
        disposition.addWidget(self.pile, stretch=1)
        self.afficher_infos()

    def definir_infos(self, contenu: QWidget) -> None:
        """Place le contenu de l'entrée « Infos »."""
        self.pile.removeWidget(self.infos)
        self.infos = contenu
        self.pile.insertWidget(0, contenu)
        if self.entree_infos.isChecked():
            self.pile.setCurrentWidget(contenu)

    def ajouter_en_bas(self, bouton: QWidget) -> None:
        """Place un bouton juste sous le dernier onglet, comme « + »."""
        self.colonne.insertWidget(self.colonne.count() - 1, bouton)

    # --- Infos --------------------------------------------------------------------------

    def afficher_infos(self) -> None:
        """Montre les informations de la page à la place de l'onglet courant."""
        self.entree_infos.setChecked(True)
        self.barre.sans_selection = True
        self.barre.update()
        self.pile.setCurrentWidget(self.infos)

    def infos_affichees(self) -> bool:
        """Indique si l'entrée « Infos » est affichée."""
        return self.entree_infos.isChecked()

    def _montrer(self, position: int) -> None:
        self.entree_infos.setChecked(False)
        self.barre.sans_selection = False
        self.barre.update()
        self.pile.setCurrentWidget(self._pages[position])

    def _sur_changement(self, position: int) -> None:
        if position < 0:
            self.afficher_infos()
            return
        self._montrer(position)
        self.currentChanged.emit(position)

    def _sur_clic(self, position: int) -> None:
        """Un clic sur l'onglet déjà courant quitte l'entrée « Infos »."""
        if position >= 0 and position == self.barre.currentIndex():
            self._montrer(position)

    def _sur_deplacement(self, depart: int, arrivee: int) -> None:
        self._pages.insert(arrivee, self._pages.pop(depart))

    # --- Méthodes de QTabWidget ---------------------------------------------------------

    def tabBar(self) -> BarreOnglets:  # noqa: N802
        return self.barre

    def count(self) -> int:
        return len(self._pages)

    def widget(self, position: int) -> QWidget | None:
        return self._pages[position] if 0 <= position < len(self._pages) else None

    def indexOf(self, page: QWidget) -> int:  # noqa: N802
        return self._pages.index(page) if page in self._pages else -1

    def currentIndex(self) -> int:  # noqa: N802
        return self.barre.currentIndex()

    def currentWidget(self) -> QWidget | None:  # noqa: N802
        """L'onglet affiché : le contenu de « Infos » quand c'est lui qui est affiché."""
        if self.infos_affichees():
            return self.infos
        return self.widget(self.barre.currentIndex())

    def setCurrentIndex(self, position: int) -> None:  # noqa: N802
        if not 0 <= position < self.count():
            return
        if position == self.barre.currentIndex():
            self._montrer(position)
        else:
            self.barre.setCurrentIndex(position)

    def setCurrentWidget(self, page: QWidget | None) -> None:  # noqa: N802
        if page is self.infos:
            self.afficher_infos()
        elif page in self._pages:
            self.setCurrentIndex(self._pages.index(page))

    def addTab(self, page: QWidget, titre: str, logo: str = "inconnu") -> int:  # noqa: N802
        self._pages.append(page)
        self.pile.addWidget(page)
        position = self.barre.addTab(titre)
        self.barre.setTabToolTip(position, titre)
        self.barre.definir(position, logo, False)
        return position

    def removeTab(self, position: int) -> None:  # noqa: N802
        if not 0 <= position < self.count():
            return
        page = self._pages.pop(position)
        self.barre.removeTab(position)
        self.pile.removeWidget(page)
        if not self._pages:
            self.afficher_infos()

    def tabText(self, position: int) -> str:  # noqa: N802
        return self.barre.tabText(position)

    def setTabText(self, position: int, titre: str) -> None:  # noqa: N802
        self.barre.setTabText(position, titre)
        self.barre.setTabToolTip(position, titre)

    def noter_alerte(self, page: QWidget, alerte: bool) -> None:
        """Met ou retire le point d'alerte sur l'onglet d'un contenu."""
        position = self.indexOf(page)
        if position >= 0:
            self.barre.definir(position, self.barre.logo(position), alerte)

    def en_alerte(self, position: int) -> bool:
        """Indique si l'onglet porte le point d'alerte."""
        return self.barre.en_alerte(position)
