"""Fenêtre principale de MedPhysAnalysis.

À gauche : le dossier des scripts, les pages du cahier et leurs analyses enregistrées.
À droite : les onglets du script choisi, rangés dans une barre étroite comme ceux du cahier
— script, entrées, paramètres, puis une entrée par nature de résultat, le rapport et
l'enregistrement dans le cahier.

Le calcul tourne dans un fil Python séparé : l'interface reste réactive. Un seul calcul à
la fois ; une demande faite pendant un calcul est relancée à la fin.
"""

from __future__ import annotations

import contextlib
import threading
import traceback
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from medphystools.archive import Archive, ArchiveIntrouvable, ArchiveInvalide
from medphystools.index import Criteres
from medphystools.interface import theme
from medphystools.interface.barre_onglets import OngletsLateraux
from medphystools.interface.messages import message_erreur
from medphystools.interface.photos import (
    DialogueAnnotation,
    charger_image,
    rendre_photo,
)
from medphystools.interface.theme import appliquer_theme
from medphystools.page import Page, PhotoAnnotee
from PySide6.QtCore import QObject, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import (
    QAction,
    QActionGroup,
    QCloseEvent,
    QDesktopServices,
    QKeySequence,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTextBrowser,
    QTreeWidget,
    QTreeWidgetItem,
    QTreeWidgetItemIterator,
    QVBoxLayout,
    QWidget,
)

from medphysanalysis.archivage import (
    AnalyseArchivee,
    Capture,
    enregistrer_analyse,
    lister_analyses,
    page_cible,
    rejouer,
)
from medphysanalysis.correspondance import (
    Assignation,
    bilan,
    correspondance_automatique,
    pret,
    variables_compatibles,
)
from medphysanalysis.declaration import (
    DescriptionScript,
    inventorier_scripts,
    lire_script,
)
from medphysanalysis.execution import (
    EntreesIncompletes,
    Execution,
    executer_description,
    lire_entree,
    parametre_depuis_json,
)
from medphysanalysis.interface import preferences
from medphysanalysis.interface.formulaires import (
    ChampExclusion,
    FormulaireParametres,
    PanneauEntrees,
    tableau_a_exclure,
)
from medphysanalysis.interface.vues_resultats import (
    PanneauListe,
    VueControles,
    VueDicom,
    VueFigure,
    VueGrandeurs,
    VueGraphe,
    VueImage,
    VueTableau,
)
from medphysanalysis.proposition import (
    DescriptionsScripts,
    ResultatGroupe,
    ScriptPropose,
    executer_groupe,
    proposer,
)
from medphysanalysis.rapport import (
    Compilation,
    compiler,
    decrire_latex,
    definir_dossier_latex,
    dossier_bin_latex,
    preparer_rapport,
    serie_du_cahier,
    trame_par_defaut,
)
from medphysanalysis.resultats import ResultatsNormalises, lire_resultats
from medphysanalysis.script import Exclusion

_DELAI_RECALCUL_MS = 350


def ouvrir_fichier(chemin: Path) -> None:
    """Ouvre un fichier ou un dossier avec l'application du système."""
    QDesktopServices.openUrl(QUrl.fromLocalFile(str(chemin)))


class _Signaux(QObject):
    """Résultats renvoyés par les fils de travail vers l'interface."""

    fini = Signal(object, object)  # (jeton, résultat ou exception)
    avance = Signal(str)  # où en est l'exécution groupée
    groupe_fini = Signal(object)  # list[ResultatGroupe] ou exception


# --- Panneau de gauche ----------------------------------------------------------------------


