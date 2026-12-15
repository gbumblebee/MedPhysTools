"""Visualiseur de volumes : coupes axiale, sagittale et coronale, et vue 3D en transparence.

Il ne connaît ni les pages ni les archives : `VisualiseurVolume.afficher` reçoit un volume, et
éventuellement des structures et une dose. Il pourra servir tel quel au programme de CQ.

La vue 3D est calculée sur le processeur, sur un petit volume réduit et dans un fil à part :
elle ne demande pas de carte graphique et ne fige pas l'interface.
"""

import contextlib
import math
import tempfile
import threading
from collections.abc import Callable, Sequence
from functools import partial
from pathlib import Path

import numpy as np
from pydicom.dataset import Dataset
from PySide6.QtCore import QObject, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QIcon,
    QImage,
    QKeyEvent,
    QLinearGradient,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPaintEvent,
    QPen,
    QPixmap,
    QWheelEvent,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QSizePolicy,
    QSlider,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QToolButton,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from medphystools.interface.ramasse_miettes import assurer_ramasse_miettes_principal
from medphystools.interface.theme import ANNOTATION_CHOISIE
from medphystools.outils_image import (
    AVERTISSEMENT_FORCE,
    LIBELLES_PALETTES,
    PALETTES,
    ROI,
    AnnotationImage,
    DefinitionProfil,
    Profil,
    StatistiquesROI,
    Superposition,
    VueCapturee,
    capturer_coupe,
    capturer_rendu_3d,
    couleurs_superposees,
    coupe_de_masque,
    ecrire_svg,
    ecrire_svg_vues,
    meme_repere,
    niveaux_gris,
    pixel_du_point,
    point_du_pixel,
    profil,
    statistiques,
    voxel_du_point,
)
from medphystools.rtstruct import ecrire_rtstruct
from medphystools.volumes import (
    ETIQUETTES_PLAN,
    PLANS,
    Structure,
    Volume,
    Volume3D,
    coupe,
    fenetre_automatique,
    nombre_de_coupes,
    pixel_du_voxel,
    preparer_3d,
    projeter_3d,
    rendre_3d,
    repere_du_plan,
    segments_sur_coupe,
    taille_pixel,
    valeur_au_point,
    voxel_du_pixel,
)

_FOND_IMAGE = QColor("#000000")
_TEXTE_IMAGE = QColor("#e8eaed")
_COULEUR_PROFIL = (0, 230, 118)
_LIBELLES_PLAN = {"axial": "Axiale", "sagittal": "Sagittale", "coronal": "Coronale"}
# Niveaux habituels en scanner, en HU : (bas, haut).
_FENETRES_SCANNER = {
    "Tissus mous": (-160.0, 240.0),
    "Poumon": (-1350.0, 150.0),
    "Os": (-450.0, 1050.0),
    "Cerveau": (0.0, 80.0),
}
_FENETRE_SCANNER_DEFAUT = "Tissus mous"
_AUTOMATIQUE = "Automatique"
_PERSONNALISEE = "Personnalisée"
PALETTE_DOSE = PALETTES["dose"]
_POINTS_3D_MAX = 20_000
_TAILLE_3D = 96
_MAX_DOSES_GARDEES = 24
_DEPLACEMENT_MIN_PIXELS = 3.0
# À cette distance d'une flèche ou d'un texte, en pixels d'écran, la souris le prend.
_RAYON_PRISE = 8.0
# Les outils avec lesquels on peut reprendre une annotation pour la déplacer.
_OUTILS_QUI_PRENNENT = ("naviguer", "fleche", "texte")

# Les outils de la souris : (clé, libellé, aide).
OUTILS: tuple[tuple[str, str, str], ...] = (
    (
        "naviguer",
        "Naviguer",
        "Clic : viser. Molette : coupe. Clic droit tiré : fenêtrage.",
    ),
    ("profil", "Profil", "Tirer un segment : les valeurs le long de ce segment."),
    (
        "rectangle",
        "Rectangle",
        "ROI rectangulaire sur la coupe : tirer d'un coin à l'autre.",
    ),
    ("ellipse", "Ellipse", "ROI elliptique sur la coupe : tirer d'un coin à l'autre."),
    (
        "polygone",
        "Polygone",
        "ROI polygonale : un clic par sommet, double-clic pour fermer.",
    ),
    ("main_levee", "Main levée", "ROI dessinée à main levée : tirer le contour."),
    ("sphere", "Sphère", "ROI sphérique 3D : clic au centre, tirer jusqu'au rayon."),
    (
        "seuil",
        "Seuil",
        "ROI par seuil : clic sur la région, réglages dans « Mesures ».",
    ),
    ("fleche", "Flèche", "Annotation : tirer de la queue vers la pointe."),
    ("texte", "Texte", "Annotation : clic à l'endroit du texte."),
)
_OUTILS_A_DEUX_POINTS = ("profil", "rectangle", "ellipse", "sphere", "fleche")


def image_grise(
    valeurs: np.ndarray, bas: float, haut: float, inverser: bool = False
) -> QImage:
    """Convertit des valeurs physiques en image, selon la fenêtre : `bas` noir, `haut` blanc."""
    octets = niveaux_gris(valeurs, bas, haut, inverser)
    lignes, colonnes = octets.shape
    # `copy` : l'image garde ses propres octets une fois le tableau disparu.
    return QImage(
        octets.tobytes(), colonnes, lignes, colonnes, QImage.Format.Format_Grayscale8
    ).copy()


def image_rgba(couleurs: np.ndarray) -> QImage:
    """Une image Qt à partir d'un tableau RGBA d'octets."""
    lignes, colonnes = couleurs.shape[:2]
    return QImage(
        np.ascontiguousarray(couleurs).tobytes(),
        colonnes,
        lignes,
        colonnes * 4,
        QImage.Format.Format_RGBA8888,
    ).copy()


def image_dose(
    valeurs: np.ndarray,
    bas: float,
    haut: float,
    opacite: float,
    palette: str = "dose",
) -> QImage:
    """Colore une superposition : sous le seuil `bas` et hors de la grille, rien ne se voit."""
    return image_rgba(couleurs_superposees(valeurs, palette, bas, haut, opacite))


def _distance(a: QPointF, b: QPointF) -> float:
    return math.hypot(a.x() - b.x(), a.y() - b.y())


def _distance_au_segment(point: QPointF, debut: QPointF, fin: QPointF) -> float:
    longueur_carree = (fin.x() - debut.x()) ** 2 + (fin.y() - debut.y()) ** 2
    if longueur_carree == 0.0:
        return _distance(point, debut)
    t = (
        (point.x() - debut.x()) * (fin.x() - debut.x())
        + (point.y() - debut.y()) * (fin.y() - debut.y())
    ) / longueur_carree
    t = min(max(t, 0.0), 1.0)
    return _distance(point, debut + (fin - debut) * t)


def _qcouleur(couleur: Sequence[int], alpha: int = 255) -> QColor:
    resultat = QColor(*couleur[:3])
    resultat.setAlpha(alpha)
    return resultat


