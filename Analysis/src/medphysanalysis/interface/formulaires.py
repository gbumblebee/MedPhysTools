"""Panneau des entrées (correspondance avec le cahier) et formulaire des paramètres.

Le formulaire est généré à partir de la signature du script : un champ par paramètre, un
composant dédié pour l'exclusion de points et pour le choix d'une coupe.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import Any

import numpy as np
import pandas as pd
from medphystools.interface.visualiseur import VisualiseurVolume
from medphystools.page import Page
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from medphysanalysis.correspondance import (
    Assignation,
    EtatEntree,
    colonnes_du_tableau,
    variables_compatibles,
)
from medphysanalysis.declaration import (
    DescriptionScript,
    EntreeCahier,
    ParametreDeclare,
)
from medphysanalysis.interface.vues_resultats import ecrire_nombre
from medphysanalysis.script import Coupe, Exclusion, ParPage, SerieDICOM

VIDE = "— laisser vide —"
A_CHOISIR = "— à choisir —"
COULEURS_ETATS = {
    "trouvee": "#2e933c",
    "assignee": "#1f5fa8",
    "vide": "#888888",
    "absente": "#d1495b",
    "incompatible": "#d1495b",
}
LIBELLES_ETATS = {
    "trouvee": "trouvée",
    "assignee": "assignée à la main",
    "vide": "laissée vide",
    "absente": "introuvable",
    "incompatible": "incompatible",
}


# --- Entrées --------------------------------------------------------------------------------


class DialogueColonnes(QDialog):
    """Associe chaque colonne attendue à une colonne réelle du tableau."""

    def __init__(
        self,
        entree: EntreeCahier,
        reelles: Mapping[str, str],
        actuelles: Mapping[str, str],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Colonnes de « {entree.libelle} »")
        self.listes: dict[str, QComboBox] = {}
        formulaire = QFormLayout()
        for attendue, unite in (entree.cahier.colonnes or {}).items():
            liste = QComboBox()
            for nom, unite_reelle in reelles.items():
                liste.addItem(f"{nom} ({unite_reelle or 'sans unité'})", nom)
            choisie = actuelles.get(attendue, attendue)
            if choisie in reelles:
                liste.setCurrentIndex(list(reelles).index(choisie))
            self.listes[attendue] = liste
            formulaire.addRow(f"{attendue} {f'({unite})' if unite else ''}", liste)
        boutons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        boutons.accepted.connect(self.accept)
        boutons.rejected.connect(self.reject)
        disposition = QVBoxLayout(self)
        disposition.addLayout(formulaire)
        disposition.addWidget(boutons)

    def colonnes(self) -> dict[str, str]:
        return {
            attendue: liste.currentData() for attendue, liste in self.listes.items()
        }


class PanneauEntrees(QWidget):
    """Les entrées du script : où chacune est lue dans le cahier, et son état."""

    changement = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.description: DescriptionScript | None = None
        self.pages: list[Page] = []
        self.assignations: dict[str, Assignation] = {}
        self._remplissage = False
        self.explication = QLabel(
            "Chaque entrée est cherchée dans les pages choisies par son nom normalisé. "
            "Une entrée introuvable se choisit parmi les variables compatibles ; seule une "
            "entrée facultative peut rester vide."
        )
        self.explication.setWordWrap(True)
        self.explication.setObjectName("discret")
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(
            ["Entrée", "Attendu", "Variable du cahier", "Colonnes", "État"]
        )
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.table.horizontalHeader().setSectionResizeMode(
            1, QHeaderView.ResizeMode.Stretch
        )
        self.table.horizontalHeader().setSectionResizeMode(
            4, QHeaderView.ResizeMode.Stretch
        )
        self.precedents = QLabel()
        self.precedents.setWordWrap(True)
        self.precedents.setObjectName("discret")
        disposition = QVBoxLayout(self)
        disposition.addWidget(self.explication)
        disposition.addWidget(self.table, stretch=1)
        disposition.addWidget(self.precedents)

    def definir(
        self,
        description: DescriptionScript,
        pages: Sequence[Page],
        assignations: Mapping[str, Assignation],
        etats: Sequence[EtatEntree],
    ) -> None:
        self.description = description
        self.pages = list(pages)
        self.assignations = dict(assignations)
        self._remplir(etats)
        if description.precedents:
            noms = ", ".join(
                f"{p.libelle} (analyses « {p.precedents.script} » enregistrées"
                f"{' et données historiques' if p.precedents.historique else ''})"
                for p in description.precedents
            )
            self.precedents.setText(f"Relu sans recalcul dans l'archive : {noms}.")
        else:
            self.precedents.setText("")

    def _options(
        self, entree: EntreeCahier
    ) -> list[tuple[str, tuple[str, str] | None]]:
        """(libellé, (page, variable)) des variables compatibles des pages choisies."""
        options: list[tuple[str, tuple[str, str] | None]] = []
        plusieurs = len(self.pages) > 1
        for page in sorted(self.pages, key=lambda p: p.date_mesure, reverse=True):
            for nom in variables_compatibles(page, entree):
                suffixe = f" — {page.date_mesure:%d/%m/%Y}" if plusieurs else ""
                options.append((f"{nom}{suffixe}", (page.id, nom)))
        return options

    def _remplir(self, etats: Sequence[EtatEntree]) -> None:
        self._remplissage = True
        # Les anciens menus sont détruits plus tard par Qt : on les cache tout de suite.
        for ligne in range(self.table.rowCount()):
            for colonne in (2, 3):
                ancien_widget = self.table.cellWidget(ligne, colonne)
                if ancien_widget is not None:
                    ancien_widget.hide()
                    self.table.removeCellWidget(ligne, colonne)
        self.table.setRowCount(len(etats))
        for ligne, etat in enumerate(etats):
            entree = etat.entree
            nom = QTableWidgetItem(entree.libelle)
            nom.setToolTip(
                f"Argument « {entree.argument} », nom normalisé « {entree.cahier.nom} »"
            )
            self.table.setItem(ligne, 0, nom)
            self.table.setItem(ligne, 1, QTableWidgetItem(entree.attendu))
            if entree.par_page:
                noms = sorted({o[1][1] for o in self._options(entree) if o[1]})
                liste = QComboBox()
                liste.addItem(A_CHOISIR, None)
                for n in noms:
                    liste.addItem(f"{n} (dans chaque page)", n)
                actuel = next(iter(etat.assignation.noms.values()), None)
                if actuel in noms:
                    liste.setCurrentIndex(noms.index(actuel) + 1)
                liste.currentIndexChanged.connect(
                    lambda _r, e=entree, li=liste: self._choisir_par_page(
                        e, li.currentData()
                    )
                )
            else:
                liste = QComboBox()
                liste.addItem(VIDE if entree.facultative else A_CHOISIR, None)
                options = self._options(entree)
                for libelle, donnee in options:
                    liste.addItem(libelle, donnee)
                actuel = next(iter(etat.assignation.noms.items()), None)
                for rang, (_, donnee) in enumerate(options, start=1):
                    if donnee == actuel:
                        liste.setCurrentIndex(rang)
                liste.currentIndexChanged.connect(
                    lambda _r, e=entree, li=liste: self._choisir(e, li.currentData())
                )
            self.table.setCellWidget(ligne, 2, liste)
            if (
                entree.nature == "tableau"
                and entree.cahier.colonnes
                and not entree.par_page
            ):
                bouton = QPushButton("Colonnes…")
                bouton.setEnabled(bool(etat.assignation.noms))
                bouton.clicked.connect(
                    lambda _c=False, e=entree: self._choisir_colonnes(e)
                )
                self.table.setCellWidget(ligne, 3, bouton)
            else:
                self.table.setCellWidget(ligne, 3, None)
                self.table.setItem(ligne, 3, QTableWidgetItem(""))
            texte = f"{etat.symbole} {LIBELLES_ETATS[etat.etat]}"
            if etat.message:
                texte += f" : {etat.message}"
            item = QTableWidgetItem(texte)
            item.setForeground(QColor(COULEURS_ETATS[etat.etat]))
            item.setToolTip(etat.message)
            self.table.setItem(ligne, 4, item)
        self.table.resizeColumnToContents(0)
        self.table.resizeColumnToContents(2)
        self.table.resizeColumnToContents(3)
        self._remplissage = False

    def _choisir(self, entree: EntreeCahier, donnee: tuple[str, str] | None) -> None:
        if self._remplissage:
            return
        ancienne = self.assignations.get(entree.argument, Assignation())
        if donnee is None:
            self.assignations[entree.argument] = Assignation()
        else:
            page = next(p for p in self.pages if p.id == donnee[0])
            colonnes = dict(ancienne.colonnes)
            if entree.nature == "tableau" and entree.cahier.colonnes:
                reelles = colonnes_du_tableau(page, donnee[1])
                colonnes = {
                    a: colonnes.get(a, a)
                    for a in entree.cahier.colonnes
                    if colonnes.get(a, a) in reelles
                }
            self.assignations[entree.argument] = Assignation(
                {donnee[0]: donnee[1]}, colonnes
            )
        self.changement.emit()

    def _choisir_par_page(self, entree: EntreeCahier, nom: str | None) -> None:
        if self._remplissage:
            return
        noms = {}
        if nom is not None:
            noms = {
                p.id: nom for p in self.pages if nom in variables_compatibles(p, entree)
            }
        self.assignations[entree.argument] = Assignation(noms)
        self.changement.emit()

    def _choisir_colonnes(self, entree: EntreeCahier) -> None:
        assignation = self.assignations.get(entree.argument, Assignation())
        if not assignation.noms:
            return
        id_page, nom = next(iter(assignation.noms.items()))
        page = next(p for p in self.pages if p.id == id_page)
        dialogue = DialogueColonnes(
            entree, colonnes_du_tableau(page, nom), assignation.colonnes, self
        )
        if dialogue.exec():
            self.assignations[entree.argument] = Assignation(
                assignation.noms, dialogue.colonnes()
            )
            self.changement.emit()


# --- Paramètres : exclusion de points ---------------------------------------------------------


class DialogueExclusion(QDialog):
    """Les lignes du tableau, avec une case « Exclure » et un motif obligatoire par ligne."""

    def __init__(
        self,
        tableau: pd.DataFrame,
        exclusion: Exclusion,
        titre: str,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(titre)
        self.resize(900, 560)
        self.tableau = tableau
        colonnes = [c for c in tableau.columns if not str(c).startswith("u_")]
        unites = tableau.attrs.get("unites", {})
        self.table = QTableWidget(len(tableau), len(colonnes) + 2)
        self.table.setHorizontalHeaderLabels(
            ["Exclure", "Motif"]
            + [
                f"{c} ({unites[c]})" if unites.get(c) not in (None, "", "1") else str(c)
                for c in colonnes
            ]
        )
        self.cases: list[QCheckBox] = []
        self.motifs: list[QLineEdit] = []
        for ligne in range(len(tableau)):
            case = QCheckBox()
            case.setChecked(ligne in exclusion.motifs)
            motif = QLineEdit(exclusion.motifs.get(ligne, ""))
            motif.setPlaceholderText("Motif obligatoire")
            motif.setEnabled(case.isChecked())
            case.toggled.connect(motif.setEnabled)
            case.toggled.connect(self._actualiser)
            motif.textChanged.connect(self._actualiser)
            self.cases.append(case)
            self.motifs.append(motif)
            conteneur = QWidget()
            centre = QHBoxLayout(conteneur)
            centre.setContentsMargins(8, 0, 0, 0)
            centre.addWidget(case)
            self.table.setCellWidget(ligne, 0, conteneur)
            self.table.setCellWidget(ligne, 1, motif)
            for colonne, nom in enumerate(colonnes, start=2):
                valeur = tableau[nom].iloc[ligne]
                texte = (
                    ecrire_nombre(valeur, 6)
                    if isinstance(valeur, (int, float, np.floating, np.integer))
                    else str(valeur)
                )
                item = QTableWidgetItem(texte)
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                self.table.setItem(ligne, colonne, item)
        self.table.horizontalHeader().setSectionResizeMode(
            1, QHeaderView.ResizeMode.Stretch
        )
        self.table.setColumnWidth(1, 260)
        self.alerte = QLabel()
        self.alerte.setObjectName("alerte")
        explication = QLabel(
            "Le cahier n'est pas modifié : l'exclusion est un paramètre de l'analyse, "
            "enregistré avec elle et imprimé dans le rapport."
        )
        explication.setObjectName("discret")
        explication.setWordWrap(True)
        self.boutons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        self.boutons.button(QDialogButtonBox.StandardButton.Ok).setText("Appliquer")
        self.boutons.accepted.connect(self.accept)
        self.boutons.rejected.connect(self.reject)
        disposition = QVBoxLayout(self)
        disposition.addWidget(explication)
        disposition.addWidget(self.table, stretch=1)
        disposition.addWidget(self.alerte)
        disposition.addWidget(self.boutons)
        self._actualiser()

    def _actualiser(self) -> None:
        manquants = [
            str(rang + 1)
            for rang, (case, motif) in enumerate(
                zip(self.cases, self.motifs, strict=True)
            )
            if case.isChecked() and not motif.text().strip()
        ]
        self.alerte.setText(
            f"Motif à donner pour la ligne {', '.join(manquants)}." if manquants else ""
        )
        self.boutons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(
            not manquants
        )

    def exclusion(self) -> Exclusion:
        return Exclusion(
            {
                rang: motif.text().strip()
                for rang, (case, motif) in enumerate(
                    zip(self.cases, self.motifs, strict=True)
                )
                if case.isChecked()
            },
            len(self.tableau),
        )


def tableau_a_exclure(objet: object) -> pd.DataFrame | None:
    """Les lignes proposées à l'exclusion : un tableau, ou une ligne par page (ParPage)."""
    if isinstance(objet, ParPage):
        return objet.tableau()
    return objet if isinstance(objet, pd.DataFrame) else None