class PanneauChoix(QWidget):
    """Le script, les pages du cahier et les analyses déjà enregistrées."""

    script_choisi = Signal(object)  # Path | None
    pages_choisies = Signal()
    analyse_ouverte = Signal(object)  # AnalyseArchivee
    analyse_rejouee = Signal(object)
    execution_groupee_demandee = Signal(object)  # list[ScriptPropose]

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.archive: Archive | None = None
        self.dossier_scripts: Path | None = None
        self._descriptions: DescriptionsScripts | None = None
        # Pour les mêmes pages, la liste reconstruite garde cases et résultats groupés.
        self._pages_proposees: tuple[str, ...] = ()
        self._resultats_groupe: dict[Path, ResultatGroupe] = {}
        self.description: DescriptionScript | None = None
        self._pages: dict[str, Page] = {}

        titre_scripts = QLabel("Scripts")
        titre_scripts.setObjectName("section")
        self.libelle_dossier = QLabel()
        self.libelle_dossier.setObjectName("discret")
        self.libelle_dossier.setWordWrap(True)
        # Les scripts rangés par catégorie : dossiers dépliables, puis scripts par titre.
        self.liste_scripts = QTreeWidget()
        self.liste_scripts.setHeaderHidden(True)
        self.liste_scripts.setIndentation(14)
        self.liste_scripts.currentItemChanged.connect(self._sur_script)
        self.recherche_scripts = QLineEdit()
        self.recherche_scripts.setPlaceholderText(
            "Rechercher un script (titre, nom, catégorie…)"
        )
        self.recherche_scripts.setClearButtonEnabled(True)
        self.recherche_scripts.textChanged.connect(self._filtrer_scripts)
        self.bouton_actualiser = QPushButton("Actualiser")
        self.bouton_actualiser.setToolTip("Relit le dossier des scripts")
        self.bouton_actualiser.clicked.connect(self.actualiser_scripts)

        titre_pages = QLabel("Pages du cahier")
        titre_pages.setObjectName("section")
        self.recherche = QLineEdit()
        self.recherche.setPlaceholderText("Rechercher (titre, tags, texte…)")
        self.recherche.textChanged.connect(lambda _t: self._filtrer())
        self.case_compatibles = QCheckBox("Seulement les pages utiles à ce script")
        self.case_compatibles.setChecked(True)
        self.case_compatibles.toggled.connect(lambda _c: self._filtrer())
        self.table_pages = QTableWidget(0, 3)
        self.table_pages.setHorizontalHeaderLabels(["Date", "Titre", "Statut"])
        self.table_pages.verticalHeader().setVisible(False)
        self.table_pages.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.table_pages.setSelectionMode(
            QAbstractItemView.SelectionMode.ExtendedSelection
        )
        self.table_pages.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table_pages.horizontalHeader().setSectionResizeMode(
            1, QHeaderView.ResizeMode.Stretch
        )
        self.table_pages.itemSelectionChanged.connect(self._sur_pages)
        aide_pages = QLabel(
            "Ctrl+clic pour choisir plusieurs pages (suivi de constance)."
        )
        aide_pages.setObjectName("discret")

        titre_proposes = QLabel("Scripts proposés pour ces pages")
        titre_proposes.setObjectName("section")
        self.liste_proposes = QListWidget()
        self.liste_proposes.setToolTip(
            "Les scripts dont toutes les entrées sont trouvées dans les pages choisies.\n"
            "Double-clic : ouvrir le script et ses résultats."
        )
        self.liste_proposes.itemDoubleClicked.connect(self._ouvrir_propose)
        self.liste_proposes.itemChanged.connect(
            lambda _i: self._actualiser_boutons_proposes()
        )
        self.bouton_tout_cocher = QPushButton("Tout cocher")
        self.bouton_tout_cocher.clicked.connect(lambda: self.cocher_proposes(True))
        self.bouton_tout_decocher = QPushButton("Tout décocher")
        self.bouton_tout_decocher.clicked.connect(lambda: self.cocher_proposes(False))
        self.bouton_executer_proposes = QPushButton("Exécuter les scripts cochés")
        self.bouton_executer_proposes.setToolTip(
            "Exécute chaque script coché avec ses paramètres par défaut. Les résultats\n"
            "s'ouvrent ensuite d'un double-clic ; l'enregistrement se fait script par\n"
            "script, après relecture."
        )
        self.bouton_executer_proposes.clicked.connect(
            lambda: self.execution_groupee_demandee.emit(self.proposes_coches())
        )
        ligne_proposes = QHBoxLayout()
        for bouton in (self.bouton_tout_cocher, self.bouton_tout_decocher):
            ligne_proposes.addWidget(bouton)
        ligne_proposes.addStretch(1)
        ligne_proposes.addWidget(self.bouton_executer_proposes)

        titre_analyses = QLabel("Analyses enregistrées")
        titre_analyses.setObjectName("section")
        self.liste_analyses = QListWidget()
        self.liste_analyses.itemDoubleClicked.connect(lambda _i: self._ouvrir_analyse())
        self.bouton_ouvrir_analyse = QPushButton("Relire")
        self.bouton_ouvrir_analyse.setToolTip(
            "Affiche les résultats enregistrés, sans recalcul, et reprend leurs réglages."
        )
        self.bouton_ouvrir_analyse.clicked.connect(self._ouvrir_analyse)
        self.bouton_rejouer = QPushButton("Rejouer")
        self.bouton_rejouer.setToolTip(
            "Relance l'analyse avec la copie de ses scripts et compare les résultats."
        )
        self.bouton_rejouer.clicked.connect(self._rejouer)
        self.bouton_dossier_analyse = QPushButton("Dossier")
        self.bouton_dossier_analyse.clicked.connect(self._ouvrir_dossier_analyse)
        ligne_analyses = QHBoxLayout()
        for bouton in (
            self.bouton_ouvrir_analyse,
            self.bouton_rejouer,
            self.bouton_dossier_analyse,
        ):
            ligne_analyses.addWidget(bouton)

        ligne_scripts = QHBoxLayout()
        ligne_scripts.addWidget(titre_scripts, stretch=1)
        ligne_scripts.addWidget(self.bouton_actualiser)
        disposition = QVBoxLayout(self)
        disposition.addLayout(ligne_scripts)
        disposition.addWidget(self.libelle_dossier)
        disposition.addWidget(self.recherche_scripts)
        disposition.addWidget(self.liste_scripts, stretch=3)
        disposition.addWidget(titre_pages)
        disposition.addWidget(self.recherche)
        disposition.addWidget(self.case_compatibles)
        disposition.addWidget(self.table_pages, stretch=4)
        disposition.addWidget(aide_pages)
        disposition.addWidget(titre_proposes)
        disposition.addWidget(self.liste_proposes, stretch=2)
        disposition.addLayout(ligne_proposes)
        disposition.addWidget(titre_analyses)
        disposition.addWidget(self.liste_analyses, stretch=2)
        disposition.addLayout(ligne_analyses)
        self._actualiser_boutons_analyses()
        self._actualiser_boutons_proposes()

    # --- Scripts ------------------------------------------------------------------------

    def definir_dossier_scripts(self, dossier: Path | None) -> None:
        self.dossier_scripts = dossier
        self._descriptions = DescriptionsScripts(dossier) if dossier else None
        self.actualiser_scripts()

    def actualiser_scripts(self) -> None:
        choisi = self.script_courant()
        self.liste_scripts.blockSignals(True)
        self.liste_scripts.clear()
        if self.dossier_scripts is None:
            self.libelle_dossier.setText(
                "Aucun dossier de scripts : Fichier > Dossier des scripts…"
            )
        else:
            self.libelle_dossier.setText(str(self.dossier_scripts))
            dossiers: dict[tuple[str, ...], QTreeWidgetItem] = {}
            for repere in inventorier_scripts(self.dossier_scripts):
                parent = self._dossier(dossiers, repere.categorie)
                item = QTreeWidgetItem([repere.titre])
                item.setData(0, Qt.ItemDataRole.UserRole, str(repere.chemin))
                item.setToolTip(
                    0,
                    f"{repere.nom}\n{' / '.join(repere.categorie) or 'Sans catégorie'}"
                    f"\n{repere.chemin}",
                )
                if parent is None:
                    self.liste_scripts.addTopLevelItem(item)
                else:
                    parent.addChild(item)
                if choisi is not None and repere.chemin == choisi:
                    self.liste_scripts.setCurrentItem(item)
            self.liste_scripts.expandAll()
        self._filtrer_scripts()
        self.liste_scripts.blockSignals(False)
        if choisi is not None:
            self.script_choisi.emit(self.script_courant())
        self.actualiser_proposes()

    def _dossier(
        self,
        dossiers: dict[tuple[str, ...], QTreeWidgetItem],
        categorie: tuple[str, ...],
    ) -> QTreeWidgetItem | None:
        """Le nœud d'une catégorie, créé avec ses parents au besoin."""
        if not categorie:
            return None
        if categorie not in dossiers:
            parent = self._dossier(dossiers, categorie[:-1])
            noeud = QTreeWidgetItem([categorie[-1]])
            noeud.setFlags(Qt.ItemFlag.ItemIsEnabled)  # un dossier ne se choisit pas
            police = noeud.font(0)
            police.setBold(True)
            noeud.setFont(0, police)
            if parent is None:
                self.liste_scripts.addTopLevelItem(noeud)
            else:
                parent.addChild(noeud)
            dossiers[categorie] = noeud
        return dossiers[categorie]

    def _scripts(self) -> list[QTreeWidgetItem]:
        """Les feuilles de l'arbre : les scripts, sans les dossiers."""
        items = []
        iterateur = QTreeWidgetItemIterator(self.liste_scripts)
        while iterateur.value():
            item = iterateur.value()
            if item.data(0, Qt.ItemDataRole.UserRole):
                items.append(item)
            iterateur += 1
        return items

    def _filtrer_scripts(self) -> None:
        """Cache les scripts qui ne correspondent pas à la recherche, et les dossiers vides."""
        mots = self.recherche_scripts.text().lower().split()

        def filtrer(item: QTreeWidgetItem) -> bool:
            """Montre ou cache `item` ; vrai s'il reste visible."""
            if item.data(0, Qt.ItemDataRole.UserRole):  # un script
                texte = f"{item.text(0)} {item.toolTip(0)}".lower()
                visible = all(m in texte for m in mots)
            else:  # un dossier : visible s'il contient un script visible
                enfants = [filtrer(item.child(i)) for i in range(item.childCount())]
                visible = any(enfants)
                if mots and visible:
                    item.setExpanded(True)
            item.setHidden(not visible)
            return visible

        for rang in range(self.liste_scripts.topLevelItemCount()):
            filtrer(self.liste_scripts.topLevelItem(rang))

    def script_courant(self) -> Path | None:
        item = self.liste_scripts.currentItem()
        chemin = item.data(0, Qt.ItemDataRole.UserRole) if item else None
        return Path(chemin) if chemin else None

    def choisir_script(self, chemin: Path) -> bool:
        for item in self._scripts():
            if Path(item.data(0, Qt.ItemDataRole.UserRole)) == chemin:
                self.liste_scripts.setCurrentItem(item)
                return True
        return False

    def _sur_script(self, *_args: object) -> None:
        self.script_choisi.emit(self.script_courant())

    def definir_description(self, description: DescriptionScript | None) -> None:
        """Le script décrit sert à ne montrer que les pages utiles."""
        self.description = description
        self._filtrer()

    # --- Pages --------------------------------------------------------------------------

    def definir_archive(self, archive: Archive | None) -> None:
        self.archive = archive
        self._pages = {}
        if archive is not None:
            for identifiant in archive.identifiants():
                with contextlib.suppress(Exception):
                    self._pages[identifiant] = archive.lire_page(identifiant)
        self._filtrer()

    def relire_page(self, identifiant: str) -> None:
        if self.archive is not None:
            self._pages[identifiant] = self.archive.lire_page(identifiant)

    def _utile(self, page: Page) -> bool:
        """Une page est utile si chaque entrée obligatoire y trouve une variable compatible."""
        if self.description is None or not self.case_compatibles.isChecked():
            return True
        obligatoires = [e for e in self.description.entrees if not e.facultative]
        return all(variables_compatibles(page, e) for e in obligatoires)

    def _filtrer(self) -> None:
        choisis = set(self.ids_choisis())
        texte = self.recherche.text().strip()
        trouves: set[str] | None = None
        if texte and self.archive is not None:
            with contextlib.suppress(Exception):
                trouves = set(self.archive.chercher_identifiants(Criteres(texte=texte)))
        pages = sorted(self._pages.values(), key=lambda p: p.date_mesure, reverse=True)
        pages = [
            p for p in pages if (trouves is None or p.id in trouves) and self._utile(p)
        ]
        self.table_pages.blockSignals(True)
        self.table_pages.clearSelection()
        self.table_pages.setRowCount(len(pages))
        for ligne, page in enumerate(pages):
            date = QTableWidgetItem(page.date_mesure.strftime("%d/%m/%Y"))
            date.setData(Qt.ItemDataRole.UserRole, page.id)
            titre = QTableWidgetItem(page.titre or page.id)
            titre.setToolTip(f"{page.id}\nTags : {', '.join(page.tags)}")
            self.table_pages.setItem(ligne, 0, date)
            self.table_pages.setItem(ligne, 1, titre)
            self.table_pages.setItem(ligne, 2, QTableWidgetItem(page.statut))
        self.table_pages.resizeColumnToContents(0)
        self.table_pages.resizeColumnToContents(2)
        for ligne in range(self.table_pages.rowCount()):
            if (
                self.table_pages.item(ligne, 0).data(Qt.ItemDataRole.UserRole)
                in choisis
            ):
                self.table_pages.selectRow(ligne)
        self.table_pages.blockSignals(False)
        self._sur_pages()

    def ids_choisis(self) -> list[str]:
        lignes = sorted({index.row() for index in self.table_pages.selectedIndexes()})
        return [
            self.table_pages.item(ligne, 0).data(Qt.ItemDataRole.UserRole)
            for ligne in lignes
        ]

    def pages_choisies_contenu(self) -> list[Page]:
        return [self._pages[i] for i in self.ids_choisis() if i in self._pages]

    def choisir_pages(self, identifiants: Sequence[str]) -> None:
        self.table_pages.blockSignals(True)
        self.table_pages.clearSelection()
        mode = self.table_pages.selectionMode()
        self.table_pages.setSelectionMode(
            QAbstractItemView.SelectionMode.MultiSelection
        )
        for ligne in range(self.table_pages.rowCount()):
            if (
                self.table_pages.item(ligne, 0).data(Qt.ItemDataRole.UserRole)
                in identifiants
            ):
                self.table_pages.selectRow(ligne)
        self.table_pages.setSelectionMode(mode)
        self.table_pages.blockSignals(False)
        self._sur_pages()

    def _sur_pages(self) -> None:
        self.actualiser_analyses()
        self.actualiser_proposes()
        self.pages_choisies.emit()

    # --- Scripts proposés -----------------------------------------------------------------

    def actualiser_proposes(self) -> None:
        """Les scripts exécutables tels quels sur les pages choisies, cochés d'office."""
        identifiants = tuple(self.ids_choisis())
        decoches: set[Path] = set()
        if identifiants == self._pages_proposees:
            decoches = {
                i.data(Qt.ItemDataRole.UserRole).chemin
                for i in self._items_proposes()
                if i.checkState() != Qt.CheckState.Checked
            }
        else:
            self._resultats_groupe = {}
        self._pages_proposees = identifiants
        self.liste_proposes.blockSignals(True)
        self.liste_proposes.clear()
        pages = self.pages_choisies_contenu()
        if self._descriptions is not None and pages:
            for propose in proposer(self._descriptions.toutes(), pages):
                item = QListWidgetItem(propose.titre)
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(
                    Qt.CheckState.Unchecked
                    if propose.chemin in decoches
                    else Qt.CheckState.Checked
                )
                item.setData(Qt.ItemDataRole.UserRole, propose)
                item.setToolTip(f"{propose.description.nom}\n{propose.chemin}")
                self.liste_proposes.addItem(item)
        self.liste_proposes.blockSignals(False)
        self._marquer_resultats()
        self._actualiser_boutons_proposes()

    def _items_proposes(self) -> list[QListWidgetItem]:
        return [self.liste_proposes.item(i) for i in range(self.liste_proposes.count())]

    def proposes(self) -> list[ScriptPropose]:
        return [i.data(Qt.ItemDataRole.UserRole) for i in self._items_proposes()]

    def proposes_coches(self) -> list[ScriptPropose]:
        return [
            i.data(Qt.ItemDataRole.UserRole)
            for i in self._items_proposes()
            if i.checkState() == Qt.CheckState.Checked
        ]

    def cocher_proposes(self, coche: bool) -> None:
        etat = Qt.CheckState.Checked if coche else Qt.CheckState.Unchecked
        for item in self._items_proposes():
            item.setCheckState(etat)

    def _actualiser_boutons_proposes(self) -> None:
        present = self.liste_proposes.count() > 0
        self.bouton_tout_cocher.setEnabled(present)
        self.bouton_tout_decocher.setEnabled(present)
        self.bouton_executer_proposes.setEnabled(bool(self.proposes_coches()))

    def afficher_resultats_groupe(self, resultats: Sequence[ResultatGroupe]) -> None:
        """Note le résultat de chaque script exécuté à côté de son titre."""
        self._resultats_groupe.update({r.propose.chemin: r for r in resultats})
        self._marquer_resultats()

    def _marquer_resultats(self) -> None:
        self.liste_proposes.blockSignals(True)
        for item in self._items_proposes():
            propose: ScriptPropose = item.data(Qt.ItemDataRole.UserRole)
            resultat = self._resultats_groupe.get(propose.chemin)
            if resultat is None:
                continue
            item.setText(f"{'✓' if resultat.reussi else '✗'} {propose.titre}")
            item.setToolTip(
                f"{resultat.resume}\n{propose.chemin}\nDouble-clic : ouvrir les résultats."
                if resultat.reussi
                else f"{resultat.erreur}\nDouble-clic : ouvrir le script."
            )
        self.liste_proposes.blockSignals(False)

    def _ouvrir_propose(self, item: QListWidgetItem) -> None:
        propose: ScriptPropose = item.data(Qt.ItemDataRole.UserRole)
        self.choisir_script(propose.chemin)

    # --- Analyses enregistrées ------------------------------------------------------------

    def actualiser_analyses(self) -> None:
        self.liste_analyses.clear()
        if self.archive is None:
            self._actualiser_boutons_analyses()
            return
        for identifiant in self.ids_choisis():
            with contextlib.suppress(Exception):
                for analyse in reversed(lister_analyses(self.archive, identifiant)):
                    item = QListWidgetItem(
                        f"{analyse.date:%d/%m/%Y %H:%M} — {analyse.titre} v{analyse.version}"
                    )
                    item.setData(Qt.ItemDataRole.UserRole, analyse)
                    item.setToolTip(
                        f"{analyse.destination}\nPage {identifiant}\n"
                        f"Enregistrée par {analyse.analyse.get('enregistree_par', '?')}\n"
                        f"Motif : {analyse.analyse.get('motif', '')}"
                    )
                    self.liste_analyses.addItem(item)
        self._actualiser_boutons_analyses()

    def _actualiser_boutons_analyses(self) -> None:
        present = self.liste_analyses.count() > 0
        for bouton in (
            self.bouton_ouvrir_analyse,
            self.bouton_rejouer,
            self.bouton_dossier_analyse,
        ):
            bouton.setEnabled(present)
        if present and self.liste_analyses.currentRow() < 0:
            self.liste_analyses.setCurrentRow(0)

    def analyse_courante(self) -> AnalyseArchivee | None:
        item = self.liste_analyses.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _ouvrir_analyse(self) -> None:
        analyse = self.analyse_courante()
        if analyse is not None:
            self.analyse_ouverte.emit(analyse)

    def _rejouer(self) -> None:
        analyse = self.analyse_courante()
        if analyse is not None:
            self.analyse_rejouee.emit(analyse)

    def _ouvrir_dossier_analyse(self) -> None:
        analyse = self.analyse_courante()
        if analyse is not None:
            ouvrir_fichier(analyse.dossier)


