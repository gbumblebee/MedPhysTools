"""La fenêtre du visualiseur ouverte depuis Python, et l'objet qui la lit : `Visualisation`.

C'est le même `VisualiseurVolume` que dans l'onglet DICOM du cahier de labo. On y trace des
ROI, des profils et des annotations à la souris ; le script lit ensuite ce qui a été tracé,
la position de la croix et les coupes affichées, pour enchaîner un post-traitement.
"""

from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np
import pandas as pd
from PySide6.QtCore import QEventLoop, Qt, Signal
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QVBoxLayout,
    QWidget,
)

from medphystools.interface.ramasse_miettes import assurer_ramasse_miettes_principal
from medphystools.interface.theme import appliquer_theme
from medphystools.interface.visualiseur import VisualiseurVolume
from medphystools.outils_image import (
    ROI,
    AnnotationImage,
    Profil,
    profils_vers_tableau,
    statistiques_vers_tableau,
)
from medphystools.volumes import Volume

if TYPE_CHECKING:
    from pydicom.dataset import Dataset

    from medphystools.visualisation import ContenuAffiche

_AUCUNE = "Aucune"
# Les fenêtres ouvertes sans attendre restent en vie tant qu'elles sont à l'écran.
_ouvertes: list["FenetreVisualiseur"] = []


class FenetreVisualiseur(QMainWindow):
    """Une fenêtre avec le visualiseur, et le choix de l'image et de la superposition."""

    fermee = Signal()

    def __init__(
        self, contenu: "ContenuAffiche", forcer: bool = False, titre: str | None = None
    ) -> None:
        super().__init__()
        assurer_ramasse_miettes_principal()
        self.contenu = contenu
        self.setWindowTitle(titre or "MedPhysTools — visualiseur")
        self.resize(1500, 950)
        self.visualiseur = VisualiseurVolume()
        self.choix_image = QComboBox()
        self.choix_superposition = QComboBox()
        series = contenu.series
        for serie in series:
            self.choix_image.addItem(serie.nom)
        self.choix_superposition.addItem(_AUCUNE)
        for serie in series:
            self.choix_superposition.addItem(serie.nom)
        ligne = QHBoxLayout()
        ligne.addWidget(QLabel("Image"))
        ligne.addWidget(self.choix_image, stretch=1)
        ligne.addWidget(QLabel("Superposer"))
        ligne.addWidget(self.choix_superposition, stretch=1)
        self.zone_series = QWidget()
        self.zone_series.setLayout(ligne)
        self.zone_series.setVisible(len(series) > 1)
        centre = QWidget()
        disposition = QVBoxLayout(centre)
        disposition.addWidget(self.zone_series)
        disposition.addWidget(self.visualiseur, stretch=1)
        self.setCentralWidget(centre)
        self.visualiseur.afficher(
            contenu.volume,
            contenu.structures,
            balises=contenu.balises,
            remarques=contenu.remarques,
            superposition=contenu.superposition,
            forcer=forcer,
            nom_superposition=contenu.nom_superposition,
        )
        self.visualiseur.entetes_images = self._entetes_images
        self._selectionner_depart()
        self.choix_image.activated.connect(self._series_choisies)
        self.choix_superposition.activated.connect(self._series_choisies)

    def _selectionner_depart(self) -> None:
        for rang, serie in enumerate(self.contenu.series):
            if serie._volume is self.contenu.volume:
                self.choix_image.setCurrentIndex(rang)
            if (
                self.contenu.superposition is not None
                and serie._volume is self.contenu.superposition
            ):
                self.choix_superposition.setCurrentIndex(rang + 1)

    def _entetes_images(self) -> list["Dataset"]:
        """Les fichiers de la série affichée, si elle vient de fichiers DICOM."""
        for serie in self.contenu.series:
            if serie._volume is self.visualiseur.volume:
                return serie.jeux()
        return []

    def _series_choisies(self, _rang: int) -> None:
        """Change d'image ou de superposition : les mesures restent si le repère est le même."""
        series = self.contenu.series
        image = series[self.choix_image.currentIndex()]
        rang = self.choix_superposition.currentIndex()
        superposee = series[rang - 1] if rang > 0 else None
        if superposee is image:
            superposee = None
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            self.visualiseur.afficher(
                image.volume(),
                self.contenu.structures,
                balises=image.balises(),
                superposition=superposee.volume() if superposee is not None else None,
                forcer=self.visualiseur.case_forcer.isChecked(),
            )
        finally:
            QApplication.restoreOverrideCursor()

    def closeEvent(self, evenement: QCloseEvent) -> None:  # noqa: N802
        super().closeEvent(evenement)
        if self in _ouvertes:
            _ouvertes.remove(self)
        self.fermee.emit()


