"""Affichage des résultats, une vue par nature : grandeurs, tableaux, graphes, figures,
images, vues DICOM et contrôles.

Les graphes, images et séries DICOM s'affichent avec les composants du cahier : même
survol, même zoom, même visualiseur. Chaque vue visuelle propose « Capturer et annoter ».
"""

from __future__ import annotations

import math
import tempfile
from collections.abc import Callable
from pathlib import Path

import numpy as np
import pandas as pd
from medphystools.graphes import DonneesGraphe
from medphystools.interface import theme
from medphystools.interface.graphique import ToileGraphe
from medphystools.interface.visualiseur import VisualiseurVolume
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QDoubleSpinBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QListWidget,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from medphysanalysis.dessins import marquer_exclus, sans_exclus
from medphysanalysis.interface.conversions import (
    donnees_graphe,
    rois_dicom,
    volume_image,
)
from medphysanalysis.resultats import DicomResultat, FigureResultat
from medphysanalysis.script import Grandeur, Graphe, Image, SerieDICOM


def ecrire_nombre(valeur: object, chiffres: int = 4) -> str:
    """Un nombre lisible : entier tel quel, sinon `chiffres` chiffres significatifs."""
    if valeur is None:
        return ""
    nombre = float(valeur)
    if math.isnan(nombre):
        return ""
    if nombre.is_integer() and abs(nombre) < 1e9:
        return str(int(nombre))
    return f"{nombre:.{chiffres}g}"


def dossier_captures() -> Path:
    """Un dossier de session pour les captures, effacé à la fermeture du système."""
    if not hasattr(dossier_captures, "chemin"):
        dossier_captures.chemin = Path(
            tempfile.mkdtemp(prefix="medphysanalysis_captures_")
        )
    return dossier_captures.chemin


class _BarreCapture(QHBoxLayout):
    """Le titre d'une vue, et son bouton « Capturer et annoter »."""

    def __init__(self, titre: str, capturer: Callable[[], None]) -> None:
        super().__init__()
        etiquette = QLabel(titre)
        etiquette.setObjectName("discret")
        self.bouton = QPushButton("Capturer et annoter…")
        self.bouton.setToolTip(
            "Fige la vue telle qu'elle est affichée, puis l'annote : la capture est "
            "enregistrée avec l'analyse et utilisable dans le rapport."
        )
        self.bouton.clicked.connect(capturer)
        self.addWidget(etiquette, stretch=1)
        self.addWidget(self.bouton)