# --- Onglets du script ----------------------------------------------------------------------


class PanneauScript(QWidget):
    """L'entrée « Infos » : ce que fait le script, et ses fichiers."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.description: DescriptionScript | None = None
        self.titre = QLabel("Choisissez un script à gauche.")
        self.titre.setObjectName("titre_page")
        self.titre.setWordWrap(True)
        self.details = QLabel()
        self.details.setObjectName("discret")
        self.details.setWordWrap(True)
        self.texte = QTextBrowser()
        self.bouton_script = QPushButton("Ouvrir le script")
        self.bouton_script.clicked.connect(
            lambda: self._ouvrir(self.description.chemin)
        )
        self.bouton_trame = QPushButton("Ouvrir la trame .tex")
        self.bouton_trame.clicked.connect(
            lambda: self._ouvrir(self.description.rapport)
        )
        self.bouton_dossier = QPushButton("Dossier des scripts")
        self.bouton_dossier.clicked.connect(
            lambda: self._ouvrir(self.description.racine)
        )
        boutons = QHBoxLayout()
        for bouton in (self.bouton_script, self.bouton_trame, self.bouton_dossier):
            boutons.addWidget(bouton)
        boutons.addStretch()
        self.erreur = QPlainTextEdit()
        self.erreur.setReadOnly(True)
        self.erreur.setVisible(False)
        disposition = QVBoxLayout(self)
        disposition.addWidget(self.titre)
        disposition.addWidget(self.details)
        disposition.addLayout(boutons)
        disposition.addWidget(self.texte, stretch=1)
        disposition.addWidget(self.erreur, stretch=1)
        self.definir(None)

    def _ouvrir(self, chemin: Path | None) -> None:
        if chemin is not None:
            ouvrir_fichier(chemin)

    def definir(self, description: DescriptionScript | None, erreur: str = "") -> None:
        self.description = description
        presente = description is not None
        for bouton in (self.bouton_script, self.bouton_dossier):
            bouton.setEnabled(presente)
        self.bouton_trame.setEnabled(presente and description.rapport is not None)
        self.erreur.setPlainText(erreur)
        self.erreur.setVisible(bool(erreur))
        self.texte.setVisible(not erreur)
        if description is None:
            self.titre.setText(
                "Script illisible" if erreur else "Choisissez un script à gauche."
            )
            self.details.setText("")
            self.texte.setPlainText("")
            return
        self.titre.setText(description.titre)
        trame = (
            description.rapport.name
            if description.rapport
            else "aucune (trame par défaut)"
        )
        self.details.setText(
            f"{description.chemin.name} — version {description.version}"
            f"{f' — {description.auteur}' if description.auteur else ''}\n"
            f"{len(description.entrees)} entrée(s) du cahier, "
            f"{len(description.precedents)} entrée(s) d'analyses enregistrées, "
            f"{len(description.parametres)} paramètre(s). Trame de rapport : {trame}."
        )
        self.texte.setPlainText(description.description)


class PanneauErreur(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.titre = QLabel("Le script s'est arrêté sur une erreur :")
        self.titre.setObjectName("alerte")
        self.texte = QPlainTextEdit()
        self.texte.setReadOnly(True)
        disposition = QVBoxLayout(self)
        disposition.addWidget(self.titre)
        disposition.addWidget(self.texte)


class PanneauRapport(QWidget):
    """Préparer et compiler le rapport ; ouvrir le PDF, le dossier, la trame."""

    def __init__(self, fenetre: FenetreAnalyse) -> None:
        super().__init__()
        self.fenetre = fenetre
        self.dossier: Path | None = None
        self.pdf: Path | None = None
        explication = QLabel(
            "Le rapport utilise la trame .tex de même nom que le script, et valeurs.tex, "
            "écrit ici avec toutes les clés des résultats (\\mptval{cle}, \\mptfigure{cle}, "
            "\\mpttab{cle}). Sans trame, une trame par défaut est écrite : copiez-la à côté "
            "du script pour l'adapter."
        )
        explication.setWordWrap(True)
        explication.setObjectName("discret")
        self.bouton_compiler = QPushButton("Préparer et compiler le rapport")
        self.bouton_compiler.setObjectName("principal")
        # Le signal clicked passe `checked` : sans lambda, il arriverait dans compiler_pdf.
        self.bouton_compiler.clicked.connect(lambda: self.compiler(ouvrir=True))
        self.bouton_preparer = QPushButton("Préparer seulement")
        self.bouton_preparer.setToolTip(
            "Écrit le dossier du rapport, pour compiler à la main."
        )
        self.bouton_preparer.clicked.connect(lambda: self.compiler(compiler_pdf=False))
        self.bouton_pdf = QPushButton("Ouvrir le PDF")
        self.bouton_pdf.clicked.connect(lambda: self.pdf and ouvrir_fichier(self.pdf))
        self.bouton_dossier = QPushButton("Ouvrir le dossier du rapport")
        self.bouton_dossier.clicked.connect(
            lambda: self.dossier and ouvrir_fichier(self.dossier)
        )
        self.bouton_trame = QPushButton("Créer la trame à côté du script…")
        self.bouton_trame.clicked.connect(self.creer_trame)
        boutons = QHBoxLayout()
        for bouton in (
            self.bouton_compiler,
            self.bouton_preparer,
            self.bouton_pdf,
            self.bouton_dossier,
            self.bouton_trame,
        ):
            boutons.addWidget(bouton)
        boutons.addStretch()
        self.latex = QLabel()
        self.latex.setObjectName("discret")
        self.latex.setWordWrap(True)
        self.bouton_latex = QPushButton("Distribution LaTeX…")
        self.bouton_latex.setToolTip(
            "Choisir le dossier de TeX Live ou de MiKTeX, si celui du système "
            "est absent ou trop ancien."
        )
        self.bouton_latex.clicked.connect(self.fenetre.demander_dossier_latex)
        self.vide = QLabel(
            "⚠ Le script n'a renvoyé aucun résultat (voir ses avertissements) : le rapport "
            "ne contiendra que l'identification des pages."
        )
        self.vide.setObjectName("alerte")
        self.vide.setWordWrap(True)
        self.vide.setVisible(False)
        ligne_latex = QHBoxLayout()
        ligne_latex.addWidget(self.latex, stretch=1)
        ligne_latex.addWidget(self.bouton_latex)
        self.etat = QLabel()
        self.etat.setWordWrap(True)
        self.journal = QPlainTextEdit()
        self.journal.setReadOnly(True)
        disposition = QVBoxLayout(self)
        disposition.addWidget(explication)
        disposition.addLayout(ligne_latex)
        disposition.addWidget(self.vide)
        disposition.addLayout(boutons)
        disposition.addWidget(self.etat)
        disposition.addWidget(self.journal, stretch=1)
        self.actualiser()

    def actualiser(self) -> None:
        self.latex.setText(f"LaTeX utilisé : {decrire_latex()}")
        resultats = (
            self.fenetre.execution.resultats
            if self.fenetre.execution is not None
            else None
        )
        self.vide.setVisible(resultats is not None and not resultats.cles())
        execution = self.fenetre.execution
        possible = (
            execution is not None
            and execution.reussie
            and self.fenetre.archive is not None
        )
        self.bouton_compiler.setEnabled(possible)
        self.bouton_preparer.setEnabled(possible)
        self.bouton_pdf.setEnabled(self.pdf is not None and self.pdf.is_file())
        self.bouton_dossier.setEnabled(
            self.dossier is not None and self.dossier.is_dir()
        )
        description = self.fenetre.description
        self.bouton_trame.setVisible(
            description is not None and description.rapport is None
        )

    def oublier(self) -> None:
        self.dossier = self.pdf = None
        self.etat.setText("")
        self.journal.setPlainText("")
        self.actualiser()

    def compiler(
        self, compiler_pdf: bool = True, ouvrir: bool = False
    ) -> Compilation | None:
        """Prépare le dossier du rapport et, sauf demande contraire, le compile ;
        `ouvrir` affiche le PDF obtenu."""
        execution = self.fenetre.execution
        archive = self.fenetre.archive
        if execution is None or archive is None or execution.dossier is None:
            return None
        self.dossier = execution.dossier / "rapport"
        captures = self.fenetre.captures_valides()
        try:
            bilan = preparer_rapport(
                archive, execution, self.dossier, self.fenetre.auteur(), captures
            )
        except Exception as erreur:  # noqa: BLE001 - montrée à l'utilisateur
            self.etat.setText(f"Préparation impossible : {message_erreur(erreur)}")
            self.etat.setObjectName("alerte")
            self.journal.setPlainText(traceback.format_exc())
            self.actualiser()
            return None
        texte = str(bilan)
        self.pdf = None
        compilation = None
        if compiler_pdf:
            self.etat.setText("Compilation en cours…")
            self.repaint()
            compilation = compiler(
                self.dossier,
                f"{execution.description.nom}.tex",
                execution.description.racine,
            )
            self.pdf = compilation.pdf
            if compilation.reussie:
                self.etat.setText(f"✓ Rapport compilé : {compilation.pdf}")
                # Le journal complet de LaTeX est long : il reste dans le fichier .log.
                texte = (
                    f"Rapport compilé avec {Path(compilation.commande[0]).name} : "
                    f"{compilation.pdf}\n"
                    f"Journal complet de LaTeX : {compilation.pdf.with_suffix('.log')}\n\n"
                    + texte
                )
                if ouvrir:
                    ouvrir_fichier(compilation.pdf)
            else:
                self.etat.setText(
                    "✗ La compilation a échoué : voir le journal ci-dessous."
                )
                texte = f"{compilation.journal}\n\n{texte}"
        else:
            self.etat.setText(f"Dossier du rapport prêt : {self.dossier}")
        self.journal.setPlainText(texte)
        self.actualiser()
        return compilation

    def creer_trame(self) -> None:
        execution = self.fenetre.execution
        description = self.fenetre.description
        if description is None or execution is None or execution.resultats is None:
            return
        cible = description.chemin.with_suffix(".tex")
        if cible.exists():
            return
        cible.write_text(trame_par_defaut(execution), encoding="utf-8")
        self.fenetre.recharger_script()
        ouvrir_fichier(cible)


class PanneauEnregistrement(QWidget):
    """Ajoute l'analyse au cahier : contrôles, captures, rapport, motif, auteur."""

    def __init__(self, fenetre: FenetreAnalyse) -> None:
        super().__init__()
        self.fenetre = fenetre
        explication = QLabel(
            "L'analyse est ajoutée aux pièces jointes de la page la plus récente : scripts "
            "et modules perso copiés, entrées, paramètres, exclusions, résultats, captures "
            "et rapport. Rien d'autre n'est modifié dans le cahier."
        )
        explication.setWordWrap(True)
        explication.setObjectName("discret")
        self.cible = QLabel()
        self.controles = QLabel()
        self.controles.setWordWrap(True)
        self.liste_captures = QListWidget()
        self.liste_captures.setMaximumHeight(160)
        self.liste_captures.itemChanged.connect(self._legende_modifiee)
        self.bouton_retirer = QPushButton("Retirer la capture")
        self.bouton_retirer.clicked.connect(self._retirer_capture)
        self.case_rapport = QCheckBox(
            "Joindre le dossier du rapport (trame, valeurs.tex, figures, PDF)"
        )
        self.case_rapport.setChecked(True)
        self.champ_auteur = QLineEdit(preferences.lire("auteur") or "")
        self.champ_auteur.setPlaceholderText("Votre nom")
        self.champ_auteur.textChanged.connect(self.actualiser)
        self.champ_motif = QLineEdit()
        self.champ_motif.setPlaceholderText(
            "Complément facultatif au motif automatique"
        )
        self.motif = QLabel()
        self.motif.setObjectName("discret")
        self.bouton = QPushButton("Enregistrer dans le cahier")
        self.bouton.setObjectName("principal")
        self.bouton.clicked.connect(self.enregistrer)
        self.etat = QLabel()
        self.etat.setWordWrap(True)
        formulaire = QFormLayout()
        formulaire.addRow("Page qui reçoit l'analyse", self.cible)
        formulaire.addRow("Contrôles", self.controles)
        formulaire.addRow("Auteur", self.champ_auteur)
        formulaire.addRow("Motif", self.champ_motif)
        formulaire.addRow("", self.motif)
        disposition = QVBoxLayout(self)
        disposition.addWidget(explication)
        disposition.addLayout(formulaire)
        titre_captures = QLabel(
            "Captures annotées (double-clic pour changer la légende)"
        )
        titre_captures.setObjectName("section")
        disposition.addWidget(titre_captures)
        disposition.addWidget(self.liste_captures)
        disposition.addWidget(self.bouton_retirer, alignment=Qt.AlignmentFlag.AlignLeft)
        disposition.addWidget(self.case_rapport)
        disposition.addWidget(self.bouton, alignment=Qt.AlignmentFlag.AlignLeft)
        disposition.addWidget(self.etat)
        disposition.addStretch()
        self.champ_motif.textChanged.connect(self.actualiser)

    def actualiser(self) -> None:
        fenetre = self.fenetre
        execution = fenetre.execution
        archive = fenetre.archive
        self._remplir_captures()
        if execution is None or not execution.reussie or archive is None:
            self.cible.setText("—")
            self.controles.setText("Exécutez d'abord le script.")
            self.bouton.setEnabled(False)
            return
        if fenetre.analyse_lue is not None:
            self.cible.setText(fenetre.analyse_lue.id_page)
            self.controles.setText(
                "Cette analyse est déjà enregistrée : relancez-la pour en créer une nouvelle."
            )
            self.bouton.setEnabled(False)
            return
        with contextlib.suppress(Exception):
            self.cible.setText(page_cible(archive, execution))
        controles = execution.resultats.controles
        restants = len(controles) - len(fenetre.vue_controles.coches())
        if not controles:
            self.controles.setText("Aucun contrôle demandé par le script.")
        elif restants:
            self.controles.setText(
                f"{restants} contrôle(s) à cocher dans l'onglet Contrôles."
            )
        else:
            self.controles.setText("Tous les contrôles sont cochés.")
        description = execution.description
        complement = self.champ_motif.text().strip()
        self.motif.setText(
            f"Ajout de l'analyse {description.nom} v{description.version}"
            + (f" : {complement}" if complement else "")
        )
        self.bouton.setEnabled(not restants and bool(self.champ_auteur.text().strip()))

    def _remplir_captures(self) -> None:
        self.liste_captures.blockSignals(True)
        self.liste_captures.clear()
        empreinte = self.fenetre.empreinte_courante()
        for capture in self.fenetre.captures:
            perimee = capture.empreinte != empreinte
            item = QListWidgetItem(capture.legende or capture.cle)
            item.setData(Qt.ItemDataRole.UserRole, capture)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsEditable)
            item.setToolTip(str(capture.image))
            if perimee:
                item.setText(
                    f"{capture.legende or capture.cle} (périmée : autres résultats)"
                )
                item.setForeground(Qt.GlobalColor.gray)
            self.liste_captures.addItem(item)
        self.liste_captures.blockSignals(False)
        self.bouton_retirer.setEnabled(bool(self.fenetre.captures))

    def _legende_modifiee(self, item: QListWidgetItem) -> None:
        capture = item.data(Qt.ItemDataRole.UserRole)
        capture.legende = item.text().removesuffix(" (périmée : autres résultats)")

    def _retirer_capture(self) -> None:
        item = self.liste_captures.currentItem()
        if item is not None:
            self.fenetre.captures.remove(item.data(Qt.ItemDataRole.UserRole))
            self.actualiser()

    def enregistrer(self) -> AnalyseArchivee | None:
        fenetre = self.fenetre
        execution, archive = fenetre.execution, fenetre.archive
        if execution is None or archive is None:
            return None
        auteur = self.champ_auteur.text().strip()
        preferences.retenir("auteur", auteur)
        dossier_rapport = None
        if self.case_rapport.isChecked():
            rapport = fenetre.panneau_rapport
            if rapport.dossier is None or not rapport.dossier.is_dir():
                rapport.compiler()
            dossier_rapport = rapport.dossier
        try:
            archivee = enregistrer_analyse(
                archive,
                execution,
                auteur,
                fenetre.vue_controles.coches(),
                self.champ_motif.text(),
                fenetre.captures_valides(),
                dossier_rapport,
            )
        except Exception as erreur:  # noqa: BLE001 - montrée à l'utilisateur
            self.etat.setText(f"Enregistrement impossible : {message_erreur(erreur)}")
            return None
        self.etat.setText(
            f"Analyse enregistrée dans la page {archivee.id_page}, "
            f"pièces jointes « {archivee.destination} »."
        )
        fenetre.apres_enregistrement(archivee)
        return archivee


