"""Panneau « Mesures » du visualiseur : ROI et leurs statistiques, profils, annotations.

Le panneau ne calcule rien lui-même : il montre ce que tient le visualiseur et lui transmet
les demandes. Il exporte toujours en CSV, et les ROI en RTSTRUCT ; dans le cahier de labo,
l'onglet DICOM lui donne un `Enregistreur` pour en faire aussi un tableau de la page. Un
clic droit sur une ligne propose d'aller sur sa coupe.
"""

import math
from collections.abc import Callable, Sequence
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

import numpy as np
from PySide6.QtCore import QPoint, Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMenu,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from medphystools.interface import theme
from medphystools.outils_image import (
    AnnotationImage,
    Profil,
    StatistiquesROI,
    profils_vers_tableau,
    statistiques_vers_tableau,
)

if TYPE_CHECKING:
    from medphystools.outils_image import ROI

_COLONNES_ROI = (
    "Nom",
    "Forme",
    "Coupe",
    "Voxels",
    "Volume (mL)",
    "Moyenne",
    "Écart type",
    "Min",
    "Max",
    "Unité",
)
_COLONNES_PROFILS = ("Nom", "Longueur (mm)", "Points", "Min", "Max", "Moyenne", "Unité")
_COLONNES_ANNOTATIONS = ("Forme", "Coupe", "Texte")


class Enregistreur(Protocol):
    """Ce que l'hôte du visualiseur sait faire des mesures : les écrire dans une page.

    Chaque méthode renvoie un message à afficher, ou lève `ValueError` pour un refus.
    """

    def enregistrer_profils(self, profils: Sequence[Profil]) -> str: ...

    def enregistrer_rois(
        self,
        rois: Sequence["ROI"],
        lignes: Sequence[tuple[StatistiquesROI, StatistiquesROI | None]],
    ) -> str: ...

    def enregistrer_capture(self, chemin_svg: Path, titre: str) -> str: ...


def _texte_nombre(valeur: float | None) -> str:
    if valeur is None or (isinstance(valeur, float) and math.isnan(valeur)):
        return "—"
    return f"{valeur:.5g}"


def _element(texte: str, modifiable: bool = False) -> QTableWidgetItem:
    element = QTableWidgetItem(texte)
    if not modifiable:
        element.setFlags(element.flags() & ~Qt.ItemFlag.ItemIsEditable)
    return element


def _table(colonnes: Sequence[str]) -> QTableWidget:
    table = QTableWidget(0, len(colonnes))
    table.setHorizontalHeaderLabels(list(colonnes))
    table.verticalHeader().setVisible(False)
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    table.horizontalHeader().setSectionResizeMode(
        QHeaderView.ResizeMode.ResizeToContents
    )
    table.horizontalHeader().setStretchLastSection(True)
    return table