class VueVisuelle(QWidget):
    """Une vue qu'on peut capturer : émet `capture_demandee(cle, chemin de l'image)`."""

    capture_demandee = Signal(str, str)

    def __init__(self, cle: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.cle = cle

    def _chemin_capture(self) -> Path:
        dossier = dossier_captures()
        rang = len(list(dossier.glob(f"{self.cle}_*.png"))) + 1
        return dossier / f"{self.cle}_{rang}.png"

    def ecrire_capture(self, chemin: Path) -> None:
        self.grab().save(str(chemin))

    def capturer(self) -> Path:
        chemin = self._chemin_capture()
        self.ecrire_capture(chemin)
        self.capture_demandee.emit(self.cle, str(chemin))
        return chemin


# --- Grandeurs ----------------------------------------------------------------------------


class VueGrandeurs(QWidget):
    """Les grandeurs : valeur, U = k·u, U relatif et unité, au facteur k choisi."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.grandeurs: dict[str, Grandeur] = {}
        self.champ_k = QDoubleSpinBox()
        self.champ_k.setRange(1.0, 3.0)
        self.champ_k.setSingleStep(0.5)
        self.champ_k.setValue(2.0)
        self.champ_k.setPrefix("k = ")
        self.champ_k.valueChanged.connect(self._remplir)
        haut = QHBoxLayout()
        haut.addWidget(QLabel("Incertitudes élargies :"))
        haut.addWidget(self.champ_k)
        haut.addStretch()
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(
            ["Clé", "Grandeur", "Valeur", "U", "U relatif", "Unité"]
        )
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(
            1, QHeaderView.ResizeMode.Stretch
        )
        disposition = QVBoxLayout(self)
        disposition.addLayout(haut)
        disposition.addWidget(self.table)

    def definir(self, grandeurs: dict[str, Grandeur]) -> None:
        self.grandeurs = grandeurs
        self._remplir()

    def _remplir(self) -> None:
        k = self.champ_k.value()
        self.table.setRowCount(len(self.grandeurs))
        for ligne, (cle, g) in enumerate(self.grandeurs.items()):
            relatif = (
                f"{100 * k * g.u / abs(g.valeur):.2g} %"
                if g.valeur and math.isfinite(g.valeur) and g.u
                else ""
            )
            cellules = [
                cle,
                g.libelle,
                ecrire_nombre(g.valeur, 6),
                ecrire_nombre(k * g.u, 2) if g.u else "0",
                relatif,
                "" if g.unite == "1" else g.unite,
            ]
            for colonne, texte in enumerate(cellules):
                item = QTableWidgetItem(texte)
                if colonne in (2, 3, 4):
                    item.setTextAlignment(
                        Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
                    )
                self.table.setItem(ligne, colonne, item)
        self.table.resizeColumnsToContents()
        self.table.horizontalHeader().setSectionResizeMode(
            1, QHeaderView.ResizeMode.Stretch
        )


# --- Tableaux -----------------------------------------------------------------------------


def remplir_table(table: QTableWidget, donnees: pd.DataFrame) -> None:
    """Montre un DataFrame : l'unité de chaque colonne dans son en-tête."""
    unites = donnees.attrs.get("unites", {})
    table.clear()
    table.setRowCount(len(donnees))
    table.setColumnCount(len(donnees.columns))
    table.setHorizontalHeaderLabels(
        [
            f"{c}\n({unites[c]})" if unites.get(c) not in (None, "", "1") else str(c)
            for c in donnees.columns
        ]
    )
    for colonne, nom in enumerate(donnees.columns):
        for ligne, valeur in enumerate(donnees[nom]):
            if isinstance(
                valeur, (float, int, np.floating, np.integer)
            ) and not isinstance(valeur, bool):
                texte = ecrire_nombre(float(valeur), 5)
                item = QTableWidgetItem(texte)
                item.setTextAlignment(
                    Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
                )
            else:
                item = QTableWidgetItem("" if valeur is None else str(valeur))
            table.setItem(ligne, colonne, item)
    table.resizeColumnsToContents()


class VueTableau(QWidget):
    def __init__(self, donnees: pd.DataFrame, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.table = QTableWidget()
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        remplir_table(self.table, donnees)
        disposition = QVBoxLayout(self)
        disposition.setContentsMargins(0, 0, 0, 0)
        disposition.addWidget(self.table)


# --- Graphes et figures -------------------------------------------------------------------


class ToileExclusion(ToileGraphe):
    """Le graphe du cahier, avec les points exclus marqués « exclu » par-dessus."""

    def __init__(self, graphe: Graphe, k: float, parent: QWidget | None = None) -> None:
        super().__init__(parent=parent)
        self.graphe = graphe
        self.k = k

    def tracer(self, donnees: DonneesGraphe) -> None:
        super().tracer(donnees)
        if self.axes is None or donnees.reglages.mode != "2d":
            return
        if marquer_exclus(self.axes, self.graphe, self.k):
            legende = self.axes.legend(frameon=False, fontsize=8)
            for texte in legende.get_texts():
                texte.set_color(theme.TEXTE)
            self.canevas.draw_idle()


# Distance maximale, en pixels, entre le clic et le point visé.
RAYON_CLIC = 12


class VueGraphe(VueVisuelle):
    """Un graphe tracé avec le composant du cahier.

    Si le script le permet (`Graphe(exclusion=...)`), un clic sur un point demande de
    l'exclure ou de le réintégrer : signal `point_clique(paramètre, ligne du tableau)`.
    """

    point_clique = Signal(str, int)

    def __init__(
        self, cle: str, graphe: Graphe, k: float = 2.0, parent: QWidget | None = None
    ) -> None:
        super().__init__(cle, parent)
        self.graphe = graphe
        self.toile = ToileExclusion(graphe, k)
        self.toile.tracer(donnees_graphe(sans_exclus(graphe), k))
        disposition = QVBoxLayout(self)
        disposition.setContentsMargins(0, 0, 0, 0)
        disposition.addLayout(_BarreCapture(graphe.titre or cle, self.capturer))
        self.aide_exclusion = QLabel(
            "Cliquer sur un point pour l'exclure (un motif est demandé), "
            "ou sur un point exclu pour le réintégrer. Le cahier n'est pas modifié."
        )
        self.aide_exclusion.setObjectName("discret")
        self.aide_exclusion.setWordWrap(True)
        cliquable = bool(graphe.exclusion) and graphe.z is None
        self.aide_exclusion.setVisible(cliquable)
        disposition.addWidget(self.aide_exclusion)
        disposition.addWidget(self.toile, stretch=1)
        if cliquable:
            self.toile.canevas.mpl_connect("button_press_event", self._sur_clic)

    def point_proche(self, x_pixel: float, y_pixel: float) -> int | None:
        """Le numéro du point le plus proche d'une position à l'écran, s'il est assez près."""
        axes = self.toile.axes
        if axes is None:
            return None
        x = np.asarray(self.graphe.x.valeurs, dtype=float)
        meilleur, distance = None, float(RAYON_CLIC)
        for serie in self.graphe.series:
            y = np.asarray(serie.valeurs, dtype=float)
            valides = np.isfinite(x) & np.isfinite(y)
            if not valides.any():
                continue
            pixels = axes.transData.transform(np.column_stack([x[valides], y[valides]]))
            ecarts = np.hypot(pixels[:, 0] - x_pixel, pixels[:, 1] - y_pixel)
            rang = int(np.argmin(ecarts))
            if ecarts[rang] <= distance:
                meilleur, distance = (
                    int(np.flatnonzero(valides)[rang]),
                    float(ecarts[rang]),
                )
        return meilleur

    def _sur_clic(self, evenement: object) -> None:
        barre = self.toile.barre_outils
        if barre is not None and str(barre.mode):  # zoom ou déplacement en cours
            return
        if getattr(evenement, "inaxes", None) is not self.toile.axes:
            return
        point = self.point_proche(evenement.x, evenement.y)
        if point is not None:
            self.point_clique.emit(self.graphe.exclusion, self.graphe.ligne(point))

    def ecrire_capture(self, chemin: Path) -> None:
        self.toile.enregistrer_image(chemin)


class VueFigure(VueVisuelle):
    """Une figure matplotlib : interactive juste après le calcul, en image une fois relue."""

    def __init__(
        self, cle: str, figure: FigureResultat, parent: QWidget | None = None
    ) -> None:
        super().__init__(cle, parent)
        self.figure = figure
        disposition = QVBoxLayout(self)
        disposition.setContentsMargins(0, 0, 0, 0)
        disposition.addLayout(_BarreCapture(figure.titre or cle, self.capturer))
        if figure.figure is not None:
            from matplotlib.backends.backend_qtagg import (  # noqa: PLC0415
                FigureCanvasQTAgg,
                NavigationToolbar2QT,
            )

            canevas = FigureCanvasQTAgg(figure.figure)
            disposition.addWidget(NavigationToolbar2QT(canevas, self))
            disposition.addWidget(canevas, stretch=1)
        else:
            image = QLabel()
            image.setAlignment(Qt.AlignmentFlag.AlignCenter)
            if figure.png is not None and figure.png.is_file():
                image.setPixmap(QPixmap(str(figure.png)))
            else:
                image.setText("Figure introuvable.")
            zone = QScrollArea()
            zone.setWidget(image)
            zone.setWidgetResizable(True)
            disposition.addWidget(zone, stretch=1)

    def ecrire_capture(self, chemin: Path) -> None:
        if self.figure.figure is not None:
            self.figure.figure.savefig(chemin, dpi=150)
        elif self.figure.png is not None:
            chemin.write_bytes(self.figure.png.read_bytes())


# --- Images et DICOM ----------------------------------------------------------------------


class VueVolume(VueVisuelle):
    """Une image 2D ou 3D dans le visualiseur du cahier, avec sa superposition."""

    def __init__(self, cle: str, titre: str, parent: QWidget | None = None) -> None:
        super().__init__(cle, parent)
        self.visualiseur = VisualiseurVolume()
        disposition = QVBoxLayout(self)
        disposition.setContentsMargins(0, 0, 0, 0)
        disposition.addLayout(_BarreCapture(titre or cle, self.capturer))
        disposition.addWidget(self.visualiseur, stretch=1)

    def ecrire_capture(self, chemin: Path) -> None:
        """La coupe active, telle qu'affichée, mesures et annotations comprises."""
        vue = self.visualiseur.vues.get(self.visualiseur.plan_actif)
        (vue or self.visualiseur).grab().save(str(chemin))


class VueImage(VueVolume):
    def __init__(self, cle: str, image: Image, parent: QWidget | None = None) -> None:
        super().__init__(cle, image.titre, parent)
        volume, superposition = volume_image(image)
        self.visualiseur.afficher(
            volume,
            superposition=superposition,
            nom_superposition=image.nom_superposition,
            forcer=True,
        )


class VueDicom(VueVolume):
    """Une série du cahier sur la coupe choisie par le script, avec ses ROI."""

    def __init__(
        self,
        cle: str,
        vue: DicomResultat,
        serie: SerieDICOM | None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(cle, vue.titre, parent)
        if serie is None:
            self.visualiseur.setVisible(False)
            message = QLabel("Série introuvable : ouvrez l'archive de cette analyse.")
            message.setObjectName("alerte")
            self.layout().addWidget(message)
            return
        volume = serie.volume()
        self.visualiseur.afficher(volume)
        coupe = vue.coupe if vue.coupe is not None else serie.nombre_de_coupes() // 2
        for roi in rois_dicom(volume, vue.rois, coupe):
            self.visualiseur.ajouter_roi(roi)
        self.visualiseur.aller_a_la_coupe(vue.plan, coupe)


# --- Contrôles ----------------------------------------------------------------------------


class VueControles(QWidget):
    """Les contrôles à cocher avant d'enregistrer, et les avertissements du script."""

    changement = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.cases: list[QCheckBox] = []
        self.avertissements = QLabel()
        self.avertissements.setObjectName("alerte")
        self.avertissements.setWordWrap(True)
        self.liste = QVBoxLayout()
        explication = QLabel(
            "Le script demande de vérifier ces points. L'analyse ne s'enregistre dans le "
            "cahier qu'une fois tous les contrôles cochés."
        )
        explication.setWordWrap(True)
        explication.setObjectName("discret")
        disposition = QVBoxLayout(self)
        disposition.addWidget(self.avertissements)
        disposition.addWidget(explication)
        disposition.addLayout(self.liste)
        disposition.addStretch()

    def definir(self, controles: list[str], avertissements: list[str]) -> None:
        for case in self.cases:
            case.deleteLater()
        self.cases = []
        for texte in controles:
            case = QCheckBox(texte)
            case.toggled.connect(self.changement)
            self.liste.addWidget(case)
            self.cases.append(case)
        self.avertissements.setText("\n".join(f"⚠ {a}" for a in avertissements))
        self.avertissements.setVisible(bool(avertissements))
        self.changement.emit()

    def coches(self) -> list[str]:
        return [c.text() for c in self.cases if c.isChecked()]

    def tous_coches(self) -> bool:
        return all(c.isChecked() for c in self.cases)


# --- Liste de vues ------------------------------------------------------------------------


class PanneauListe(QWidget):
    """Une liste de clés à gauche, la vue de la clé choisie à droite, créée à la demande."""

    def __init__(self, vide: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.liste = QListWidget()
        self.liste.setFixedWidth(190)
        self.liste.setWordWrap(True)
        self.liste.currentRowChanged.connect(self._montrer)
        self.pile = QStackedWidget()
        self.message_vide = QLabel(vide)
        self.message_vide.setObjectName("discret")
        self.message_vide.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.pile.addWidget(self.message_vide)
        self._fabriques: list[Callable[[], QWidget]] = []
        self._vues: dict[int, QWidget] = {}
        disposition = QHBoxLayout(self)
        disposition.setContentsMargins(0, 0, 0, 0)
        disposition.addWidget(self.liste)
        disposition.addWidget(self.pile, stretch=1)

    def definir(self, elements: list[tuple[str, Callable[[], QWidget]]]) -> None:
        """Remplace les éléments : (libellé, fabrique de la vue).

        L'élément affiché le reste s'il existe encore : après un recalcul (un point exclu,
        un paramètre changé), on garde sous les yeux le graphe qu'on regardait.
        """
        courant = self.liste.currentItem()
        ancien = courant.text() if courant is not None else None
        for vue in self._vues.values():
            self.pile.removeWidget(vue)
            vue.deleteLater()
        self._vues = {}
        self._fabriques = [fabrique for _, fabrique in elements]
        libelles = [libelle for libelle, _ in elements]
        self.liste.blockSignals(True)
        self.liste.clear()
        self.liste.addItems(libelles)
        self.liste.blockSignals(False)
        self.liste.setVisible(len(elements) > 1)
        if elements:
            rang = libelles.index(ancien) if ancien in libelles else 0
            self.liste.blockSignals(True)
            self.liste.setCurrentRow(rang)
            self.liste.blockSignals(False)
            self._montrer(rang)
        else:
            self.pile.setCurrentWidget(self.message_vide)

    def _montrer(self, rang: int) -> None:
        if rang < 0 or rang >= len(self._fabriques):
            return
        if rang not in self._vues:
            try:
                vue = self._fabriques[rang]()
            except Exception as erreur:  # noqa: BLE001 - une vue impossible ne bloque pas les autres
                vue = QLabel(f"Affichage impossible : {erreur}")
                vue.setObjectName("alerte")
                vue.setWordWrap(True)
            self._vues[rang] = vue
            self.pile.addWidget(vue)
        self.pile.setCurrentWidget(self._vues[rang])

    def vue(self, rang: int) -> QWidget | None:
        self._montrer(rang)
        return self._vues.get(rang)