class VueCoupe(QWidget):
    """Une coupe : molette pour défiler, clic pour viser, clic droit tiré pour le fenêtrage.

    Avec un autre outil que « naviguer », le clic gauche trace une forme : elle est rendue en
    pixels de la coupe (ligne, colonne) par `forme_tracee`, et le visualiseur en fait une
    ROI, un profil ou une annotation. Avec « naviguer », « flèche » ou « texte », une
    annotation déjà posée se prend à la souris : sa pointe, sa queue, ou toute entière.
    """

    defilement = Signal(int)
    point_choisi = Signal(object)
    survol = Signal(object)
    fenetre_tiree = Signal(float, float)
    agrandissement = Signal()
    forme_tracee = Signal(str, object)
    annotation_deplacee = Signal(int)

    def __init__(self, plan: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.plan = plan
        self.volume: Volume | None = None
        self.superposition: Superposition | None = None
        self.structures: list[Structure] = []
        self.rois: list[ROI] = []
        self.masques_rois: dict[int, np.ndarray] = {}
        self.profils: list[Profil] = []
        self.annotations: list[AnnotationImage] = []
        self.outil = "naviguer"
        self.indice = 0
        self.t = 0
        self.bas = 0.0
        self.haut = 1.0
        self.croix: tuple[float, float, float] | None = None
        self._image: QImage | None = None
        self._image_dose: QImage | None = None
        self._doses: dict[tuple[int, int], np.ndarray] = {}
        self._traces: dict[tuple[int, int], list[np.ndarray]] = {}
        self._dernier_droit: QPointF | None = None
        self._trace: list[tuple[float, float]] = []
        self._ecran_depart: QPointF | None = None
        # L'annotation prise : (rang, partie, pixel de départ, points de départ en mm).
        self._prise: tuple[int, str, np.ndarray, np.ndarray] | None = None
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.setMinimumSize(120, 120)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    # --- Contenu --------------------------------------------------------------------------

    @property
    def dose(self) -> Volume | None:
        """Le volume superposé : une dose, une TEP, une TEMP…"""
        return self.superposition.volume if self.superposition is not None else None

    def definir(
        self, volume: Volume | None, superposition: Superposition | None = None
    ) -> None:
        """Change de volume : tout ce qui en dépendait est oublié."""
        self.volume = volume
        self.superposition = superposition
        self._doses.clear()
        self._traces.clear()
        self._trace = []
        self._prise = None
        self.rafraichir()

    def definir_superposition(self, superposition: Superposition | None) -> None:
        if (
            superposition is None
            or self.superposition is None
            or (superposition.volume is not self.superposition.volume)
        ):
            self._doses.clear()
        self.superposition = superposition
        self.rafraichir()

    def rafraichir(self) -> None:
        """Recalcule les images au prochain affichage."""
        self._image = None
        self._image_dose = None
        self.update()

    def valeurs_affichees(self) -> np.ndarray:
        """Les valeurs physiques de la coupe, telles que chaque pixel les montre."""
        return coupe(self.volume, self.plan, self.indice, self.t)

    def dose_affichee(self) -> np.ndarray | None:
        """La superposition relue sur la grille de cette coupe, gardée pour un défilement fluide."""
        if self.superposition is None or self.volume is None:
            return None
        cle = (self.indice, self.t)
        if cle not in self._doses:
            if len(self._doses) >= _MAX_DOSES_GARDEES:
                self._doses.clear()
            self._doses[cle] = self.superposition.sur_coupe(
                self.volume, self.plan, self.indice, self.t
            )
        return self._doses[cle]

    def _preparer(self) -> None:
        if self._image is None:
            self._image = image_grise(
                self.valeurs_affichees(),
                self.bas,
                self.haut,
                self.volume.inverse_monochrome,
            )
        dose = self.dose_affichee()
        if dose is not None and self._image_dose is None:
            reglage = self.superposition
            self._image_dose = image_dose(
                dose, reglage.bas, reglage.haut, reglage.opacite, reglage.palette
            )

    # --- Géométrie de l'écran -------------------------------------------------------------

    def _forme(self) -> tuple[int, int]:
        repere = repere_du_plan(self.volume, self.plan)
        forme = self.volume.donnees.shape[1:]
        return forme[repere.axe_lignes], forme[repere.axe_colonnes]

    def zone_image(self) -> QRectF:
        """Le rectangle occupé par l'image : ses proportions sont celles du patient, en mm."""
        lignes, colonnes = self._forme()
        pas_ligne, pas_colonne = taille_pixel(self.volume, self.plan)
        hauteur_mm = lignes * pas_ligne
        largeur_mm = colonnes * pas_colonne
        echelle = min(self.width() / largeur_mm, self.height() / hauteur_mm)
        largeur = largeur_mm * echelle
        hauteur = hauteur_mm * echelle
        return QRectF(
            (self.width() - largeur) / 2,
            (self.height() - hauteur) / 2,
            largeur,
            hauteur,
        )

    def ecran_du_pixel(self, ligne: float, colonne: float) -> QPointF:
        """Le centre d'un pixel à l'écran : le pixel 0 va de 0 à 1 fois sa taille."""
        zone = self.zone_image()
        lignes, colonnes = self._forme()
        return QPointF(
            zone.left() + (colonne + 0.5) * zone.width() / colonnes,
            zone.top() + (ligne + 0.5) * zone.height() / lignes,
        )

    def position_pixel(self, point: QPointF) -> tuple[float, float]:
        """La position (ligne, colonne) d'un point de l'écran, non arrondie : 0 au centre du
        premier pixel. Hors de l'image, elle est ramenée au bord."""
        zone = self.zone_image()
        lignes, colonnes = self._forme()
        ligne = (point.y() - zone.top()) * lignes / zone.height() - 0.5
        colonne = (point.x() - zone.left()) * colonnes / zone.width() - 0.5
        return (
            min(max(ligne, -0.5), lignes - 0.5),
            min(max(colonne, -0.5), colonnes - 0.5),
        )

    def pixel_de_l_ecran(self, point: QPointF) -> tuple[int, int] | None:
        """Le pixel sous un point de l'écran, ou None hors de l'image."""
        if self.volume is None:
            return None
        zone = self.zone_image()
        if not zone.contains(point):
            return None
        lignes, colonnes = self._forme()
        ligne = int((point.y() - zone.top()) * lignes / zone.height())
        colonne = int((point.x() - zone.left()) * colonnes / zone.width())
        return min(ligne, lignes - 1), min(colonne, colonnes - 1)

    def _voxel_sous(self, point: QPointF) -> tuple[float, float, float] | None:
        pixel = self.pixel_de_l_ecran(point)
        if pixel is None:
            return None
        return voxel_du_pixel(self.volume, self.plan, self.indice, *pixel)

    # --- Dessin ---------------------------------------------------------------------------

    def _chemin(self, points: np.ndarray, fermer: bool = False) -> QPainterPath:
        chemin = QPainterPath(self.ecran_du_pixel(*points[0]))
        for point in points[1:]:
            chemin.lineTo(self.ecran_du_pixel(*point))
        if fermer:
            chemin.closeSubpath()
        return chemin

    def _traces_de(self, structure: Structure) -> list[np.ndarray]:
        cle = (structure.numero, self.indice)
        if cle not in self._traces:
            self._traces[cle] = segments_sur_coupe(
                structure, self.volume, self.plan, self.indice
            )
        return self._traces[cle]

    def _dessiner_structures(self, peintre: QPainter) -> None:
        for structure in self.structures:
            peintre.setPen(QPen(QColor(*structure.couleur), 1.5))
            for trace in self._traces_de(structure):
                peintre.drawPath(self._chemin(trace))

    def _dessiner_rois(self, peintre: QPainter, zone: QRectF) -> None:
        for roi in self.rois:
            couleur = _qcouleur(roi.couleur)
            masque = self.masques_rois.get(id(roi))
            if masque is not None:
                # Une ROI par seuil n'a pas de contour : sa coupe se voit en transparence.
                tranche = coupe_de_masque(self.volume, self.plan, self.indice, masque)
                if tranche.any():
                    couleurs = np.zeros((*tranche.shape, 4), dtype=np.uint8)
                    couleurs[tranche] = (*roi.couleur, 110)
                    peintre.drawImage(zone, image_rgba(couleurs))
                continue
            peintre.setPen(QPen(couleur, 1.5))
            for contour in roi.contours_sur_coupe(self.volume, self.plan, self.indice):
                peintre.drawPath(self._chemin(contour))
                peintre.drawText(
                    self.ecran_du_pixel(*contour[0]) + QPointF(3, -3), roi.nom
                )

    def _sur_cette_coupe(self, points_mm: np.ndarray) -> np.ndarray | None:
        """Les points en pixels s'ils sont tous sur cette coupe, à une demi-coupe près."""
        pixels = np.array(
            [pixel_du_point(self.volume, self.plan, p) for p in points_mm]
        )
        if np.any(np.abs(pixels[:, 0] - self.indice) > 0.5):
            return None
        return pixels[:, 1:]

    def _dessiner_profils(self, peintre: QPainter) -> None:
        peintre.setPen(QPen(_qcouleur(_COULEUR_PROFIL), 1.5))
        for un in self.profils:
            pixels = self._sur_cette_coupe(np.vstack((un.depart_mm, un.arrivee_mm)))
            if pixels is None:
                continue
            peintre.drawPath(self._chemin(pixels))
            peintre.drawText(self.ecran_du_pixel(*pixels[0]) + QPointF(3, -3), un.nom)

    def _dessiner_annotations(self, peintre: QPainter) -> None:
        for annotation in self.annotations:
            if annotation.plan != self.plan or annotation.indice != self.indice:
                continue
            pixels = np.array(
                [
                    pixel_du_point(self.volume, self.plan, p)[1:]
                    for p in annotation.points_mm
                ]
            )
            couleur = _qcouleur(annotation.couleur)
            peintre.setPen(QPen(couleur, 2))
            if annotation.forme == "fleche" and len(pixels) >= 2:
                self._dessiner_fleche(peintre, pixels[0], pixels[-1])
            if annotation.texte:
                self._texte_lisible(
                    peintre, self.ecran_du_pixel(*pixels[0]), annotation.texte, couleur
                )

    def _dessiner_fleche(
        self, peintre: QPainter, queue: np.ndarray, pointe: np.ndarray
    ) -> None:
        debut = self.ecran_du_pixel(*queue)
        fin = self.ecran_du_pixel(*pointe)
        peintre.drawLine(debut, fin)
        angle = math.atan2(fin.y() - debut.y(), fin.x() - debut.x())
        for ecart in (math.radians(150), math.radians(-150)):
            peintre.drawLine(
                fin,
                fin
                + QPointF(10 * math.cos(angle + ecart), 10 * math.sin(angle + ecart)),
            )

    def _texte_lisible(
        self, peintre: QPainter, position: QPointF, texte: str, couleur: QColor
    ) -> None:
        position = position + QPointF(4, -4)
        peintre.setPen(_FOND_IMAGE)
        for ecart_x, ecart_y in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            peintre.drawText(position + QPointF(ecart_x, ecart_y), texte)
        peintre.setPen(couleur)
        peintre.drawText(position, texte)

    def _dessiner_trace_en_cours(self, peintre: QPainter) -> None:
        if not self._trace:
            return
        peintre.setPen(QPen(QColor(ANNOTATION_CHOISIE), 1.5, Qt.PenStyle.DashLine))
        points = np.array(self._trace)
        if self.outil in ("rectangle", "ellipse") and len(points) >= 2:
            premier = self.ecran_du_pixel(*points[0])
            dernier = self.ecran_du_pixel(*points[-1])
            rectangle = QRectF(premier, dernier).normalized()
            if self.outil == "rectangle":
                peintre.drawRect(rectangle)
            else:
                peintre.drawEllipse(rectangle)
        elif self.outil == "sphere" and len(points) >= 2:
            centre = self.ecran_du_pixel(*points[0])
            bord = self.ecran_du_pixel(*points[-1])
            rayon = math.hypot(bord.x() - centre.x(), bord.y() - centre.y())
            peintre.drawEllipse(centre, rayon, rayon)
        elif len(points) >= 2:
            peintre.drawPath(self._chemin(points))

    def _dessiner_croix(self, peintre: QPainter, zone: QRectF) -> None:
        if self.croix is None:
            return
        _indice, ligne, colonne = pixel_du_voxel(self.volume, self.plan, self.croix)
        centre = self.ecran_du_pixel(ligne, colonne)
        couleur = QColor(ANNOTATION_CHOISIE)
        couleur.setAlpha(150)
        peintre.setPen(QPen(couleur, 1))
        peintre.drawLine(
            QPointF(zone.left(), centre.y()), QPointF(zone.right(), centre.y())
        )
        peintre.drawLine(
            QPointF(centre.x(), zone.top()), QPointF(centre.x(), zone.bottom())
        )

    def _dessiner_reperes(self, peintre: QPainter, zone: QRectF) -> None:
        if not self.volume.geometrie_connue:
            return
        haut, bas, gauche, droite = ETIQUETTES_PLAN[self.plan]
        rectangle = zone.adjusted(4, 2, -4, -2)
        drapeaux = Qt.AlignmentFlag
        reperes = (
            (drapeaux.AlignTop | drapeaux.AlignHCenter, haut),
            (drapeaux.AlignBottom | drapeaux.AlignHCenter, bas),
            (drapeaux.AlignLeft | drapeaux.AlignVCenter, gauche),
            (drapeaux.AlignRight | drapeaux.AlignVCenter, droite),
        )
        # Un contour sombre : la lettre reste lisible sur une image claire comme sur le noir.
        for alignement, lettre in reperes:
            peintre.setPen(_FOND_IMAGE)
            for ecart_x, ecart_y in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                peintre.drawText(
                    rectangle.translated(ecart_x, ecart_y), alignement, lettre
                )
            peintre.setPen(_TEXTE_IMAGE)
            peintre.drawText(rectangle, alignement, lettre)

    def _dessiner_avertissement(self, peintre: QPainter, zone: QRectF) -> None:
        """Une superposition forcée le dit sur l'image même : une capture le garde."""
        if self.superposition is None or not self.superposition.forcee:
            return
        peintre.setPen(QColor(ANNOTATION_CHOISIE))
        peintre.drawText(
            zone.adjusted(4, 16, -4, -2),
            Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft,
            "Superposition forcée, sans recalage",
        )

    def paintEvent(self, _evenement: QPaintEvent) -> None:  # noqa: N802
        peintre = QPainter(self)
        peintre.fillRect(self.rect(), _FOND_IMAGE)
        if self.volume is None:
            return
        self._preparer()
        zone = self.zone_image()
        # Sans lissage : chaque carré est une vraie valeur du fichier.
        peintre.drawImage(zone, self._image)
        if self._image_dose is not None:
            peintre.drawImage(zone, self._image_dose)
        peintre.setRenderHint(QPainter.RenderHint.Antialiasing)
        self._dessiner_structures(peintre)
        self._dessiner_rois(peintre, zone)
        self._dessiner_profils(peintre)
        self._dessiner_annotations(peintre)
        self._dessiner_trace_en_cours(peintre)
        peintre.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        self._dessiner_croix(peintre, zone)
        self._dessiner_reperes(peintre, zone)
        self._dessiner_avertissement(peintre, zone)

    # --- Reprise des annotations --------------------------------------------------------

    def _ecrans_de(self, annotation: AnnotationImage) -> list[QPointF]:
        return [
            self.ecran_du_pixel(*pixel_du_point(self.volume, self.plan, p)[1:])
            for p in annotation.points_mm
        ]

    def _rectangle_texte(self, ancre: QPointF, texte: str) -> QRectF:
        """Là où `_texte_lisible` écrit un texte, à partir de son ancre."""
        return QRectF(self.fontMetrics().boundingRect(texte)).translated(
            ancre + QPointF(4, -4)
        )

    def annotation_sous(self, point: QPointF) -> tuple[int, str] | None:
        """L'annotation de cette coupe sous la souris, et la partie prise : `pointe`,
        `queue` ou `tout`. La plus récente passe devant."""
        if self.volume is None:
            return None
        for rang in reversed(range(len(self.annotations))):
            annotation = self.annotations[rang]
            if annotation.plan != self.plan or annotation.indice != self.indice:
                continue
            ecrans = self._ecrans_de(annotation)
            if annotation.forme == "fleche" and len(ecrans) >= 2:
                if _distance(point, ecrans[-1]) <= _RAYON_PRISE:
                    return rang, "pointe"
                if _distance(point, ecrans[0]) <= _RAYON_PRISE:
                    return rang, "queue"
                if (
                    _distance_au_segment(point, ecrans[0], ecrans[-1])
                    <= _RAYON_PRISE / 2
                ):
                    return rang, "tout"
            if annotation.texte and (
                _distance(point, ecrans[0]) <= _RAYON_PRISE
                or self._rectangle_texte(ecrans[0], annotation.texte)
                .adjusted(-3, -3, 3, 3)
                .contains(point)
            ):
                return rang, "tout"
        return None

    def _prendre(self, point: QPointF) -> bool:
        if self.outil not in _OUTILS_QUI_PRENNENT:
            return False
        sous = self.annotation_sous(point)
        if sous is None:
            return False
        rang, partie = sous
        self._prise = (
            rang,
            partie,
            np.array(self.position_pixel(point)),
            np.array(self.annotations[rang].points_mm, dtype=float),
        )
        self.setCursor(Qt.CursorShape.ClosedHandCursor)
        return True

    def _deplacer_prise(self, point: QPointF) -> None:
        rang, partie, depart, origine = self._prise
        ecart = np.array(self.position_pixel(point)) - depart
        pixels = np.array([pixel_du_point(self.volume, self.plan, p) for p in origine])
        bougent = {
            "tout": range(len(pixels)),
            "queue": [0],
            "pointe": [len(pixels) - 1],
        }[partie]
        for k in bougent:
            pixels[k, 1:] += ecart
        self.annotations[rang].points_mm = np.array(
            [
                point_du_pixel(self.volume, self.plan, self.indice, li, co)
                for _i, li, co in pixels
            ]
        )
        self.update()

    def _lacher_prise(self, annuler: bool = False) -> None:
        rang, _partie, _depart, origine = self._prise
        self._prise = None
        self.unsetCursor()
        if rang >= len(self.annotations):
            return
        annotation = self.annotations[rang]
        if annuler:
            annotation.points_mm = origine
            self.update()
        elif not np.allclose(annotation.points_mm, origine):
            self.annotation_deplacee.emit(rang)

    # --- Souris ---------------------------------------------------------------------------

    def annuler_trace(self) -> None:
        if self._prise is not None:
            self._lacher_prise(annuler=True)
        self._trace = []
        self._ecran_depart = None
        self.update()

    def _rendre_trace(self) -> None:
        points = np.array(self._trace, dtype=float)
        outil = self.outil
        self.annuler_trace()
        self.forme_tracee.emit(outil, points)

    def mousePressEvent(self, evenement: QMouseEvent) -> None:  # noqa: N802
        if evenement.button() == Qt.MouseButton.RightButton:
            self._dernier_droit = evenement.position()
            return
        if evenement.button() != Qt.MouseButton.LeftButton or self.volume is None:
            return
        if not self._trace and self._prendre(evenement.position()):
            return
        if self.outil == "naviguer":
            voxel = self._voxel_sous(evenement.position())
            if voxel is not None:
                self.point_choisi.emit(voxel)
            return
        if self.pixel_de_l_ecran(evenement.position()) is None:
            return
        point = self.position_pixel(evenement.position())
        if self.outil == "polygone":
            self._trace.append(point)
            self.update()
        elif self.outil in ("texte", "seuil"):
            self._trace = [point]
            self._rendre_trace()
        else:
            self._trace = [point, point]
            self._ecran_depart = evenement.position()

    def mouseMoveEvent(self, evenement: QMouseEvent) -> None:  # noqa: N802
        position = evenement.position()
        boutons = evenement.buttons()
        if boutons & Qt.MouseButton.RightButton and self._dernier_droit is not None:
            ecart = position - self._dernier_droit
            self._dernier_droit = position
            self.fenetre_tiree.emit(ecart.x(), ecart.y())
            return
        if self._prise is not None:
            self._deplacer_prise(position)
            return
        if (
            not boutons
            and self.outil in _OUTILS_QUI_PRENNENT
            and self.annotation_sous(position) is not None
        ):
            self.setCursor(Qt.CursorShape.OpenHandCursor)
        else:
            self.unsetCursor()
        voxel = self._voxel_sous(position)
        if self.outil == "naviguer":
            if boutons & Qt.MouseButton.LeftButton and voxel is not None:
                self.point_choisi.emit(voxel)
        elif boutons & Qt.MouseButton.LeftButton and self._ecran_depart is not None:
            point = self.position_pixel(position)
            if self.outil == "main_levee":
                self._trace.append(point)
            else:
                self._trace[-1] = point
            self.update()
        self.survol.emit(voxel)

    def mouseReleaseEvent(self, evenement: QMouseEvent) -> None:  # noqa: N802
        self._dernier_droit = None
        if evenement.button() == Qt.MouseButton.LeftButton and self._prise is not None:
            self._lacher_prise()
            return
        if (
            evenement.button() != Qt.MouseButton.LeftButton
            or self._ecran_depart is None
        ):
            return
        ecart = evenement.position() - self._ecran_depart
        self._ecran_depart = None
        trop_court = math.hypot(ecart.x(), ecart.y()) < _DEPLACEMENT_MIN_PIXELS
        if trop_court or (self.outil == "main_levee" and len(self._trace) < 3):
            self.annuler_trace()
            return
        self._rendre_trace()

    def mouseDoubleClickEvent(self, _evenement: QMouseEvent) -> None:  # noqa: N802
        if self.outil == "polygone":
            # Le double-clic ajoute deux fois le dernier sommet : un seul suffit.
            if len(self._trace) >= 2 and self._trace[-1] == self._trace[-2]:
                self._trace.pop()
            if len(self._trace) >= 3:
                self._rendre_trace()
            return
        if self.outil == "naviguer":
            self.agrandissement.emit()

    def keyPressEvent(self, evenement: QKeyEvent) -> None:  # noqa: N802
        if evenement.key() == Qt.Key.Key_Escape and self._prise is not None:
            self._lacher_prise(annuler=True)
            return
        if evenement.key() == Qt.Key.Key_Escape and self._trace:
            self.annuler_trace()
            return
        if evenement.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and (
            self.outil == "polygone" and len(self._trace) >= 3
        ):
            self._rendre_trace()
            return
        super().keyPressEvent(evenement)

    def leaveEvent(self, _evenement: object) -> None:  # noqa: N802
        self.survol.emit(None)

    def wheelEvent(self, evenement: QWheelEvent) -> None:  # noqa: N802
        ecart = evenement.angleDelta().y()
        if ecart:
            self.defilement.emit(1 if ecart > 0 else -1)
        evenement.accept()


class _SignauxRendu(QObject):
    """Rapporte une vue 3D calculée dans son fil de travail."""

    fini = Signal(object)


class Vue3D(QWidget):
    """Le volume vu en transparence ou en projection d'intensité maximale, à faire tourner."""

    agrandissement = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        assurer_ramasse_miettes_principal()
        self.volume: Volume | None = None
        self.structures: list[Structure] = []
        self.t = 0
        self.bas = 0.0
        self.haut = 1.0
        self.azimut = 0.0
        self.elevation = 0.0
        self.mode = "transparence"
        # Ce que montre l'écran : l'image va avec les angles qui l'ont produite.
        self.image: np.ndarray | None = None
        self._rendu_cube: Volume3D | None = None
        self._rendu_angles = (0.0, 0.0)
        self._cube: Volume3D | None = None
        self._cube_cle: tuple[int, int] | None = None
        self._occupe = False
        self._demande = False
        self._dernier: QPointF | None = None
        self._inverser = False
        self._signaux = _SignauxRendu(self)
        self._signaux.fini.connect(self._rendu_fini)
        self.setMinimumSize(120, 120)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def definir(self, volume: Volume | None) -> None:
        self.volume = volume
        self.image = None
        self._rendu_cube = None
        self._cube = None
        self._cube_cle = None
        self._inverser = bool(volume is not None and volume.inverse_monochrome)
        self.update()

    def demander_rendu(self) -> None:
        """Lance un calcul, ou le retient si un autre tourne : seul le dernier état compte."""
        if self.volume is None:
            return
        if self._occupe:
            self._demande = True
            return
        self._occupe = True
        self._demande = False
        cle = (id(self.volume), self.t)
        travail = partial(
            self._calculer,
            self.volume,
            self.t,
            cle,
            self._cube if self._cube_cle == cle else None,
            self.azimut,
            self.elevation,
            self.bas,
            self.haut,
            self.mode,
        )
        threading.Thread(target=travail, daemon=True).start()

    def _calculer(
        self,
        volume: Volume,
        t: int,
        cle: tuple[int, int],
        cube: Volume3D | None,
        azimut: float,
        elevation: float,
        bas: float,
        haut: float,
        mode: str,
    ) -> None:
        """Hors du fil de l'interface : réduit le volume si besoin, puis le rend."""
        if cube is None:
            cube = preparer_3d(volume, t, _TAILLE_3D)
        image = rendre_3d(cube, azimut, elevation, bas, haut, mode)
        with contextlib.suppress(RuntimeError):
            self._signaux.fini.emit((volume, cle, cube, image, azimut, elevation))

    def _rendu_fini(self, resultat: tuple) -> None:
        volume, cle, cube, image, azimut, elevation = resultat
        self._occupe = False
        if volume is self.volume:
            self._cube = cube
            self._cube_cle = cle
            self.image = image
            self._rendu_cube = cube
            self._rendu_angles = (azimut, elevation)
            self.update()
        if self._demande:
            self.demander_rendu()

    # --- Dessin ---------------------------------------------------------------------------

    def _carre(self) -> QRectF:
        cote = min(self.width(), self.height())
        return QRectF((self.width() - cote) / 2, (self.height() - cote) / 2, cote, cote)

    def _contours_a_dessiner(self) -> list[tuple[QColor, np.ndarray]]:
        """Les contours projetés, allégés : le dessin reste fluide quand la vue tourne."""
        total = sum(len(c) for s in self.structures for c in s.contours)
        pas = max(1, math.ceil(total / _POINTS_3D_MAX))
        resultat = []
        for structure in self.structures:
            couleur = QColor(*structure.couleur)
            couleur.setAlpha(170)
            for contour in structure.contours:
                points = np.vstack((contour[::pas], contour[:1]))
                resultat.append(
                    (
                        couleur,
                        projeter_3d(self._rendu_cube, points, *self._rendu_angles),
                    )
                )
        return resultat

    def paintEvent(self, _evenement: QPaintEvent) -> None:  # noqa: N802
        peintre = QPainter(self)
        peintre.fillRect(self.rect(), _FOND_IMAGE)
        if self.image is None:
            return
        carre = self._carre()
        peintre.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        peintre.drawImage(carre, image_grise(self.image, 0.0, 1.0, self._inverser))
        taille = self.image.shape[0]
        echelle = carre.width() / taille
        peintre.setRenderHint(QPainter.RenderHint.Antialiasing)
        for couleur, points in self._contours_a_dessiner():
            peintre.setPen(QPen(couleur, 1))
            chemin = QPainterPath(
                QPointF(
                    carre.left() + (points[0, 1] + 0.5) * echelle,
                    carre.top() + (points[0, 0] + 0.5) * echelle,
                )
            )
            for ligne, colonne in points[1:]:
                chemin.lineTo(
                    carre.left() + (colonne + 0.5) * echelle,
                    carre.top() + (ligne + 0.5) * echelle,
                )
            peintre.drawPath(chemin)

    # --- Souris ---------------------------------------------------------------------------

    def mousePressEvent(self, evenement: QMouseEvent) -> None:  # noqa: N802
        self._dernier = evenement.position()

    def mouseMoveEvent(self, evenement: QMouseEvent) -> None:  # noqa: N802
        if self._dernier is None or not evenement.buttons():
            return
        ecart = evenement.position() - self._dernier
        self._dernier = evenement.position()
        self.azimut = (self.azimut + ecart.x() * 0.6) % 360.0
        self.elevation = (self.elevation + ecart.y() * 0.6) % 360.0
        self.demander_rendu()

    def mouseReleaseEvent(self, _evenement: QMouseEvent) -> None:  # noqa: N802
        self._dernier = None

    def mouseDoubleClickEvent(self, _evenement: QMouseEvent) -> None:  # noqa: N802
        self.agrandissement.emit()


class LegendeDose(QWidget):
    """La correspondance entre les couleurs et les valeurs : sans elle, une couleur ne dit rien."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.palette_nom = "dose"
        self.setFixedHeight(14)

    def paintEvent(self, _evenement: QPaintEvent) -> None:  # noqa: N802
        peintre = QPainter(self)
        degrade = QLinearGradient(0, 0, self.width(), 0)
        couleurs = PALETTES[self.palette_nom]
        for niveau in np.linspace(0.0, 1.0, 9):
            degrade.setColorAt(float(niveau), QColor(*couleurs[int(niveau * 255)]))
        peintre.fillRect(self.rect(), degrade)


class _PanneauCoupe(QWidget):
    """Une vue, son titre et son curseur de défilement."""

    def __init__(self, vue: QWidget, titre: str, curseur: bool = True) -> None:
        super().__init__()
        self.vue = vue
        self.titre = QLabel(titre)
        self.titre.setObjectName("discret")
        self.curseur = QSlider(Qt.Orientation.Horizontal) if curseur else None
        disposition = QVBoxLayout(self)
        disposition.setContentsMargins(2, 2, 2, 2)
        disposition.setSpacing(2)
        disposition.addWidget(self.titre)
        disposition.addWidget(vue, stretch=1)
        if self.curseur is not None:
            disposition.addWidget(self.curseur)


def _nom_superposition(volume: Volume) -> str:
    """Le nom court d'une superposition, dans la lecture : « dose », « PT »…"""
    return "dose" if volume.modalite == "RTDOSE" else volume.modalite


class VisualiseurVolume(QWidget):
    """Affiche un volume dans trois coupes liées et une vue 3D. Réutilisable partout.

    Il ne connaît ni les pages ni les archives : le cahier de labo et l'API Python
    (`medphystools.visualiser`) s'en servent tels quels. Les ROI, profils et annotations
    sont gardés en mm : ils restent valables quand la même série est relue, ou qu'une autre
    série de même repère est affichée.
    """

    mesures_changees = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        from medphystools.interface.mesures_visualiseur import (  # noqa: PLC0415
            PanneauMesures,
        )

        self.volume: Volume | None = None
        self.superposition: Superposition | None = None
        self._superposee: Volume | None = None
        self._nom_superposee = ""
        self.structures: tuple[Structure, ...] = ()
        self.rois: list[ROI] = []
        self._masques: dict[int, np.ndarray] = {}
        self.profils: list[Profil] = []
        self.annotations: list[AnnotationImage] = []
        self._cadre_mesures: str | None = None
        self._dose_maximale = 0.0
        self.voxel: list[int] = [0, 0, 0]
        self.t = 0
        self.plan_actif = "axial"
        self._agrandie: QWidget | None = None
        self._remplissage = False
        self._compteurs = {"roi": 0, "profil": 0}
        # Pour les tests : les questions à l'utilisateur passent par ces fonctions.
        self.demander_texte: Callable[[str], str | None] = self._demander_texte
        self.choisir_fichier_svg: Callable[[], str] = self._choisir_fichier_svg
        self.choisir_fichier_rtstruct: Callable[[], str] = (
            self._choisir_fichier_rtstruct
        )
        # Les en-têtes des images affichées, que l'hôte sait relire : un RTSTRUCT y reprend
        # le patient, l'étude et les images de chaque contour.
        self.entetes_images: Callable[[], Sequence[Dataset]] = lambda: ()

        self.vues = {plan: VueCoupe(plan) for plan in PLANS}
        self.vue_3d = Vue3D()
        self.vue_3d.agrandissement.connect(partial(self._agrandir, "3d"))
        self.panneaux = {
            plan: _PanneauCoupe(vue, _LIBELLES_PLAN[plan])
            for plan, vue in self.vues.items()
        }
        self.panneau_3d = _PanneauCoupe(
            self.vue_3d, "Vue 3D : glisser pour tourner", curseur=False
        )
        for plan, vue in self.vues.items():
            vue.defilement.connect(partial(self._defiler, plan))
            vue.point_choisi.connect(partial(self._point_choisi, plan))
            vue.survol.connect(self._survol)
            vue.fenetre_tiree.connect(self._fenetre_tiree)
            vue.agrandissement.connect(partial(self._agrandir, plan))
            vue.forme_tracee.connect(partial(self._forme_tracee, plan))
            vue.annotation_deplacee.connect(self._annotation_deplacee)
            self.panneaux[plan].curseur.valueChanged.connect(
                partial(self._curseur_bouge, plan)
            )
        grille = QGridLayout()
        grille.setContentsMargins(0, 0, 0, 0)
        grille.setSpacing(4)
        grille.addWidget(self.panneaux["axial"], 0, 0)
        grille.addWidget(self.panneaux["sagittal"], 0, 1)
        grille.addWidget(self.panneaux["coronal"], 1, 0)
        grille.addWidget(self.panneau_3d, 1, 1)
        zone_vues = QWidget()
        zone_vues.setLayout(grille)

        self.boutons_outils: dict[str, QToolButton] = {}
        self.groupe_outils = QButtonGroup(self)
        self.groupe_outils.setExclusive(True)
        barre_outils = QHBoxLayout()
        barre_outils.setSpacing(2)
        for cle, libelle, aide in OUTILS:
            bouton = QToolButton()
            bouton.setText(libelle)
            bouton.setToolTip(aide)
            bouton.setCheckable(True)
            bouton.clicked.connect(partial(self.choisir_outil, cle))
            self.groupe_outils.addButton(bouton)
            self.boutons_outils[cle] = bouton
            barre_outils.addWidget(bouton)
            if cle == "naviguer":
                barre_outils.addSpacing(8)
        self.boutons_outils["naviguer"].setChecked(True)
        barre_outils.addStretch()
        self.bouton_capture = QToolButton()
        self.bouton_capture.setText("Capture SVG")
        self.bouton_capture.setToolTip(
            "Capture les 4 vues en une image SVG, avec ROI, profils et annotations "
            "modifiables. Ouvert depuis une page, la capture rejoint ses notes."
        )
        self.bouton_capture.clicked.connect(self.demander_capture)
        barre_outils.addWidget(self.bouton_capture)
        self.bouton_copier = QToolButton()
        self.bouton_copier.setText("Copier la position")
        self.bouton_copier.setToolTip(
            "Copie la position de la croix en mm, son voxel et ses coupes, à coller dans "
            "un script Python"
        )
        self.bouton_copier.clicked.connect(self.copier_position)
        barre_outils.addWidget(self.bouton_copier)

        self.lecture = QLabel("")
        self.lecture.setTextFormat(Qt.TextFormat.PlainText)
        self.lecture.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        self.lecture.setToolTip(
            "Valeur physique sous la souris. Molette : coupe. Clic : viser. "
            "Clic droit tiré : fenêtrage. Double-clic : agrandir une vue."
        )

        self.choix_fenetre = QComboBox()
        self.choix_fenetre.activated.connect(self._fenetre_choisie)
        self.champ_bas = self._champ_fenetre("Bas de la fenêtre")
        self.champ_haut = self._champ_fenetre("Haut de la fenêtre")
        self.choix_3d = QComboBox()
        self.choix_3d.addItem("Transparence", "transparence")
        self.choix_3d.addItem("Intensité maximale", "mip")
        self.choix_3d.currentIndexChanged.connect(self._mode_3d_change)
        self.curseur_temps = QSlider(Qt.Orientation.Horizontal)
        self.curseur_temps.valueChanged.connect(self.aller_a_la_phase)
        self.libelle_temps = QLabel("")
        self.zone_temps = QWidget()
        ligne_temps = QHBoxLayout(self.zone_temps)
        ligne_temps.setContentsMargins(0, 0, 0, 0)
        ligne_temps.addWidget(self.libelle_temps)
        ligne_temps.addWidget(self.curseur_temps, stretch=1)

        commandes = QHBoxLayout()
        commandes.addWidget(QLabel("Fenêtre"))
        commandes.addWidget(self.choix_fenetre)
        commandes.addWidget(self.champ_bas)
        commandes.addWidget(self.champ_haut)
        commandes.addSpacing(12)
        commandes.addWidget(QLabel("3D"))
        commandes.addWidget(self.choix_3d)
        commandes.addSpacing(12)
        commandes.addWidget(self.zone_temps, stretch=1)

        self.remarques = QLabel("")
        self.remarques.setObjectName("discret")
        self.remarques.setWordWrap(True)
        self.remarques.setTextFormat(Qt.TextFormat.PlainText)

        gauche = QWidget()
        disposition_gauche = QVBoxLayout(gauche)
        disposition_gauche.setContentsMargins(0, 0, 0, 0)
        disposition_gauche.addLayout(barre_outils)
        disposition_gauche.addWidget(zone_vues, stretch=1)
        disposition_gauche.addWidget(self.lecture)
        disposition_gauche.addLayout(commandes)
        disposition_gauche.addWidget(self.remarques)

        self.liste_structures = QListWidget()
        self.liste_structures.itemChanged.connect(self._structures_changees)
        self.titre_structures = QLabel("Structures")

        self.titre_dose = QLabel("Superposition")
        self.case_dose = QCheckBox("Afficher la superposition")
        self.case_dose.setChecked(True)
        self.case_dose.toggled.connect(self._dose_changee)
        self.choix_palette = QComboBox()
        for cle, libelle in LIBELLES_PALETTES.items():
            self.choix_palette.addItem(libelle, cle)
        self.choix_palette.setToolTip("Couleurs de la superposition")
        self.choix_palette.activated.connect(self._dose_changee)
        self.curseur_opacite = QSlider(Qt.Orientation.Horizontal)
        self.curseur_opacite.setRange(5, 100)
        self.curseur_opacite.setValue(40)
        self.curseur_opacite.setToolTip("Opacité de la superposition")
        self.curseur_opacite.valueChanged.connect(self._dose_changee)
        self.champ_seuil = QSpinBox()
        self.champ_seuil.setRange(0, 99)
        self.champ_seuil.setValue(10)
        self.champ_seuil.setSuffix(" % du max")
        self.champ_seuil.setToolTip("En dessous, rien ne se superpose à l'image")
        self.champ_seuil.valueChanged.connect(self._dose_changee)
        self.champ_sature = QSpinBox()
        self.champ_sature.setRange(1, 100)
        self.champ_sature.setValue(100)
        self.champ_sature.setSuffix(" % du max")
        self.champ_sature.setToolTip("Au-dessus, la couleur ne change plus")
        self.champ_sature.valueChanged.connect(self._dose_changee)
        self.legende_dose = LegendeDose()
        self.echelle_dose = QLabel("")
        self.echelle_dose.setObjectName("discret")
        self.zone_dose = QWidget()
        disposition_dose = QVBoxLayout(self.zone_dose)
        disposition_dose.setContentsMargins(0, 0, 0, 0)
        disposition_dose.addWidget(self.titre_dose)
        ligne_case = QHBoxLayout()
        ligne_case.addWidget(self.case_dose)
        ligne_case.addWidget(self.choix_palette, stretch=1)
        disposition_dose.addLayout(ligne_case)
        ligne_dose = QHBoxLayout()
        ligne_dose.addWidget(self.curseur_opacite, stretch=1)
        ligne_dose.addWidget(self.champ_seuil)
        ligne_dose.addWidget(self.champ_sature)
        disposition_dose.addLayout(ligne_dose)
        disposition_dose.addWidget(self.legende_dose)
        disposition_dose.addWidget(self.echelle_dose)
        self.case_forcer = QCheckBox(
            "Superposer quand même, par les coordonnées DICOM (sans recalage)"
        )
        self.case_forcer.setToolTip(
            "Les deux séries n'ont pas le même repère : rien ne garantit leur alignement."
        )
        self.case_forcer.toggled.connect(self._forcer_change)

        self.table_balises = QTableWidget(0, 2)
        self.table_balises.setHorizontalHeaderLabels(["Balise", "Valeur"])
        self.table_balises.verticalHeader().setVisible(False)
        self.table_balises.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table_balises.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.ResizeToContents
        )
        self.table_balises.horizontalHeader().setStretchLastSection(True)
        self.mesures = PanneauMesures()
        self.mesures.retrait_demande.connect(self._retrait_demande)
        self.mesures.renommage.connect(self._renommage)
        self.mesures.rtstruct_demande.connect(self.demander_rtstruct)
        self.mesures.aller_demande.connect(self.aller_a_la_mesure)
        self.onglets_droite = QTabWidget()
        self.onglets_droite.addTab(self.table_balises, "Balises principales")
        self.onglets_droite.addTab(self.mesures, "Mesures")

        droite = QWidget()
        disposition_droite = QVBoxLayout(droite)
        disposition_droite.setContentsMargins(0, 0, 0, 0)
        disposition_droite.addWidget(self.titre_structures)
        disposition_droite.addWidget(self.liste_structures, stretch=1)
        disposition_droite.addWidget(self.zone_dose)
        disposition_droite.addWidget(self.case_forcer)
        disposition_droite.addWidget(self.onglets_droite, stretch=3)

        separation = QSplitter(Qt.Orientation.Horizontal)
        separation.addWidget(gauche)
        separation.addWidget(droite)
        separation.setStretchFactor(0, 4)
        separation.setStretchFactor(1, 1)
        separation.setSizes([800, 300])
        disposition = QVBoxLayout(self)
        disposition.setContentsMargins(0, 0, 0, 0)
        disposition.addWidget(separation)
        self.vider()

    def _champ_fenetre(self, aide: str) -> QDoubleSpinBox:
        champ = QDoubleSpinBox()
        champ.setRange(-1e12, 1e12)
        champ.setDecimals(3)
        champ.setToolTip(aide)
        champ.setKeyboardTracking(False)
        champ.valueChanged.connect(self._champs_fenetre_changes)
        return champ

    @property
    def dose(self) -> Volume | None:
        """Le volume superposé à l'image : une dose, une TEP, une TEMP…"""
        return self.superposition.volume if self.superposition is not None else None

    # --- Contenu --------------------------------------------------------------------------

    def vider(self) -> None:
        """Retire ce qui était affiché. Les mesures restent, pour une série relue."""
        self.volume = None
        self.superposition = None
        self._superposee = None
        self.structures = ()
        self._masques.clear()
        for vue in self.vues.values():
            vue.structures = []
            vue.masques_rois = {}
            vue.definir(None)
        self.vue_3d.structures = []
        self.vue_3d.definir(None)
        self.lecture.setText("")
        self.remarques.setText("")
        self.liste_structures.clear()
        self.table_balises.setRowCount(0)
        self.titre_structures.setVisible(False)
        self.liste_structures.setVisible(False)
        self.zone_dose.setVisible(False)
        self.case_forcer.setVisible(False)
        self.zone_temps.setVisible(False)

    def afficher(
        self,
        volume: Volume,
        structures: Sequence[Structure] = (),
        dose: Volume | None = None,
        balises: Sequence[tuple[str, str]] = (),
        remarques: Sequence[str] = (),
        superposition: Volume | None = None,
        forcer: bool = False,
        nom_superposition: str = "",
    ) -> None:
        """Montre un volume, avec ses structures et une série superposée.

        `dose` et `superposition` désignent la même chose : un second volume en couleur.
        Il ne se superpose que s'il partage le repère de l'image, sauf avec `forcer`.
        """
        self.volume = volume
        self.structures = tuple(structures)
        self._lignes_remarques = [*volume.avertissements, *remarques]
        self._superposee = superposition if superposition is not None else dose
        self._nom_superposee = nom_superposition
        self.t = 0
        forme = volume.donnees.shape[1:]
        self.voxel = [taille // 2 for taille in forme]
        # Un scanner a des niveaux habituels. Sur toute sa dynamique, il serait saturé ou gris.
        scanner = volume.unite == "HU"
        bas, haut = (
            _FENETRES_SCANNER[_FENETRE_SCANNER_DEFAUT]
            if scanner
            else fenetre_automatique(volume)
        )
        self._remplissage = True
        for plan, vue in self.vues.items():
            vue.t = 0
            vue.definir(volume)
            curseur = self.panneaux[plan].curseur
            curseur.setRange(0, nombre_de_coupes(volume, plan) - 1)
        self.vue_3d.t = 0
        self.vue_3d.definir(volume)
        self.choix_fenetre.clear()
        self.choix_fenetre.addItem(_AUTOMATIQUE)
        if scanner:
            self.choix_fenetre.addItems(list(_FENETRES_SCANNER))
        self.choix_fenetre.addItem(_PERSONNALISEE)
        if scanner:
            self.choix_fenetre.setCurrentText(_FENETRE_SCANNER_DEFAUT)
        self.curseur_temps.setRange(0, volume.phases - 1)
        self.curseur_temps.setValue(0)
        self.zone_temps.setVisible(volume.phases > 1)
        self._remplir_structures()
        self._remplir_balises(balises)
        self.case_forcer.blockSignals(True)
        self.case_forcer.setChecked(forcer)
        self.case_forcer.blockSignals(False)
        self._preparer_superposition()
        self._remplissage = False
        self._montrer_volumes_utiles()
        self.definir_fenetre(bas, haut)
        self.mesures.proposer_seuil(bas)
        self._ecrire_phase()
        self._appliquer_voxel()
        self._reprendre_mesures()
        self._afficher_lecture(tuple(self.voxel))

    def _montrer_volumes_utiles(self) -> None:
        """Une image seule n'a qu'une vue : ses autres coupes ne montreraient qu'une ligne."""
        volume_entier = (
            self.volume.geometrie_connue and min(self.volume.donnees.shape[1:]) > 1
        )
        self.panneaux["sagittal"].setVisible(volume_entier)
        self.panneaux["coronal"].setVisible(volume_entier)
        self.panneau_3d.setVisible(volume_entier)
        self.choix_3d.setEnabled(volume_entier)
        self._agrandie = None
        self.panneaux["axial"].setVisible(True)
        titre = _LIBELLES_PLAN["axial"] if volume_entier else "Image"
        self.panneaux["axial"].titre.setText(titre)

    def _remplir_structures(self) -> None:
        self.liste_structures.clear()
        for structure in self.structures:
            element = QListWidgetItem(structure.nom)
            element.setFlags(element.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            element.setCheckState(Qt.CheckState.Checked)
            pastille = QPixmap(12, 12)
            pastille.fill(QColor(*structure.couleur))
            element.setIcon(QIcon(pastille))
            self.liste_structures.addItem(element)
        presentes = bool(self.structures)
        self.titre_structures.setVisible(presentes)
        self.liste_structures.setVisible(presentes)
        self._appliquer_structures()

    def _remplir_balises(self, balises: Sequence[tuple[str, str]]) -> None:
        self.table_balises.setRowCount(len(balises))
        for rang, (libelle, valeur) in enumerate(balises):
            self.table_balises.setItem(rang, 0, QTableWidgetItem(libelle))
            self.table_balises.setItem(rang, 1, QTableWidgetItem(valeur))

    def structures_visibles(self) -> list[Structure]:
        return [
            structure
            for rang, structure in enumerate(self.structures)
            if self.liste_structures.item(rang).checkState() == Qt.CheckState.Checked
        ]

    def _appliquer_structures(self) -> None:
        visibles = self.structures_visibles()
        for vue in self.vues.values():
            vue.structures = visibles
            vue.update()
        self.vue_3d.structures = visibles
        self.vue_3d.update()

    def _structures_changees(self, _element: QListWidgetItem) -> None:
        self._appliquer_structures()

    # --- Superposition --------------------------------------------------------------------

    def _preparer_superposition(self) -> None:
        """Superpose le second volume s'il partage le repère, ou si l'on force."""
        autre = self._superposee
        lignes = list(self._lignes_remarques)
        self.superposition = None
        refusee = autre is not None and not meme_repere(self.volume, autre)
        if autre is not None and (not refusee or self.case_forcer.isChecked()):
            self.superposition = Superposition.automatique(
                self.volume, autre, forcer=True, nom=self._nom_superposee
            )
            self._dose_maximale = float(np.nanmax(autre.donnees))
            self.choix_palette.setCurrentIndex(
                self.choix_palette.findData(self.superposition.palette)
            )
            if self.superposition.forcee:
                lignes.append(AVERTISSEMENT_FORCE)
        elif refusee:
            nom = "Dose" if autre.modalite == "RTDOSE" else "Série"
            lignes.append(
                f"{nom} non superposée : son repère diffère de celui de l'image."
            )
        self.case_forcer.setVisible(refusee)
        self.remarques.setText("\n".join(lignes))
        self.zone_dose.setVisible(self.superposition is not None)
        if self.superposition is not None:
            nom = self._nom_superposee or _nom_superposition(autre)
            self.titre_dose.setText(f"Superposition : {nom}")
        self._dose_changee()

    def _forcer_change(self, _coche: bool) -> None:
        if self.volume is not None and not self._remplissage:
            self._preparer_superposition()
            self._afficher_lecture(tuple(self.voxel))

    def _dose_changee(self, *_args: object) -> None:
        if self.volume is None:
            return
        reglage = self.superposition
        if reglage is not None:
            maximum = self._dose_maximale
            reglage.bas = maximum * self.champ_seuil.value() / 100.0
            reglage.haut = max(maximum * self.champ_sature.value() / 100.0, reglage.bas)
            reglage.opacite = self.curseur_opacite.value() / 100.0
            reglage.palette = self.choix_palette.currentData()
            self.legende_dose.palette_nom = reglage.palette
            self.legende_dose.update()
            self.echelle_dose.setText(
                f"{reglage.bas:.4g} à {reglage.haut:.4g} {reglage.volume.unite}"
            )
        affichee = reglage if self.case_dose.isChecked() else None
        for vue in self.vues.values():
            vue.definir_superposition(affichee)

    # --- Navigation -----------------------------------------------------------------------

    def _defiler(self, plan: str, sens: int) -> None:
        self.plan_actif = plan
        self.aller_a_la_coupe(plan, self.vues[plan].indice + sens)

    def _curseur_bouge(self, plan: str, valeur: int) -> None:
        if not self._remplissage and self.volume is not None:
            self.plan_actif = plan
            self.aller_a_la_coupe(plan, valeur)

    def _point_choisi(self, plan: str, voxel: Sequence[float]) -> None:
        self.plan_actif = plan
        self.aller_au_voxel(voxel)

    def aller_a_la_coupe(self, plan: str, indice: int) -> None:
        """Change de coupe dans un plan : la croix suit, et les autres vues avec elle."""
        if self.volume is None:
            return
        repere = repere_du_plan(self.volume, plan)
        voxel = list(self.voxel)
        voxel[repere.axe_fixe] = indice
        self.aller_au_voxel(voxel)

    def aller_au_voxel(self, voxel: Sequence[float]) -> None:
        """Place la croix sur un voxel (z, y, x) : les trois coupes passent par lui."""
        forme = self.volume.donnees.shape[1:]
        self.voxel = [
            min(max(round(float(v)), 0), taille - 1)
            for v, taille in zip(voxel, forme, strict=True)
        ]
        self._appliquer_voxel()
        self._afficher_lecture(tuple(self.voxel))

    def aller_au_point(self, point_mm: Sequence[float]) -> None:
        """Place la croix au plus près d'une position en mm, dans le repère patient."""
        self.aller_au_voxel(voxel_du_point(self.volume, point_mm))

    def position_mm(self) -> np.ndarray:
        """La position de la croix en mm, dans le repère patient (LPS)."""
        z, y, x = self.voxel
        return self.volume.vers_patient(x, y, z)

    def coupes(self) -> dict[str, int]:
        """L'indice de la coupe affichée dans chaque plan, à partir de 0."""
        return {plan: vue.indice for plan, vue in self.vues.items()}

    def _appliquer_voxel(self) -> None:
        self._remplissage = True
        for plan, vue in self.vues.items():
            indice = round(pixel_du_voxel(self.volume, plan, self.voxel)[0])
            if indice != vue.indice:
                vue.indice = indice
                vue.annuler_trace()
                vue.rafraichir()
            vue.croix = tuple(self.voxel)
            vue.update()
            panneau = self.panneaux[plan]
            panneau.curseur.setValue(indice)
            if plan != "axial" or panneau.titre.text() != "Image":
                panneau.titre.setText(
                    f"{_LIBELLES_PLAN[plan]} : {indice + 1}/{nombre_de_coupes(self.volume, plan)}"
                )
        self._remplissage = False

    def aller_a_la_phase(self, t: int) -> None:
        """Change de phase d'un volume 4D."""
        if self.volume is None or self._remplissage:
            return
        self.t = t
        for vue in self.vues.values():
            vue.t = t
            vue.rafraichir()
        self.vue_3d.t = t
        self.vue_3d.demander_rendu()
        self._ecrire_phase()
        self._afficher_lecture(tuple(self.voxel))
        self._actualiser_rois()

    def _ecrire_phase(self) -> None:
        if self.volume.phases > 1:
            self.libelle_temps.setText(f"Phase {self.t + 1}/{self.volume.phases}")

    def _agrandir(self, cle: str) -> None:
        """Double-clic : une vue prend toute la place, un autre double-clic la rend."""
        if not self.volume.geometrie_connue or min(self.volume.donnees.shape[1:]) <= 1:
            return
        cible = self.panneau_3d if cle == "3d" else self.panneaux[cle]
        tous = [*self.panneaux.values(), self.panneau_3d]
        if self._agrandie is cible:
            self._agrandie = None
            for panneau in tous:
                panneau.setVisible(True)
            return
        self._agrandie = cible
        for panneau in tous:
            panneau.setVisible(panneau is cible)

    # --- Lecture des valeurs --------------------------------------------------------------

    def _survol(self, voxel: tuple[float, float, float] | None) -> None:
        self._afficher_lecture(voxel if voxel is not None else tuple(self.voxel))

    def texte_de_lecture(self, voxel: Sequence[float]) -> str:
        """Dit la valeur physique d'un voxel, son unité, sa position et sa superposition."""
        z, y, x = (int(v) for v in voxel)
        valeur = self.volume.valeur(self.t, z, y, x)
        unite = f" {self.volume.unite}" if self.volume.unite else ""
        morceaux = [f"{valeur:.6g}{unite}"]
        if self.volume.geometrie_connue:
            px, py, pz = self.volume.vers_patient(x, y, z)
            morceaux.append(f"x = {px:.1f}, y = {py:.1f}, z = {pz:.1f} mm")
        morceaux.append(f"voxel (z, y, x) = ({z}, {y}, {x})")
        if self.superposition is not None:
            point = self.volume.vers_patient(x, y, z)
            autre = self.superposition.volume
            lue = valeur_au_point(autre, point, self.t)
            texte = (
                "hors de la grille" if math.isnan(lue) else f"{lue:.5g} {autre.unite}"
            )
            nom = self._nom_superposee or _nom_superposition(autre)
            morceaux.append(f"{nom} : {texte}")
        return "  |  ".join(morceaux)

    def texte_position(self) -> str:
        """La position de la croix, écrite comme une ligne de Python à coller."""
        z, y, x = self.voxel
        point = self.position_mm()
        coupes = ", ".join(f"{plan} {indice}" for plan, indice in self.coupes().items())
        return (
            f"position_mm = ({point[0]:.2f}, {point[1]:.2f}, {point[2]:.2f})  "
            f"# voxel (z, y, x) = ({z}, {y}, {x}) ; coupes : {coupes}"
        )

    def copier_position(self) -> None:
        if self.volume is not None:
            QApplication.clipboard().setText(self.texte_position())

    def _afficher_lecture(self, voxel: Sequence[float]) -> None:
        self.lecture.setText(self.texte_de_lecture(voxel))

    # --- Fenêtrage ------------------------------------------------------------------------

    def definir_fenetre(self, bas: float, haut: float) -> None:
        """Change la fenêtre d'affichage. Les données, elles, ne changent jamais."""
        if not bas < haut:
            return
        self._remplissage = True
        self.champ_bas.setValue(bas)
        self.champ_haut.setValue(haut)
        self._remplissage = False
        for vue in self.vues.values():
            vue.bas = bas
            vue.haut = haut
            vue.rafraichir()
        self.vue_3d.bas = bas
        self.vue_3d.haut = haut
        self.vue_3d.demander_rendu()

    @property
    def fenetre(self) -> tuple[float, float]:
        vue = self.vues["axial"]
        return vue.bas, vue.haut

    def _fenetre_choisie(self, _rang: int) -> None:
        if self.volume is None:
            return
        choix = self.choix_fenetre.currentText()
        if choix == _AUTOMATIQUE:
            self.definir_fenetre(*fenetre_automatique(self.volume, self.t))
        elif choix in _FENETRES_SCANNER:
            self.definir_fenetre(*_FENETRES_SCANNER[choix])

    def _marquer_personnalisee(self) -> None:
        self.choix_fenetre.setCurrentText(_PERSONNALISEE)

    def _champs_fenetre_changes(self, _valeur: float) -> None:
        if self._remplissage or self.volume is None:
            return
        self._marquer_personnalisee()
        self.definir_fenetre(self.champ_bas.value(), self.champ_haut.value())

    def _fenetre_tiree(self, ecart_x: float, ecart_y: float) -> None:
        """Vers la droite, la fenêtre s'élargit. Vers le haut, son centre monte."""
        bas = self.vues["axial"].bas
        haut = self.vues["axial"].haut
        pas = max(haut - bas, 1e-9) / 256.0
        largeur = max(haut - bas + ecart_x * pas, pas)
        centre = (bas + haut) / 2 - ecart_y * pas
        self._marquer_personnalisee()
        self.definir_fenetre(centre - largeur / 2, centre + largeur / 2)

    def _mode_3d_change(self, _rang: int) -> None:
        self.vue_3d.mode = self.choix_3d.currentData()
        self.vue_3d.demander_rendu()

    # --- Outils : ROI, profils, annotations -----------------------------------------------

    def choisir_outil(self, cle: str) -> None:
        """Change l'outil de la souris : naviguer, tracer une ROI, un profil, annoter."""
        self.boutons_outils[cle].setChecked(True)
        for vue in self.vues.values():
            vue.annuler_trace()
            vue.outil = cle
        if cle == "seuil":
            self.onglets_droite.setCurrentWidget(self.mesures)
            self.mesures.onglets.setCurrentIndex(0)

    def _demander_texte(self, titre: str) -> str | None:
        texte, accepte = QInputDialog.getText(self, titre, "Texte de l'annotation :")
        return texte if accepte else None

    def _nouveau_nom(self, nature: str) -> str:
        self._compteurs[nature] += 1
        return f"{nature}_{self._compteurs[nature]}"

    def _forme_tracee(self, plan: str, outil: str, pixels: np.ndarray) -> None:
        """Une forme tracée à la souris devient une ROI, un profil ou une annotation, en mm."""
        if self.volume is None:
            return
        self.plan_actif = plan
        indice = self.vues[plan].indice
        points = np.array(
            [point_du_pixel(self.volume, plan, indice, li, co) for li, co in pixels]
        )
        if outil == "profil":
            self.ajouter_profil(points[0], points[-1])
        elif outil in ("rectangle", "ellipse", "polygone", "main_levee"):
            forme = "polygone" if outil == "main_levee" else outil
            self.ajouter_roi(ROI(self._nouveau_nom("roi"), forme, plan, indice, points))
        elif outil == "sphere":
            rayon = float(np.linalg.norm(points[-1] - points[0]))
            self.ajouter_roi(
                ROI(
                    self._nouveau_nom("roi"),
                    "sphere",
                    centre_mm=points[0],
                    rayon_mm=rayon,
                )
            )
        elif outil == "seuil":
            reglages = self.mesures.reglages_seuil()
            sur_la_coupe = reglages["sur_la_coupe"]
            self.ajouter_roi(
                ROI(
                    self._nouveau_nom("roi"),
                    "seuil",
                    plan if sur_la_coupe else None,
                    indice if sur_la_coupe else None,
                    seuil_bas=reglages["seuil_bas"],
                    seuil_haut=reglages["seuil_haut"],
                    pourcentage_du_max=reglages["pourcentage_du_max"],
                    graine_mm=points[0] if reglages["connexe"] else None,
                )
            )
        elif outil == "fleche":
            self.ajouter_annotation(AnnotationImage("fleche", plan, indice, points))
        elif outil == "texte":
            texte = self.demander_texte("Annotation")
            if texte:
                self.ajouter_annotation(
                    AnnotationImage("texte", plan, indice, points[:1], texte)
                )

    def ajouter_roi(self, roi: ROI) -> ROI:
        """Ajoute une ROI, en mm : ses statistiques se calculent aussitôt."""
        if roi.couleur == ROI.__dataclass_fields__["couleur"].default:
            roi.couleur = _COULEURS_ROI[len(self.rois) % len(_COULEURS_ROI)]
        self.rois.append(roi)
        self._noter_cadre()
        self._actualiser_rois()
        self.onglets_droite.setCurrentWidget(self.mesures)
        self.mesures.onglets.setCurrentIndex(0)
        self.mesures_changees.emit()
        return roi

    def ajouter_profil(
        self,
        depart_mm: Sequence[float],
        arrivee_mm: Sequence[float],
        nom: str | None = None,
    ) -> Profil:
        """Trace un profil entre deux positions en mm, sur l'image affichée."""
        un = profil(
            self.volume,
            depart_mm,
            arrivee_mm,
            self.t,
            nom=nom or self._nouveau_nom("profil"),
        )
        self.profils.append(un)
        self._noter_cadre()
        self._actualiser_profils()
        self.onglets_droite.setCurrentWidget(self.mesures)
        self.mesures.onglets.setCurrentIndex(1)
        self.mesures_changees.emit()
        return un

    def ajouter_annotation(self, annotation: AnnotationImage) -> AnnotationImage:
        self.annotations.append(annotation)
        self._noter_cadre()
        self._actualiser_annotations()
        self.mesures_changees.emit()
        return annotation

    def effacer_mesures(self) -> None:
        """Retire toutes les ROI, tous les profils et toutes les annotations."""
        self.rois.clear()
        self.profils.clear()
        self.annotations.clear()
        self._masques.clear()
        self._compteurs = {"roi": 0, "profil": 0}
        self._cadre_mesures = None
        if self.volume is not None:
            self._actualiser_rois()
            self._actualiser_profils()
            self._actualiser_annotations()
        self.mesures_changees.emit()

    def definir_mesures(
        self,
        rois: Sequence[ROI],
        profils: Sequence[Profil | DefinitionProfil],
        annotations: Sequence[AnnotationImage],
    ) -> None:
        """Remplace les mesures, par exemple par celles qu'une page a gardées.

        Les profils se relisent sur l'image affichée. Rien n'est signalé à l'hôte : ce
        sont déjà les siennes.
        """
        self.rois = list(rois)
        self.annotations = list(annotations)
        self.profils = []
        for un in profils:
            with contextlib.suppress(ValueError):
                self.profils.append(
                    profil(self.volume, un.depart_mm, un.arrivee_mm, self.t, nom=un.nom)
                )
        for nature, liste in (("roi", self.rois), ("profil", self.profils)):
            numeros = [
                int(m.nom.removeprefix(f"{nature}_"))
                for m in liste
                if m.nom.removeprefix(f"{nature}_").isdigit()
            ]
            self._compteurs[nature] = max(numeros, default=0)
        self._cadre_mesures = self.volume.cadre_reference if self.volume else None
        self._actualiser_rois()
        self._actualiser_profils()
        self._actualiser_annotations()

    def _annotation_deplacee(self, _rang: int) -> None:
        self._actualiser_annotations()
        self.mesures_changees.emit()

    def aller_a_la_mesure(self, nature: str, rang: int) -> None:
        """Montre une ROI, un profil ou une annotation : la croix va sur sa coupe."""
        if self.volume is None:
            return
        if nature == "annotation" and 0 <= rang < len(self.annotations):
            annotation = self.annotations[rang]
            self.plan_actif = annotation.plan
            self.aller_au_point(np.mean(annotation.points_mm, axis=0))
            self.aller_a_la_coupe(annotation.plan, annotation.indice)
        elif nature == "profil" and 0 <= rang < len(self.profils):
            un = self.profils[rang]
            self.aller_au_point((un.depart_mm + un.arrivee_mm) / 2)
        elif nature == "roi" and 0 <= rang < len(self.rois):
            roi = self.rois[rang]
            voxels = np.argwhere(self._masque(roi))
            if len(voxels):
                self.aller_au_voxel(voxels.mean(axis=0))
            if roi.est_2d:
                self.plan_actif = roi.plan
                self.aller_a_la_coupe(roi.plan, roi.indice)

    def _noter_cadre(self) -> None:
        self._cadre_mesures = self.volume.cadre_reference

    def _reprendre_mesures(self) -> None:
        """Les mesures restent si la nouvelle image a le même repère ; sinon, elles partent."""
        if self.rois or self.profils or self.annotations:
            meme = (
                self._cadre_mesures is not None
                and self._cadre_mesures == self.volume.cadre_reference
            )
            if not meme:
                self.rois.clear()
                self.profils.clear()
                self.annotations.clear()
                self._cadre_mesures = None
            else:
                # Les profils se relisent sur la nouvelle image.
                self.profils = [
                    profil(self.volume, p.depart_mm, p.arrivee_mm, self.t, nom=p.nom)
                    for p in self.profils
                ]
        self._actualiser_rois()
        self._actualiser_profils()
        self._actualiser_annotations()

    def _masque(self, roi: ROI) -> np.ndarray:
        cle = id(roi)
        if cle not in self._masques:
            self._masques[cle] = roi.masque(self.volume, self.t)
        return self._masques[cle]

    def statistiques_rois(
        self,
    ) -> list[tuple[StatistiquesROI, StatistiquesROI | None]]:
        """Pour chaque ROI : ses statistiques sur l'image, puis sur la superposition."""
        resultats = []
        for roi in self.rois:
            masque = self._masque(roi)
            image = statistiques(roi, self.volume, self.t, masque=masque)
            autre = None
            if self.superposition is not None:
                autre = statistiques(
                    roi,
                    self.volume,
                    self.t,
                    source=self.superposition.volume,
                    masque=masque,
                )
            resultats.append((image, autre))
        return resultats

    def _actualiser_rois(self) -> None:
        self._masques.clear()
        if self.volume is None:
            return
        masques = {
            id(roi): self._masque(roi) for roi in self.rois if roi.forme == "seuil"
        }
        for vue in self.vues.values():
            vue.rois = list(self.rois)
            vue.masques_rois = masques
            vue.update()
        self.mesures.montrer_rois(self.rois, self.statistiques_rois())

    def _actualiser_profils(self) -> None:
        for vue in self.vues.values():
            vue.profils = list(self.profils)
            vue.update()
        self.mesures.montrer_profils(self.profils)

    def _actualiser_annotations(self) -> None:
        for vue in self.vues.values():
            vue.annotations = list(self.annotations)
            vue.update()
        self.mesures.montrer_annotations(self.annotations)

    def _retrait_demande(self, nature: str, rang: int) -> None:
        listes = {
            "roi": self.rois,
            "profil": self.profils,
            "annotation": self.annotations,
        }
        liste = listes[nature]
        if 0 <= rang < len(liste):
            del liste[rang]
            {
                "roi": self._actualiser_rois,
                "profil": self._actualiser_profils,
                "annotation": self._actualiser_annotations,
            }[nature]()
            self.mesures_changees.emit()

    def _renommage(self, nature: str, rang: int, texte: str) -> None:
        if nature == "annotation":
            self.annotations[rang].texte = texte
            self._actualiser_annotations()
        elif texte:
            liste = self.rois if nature == "roi" else self.profils
            liste[rang].nom = texte
            for vue in self.vues.values():
                vue.update()
            if nature == "profil":
                self.mesures.graphe.tracer(self.profils)
        self.mesures_changees.emit()

    # --- Capture --------------------------------------------------------------------------

    def capturer(self, plan: str | None = None) -> VueCapturee:
        """Ce que montre une coupe, avec ses mesures en éléments vectoriels."""
        plan = plan or self.plan_actif
        superposition = self.superposition if self.case_dose.isChecked() else None
        return capturer_coupe(
            self.volume,
            plan,
            self.vues[plan].indice,
            self.fenetre,
            self.t,
            superposition,
            self.structures_visibles(),
            self.rois,
            self.profils,
            self.annotations,
        )

    def capturer_vue_3d(self) -> VueCapturee | None:
        """La vue 3D telle qu'affichée, ou `None` tant que son rendu n'est pas prêt."""
        vue = self.vue_3d
        if vue.image is None:
            return None
        contours = [
            ((couleur.red(), couleur.green(), couleur.blue()), points)
            for couleur, points in vue._contours_a_dessiner()
        ]
        mode = "MIP" if vue.mode == "mip" else "transparence"
        return capturer_rendu_3d(vue.image, vue._inverser, contours, f"Vue 3D ({mode})")

    def capturer_vues(self) -> list[VueCapturee]:
        """Les vues dans l'ordre de l'écran : axiale, sagittale, coronale, puis la 3D."""
        vues = [self.capturer(plan) for plan in ("axial", "sagittal", "coronal")]
        vue_3d = self.capturer_vue_3d()
        if vue_3d is not None:
            vues.append(vue_3d)
        return vues

    def enregistrer_svg(self, chemin: str | Path, plan: str | None = None) -> Path:
        """Écrit en SVG les 4 vues, ou la seule coupe `plan` : mesures modifiables."""
        if plan is not None:
            return ecrire_svg(self.capturer(plan), chemin)
        return ecrire_svg_vues(
            self.capturer_vues(), chemin, titre=self._titre_capture()
        )

    def _titre_capture(self) -> str:
        """La série et ses coupes : la légende de la capture dans les notes."""
        coupes = ", ".join(
            f"{plan} {self.vues[plan].indice + 1}"
            for plan in ("axial", "sagittal", "coronal")
        )
        return f"{self.volume.modalite} — {coupes}"

    def _signaler(self, texte: str) -> None:
        """Le message du panneau des mesures, montré aussi près du bouton de capture."""
        self.mesures.message.setText(texte)
        if self.bouton_capture.isVisible():
            QToolTip.showText(
                self.bouton_capture.mapToGlobal(
                    self.bouton_capture.rect().bottomLeft()
                ),
                texte,
                self.bouton_capture,
            )

    def _choisir_fichier_svg(self) -> str:
        chemin, _filtre = QFileDialog.getSaveFileName(
            self, "Capture des vues", "capture.svg", "SVG (*.svg)"
        )
        return chemin

    def _choisir_fichier_rtstruct(self) -> str:
        chemin, _filtre = QFileDialog.getSaveFileName(
            self, "ROI en RTSTRUCT", "rtstruct.dcm", "DICOM (*.dcm)"
        )
        return chemin

    def exporter_rtstruct(self, chemin: str | Path) -> Path:
        """Écrit les ROI dans un RTSTRUCT, sur l'image affichée."""
        return ecrire_rtstruct(
            chemin, self.rois, self.volume, self.t, self.entetes_images()
        )

    def demander_rtstruct(self) -> None:
        """Les ROI dans un fichier RTSTRUCT, à relire dans un TPS ou un autre logiciel."""
        if self.volume is None or not self.rois:
            self.mesures.message.setText(
                "Aucune ROI à exporter : tracez-en une d'abord."
            )
            return
        chemin = self.choisir_fichier_rtstruct()
        if not chemin:
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            self.exporter_rtstruct(chemin)
        except (ValueError, OSError) as erreur:
            self.mesures.message.setText(str(erreur))
            return
        finally:
            QApplication.restoreOverrideCursor()
        self.mesures.message.setText(
            f"{len(self.rois)} ROI écrite(s) en RTSTRUCT dans {Path(chemin).name}."
        )

    def demander_capture(self) -> None:
        """Les 4 vues en SVG : dans la page si l'hôte le permet, sinon dans un fichier."""
        if self.volume is None:
            return
        enregistreur = self.mesures.enregistreur
        if enregistreur is not None:
            with tempfile.TemporaryDirectory() as dossier:
                chemin = self.enregistrer_svg(Path(dossier) / "capture.svg")
                try:
                    self._signaler(
                        enregistreur.enregistrer_capture(chemin, self._titre_capture())
                    )
                except ValueError as erreur:
                    self._signaler(str(erreur))
            return
        chemin = self.choisir_fichier_svg()
        if chemin:
            self.enregistrer_svg(chemin)
            self._signaler(f"Capture écrite dans {Path(chemin).name}.")


_COULEURS_ROI: tuple[tuple[int, int, int], ...] = (
    (0, 200, 255),
    (255, 99, 132),
    (120, 220, 80),
    (255, 170, 0),
    (190, 120, 255),
    (255, 255, 255),
)