class GrapheProfils(QWidget):
    """Les profils tracés ensemble, valeur contre distance, avec matplotlib."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        from matplotlib.backends.backend_qtagg import (  # noqa: PLC0415
            FigureCanvasQTAgg,
        )
        from matplotlib.figure import Figure  # noqa: PLC0415

        self.figure = Figure(
            figsize=(4.0, 2.6), facecolor=theme.SURFACE, layout="tight"
        )
        self.toile = FigureCanvasQTAgg(self.figure)
        self.toile.setMinimumHeight(160)
        disposition = QVBoxLayout(self)
        disposition.setContentsMargins(0, 0, 0, 0)
        disposition.addWidget(self.toile)
        self.profils: list[Profil] = []
        self.tracer([])
        theme.annonceur().change.connect(self._sur_changement_de_theme)

    def _sur_changement_de_theme(self, _nom: str) -> None:
        self.tracer(self.profils)

    def tracer(self, profils: Sequence[Profil]) -> None:
        self.profils = list(profils)
        self.figure.clear()
        self.figure.set_facecolor(theme.SURFACE)
        axe = self.figure.add_subplot()
        axe.set_facecolor(theme.SURFACE)
        axe.tick_params(labelsize=8, colors=theme.TEXTE_DISCRET)
        for bord in axe.spines.values():
            bord.set_color(theme.BORDURE)
        for rang, un in enumerate(profils):
            axe.plot(
                un.distance_mm,
                un.valeurs,
                label=un.nom,
                color=theme.SERIES[rang % len(theme.SERIES)],
            )
        axe.set_xlabel("Distance (mm)", fontsize=8, color=theme.TEXTE)
        unites = sorted({un.unite for un in profils if un.unite})
        axe.set_ylabel(" / ".join(unites) or "Valeur", fontsize=8, color=theme.TEXTE)
        if profils:
            legende = axe.legend(fontsize=7, facecolor=theme.SURFACE)
            for texte in legende.get_texts():
                texte.set_color(theme.TEXTE)
        self.toile.draw_idle()


class PanneauMesures(QWidget):
    """Les ROI, profils et annotations du visualiseur, avec leurs actions."""

    retrait_demande = Signal(str, int)
    renommage = Signal(str, int, str)
    capture_demandee = Signal()
    rtstruct_demande = Signal()
    aller_demande = Signal(str, int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.enregistreur: Enregistreur | None = None
        self._rois: list[ROI] = []
        self._lignes: list[tuple[StatistiquesROI, StatistiquesROI | None]] = []
        self._profils: list[Profil] = []
        self._remplissage = False
        # Pour les tests : les dialogues de fichiers et les messages passent par ici.
        self.choisir_fichier: Callable[[str, str], str] = self._choisir_fichier
        self.executer_menu: Callable[[QMenu, QPoint], object] = self._executer_menu

        self.onglets = QTabWidget()
        self.onglets.addTab(self._construire_rois(), "ROI")
        self.onglets.addTab(self._construire_profils(), "Profils")
        self.onglets.addTab(self._construire_annotations(), "Annotations")
        for nature, table in (
            ("roi", self.table_rois),
            ("profil", self.table_profils),
            ("annotation", self.table_annotations),
        ):
            table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            table.customContextMenuRequested.connect(
                partial(self._menu_ligne, nature, table)
            )
        self.message = QLabel("")
        self.message.setObjectName("discret")
        self.message.setWordWrap(True)
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        disposition = QVBoxLayout(self)
        disposition.setContentsMargins(0, 0, 0, 0)
        disposition.addWidget(self.onglets, stretch=1)
        disposition.addWidget(self.message)
        self.definir_enregistreur(None)

    # --- Construction ---------------------------------------------------------------------

    def _construire_rois(self) -> QWidget:
        self.seuil_bas = QDoubleSpinBox()
        self.seuil_haut = QDoubleSpinBox()
        for champ in (self.seuil_bas, self.seuil_haut):
            champ.setRange(-1e12, 1e12)
            champ.setDecimals(3)
        self.seuil_haut.setSpecialValueText("aucun")
        self.seuil_haut.setValue(self.seuil_haut.minimum())
        self.case_pourcentage = QCheckBox("En % du maximum")
        self.case_pourcentage.setToolTip(
            "Le seuil bas vaut ce pourcentage du maximum de la zone : 40 % pour une lésion"
        )
        self.pourcentage = QDoubleSpinBox()
        self.pourcentage.setRange(1.0, 100.0)
        self.pourcentage.setValue(40.0)
        self.pourcentage.setSuffix(" %")
        self.portee = QComboBox()
        self.portee.addItem("Sur la coupe", "coupe")
        self.portee.addItem("Dans tout le volume", "volume")
        self.case_connexe = QCheckBox("Seulement la région cliquée, d'un seul tenant")
        self.case_connexe.setChecked(True)
        reglages = QFormLayout()
        reglages.addRow("Seuil bas", self.seuil_bas)
        reglages.addRow("Seuil haut", self.seuil_haut)
        ligne_pourcentage = QHBoxLayout()
        ligne_pourcentage.addWidget(self.case_pourcentage)
        ligne_pourcentage.addWidget(self.pourcentage)
        reglages.addRow(ligne_pourcentage)
        reglages.addRow("Portée", self.portee)
        reglages.addRow(self.case_connexe)

        self.table_rois = _table(_COLONNES_ROI)
        self.table_rois.itemChanged.connect(self._roi_renommee)
        self.bouton_retirer_roi = QPushButton("Retirer")
        self.bouton_retirer_roi.clicked.connect(
            lambda: self._retirer("roi", self.table_rois)
        )
        self.bouton_csv_rois = QPushButton("Exporter en CSV…")
        self.bouton_csv_rois.clicked.connect(self.exporter_rois)
        self.bouton_rtstruct = QPushButton("Exporter en RTSTRUCT…")
        self.bouton_rtstruct.setToolTip(
            "Les ROI en contours DICOM, sur les coupes de l'image : à relire dans un TPS"
        )
        self.bouton_rtstruct.clicked.connect(self.rtstruct_demande)
        self.bouton_page_rois = QPushButton("Tableau dans la page")
        self.bouton_page_rois.setToolTip(
            "Crée un tableau de la page : une ligne par ROI, avec ses statistiques"
        )
        self.bouton_page_rois.clicked.connect(self._enregistrer_rois)
        # Deux lignes : quatre boutons côte à côte élargiraient le panneau, aux dépens
        # des coupes.
        boutons = QHBoxLayout()
        boutons.addWidget(self.bouton_retirer_roi)
        boutons.addStretch()
        boutons.addWidget(self.bouton_page_rois)
        exports = QHBoxLayout()
        exports.addStretch()
        exports.addWidget(self.bouton_csv_rois)
        exports.addWidget(self.bouton_rtstruct)

        aide = QLabel(
            "Outil « Seuil » : clic sur la région à garder. Un pixel compte si son centre "
            "est dans la ROI, sans correction de volume partiel."
        )
        aide.setObjectName("discret")
        aide.setWordWrap(True)
        page = QWidget()
        disposition = QVBoxLayout(page)
        disposition.addWidget(self.table_rois, stretch=1)
        disposition.addLayout(boutons)
        disposition.addLayout(exports)
        disposition.addWidget(QLabel("Réglages de l'outil « Seuil »"))
        disposition.addLayout(reglages)
        disposition.addWidget(aide)
        return page

    def _construire_profils(self) -> QWidget:
        self.graphe = GrapheProfils()
        self.table_profils = _table(_COLONNES_PROFILS)
        self.table_profils.itemChanged.connect(self._profil_renomme)
        self.bouton_retirer_profil = QPushButton("Retirer")
        self.bouton_retirer_profil.clicked.connect(
            lambda: self._retirer("profil", self.table_profils)
        )
        self.bouton_csv_profils = QPushButton("Exporter en CSV…")
        self.bouton_csv_profils.clicked.connect(self.exporter_profils)
        self.bouton_page_profils = QPushButton("Tableau dans la page")
        self.bouton_page_profils.setToolTip(
            "Crée un tableau avec les valeurs de tous les profils, et un onglet de graphes"
        )
        self.bouton_page_profils.clicked.connect(self._enregistrer_profils)
        boutons = QHBoxLayout()
        boutons.addWidget(self.bouton_retirer_profil)
        boutons.addStretch()
        boutons.addWidget(self.bouton_csv_profils)
        boutons.addWidget(self.bouton_page_profils)
        page = QWidget()
        disposition = QVBoxLayout(page)
        disposition.addWidget(self.graphe, stretch=2)
        disposition.addWidget(self.table_profils, stretch=1)
        disposition.addLayout(boutons)
        return page

    def _construire_annotations(self) -> QWidget:
        self.table_annotations = _table(_COLONNES_ANNOTATIONS)
        self.table_annotations.itemChanged.connect(self._annotation_modifiee)
        self.bouton_retirer_annotation = QPushButton("Retirer")
        self.bouton_retirer_annotation.clicked.connect(
            lambda: self._retirer("annotation", self.table_annotations)
        )
        self.bouton_capture = QPushButton("Capture SVG…")
        self.bouton_capture.setToolTip(
            "La coupe active, avec ses ROI, profils et annotations en éléments modifiables"
        )
        self.bouton_capture.clicked.connect(self.capture_demandee)
        boutons = QHBoxLayout()
        boutons.addWidget(self.bouton_retirer_annotation)
        boutons.addStretch()
        boutons.addWidget(self.bouton_capture)
        page = QWidget()
        disposition = QVBoxLayout(page)
        disposition.addWidget(self.table_annotations, stretch=1)
        disposition.addLayout(boutons)
        return page

    def definir_enregistreur(self, enregistreur: Enregistreur | None) -> None:
        """Dans une page, les résultats s'y enregistrent ; ailleurs, ils s'exportent."""
        self.enregistreur = enregistreur
        self.bouton_page_rois.setVisible(enregistreur is not None)
        self.bouton_page_profils.setVisible(enregistreur is not None)

    # --- Réglages du seuil ----------------------------------------------------------------

    def reglages_seuil(self) -> dict[str, object]:
        """Les réglages de l'outil « Seuil », tels que les attend une ROI."""
        haut = self.seuil_haut.value()
        return {
            "seuil_bas": None
            if self.case_pourcentage.isChecked()
            else self.seuil_bas.value(),
            "seuil_haut": None if haut == self.seuil_haut.minimum() else haut,
            "pourcentage_du_max": (
                self.pourcentage.value() if self.case_pourcentage.isChecked() else None
            ),
            "sur_la_coupe": self.portee.currentData() == "coupe",
            "connexe": self.case_connexe.isChecked(),
        }

    def proposer_seuil(self, bas: float) -> None:
        """Préremplit le seuil bas, par exemple avec la fenêtre affichée."""
        self.seuil_bas.setValue(bas)

    # --- Contenu --------------------------------------------------------------------------

    def montrer_rois(
        self,
        rois: Sequence["ROI"],
        lignes: Sequence[tuple[StatistiquesROI, StatistiquesROI | None]],
    ) -> None:
        self._rois = list(rois)
        self._lignes = list(lignes)
        superposee = next((s for _i, s in lignes if s is not None), None)
        colonnes = list(_COLONNES_ROI)
        if superposee is not None:
            nom = superposee.source or "superposition"
            colonnes += [
                f"Moyenne {nom}",
                f"Écart type {nom}",
                f"Max {nom}",
                f"Unité {nom}",
            ]
        self._remplissage = True
        self.table_rois.setColumnCount(len(colonnes))
        self.table_rois.setHorizontalHeaderLabels(colonnes)
        self.table_rois.setRowCount(len(rois))
        for rang, (roi, (image, autre)) in enumerate(zip(rois, lignes, strict=True)):
            coupe = f"{roi.plan} {roi.indice + 1}" if roi.est_2d else "3D"
            cellules = [
                roi.forme,
                coupe,
                str(image.nombre_voxels),
                _texte_nombre(image.volume_ml),
                _texte_nombre(image.moyenne),
                _texte_nombre(image.ecart_type),
                _texte_nombre(image.minimum),
                _texte_nombre(image.maximum),
                image.unite,
            ]
            if superposee is not None:
                cellules += (
                    [
                        _texte_nombre(autre.moyenne),
                        _texte_nombre(autre.ecart_type),
                        _texte_nombre(autre.maximum),
                        autre.unite,
                    ]
                    if autre is not None
                    else ["—"] * 4
                )
            self.table_rois.setItem(rang, 0, _element(roi.nom, True))
            for colonne, texte in enumerate(cellules, start=1):
                self.table_rois.setItem(rang, colonne, _element(texte))
        self._remplissage = False

    def montrer_profils(self, profils: Sequence[Profil]) -> None:
        self._profils = list(profils)
        self._remplissage = True
        self.table_profils.setRowCount(len(profils))
        for rang, un in enumerate(profils):
            valides = un.valeurs[~np.isnan(un.valeurs)]
            cellules = [
                _texte_nombre(un.longueur_mm),
                str(len(un.valeurs)),
                _texte_nombre(float(valides.min()) if valides.size else None),
                _texte_nombre(float(valides.max()) if valides.size else None),
                _texte_nombre(float(valides.mean()) if valides.size else None),
                un.unite,
            ]
            self.table_profils.setItem(rang, 0, _element(un.nom, True))
            for colonne, texte in enumerate(cellules, start=1):
                self.table_profils.setItem(rang, colonne, _element(texte))
        self._remplissage = False
        self.graphe.tracer(profils)

    def montrer_annotations(self, annotations: Sequence[AnnotationImage]) -> None:
        self._remplissage = True
        self.table_annotations.setRowCount(len(annotations))
        for rang, annotation in enumerate(annotations):
            self.table_annotations.setItem(rang, 0, _element(annotation.forme))
            self.table_annotations.setItem(
                rang, 1, _element(f"{annotation.plan} {annotation.indice + 1}")
            )
            self.table_annotations.setItem(rang, 2, _element(annotation.texte, True))
        self._remplissage = False

    # --- Modifications --------------------------------------------------------------------

    def _menu_ligne(self, nature: str, table: QTableWidget, position: QPoint) -> None:
        """Clic droit sur une ligne : aller sur sa coupe, ou la retirer."""
        element = table.itemAt(position)
        if element is None:
            return
        rang = element.row()
        table.selectRow(rang)
        menu = QMenu(table)
        aller = menu.addAction("Aller sur la coupe")
        retirer = menu.addAction("Retirer")
        choisie = self.executer_menu(menu, table.viewport().mapToGlobal(position))
        if choisie is aller:
            self.aller_demande.emit(nature, rang)
        elif choisie is retirer:
            self.retrait_demande.emit(nature, rang)
        menu.deleteLater()

    @staticmethod
    def _executer_menu(menu: QMenu, position: QPoint) -> object:
        return menu.exec(position)

    def _retirer(self, nature: str, table: QTableWidget) -> None:
        rang = table.currentRow()
        if rang >= 0:
            self.retrait_demande.emit(nature, rang)

    def _roi_renommee(self, element: QTableWidgetItem) -> None:
        if not self._remplissage and element.column() == 0:
            self.renommage.emit("roi", element.row(), element.text().strip())

    def _profil_renomme(self, element: QTableWidgetItem) -> None:
        if not self._remplissage and element.column() == 0:
            self.renommage.emit("profil", element.row(), element.text().strip())

    def _annotation_modifiee(self, element: QTableWidgetItem) -> None:
        if not self._remplissage and element.column() == 2:
            self.renommage.emit("annotation", element.row(), element.text())

    # --- Export et enregistrement ---------------------------------------------------------

    def _choisir_fichier(self, titre: str, filtre: str) -> str:
        chemin, _filtre = QFileDialog.getSaveFileName(self, titre, "", filtre)
        return chemin

    def _signaler(self, texte: str) -> None:
        self.message.setText(texte)

    def exporter_rois(self) -> None:
        if not self._lignes:
            self._signaler("Aucune ROI à exporter : tracez-en une d'abord.")
            return
        chemin = self.choisir_fichier("Statistiques des ROI", "CSV (*.csv)")
        if not chemin:
            return
        lignes = [image for image, _autre in self._lignes]
        lignes += [autre for _image, autre in self._lignes if autre is not None]
        statistiques_vers_tableau(lignes).to_csv(chemin, index=False)
        self._signaler(f"Statistiques écrites dans {Path(chemin).name}.")

    def exporter_profils(self) -> None:
        if not self._profils:
            self._signaler("Aucun profil à exporter : tracez-en un d'abord.")
            return
        chemin = self.choisir_fichier("Profils", "CSV (*.csv)")
        if not chemin:
            return
        profils_vers_tableau(self._profils).to_csv(chemin, index=False)
        self._signaler(f"Profils écrits dans {Path(chemin).name}.")

    def _enregistrer_rois(self) -> None:
        if self.enregistreur is None or not self._lignes:
            self._signaler("Aucune ROI à enregistrer.")
            return
        try:
            self._signaler(self.enregistreur.enregistrer_rois(self._rois, self._lignes))
        except ValueError as erreur:
            self._signaler(str(erreur))

    def _enregistrer_profils(self) -> None:
        if self.enregistreur is None or not self._profils:
            self._signaler("Aucun profil à enregistrer.")
            return
        try:
            self._signaler(self.enregistreur.enregistrer_profils(self._profils))
        except ValueError as erreur:
            self._signaler(str(erreur))