# --- Fenêtre --------------------------------------------------------------------------------


class FenetreAnalyse(QMainWindow):
    """La fenêtre de MedPhysAnalysis."""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("MedPhysAnalysis")
        self.resize(1500, 920)
        self.archive: Archive | None = None
        self.description: DescriptionScript | None = None
        self.execution: Execution | None = None
        self.analyse_lue: AnalyseArchivee | None = None
        self.captures: list[Capture] = []
        self.assignations: dict[str, Assignation] = {}
        self._jeton = 0
        self._en_cours = False
        self._a_relancer = False
        self._signaux = _Signaux()
        self._signaux.fini.connect(self._sur_fin)
        self._minuteur = QTimer(self)
        self._minuteur.setSingleShot(True)
        self._minuteur.setInterval(_DELAI_RECALCUL_MS)
        self._minuteur.timeout.connect(self.executer)
        # Pour les tests : les questions et messages passent par ces fonctions.
        self.informer: Callable[[str, str], None] = lambda titre, texte: (
            QMessageBox.information(self, titre, texte)
        )

        self.choix = PanneauChoix()
        self.choix.script_choisi.connect(self.charger_script)
        self.choix.pages_choisies.connect(self._sur_pages)
        self.choix.analyse_ouverte.connect(self.relire_analyse)
        self.choix.analyse_rejouee.connect(self.rejouer_analyse)
        self.choix.execution_groupee_demandee.connect(self.executer_groupe)
        self._signaux.groupe_fini.connect(self._sur_fin_groupe)
        self.resultats_groupe: list[ResultatGroupe] = []

        self.panneau_script = PanneauScript()
        self.entrees = PanneauEntrees()
        self.entrees.changement.connect(self._sur_assignations)
        self.parametres = FormulaireParametres()
        self.parametres.lire_tableau = self._lire_entree
        self.parametres.lire_serie = self._lire_entree
        self.parametres.changement.connect(self._demander_calcul)
        self.vue_grandeurs = VueGrandeurs()
        self.vue_tableaux = PanneauListe("Aucun tableau.")
        self.vue_graphes = PanneauListe("Aucun graphe.")
        self.vue_figures = PanneauListe("Aucune figure.")
        self.vue_images = PanneauListe("Aucune image.")
        self.vue_dicom = PanneauListe("Aucune vue DICOM.")
        self.vue_controles = VueControles()
        self.vue_controles.changement.connect(self._sur_controles)
        self.vue_erreur = PanneauErreur()
        self.panneau_rapport = PanneauRapport(self)
        self.panneau_enregistrement = PanneauEnregistrement(self)

        self.onglets = OngletsLateraux()
        self.onglets.definir_infos(self.panneau_script)
        self.onglets.entree_infos.setToolTip("Le script : ce qu'il fait, ses fichiers")
        self.onglets.addTab(self.entrees, "Entrées", "fiche")
        self.onglets.addTab(self.parametres, "Paramètres", "calculs")
        self._onglets_resultats: list[tuple[QWidget, str, str]] = []

        self.titre = QLabel("MedPhysAnalysis")
        self.titre.setObjectName("titre")
        self.etat = QLabel()
        self.etat.setObjectName("discret")
        self.etat.setWordWrap(True)
        self._signaux.avance.connect(self.etat.setText)
        self.bouton_executer = QPushButton("Exécuter")
        self.bouton_executer.setObjectName("principal")
        self.bouton_executer.setShortcut(QKeySequence("F5"))
        self.bouton_executer.setToolTip(
            "Exécute le script (F5) ; relit le cache si rien n'a changé."
        )
        self.bouton_executer.clicked.connect(self.executer)
        self.bouton_forcer = QPushButton("Recalculer")
        self.bouton_forcer.setToolTip("Relance le calcul même si le cache est à jour.")
        self.bouton_forcer.clicked.connect(lambda: self.executer(forcer=True))
        self.case_auto = QCheckBox("Recalcul automatique")
        self.case_auto.setChecked(True)
        self.case_auto.setToolTip(
            "Relance le calcul à chaque changement d'entrée ou de paramètre."
        )
        entete = QHBoxLayout()
        colonne_titre = QVBoxLayout()
        colonne_titre.addWidget(self.titre)
        colonne_titre.addWidget(self.etat)
        entete.addLayout(colonne_titre, stretch=1)
        entete.addWidget(self.case_auto)
        entete.addWidget(self.bouton_forcer)
        entete.addWidget(self.bouton_executer)

        droite = QWidget()
        disposition_droite = QVBoxLayout(droite)
        disposition_droite.addLayout(entete)
        disposition_droite.addWidget(self.onglets, stretch=1)

        separateur = QSplitter()
        separateur.addWidget(self.choix)
        separateur.addWidget(droite)
        separateur.setStretchFactor(1, 1)
        separateur.setSizes([360, 1140])
        self.setCentralWidget(separateur)
        self._creer_menu()
        self._actualiser_etat()

    # --- Menus --------------------------------------------------------------------------

    def _creer_menu(self) -> None:
        fichier = self.menuBar().addMenu("&Fichier")
        ouvrir = QAction("Ouvrir une archive…", self)
        ouvrir.setShortcut(QKeySequence.StandardKey.Open)
        ouvrir.triggered.connect(self.demander_archive)
        fichier.addAction(ouvrir)
        scripts = QAction("Dossier des scripts…", self)
        scripts.triggered.connect(self.demander_dossier_scripts)
        fichier.addAction(scripts)
        latex = QAction("Distribution LaTeX…", self)
        latex.triggered.connect(self.demander_dossier_latex)
        fichier.addAction(latex)
        latex_systeme = QAction("Utiliser le LaTeX du système", self)
        latex_systeme.triggered.connect(lambda: self.definir_dossier_latex(None))
        fichier.addAction(latex_systeme)
        fichier.addSeparator()
        quitter = QAction("Quitter", self)
        quitter.setShortcut(QKeySequence.StandardKey.Quit)
        quitter.triggered.connect(self.close)
        fichier.addAction(quitter)

        affichage = self.menuBar().addMenu("&Affichage")
        groupe = QActionGroup(self)
        for nom, libelle in theme.NOMS_THEMES.items():
            action = QAction(f"Thème {libelle.lower()}", self, checkable=True)
            action.setChecked(nom == theme.NOM)
            action.triggered.connect(lambda _c=False, n=nom: self.choisir_theme(n))
            groupe.addAction(action)
            affichage.addAction(action)

        aide = self.menuBar().addMenu("&Aide")
        guide = QAction("Guide : écrire un script", self)
        guide.triggered.connect(self._ouvrir_guide)
        aide.addAction(guide)

    def choisir_theme(self, nom: str) -> None:
        from PySide6.QtWidgets import QApplication  # noqa: PLC0415

        appliquer_theme(QApplication.instance(), nom)
        preferences.retenir("theme", nom)

    def _ouvrir_guide(self) -> None:
        guide = Path(__file__).resolve().parents[3] / "docs" / "guide-scripts.md"
        if guide.is_file():
            ouvrir_fichier(guide)

    # --- Archive et dossier des scripts -------------------------------------------------

    def demander_archive(self) -> None:
        dossier = QFileDialog.getExistingDirectory(self, "Ouvrir une archive")
        if dossier:
            self.ouvrir_archive(Path(dossier))

    def ouvrir_archive(self, chemin: Path) -> bool:
        try:
            archive = Archive(chemin)
        except (ArchiveIntrouvable, ArchiveInvalide, OSError, ValueError) as erreur:
            QMessageBox.warning(self, "Archive", message_erreur(erreur))
            return False
        self.archive = archive
        preferences.retenir("derniere_archive", str(chemin))
        self.setWindowTitle(f"MedPhysAnalysis — {archive.racine.name}")
        self.choix.definir_archive(archive)
        self._oublier_resultats()
        self._actualiser_etat()
        return True

    def demander_dossier_scripts(self) -> None:
        dossier = QFileDialog.getExistingDirectory(self, "Dossier des scripts")
        if dossier:
            self.definir_dossier_scripts(Path(dossier))

    def demander_dossier_latex(self) -> None:
        dossier = QFileDialog.getExistingDirectory(
            self, "Dossier de la distribution LaTeX (TeX Live, MiKTeX)"
        )
        if not dossier:
            return
        if dossier_bin_latex(Path(dossier)) is None:
            QMessageBox.warning(
                self,
                "Distribution LaTeX",
                f"Aucun lualatex ni pdflatex dans {dossier}, ni dans son dossier bin.",
            )
            return
        self.definir_dossier_latex(Path(dossier))

    def definir_dossier_latex(self, dossier: Path | None) -> None:
        """Choisit la distribution LaTeX des rapports ; None : celle du système."""
        definir_dossier_latex(dossier)
        preferences.retenir("dossier_latex", str(dossier) if dossier else "")
        self.panneau_rapport.actualiser()

    def definir_dossier_scripts(self, dossier: Path) -> None:
        preferences.retenir("dossier_scripts", str(dossier))
        self.choix.definir_dossier_scripts(dossier)

    # --- Script -------------------------------------------------------------------------

    def charger_script(self, chemin: Path | None) -> None:
        self.analyse_lue = None
        if chemin is None:
            self.description = None
            self.panneau_script.definir(None)
            self.choix.definir_description(None)
            self._oublier_resultats()
            return
        try:
            description = lire_script(chemin, self.choix.dossier_scripts)
        except Exception:  # noqa: BLE001 - un script cassé est expliqué, pas fatal
            self.description = None
            self.panneau_script.definir(None, traceback.format_exc(limit=-3))
            self.choix.definir_description(None)
            self._oublier_resultats()
            self.onglets.afficher_infos()
            return
        nouveau = (
            self.description is None or self.description.chemin != description.chemin
        )
        anciennes_valeurs = {} if nouveau else self.parametres.valeurs()
        self.description = description
        self.panneau_script.definir(description)
        self.parametres.definir(description)
        if anciennes_valeurs:
            self.parametres.definir_valeurs(
                {
                    k: v
                    for k, v in anciennes_valeurs.items()
                    if k in self.parametres.champs
                }
            )
        self.choix.definir_description(description)
        self.assignations = {}
        self._oublier_resultats()
        self._sur_pages()

    def recharger_script(self) -> None:
        if self.description is not None:
            self.charger_script(self.description.chemin)

    # --- Pages et entrées ---------------------------------------------------------------

    def pages(self) -> list[Page]:
        return self.choix.pages_choisies_contenu()

    def _sur_pages(self) -> None:
        if self.description is None:
            self._actualiser_etat()
            return
        self.assignations = correspondance_automatique(self.description, self.pages())
        self._actualiser_entrees()
        self._demander_calcul()

    def _sur_assignations(self) -> None:
        self.assignations = dict(self.entrees.assignations)
        self._actualiser_entrees()
        self._demander_calcul()

    def _actualiser_entrees(self) -> None:
        if self.description is None:
            return
        etats = bilan(self.description, self.pages(), self.assignations)
        self.entrees.definir(self.description, self.pages(), self.assignations, etats)
        self.onglets.noter_alerte(self.entrees, not pret(etats))
        self._actualiser_etat()

    def _lire_entree(self, argument: str) -> Any:  # noqa: ANN401
        if self.archive is None or self.description is None:
            return None
        try:
            return lire_entree(
                self.archive,
                self.description,
                self.pages(),
                self.assignations.get(argument, Assignation()),
                argument,
            )
        except Exception:  # noqa: BLE001 - l'entrée absente est signalée par le panneau
            return None

    def entrees_pretes(self) -> bool:
        return (
            self.archive is not None
            and self.description is not None
            and bool(self.pages())
            and pret(bilan(self.description, self.pages(), self.assignations))
        )

    # --- Exécution ----------------------------------------------------------------------

    def _demander_calcul(self) -> None:
        self.analyse_lue = None
        if self.case_auto.isChecked() and self.entrees_pretes():
            self._minuteur.start()
        self._actualiser_etat()

    def executer(self, forcer: bool = False) -> None:
        """Lance le calcul dans un fil séparé ; une demande pendant un calcul est différée."""
        self._minuteur.stop()
        if not self.entrees_pretes():
            self._actualiser_etat()
            return
        if self._en_cours:
            self._a_relancer = True
            return
        self._en_cours = True
        self._jeton += 1
        jeton = self._jeton
        archive, description = self.archive, self.description
        pages, assignations = self.pages(), dict(self.assignations)
        parametres = self.parametres.valeurs()
        self.etat.setText("Calcul en cours…")

        def travailler() -> None:
            try:
                resultat: object = executer_description(
                    archive, description, pages, assignations, parametres, forcer=forcer
                )
            except Exception as erreur:  # noqa: BLE001 - renvoyée à l'interface
                resultat = erreur
            self._signaux.fini.emit(jeton, resultat)

        threading.Thread(target=travailler, daemon=True).start()

    def executer_groupe(self, proposes: Sequence[ScriptPropose]) -> None:
        """Exécute les scripts cochés l'un après l'autre, dans un fil séparé."""
        if not proposes or self.archive is None:
            return
        if self._en_cours:
            self.informer(
                "Exécution groupée", "Un calcul est en cours : relancez à sa fin."
            )
            return
        self._minuteur.stop()
        self._en_cours = True
        self.choix.bouton_executer_proposes.setEnabled(False)
        archive, pages = self.archive, self.choix.pages_choisies_contenu()
        proposes = list(proposes)

        def avancement(rang: int, total: int, propose: ScriptPropose) -> None:
            self._signaux.avance.emit(
                f"Exécution groupée {rang + 1}/{total} : {propose.titre}…"
            )

        def travailler() -> None:
            try:
                resultat: object = executer_groupe(
                    archive, proposes, pages, avancement=avancement
                )
            except Exception as erreur:  # noqa: BLE001 - renvoyée à l'interface
                resultat = erreur
            self._signaux.groupe_fini.emit(resultat)

        threading.Thread(target=travailler, daemon=True).start()

    def _sur_fin_groupe(self, resultat: object) -> None:
        self._en_cours = False
        self.choix._actualiser_boutons_proposes()
        if isinstance(resultat, Exception):
            self.etat.setText(f"Exécution groupée interrompue : {resultat}")
            return
        self.resultats_groupe = list(resultat)
        self.choix.afficher_resultats_groupe(self.resultats_groupe)
        reussis = sum(r.reussi for r in self.resultats_groupe)
        echecs = len(self.resultats_groupe) - reussis
        texte = f"Exécution groupée : {reussis} script(s) réussi(s)"
        if echecs:
            texte += f", {echecs} en erreur"
        self.etat.setText(
            texte + ". Double-cliquez sur un script proposé pour voir ses résultats ;"
            " l'enregistrement se fait script par script."
        )
        if self._a_relancer:
            self._a_relancer = False
            self.executer()

    def attendre_calcul(self, delai_ms: int = 60000) -> None:
        """Pour les tests et les scripts : attend la fin du calcul en cours."""
        from PySide6.QtCore import QCoreApplication, QElapsedTimer  # noqa: PLC0415

        chrono = QElapsedTimer()
        chrono.start()
        while (
            self._en_cours or self._minuteur.isActive()
        ) and chrono.elapsed() < delai_ms:
            QCoreApplication.processEvents()
            threading.Event().wait(0.01)

    def _sur_fin(self, jeton: int, resultat: object) -> None:
        self._en_cours = False
        if self._a_relancer:
            self._a_relancer = False
            self.executer()
            return
        if jeton != self._jeton:
            return
        if isinstance(resultat, EntreesIncompletes):
            self.etat.setText(str(resultat))
            return
        if isinstance(resultat, Exception):
            self.vue_erreur.texte.setPlainText(
                "".join(traceback.format_exception(resultat))
            )
            self.execution = None
            self._montrer_erreur()
            return
        self.afficher_execution(resultat)

    def afficher_execution(self, execution: Execution) -> None:
        self.execution = execution
        self.panneau_rapport.oublier()
        if execution.erreur is not None:
            self.vue_erreur.texte.setPlainText(execution.erreur)
            self._montrer_erreur()
            return
        self._montrer_resultats(execution.resultats)
        self._actualiser_etat()

    def _montrer_erreur(self) -> None:
        self._remplacer_onglets_resultats([(self.vue_erreur, "Erreur", "inconnu")])
        self.onglets.setCurrentWidget(self.vue_erreur)
        self._actualiser_etat()

    def _montrer_resultats(self, resultats: ResultatsNormalises) -> None:
        self.vue_grandeurs.definir(resultats.grandeurs)
        self.vue_tableaux.definir(
            [(cle, lambda t=t: VueTableau(t)) for cle, t in resultats.tableaux.items()]
        )
        self.vue_graphes.definir(
            [
                (g.titre or cle, lambda c=cle, g=g: self._brancher(VueGraphe(c, g)))
                for cle, g in resultats.graphes.items()
            ]
        )
        self.vue_figures.definir(
            [
                (cle, lambda c=cle, f=f: self._brancher(VueFigure(c, f)))
                for cle, f in resultats.figures.items()
            ]
        )
        self.vue_images.definir(
            [
                (i.titre or cle, lambda c=cle, i=i: self._brancher(VueImage(c, i)))
                for cle, i in resultats.images.items()
            ]
        )
        self.vue_dicom.definir(
            [
                (
                    v.titre or cle,
                    lambda c=cle, v=v: self._brancher(VueDicom(c, v, self._serie(v))),
                )
                for cle, v in resultats.dicom.items()
            ]
        )
        self.vue_controles.definir(resultats.controles, resultats.avertissements)
        onglets: list[tuple[QWidget, str, str]] = []
        if resultats.grandeurs:
            onglets.append((self.vue_grandeurs, "Grandeurs", "scalaires"))
        if resultats.tableaux:
            onglets.append((self.vue_tableaux, "Tableaux", "tableau"))
        if resultats.graphes:
            onglets.append((self.vue_graphes, "Graphes", "graphes"))
        if resultats.figures:
            onglets.append((self.vue_figures, "Figures", "ajustements"))
        if resultats.images:
            onglets.append((self.vue_images, "Images", "fichiers"))
        if resultats.dicom:
            onglets.append((self.vue_dicom, "DICOM", "dicom"))
        if resultats.controles or resultats.avertissements:
            onglets.append((self.vue_controles, "Contrôles", "infos"))
        onglets.append((self.panneau_rapport, "Rapport", "notes"))
        onglets.append((self.panneau_enregistrement, "Enregistrer", "nouvelle"))
        self._remplacer_onglets_resultats(onglets)
        self.onglets.noter_alerte(self.vue_controles, bool(resultats.avertissements))
        self.panneau_rapport.actualiser()
        self.panneau_enregistrement.actualiser()

    def _serie(self, vue: object) -> Any:  # noqa: ANN401
        if getattr(vue, "serie", None) is not None:
            return vue.serie
        if self.archive is None:
            return None
        try:
            return serie_du_cahier(self.archive, vue.page, vue.nom)
        except Exception:  # noqa: BLE001
            return None

    def _remplacer_onglets_resultats(
        self, onglets: list[tuple[QWidget, str, str]]
    ) -> None:
        courant = (
            self.onglets.currentWidget() if not self.onglets.infos_affichees() else None
        )
        titre_courant = None
        for page, titre, _logo in self._onglets_resultats:
            if page is courant:
                titre_courant = titre
        while self.onglets.count() > 2:
            self.onglets.removeTab(self.onglets.count() - 1)
        self._onglets_resultats = onglets
        for page, titre, logo in onglets:
            self.onglets.addTab(page, titre, logo)
        cible = next((p for p, t, _ in onglets if t == titre_courant), None)
        if cible is not None:
            self.onglets.setCurrentWidget(cible)
        elif courant is not None and self.onglets.indexOf(courant) >= 0:
            self.onglets.setCurrentWidget(courant)

    def _oublier_resultats(self) -> None:
        self.execution = None
        self.captures = []
        self.panneau_rapport.oublier()
        self._remplacer_onglets_resultats([])
        self._actualiser_etat()

    def _brancher(self, vue: QWidget) -> QWidget:
        vue.capture_demandee.connect(self.annoter_capture)
        if isinstance(vue, VueGraphe):
            vue.point_clique.connect(self.basculer_exclusion)
        return vue

    # --- Exclusion d'un point au clic -----------------------------------------------------

    def demander_motif(self, question: str) -> str | None:
        """Le motif d'une exclusion, ou None si l'utilisateur renonce."""
        motif, ok = QInputDialog.getText(self, "Exclure un point", question)
        return motif.strip() if ok else None

    def confirmer(self, question: str) -> bool:
        reponse = QMessageBox.question(self, "Réintégrer un point", question)
        return reponse == QMessageBox.StandardButton.Yes

    def basculer_exclusion(self, argument: str, ligne: int) -> bool:
        """Exclut la ligne `ligne` (avec un motif) ou la réintègre, puis recalcule.

        Seul le paramètre d'exclusion de l'analyse change : le cahier n'est jamais modifié.
        Renvoie True si l'exclusion a changé.
        """
        champ = self.parametres.champs.get(argument)
        if not isinstance(champ, ChampExclusion):
            self.statusBar().showMessage(
                f"Le graphe désigne « {argument} », qui n'est pas un paramètre "
                "d'exclusion de ce script.",
                8000,
            )
            return False
        tableau = tableau_a_exclure(
            self._lire_entree(champ.declare.parametre.sur or "")
        )
        taille = max(
            len(tableau) if tableau is not None else 0,
            champ.valeur.taille,
            ligne + 1,
        )
        description = f"ligne {ligne + 1}"
        if tableau is not None and ligne < len(tableau):
            valeurs = ", ".join(
                f"{colonne} = {valeur}"
                for colonne, valeur in tableau.iloc[ligne].items()
                if not str(colonne).startswith("u_")
            )
            description += f" ({valeurs})"
        motifs = dict(champ.valeur.motifs)
        if ligne in motifs:
            if not self.confirmer(
                f"Réintégrer la {description} ?\n\nElle avait été exclue pour : "
                f"{motifs[ligne]}"
            ):
                return False
            del motifs[ligne]
        else:
            motif = self.demander_motif(
                f"Motif de l'exclusion de la {description} :\n"
                "(obligatoire ; enregistré avec l'analyse et imprimé dans le rapport)"
            )
            if not motif:
                if motif is not None:
                    self.statusBar().showMessage(
                        "Exclusion annulée : motif vide.", 6000
                    )
                return False
            motifs[ligne] = motif
        champ.definir(Exclusion(motifs, taille))
        champ.changement.emit()
        self.executer()  # tout de suite, même sans recalcul automatique
        return True

    def _sur_controles(self) -> None:
        self.onglets.noter_alerte(
            self.vue_controles,
            not self.vue_controles.tous_coches()
            or bool(self.vue_controles.avertissements.text()),
        )
        self.panneau_enregistrement.actualiser()

    def _actualiser_etat(self) -> None:
        description = self.description
        self.titre.setText(description.titre if description else "MedPhysAnalysis")
        pret_ = self.entrees_pretes()
        self.bouton_executer.setEnabled(pret_ and not self._en_cours)
        self.bouton_forcer.setEnabled(pret_ and not self._en_cours)
        if self.archive is None:
            texte = "Ouvrez une archive du cahier : Fichier > Ouvrir une archive…"
        elif description is None:
            texte = "Choisissez un script à gauche."
        elif not self.pages():
            texte = "Choisissez une ou plusieurs pages du cahier à gauche."
        elif not pret_:
            texte = "Des entrées manquent : voir l'onglet Entrées."
        elif self._en_cours:
            texte = "Calcul en cours…"
        elif self.analyse_lue is not None:
            texte = f"Analyse enregistrée le {self.analyse_lue.date:%d/%m/%Y à %H:%M}, relue sans recalcul."
        elif self.execution is None:
            texte = "Prêt : Exécuter (F5)."
        elif self.execution.erreur is not None:
            texte = "Le script s'est arrêté sur une erreur : voir l'onglet Erreur."
        elif self.execution.depuis_cache:
            texte = "Résultats relus du cache, sans recalcul : rien n'a changé."
        else:
            duree = self.execution.analyse.get("duree_s", 0)
            texte = f"Résultats calculés en {duree:.2f} s."
        if description and self.pages():
            noms = ", ".join(p.date_mesure.strftime("%d/%m/%Y") for p in self.pages())
            texte = f"{len(self.pages())} page(s) : {noms}. {texte}"
        resultats = self.execution.resultats if self.execution is not None else None
        if resultats is not None and resultats.avertissements and not self._en_cours:
            texte += "\n⚠ " + "\n⚠ ".join(resultats.avertissements)
        self.etat.setText(texte)

    # --- Captures -----------------------------------------------------------------------

    def empreinte_courante(self) -> str:
        if self.execution is None:
            return ""
        return str(self.execution.analyse.get("empreinte_execution", ""))

    def captures_valides(self) -> list[Capture]:
        empreinte = self.empreinte_courante()
        return [c for c in self.captures if c.empreinte == empreinte]

    def annoter_capture(
        self, cle: str, chemin: str, annoter: bool = True
    ) -> Capture | None:
        """Ouvre l'annotation d'une capture, comme pour une photo du cahier."""
        image = Path(chemin)
        annotations: tuple = ()
        legende = cle
        if annoter:
            dialogue = DialogueAnnotation(
                image,
                PhotoAnnotee(chemin=f"pieces_jointes/{image.name}", legende=cle),
                "intact",
                True,
                self,
            )
            if not dialogue.exec():
                return None
            photo = dialogue.photo()
            annotations, legende = photo.annotations, photo.legende or cle
        annotee = image.with_name(f"{image.stem}_annotee.png")
        rendre_photo(charger_image(image), annotations).save(str(annotee))
        capture = Capture(
            cle,
            annotee,
            [a.model_dump(mode="json") for a in annotations],
            legende,
            self.empreinte_courante(),
        )
        self.captures.append(capture)
        self.panneau_enregistrement.actualiser()
        return capture

    # --- Analyses enregistrées ------------------------------------------------------------

    def apres_enregistrement(self, archivee: AnalyseArchivee) -> None:
        self.choix.relire_page(archivee.id_page)
        self.choix.actualiser_analyses()
        self.analyse_lue = archivee
        self.panneau_enregistrement.actualiser()
        self._actualiser_etat()

    def relire_analyse(self, analyse: AnalyseArchivee) -> None:
        """Affiche une analyse enregistrée sans recalcul, et reprend ses réglages."""
        contenu = analyse.analyse
        script = None
        if self.choix.dossier_scripts is not None:
            candidat = self.choix.dossier_scripts / contenu["script"]["fichier"]
            if candidat.is_file():
                script = candidat
        if script is not None:
            self.choix.liste_scripts.blockSignals(True)
            self.choix.choisir_script(script)
            self.choix.liste_scripts.blockSignals(False)
            self.charger_script(script)
        ids = [p["id"] for p in contenu["pages"]]
        self.case_auto.blockSignals(True)
        auto = self.case_auto.isChecked()
        self.case_auto.setChecked(False)
        self.choix.choisir_pages(ids)
        if self.description is not None:
            self.assignations = {
                a: Assignation.depuis_json(v)
                for a, v in contenu["assignations"].items()
            }
            self._actualiser_entrees()
            self.parametres.definir_valeurs(
                {
                    p.argument: parametre_depuis_json(
                        p, contenu["parametres"][p.argument]
                    )
                    for p in self.description.parametres
                    if p.argument in contenu["parametres"]
                }
            )
        self.case_auto.setChecked(auto)
        self.case_auto.blockSignals(False)
        self._minuteur.stop()
        resultats = lire_resultats(analyse.dossier)
        if self.description is not None:
            self.execution = Execution(
                self.description,
                tuple(ids),
                self.assignations,
                self.parametres.valeurs(),
                resultats,
                None,
                analyse.dossier,
                dict(contenu),
                True,
            )
        self.captures = []
        self._montrer_resultats(resultats)
        self.analyse_lue = analyse
        self.panneau_rapport.oublier()
        pdf = next(iter((analyse.dossier / "rapport").glob("*.pdf")), None)
        if pdf is not None:
            self.panneau_rapport.pdf = pdf
            self.panneau_rapport.dossier = pdf.parent
            self.panneau_rapport.etat.setText(f"Rapport enregistré : {pdf}")
        self.panneau_rapport.actualiser()
        # Un rapport enregistré ne se régénère pas : une nouvelle exécution crée une nouvelle analyse.
        self.panneau_rapport.bouton_compiler.setEnabled(False)
        self.panneau_rapport.bouton_preparer.setEnabled(False)
        self.panneau_enregistrement.actualiser()
        self._actualiser_etat()

    def rejouer_analyse(self, analyse: AnalyseArchivee) -> None:
        if self.archive is None:
            return
        self.etat.setText("Rejeu en cours…")
        self.repaint()
        try:
            resultat = rejouer(self.archive, analyse)
        except Exception as erreur:  # noqa: BLE001 - montrée à l'utilisateur
            self.informer("Rejeu", f"Rejeu impossible : {message_erreur(erreur)}")
            return
        if resultat.execution.erreur is not None:
            texte = (
                "Le rejeu s'est arrêté sur une erreur :\n\n"
                + resultat.execution.erreur[-1500:]
            )
        elif resultat.identique:
            texte = "Rejeu identique : mêmes résultats, mêmes données d'entrée."
        else:
            lignes = []
            if resultat.pages_modifiees:
                lignes.append(
                    "Données d'entrée corrigées depuis l'enregistrement : "
                    + ", ".join(resultat.pages_modifiees)
                )
            for cle, (avant, apres) in resultat.ecarts.items():
                lignes.append(f"{cle} : {avant:g} enregistré, {apres:g} au rejeu")
            texte = "Le rejeu diffère :\n\n" + "\n".join(lignes)
        self._actualiser_etat()
        self.informer("Rejeu", texte)

    # --- Fermeture ----------------------------------------------------------------------

    def auteur(self) -> str:
        return self.panneau_enregistrement.champ_auteur.text().strip()

    def closeEvent(self, evenement: QCloseEvent) -> None:  # noqa: N802
        self._minuteur.stop()
        super().closeEvent(evenement)


def demarrer(arguments: Sequence[str]) -> FenetreAnalyse:
    """Crée la fenêtre, avec l'archive et le dossier des scripts donnés ou retenus."""
    fenetre = FenetreAnalyse()
    latex = preferences.lire("dossier_latex")
    if latex and Path(latex).is_dir():
        definir_dossier_latex(Path(latex))
        fenetre.panneau_rapport.actualiser()
    archive = Path(arguments[0]).expanduser() if arguments else None
    scripts = Path(arguments[1]).expanduser() if len(arguments) > 1 else None
    if scripts is None:
        retenu = preferences.lire("dossier_scripts")
        scripts = Path(retenu) if retenu and Path(retenu).is_dir() else None
    scripts = scripts or preferences.dossier_scripts_par_defaut()
    if scripts is not None:
        fenetre.definir_dossier_scripts(scripts)
    if archive is None:
        retenue = preferences.lire("derniere_archive")
        archive = Path(retenue) if retenue and Path(retenue).is_dir() else None
    if archive is not None:
        fenetre.ouvrir_archive(archive)
    return fenetre