class Visualisation:
    """Ce qui est affiché et tracé dans une fenêtre du visualiseur, lisible depuis Python.

    Tout est relu à chaque accès : après avoir tracé une ROI dans la fenêtre,
    `v.statistiques()` la contient déjà. Les positions sont en mm, dans le repère patient
    DICOM (LPS) ; un voxel s'écrit (z, y, x), comme dans `v.volume.donnees[t, z, y, x]`.
    """

    def __init__(self, fenetre: FenetreVisualiseur) -> None:
        self.fenetre = fenetre
        self.visualiseur = fenetre.visualiseur

    # --- Ce qui est affiché ---------------------------------------------------------------

    @property
    def volume(self) -> Volume:
        """L'image affichée : `donnees` (t, z, y, x), `affine`, `unite`, `modalite`."""
        return self.visualiseur.volume

    @property
    def superposition(self) -> Volume | None:
        """Le volume superposé (dose, TEP, TEMP…), ou None."""
        return self.visualiseur.dose

    @property
    def position_mm(self) -> tuple[float, float, float]:
        """La position de la croix, en mm."""
        return tuple(float(v) for v in self.visualiseur.position_mm())

    @property
    def voxel(self) -> tuple[int, int, int]:
        """Le voxel de la croix : (z, y, x)."""
        return tuple(int(v) for v in self.visualiseur.voxel)

    @property
    def coupes(self) -> dict[str, int]:
        """L'indice de la coupe affichée par plan, à partir de 0 : {"axial": 41, …}."""
        return self.visualiseur.coupes()

    @property
    def phase(self) -> int:
        return self.visualiseur.t

    @property
    def valeur(self) -> float:
        """La valeur de l'image sous la croix, dans son unité."""
        z, y, x = self.voxel
        return self.volume.valeur(self.phase, z, y, x)

    @property
    def fenetre_affichage(self) -> tuple[float, float]:
        """Le fenêtrage affiché : (bas, haut)."""
        return self.visualiseur.fenetre

    def coupe(self, plan: str = "axial") -> np.ndarray:
        """Les valeurs de la coupe affichée dans ce plan, orientée comme à l'écran."""
        return self.visualiseur.vues[plan].valeurs_affichees()

    # --- Ce qui est tracé -----------------------------------------------------------------

    @property
    def rois(self) -> list[ROI]:
        return list(self.visualiseur.rois)

    @property
    def profils(self) -> list[Profil]:
        return list(self.visualiseur.profils)

    @property
    def annotations(self) -> list[AnnotationImage]:
        return list(self.visualiseur.annotations)

    def roi(self, nom: str) -> ROI:
        for roi in self.visualiseur.rois:
            if roi.nom == nom:
                return roi
        raise KeyError(f"Aucune ROI « {nom} » : {[r.nom for r in self.rois]}.")

    def masque(self, nom: str) -> np.ndarray:
        """Le masque (z, y, x) d'une ROI sur l'image affichée, en booléens."""
        return self.roi(nom).masque(self.volume, self.phase)

    def statistiques(self) -> pd.DataFrame:
        """Une ligne par ROI et par série lue : voxels, volume, moyenne, écart type…"""
        lignes = []
        for image, autre in self.visualiseur.statistiques_rois():
            lignes.append(image)
            if autre is not None:
                lignes.append(autre)
        return statistiques_vers_tableau(lignes)

    def tableau_profils(self) -> pd.DataFrame:
        """Tous les profils dans un tableau : `<nom>_distance` et `<nom>_valeur`."""
        return profils_vers_tableau(self.visualiseur.profils)

    # --- Ce que le script fait --------------------------------------------------------------

    def aller_a(self, position_mm: Sequence[float]) -> None:
        """Place la croix au plus près d'une position en mm."""
        self.visualiseur.aller_au_point(position_mm)

    def aller_au_voxel(self, voxel: Sequence[int]) -> None:
        self.visualiseur.aller_au_voxel(voxel)

    def ajouter_roi(self, roi: ROI) -> ROI:
        return self.visualiseur.ajouter_roi(roi)

    def ajouter_sphere(
        self, centre_mm: Sequence[float], rayon_mm: float, nom: str | None = None
    ) -> ROI:
        """Ajoute une ROI sphérique, par exemple autour d'une sphère de fantôme."""
        nom = nom or f"sphere_{len(self.visualiseur.rois) + 1}"
        return self.ajouter_roi(
            ROI(
                nom, "sphere", centre_mm=np.asarray(centre_mm, float), rayon_mm=rayon_mm
            )
        )

    def ajouter_profil(
        self,
        depart_mm: Sequence[float],
        arrivee_mm: Sequence[float],
        nom: str | None = None,
    ) -> Profil:
        return self.visualiseur.ajouter_profil(depart_mm, arrivee_mm, nom)

    def exporter_rtstruct(self, chemin: str | Path) -> Path:
        """Écrit les ROI dans un fichier RTSTRUCT, sur l'image affichée.

        Si l'image vient de fichiers DICOM, le RTSTRUCT reprend leur patient et leur étude,
        et désigne l'image de chaque contour.
        """
        return self.visualiseur.exporter_rtstruct(chemin)

    def capturer_svg(self, chemin: str | Path, plan: str | None = None) -> Path:
        """Écrit en SVG les 4 vues, ou la seule coupe `plan`, mesures modifiables."""
        return self.visualiseur.enregistrer_svg(chemin, plan)

    def montrer(self) -> None:
        """Remet la fenêtre au premier plan, ou la rouvre si elle a été fermée."""
        if self.fenetre not in _ouvertes:
            _ouvertes.append(self.fenetre)
        self.fenetre.show()
        self.fenetre.raise_()
        self.fenetre.activateWindow()

    def fermer(self) -> None:
        self.fenetre.close()

    def __repr__(self) -> str:
        if self.volume is None:
            return "<Visualisation vide>"
        x, y, z = self.position_mm
        return (
            f"<Visualisation {self.volume.modalite} : croix en ({x:.1f}, {y:.1f}, "
            f"{z:.1f}) mm, {len(self.rois)} ROI, {len(self.profils)} profil(s)>"
        )


def ouvrir_visualisation(
    contenu: "ContenuAffiche",
    forcer: bool = False,
    titre: str | None = None,
    bloquer: bool = True,
) -> Visualisation:
    """Ouvre la fenêtre. Avec `bloquer`, rend la main seulement à sa fermeture."""
    application = QApplication.instance()
    if application is None:
        application = QApplication([])
        appliquer_theme(application)
    fenetre = FenetreVisualiseur(contenu, forcer, titre)
    visualisation = Visualisation(fenetre)
    _ouvertes.append(fenetre)
    fenetre.show()
    if bloquer:
        boucle = QEventLoop()
        fenetre.fermee.connect(boucle.quit)
        boucle.exec()
    return visualisation