class ChampExclusion(QWidget):
    changement = Signal()

    def __init__(
        self,
        declare: ParametreDeclare,
        lire_tableau: Callable[[str], pd.DataFrame | None],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.declare = declare
        self.lire_tableau = lire_tableau
        self.valeur = (
            declare.defaut if isinstance(declare.defaut, Exclusion) else Exclusion()
        )
        self.bouton = QPushButton()
        self.bouton.clicked.connect(self.choisir)
        disposition = QHBoxLayout(self)
        disposition.setContentsMargins(0, 0, 0, 0)
        disposition.addWidget(self.bouton)
        disposition.addStretch()
        self._libeller()

    def _libeller(self) -> None:
        nombre = self.valeur.nombre
        texte = "Aucun point exclu" if not nombre else f"{nombre} point(s) exclu(s)"
        self.bouton.setText(f"{texte} — choisir…")
        self.bouton.setToolTip(
            "\n".join(
                f"Ligne {rang + 1} : {m}"
                for rang, m in sorted(self.valeur.motifs.items())
            )
        )

    def choisir(self) -> None:
        tableau = tableau_a_exclure(self.lire_tableau(self.declare.parametre.sur or ""))
        if tableau is None:
            self.bouton.setText("Tableau introuvable : voir les entrées")
            return
        dialogue = DialogueExclusion(tableau, self.valeur, self.declare.libelle, self)
        if dialogue.exec():
            self.definir(dialogue.exclusion())
            self.changement.emit()

    def definir(self, valeur: Exclusion) -> None:
        self.valeur = valeur
        self._libeller()


# --- Paramètres : choix de coupe ---------------------------------------------------------------


class DialogueCoupe(QDialog):
    """La série dans le visualiseur du cahier : la coupe affichée est choisie."""

    def __init__(
        self, serie: SerieDICOM, coupe: Coupe, parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Choisir la coupe — {serie.nom}")
        self.resize(1100, 760)
        self.coupe = coupe
        self.visualiseur = VisualiseurVolume()
        self.visualiseur.afficher(serie.volume())
        indice = (
            coupe.indice
            if coupe.indice is not None
            else serie.nombre_de_coupes(coupe.plan) // 2
        )
        self.visualiseur.aller_a_la_coupe(coupe.plan, indice)
        boutons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        boutons.button(QDialogButtonBox.StandardButton.Ok).setText(
            "Prendre la coupe affichée"
        )
        boutons.accepted.connect(self.accept)
        boutons.rejected.connect(self.reject)
        disposition = QVBoxLayout(self)
        disposition.addWidget(self.visualiseur, stretch=1)
        disposition.addWidget(boutons)

    def coupe_choisie(self) -> Coupe:
        return Coupe(self.visualiseur.coupes()[self.coupe.plan], self.coupe.plan)


class ChampCoupe(QWidget):
    changement = Signal()

    def __init__(
        self,
        declare: ParametreDeclare,
        lire_serie: Callable[[str], SerieDICOM | None],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.declare = declare
        self.lire_serie = lire_serie
        self.plan = (
            declare.defaut.plan if isinstance(declare.defaut, Coupe) else "axial"
        )
        self.champ = QSpinBox()
        self.champ.setRange(-1, 100000)
        self.champ.setSpecialValueText("coupe du milieu")
        self.champ.setValue(
            -1 if declare.defaut.indice is None else declare.defaut.indice
        )
        self.champ.valueChanged.connect(self.changement)
        self.bouton = QPushButton("Choisir dans le visualiseur…")
        self.bouton.clicked.connect(self.choisir)
        disposition = QHBoxLayout(self)
        disposition.setContentsMargins(0, 0, 0, 0)
        disposition.addWidget(self.champ)
        disposition.addWidget(self.bouton)
        disposition.addStretch()

    def choisir(self) -> None:
        serie = self.lire_serie(self.declare.parametre.sur or "")
        if serie is None:
            self.bouton.setText("Série introuvable : voir les entrées")
            return
        dialogue = DialogueCoupe(serie, self.valeur, self)
        if dialogue.exec():
            self.definir(dialogue.coupe_choisie())

    @property
    def valeur(self) -> Coupe:
        indice = self.champ.value()
        return Coupe(None if indice < 0 else indice, self.plan)

    def definir(self, valeur: Coupe) -> None:
        self.plan = valeur.plan
        self.champ.setValue(-1 if valeur.indice is None else valeur.indice)


# --- Formulaire -------------------------------------------------------------------------------


class FormulaireParametres(QWidget):
    """Un champ par paramètre du script, généré à partir de sa signature."""

    changement = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.champs: dict[str, QWidget] = {}
        self.description: DescriptionScript | None = None
        self.formulaire = QFormLayout()
        self.formulaire.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        self.formulaire.setFieldGrowthPolicy(
            QFormLayout.FieldGrowthPolicy.FieldsStayAtSizeHint
        )
        self.vide = QLabel("Ce script n'a pas de paramètre.")
        self.vide.setObjectName("discret")
        self.bouton_defaut = QPushButton("Valeurs par défaut")
        self.bouton_defaut.clicked.connect(self.remettre_par_defaut)
        bas = QHBoxLayout()
        bas.addStretch()
        bas.addWidget(self.bouton_defaut)
        disposition = QVBoxLayout(self)
        disposition.addWidget(self.vide)
        disposition.addLayout(self.formulaire)
        disposition.addStretch()
        disposition.addLayout(bas)
        self.lire_tableau: Callable[[str], pd.DataFrame | None] = lambda _a: None
        self.lire_serie: Callable[[str], SerieDICOM | None] = lambda _a: None

    def definir(self, description: DescriptionScript) -> None:
        while self.formulaire.rowCount():
            self.formulaire.removeRow(0)
        self.champs = {}
        self.description = description
        for declare in description.parametres:
            champ = self._champ(declare)
            self.champs[declare.argument] = champ
            libelle = QLabel(declare.libelle)
            aide = declare.parametre.aide
            if aide:
                libelle.setToolTip(aide)
                champ.setToolTip(aide)
            self.formulaire.addRow(libelle, champ)
        self.vide.setVisible(not description.parametres)
        self.bouton_defaut.setVisible(bool(description.parametres))

    def _champ(self, declare: ParametreDeclare) -> QWidget:
        regle = declare.parametre
        if declare.nature == "reel":
            champ = QDoubleSpinBox()
            champ.setRange(
                regle.min if regle.min is not None else -1e12,
                regle.max if regle.max is not None else 1e12,
            )
            champ.setDecimals(regle.decimales if regle.decimales is not None else 3)
            champ.setSingleStep(regle.pas or 0.1)
            if regle.unite:
                champ.setSuffix(f" {regle.unite}")
            champ.setValue(float(declare.defaut))
            champ.valueChanged.connect(self.changement)
            return champ
        if declare.nature == "entier":
            champ = QSpinBox()
            champ.setRange(
                int(regle.min) if regle.min is not None else -(10**9),
                int(regle.max) if regle.max is not None else 10**9,
            )
            champ.setSingleStep(int(regle.pas or 1))
            if regle.unite:
                champ.setSuffix(f" {regle.unite}")
            champ.setValue(int(declare.defaut))
            champ.valueChanged.connect(self.changement)
            return champ
        if declare.nature == "booleen":
            champ = QCheckBox()
            champ.setChecked(bool(declare.defaut))
            champ.toggled.connect(self.changement)
            return champ
        if declare.nature == "choix":
            champ = QComboBox()
            for choix in declare.choix:
                champ.addItem(str(choix), choix)
            champ.setCurrentIndex(declare.choix.index(declare.defaut))
            champ.currentIndexChanged.connect(self.changement)
            return champ
        if declare.nature == "exclusion":
            champ = ChampExclusion(declare, lambda sur: self.lire_tableau(sur))
            champ.changement.connect(self.changement)
            return champ
        if declare.nature == "coupe":
            champ = ChampCoupe(declare, lambda sur: self.lire_serie(sur))
            champ.changement.connect(self.changement)
            return champ
        champ = QLineEdit(str(declare.defaut))
        champ.editingFinished.connect(self.changement)
        return champ

    def valeurs(self) -> dict[str, Any]:
        valeurs: dict[str, Any] = {}
        for argument, champ in self.champs.items():
            if isinstance(champ, (QDoubleSpinBox, QSpinBox)):
                valeurs[argument] = champ.value()
            elif isinstance(champ, QCheckBox):
                valeurs[argument] = champ.isChecked()
            elif isinstance(champ, QComboBox):
                valeurs[argument] = champ.currentData()
            elif isinstance(champ, (ChampExclusion, ChampCoupe)):
                valeurs[argument] = champ.valeur
            elif isinstance(champ, QLineEdit):
                valeurs[argument] = champ.text()
        return valeurs

    def definir_valeurs(self, valeurs: Mapping[str, Any]) -> None:
        """Remplit les champs, sans émettre de changement pour chacun."""
        self.blockSignals(True)
        try:
            for argument, valeur in valeurs.items():
                champ = self.champs.get(argument)
                if champ is None:
                    continue
                champ.blockSignals(True)
                if isinstance(champ, (QDoubleSpinBox, QSpinBox)):
                    champ.setValue(valeur)
                elif isinstance(champ, QCheckBox):
                    champ.setChecked(bool(valeur))
                elif isinstance(champ, QComboBox):
                    rang = champ.findData(valeur)
                    if rang >= 0:
                        champ.setCurrentIndex(rang)
                elif isinstance(champ, (ChampExclusion, ChampCoupe)):
                    champ.definir(valeur)
                elif isinstance(champ, QLineEdit):
                    champ.setText(str(valeur))
                champ.blockSignals(False)
        finally:
            self.blockSignals(False)

    def remettre_par_defaut(self) -> None:
        if self.description is None:
            return
        self.definir_valeurs(
            {p.argument: p.defaut for p in self.description.parametres}
        )
        self.changement.emit()
