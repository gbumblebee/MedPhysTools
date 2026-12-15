"""Onglet DICOM : importer des séries, telles quelles ou pseudonymisées, et les regarder.

Par défaut, les fichiers sont conservés tels quels : un CQ garde le nom de son fantôme. Si
leurs balises ressemblent à celles d'un patient, l'import demande s'il faut pseudonymiser.

Les ROI, profils et annotations tracés dans le visualiseur, ici ou dans sa grande fenêtre,
sont gardés dans l'onglet (`OngletDicom.mesures`), par repère : ils se retrouvent à la
réouverture de la page.

Les modules de lecture DICOM ne se chargent qu'à l'ouverture de cet onglet : ils sont lourds et
la plupart des pages n'en ont pas besoin. Lire ou importer se fait dans des fils de travail,
pour que l'interface reste utilisable pendant une grosse série.
"""

import contextlib
import json
import math
import shutil
import tempfile
import threading
import weakref
from collections.abc import Callable, Sequence
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

from PySide6.QtCore import QObject, QPoint, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QDragEnterEvent,
    QDragMoveEvent,
    QDropEvent,
    QHideEvent,
    QShowEvent,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QListWidget,
    QMenu,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from medphystools.archive import Archive
from medphystools.edition import Grandeur, nom_libre, suggerer_nom
from medphystools.fichiers import ETATS_ALERTE
from medphystools.interface import theme
from medphystools.interface.messages import message_erreur
from medphystools.interface.onglet_fichiers import LienFichier
from medphystools.interface.onglets import EditeurOnglet, declarer_onglet
from medphystools.interface.photos import message_etat
from medphystools.interface.pieces import ajouter_chemin_fichier, chemins_deposes
from medphystools.interface.ramasse_miettes import assurer_ramasse_miettes_principal
from medphystools.interface.texte_en_grand import afficher_en_grand_colonne
from medphystools.page import (
    Copie,
    DicomAttendu,
    Fichier,
    MesuresDicom,
    Onglet,
    OngletDicom,
    Page,
    ReferenceDicom,
)

if TYPE_CHECKING:
    import pandas as pd
    from pydicom.dataset import Dataset

    from medphystools.dicom import ExamenFichiers
    from medphystools.interface.mesures_visualiseur import Enregistreur
    from medphystools.outils_image import (
        ROI,
        AnnotationImage,
        Profil,
        StatistiquesROI,
    )

_COLONNES = (
    "Identifiant",
    "Modalité",
    "Fichiers",
    "Traitement",
    "État",
    "Identifiant PACS",
    "Commentaire",
)
_NOM, _MODALITE, _FICHIERS, _TRAITEMENT, _ETAT, _PACS, _COMMENTAIRE = range(7)
_REFERENCE = "reference"
_AUTOMATIQUE = "automatique"
_AUCUNE = "aucune"
AUCUN_DICOM = "Aucun DICOM associé"
_STATISTIQUES_ROI = ("moyenne", "ecart_type", "minimum", "maximum")
# Ce que le registre d'unités ne connaît pas : un comptage, un SUV, une valeur sans unité.
_UNITES_REMPLACEES = {"coups": "1", "": "1", "SUV (g/mL)": "g/mL"}


def _unites_de_page(unites: dict[str, str]) -> tuple[dict[str, str], str]:
    """Des unités acceptées par une page, et la note qui garde celles d'origine."""
    from medphystools.unites import verifier_unite  # noqa: PLC0415

    resultat = {}
    remplacees = []
    for cle, unite in unites.items():
        if verifier_unite(unite).valide:
            resultat[cle] = unite
            continue
        resultat[cle] = _UNITES_REMPLACEES.get(unite, "1")
        remplacees.append(f"{unite or 'sans unité'} écrit {resultat[cle]}")
    note = f" ({', '.join(dict.fromkeys(remplacees))})" if remplacees else ""
    return resultat, note


def _texte_valeur(valeur: float | None) -> str:
    if valeur is None or math.isnan(valeur):
        return ""
    return f"{valeur:.10g}"


def _lignes_de_texte(tableau: "pd.DataFrame") -> list[list[str]]:
    return [
        [_texte_valeur(float(v)) for v in ligne]
        for ligne in tableau.itertuples(index=False)
    ]


_MESSAGE_CHOISIR = "Choisissez une série pour l'afficher."
# Revenir vite sur l'onglet évite une relecture. Passé ce délai, la mémoire revient au système.
DELAI_LIBERATION_MS = 30_000
_ERREURS_LECTURE = (
    ValueError,
    OSError,
    KeyError,
    IndexError,
    AttributeError,
    TypeError,
)


class HoteMesures(Protocol):
    """Qui garde les mesures du visualiseur : l'onglet DICOM, ou une page en lecture."""

    def mesures_de(self, fichier: Fichier) -> MesuresDicom | None: ...

    def garder_mesures(
        self,
        fichier: Fichier,
        rois: Sequence["ROI"],
        profils: Sequence["Profil"],
        annotations: Sequence["AnnotationImage"],
    ) -> None: ...


def cle_mesures(fichier: Fichier) -> str | None:
    """Sous quelle clé une série range ses mesures : son repère, ou à défaut son objet.

    L'objet du magasin ne change pas quand la série est renommée.
    """
    if fichier.dicom is None:
        return None
    if fichier.dicom.frame_of_reference_uid:
        return fichier.dicom.frame_of_reference_uid
    if isinstance(fichier.stockage, Copie):
        return f"objet:{fichier.stockage.empreinte}"
    return None


class MesuresEnLecture:
    """Les mesures gardées dans une page, montrées sans pouvoir être changées."""

    def __init__(self, page: Page) -> None:
        self.page = page

    def mesures_de(self, fichier: Fichier) -> MesuresDicom | None:
        cadre = fichier.dicom.frame_of_reference_uid if fichier.dicom else None
        for onglet in self.page.onglets:
            for mesures in getattr(onglet, "mesures", ()):
                if (cadre and mesures.cadre_reference == cadre) or (
                    not cadre and mesures.serie == fichier.nom
                ):
                    return mesures
        return None

    def garder_mesures(self, *_arguments: object) -> None:
        return


class _Signaux(QObject):
    """Résultats renvoyés par les fils de travail vers l'interface."""

    charge = Signal(int, object)
    charge_echec = Signal(int, str)
    examen_fini = Signal(int, object)
    import_fini = Signal(int, object)
    import_echec = Signal(int, str)
    avancement = Signal(int, int, int)
    empreinte = Signal(str, str)
    lecture_finie = Signal()


def _emettre(signal: Signal, *valeurs: object) -> None:
    # La fenêtre a pu se fermer pendant le travail : le résultat n'intéresse plus personne.
    with contextlib.suppress(RuntimeError):
        signal.emit(*valeurs)


def _lancer(fonction: Callable[..., None], *arguments: object) -> None:
    threading.Thread(target=fonction, args=arguments, daemon=True).start()


# Le dernier panneau qui a chargé une série : un seul volume reste en mémoire dans le logiciel.
_panneau_actif: "weakref.ref[PanneauSerie] | None" = None


class PanneauSerie(QWidget):
    """Le visualiseur, et le chargement d'une série sans figer l'interface.

    Pour ménager la mémoire, seule la série affichée est lue, et :
    - changer de série libère l'ancienne avant de lire la nouvelle, et arrête sa lecture ;
    - une série n'est lue que si le panneau est visible ;
    - ouvrir une série ailleurs libère celle-ci, qui sera relue au retour ;
    - un panneau caché libère sa série après un court délai.
    """

    def __init__(
        self, parent: QWidget | None = None, hote: HoteMesures | None = None
    ) -> None:
        super().__init__(parent)
        from medphystools.interface.visualiseur import VisualiseurVolume  # noqa: PLC0415

        assurer_ramasse_miettes_principal()
        self.hote = hote
        self._generation = 0
        self.en_cours = False
        self._demande: tuple[Archive, Fichier, tuple[Fichier, ...], object] | None = (
            None
        )
        self._fil_occupe = False
        self._a_relancer = False
        self._signaux = _Signaux(self)
        self._signaux.charge.connect(self._charge)
        self._signaux.charge_echec.connect(self._charge_echec)
        self._signaux.lecture_finie.connect(self._lecture_finie)
        self._minuteur = QTimer(self)
        self._minuteur.setSingleShot(True)
        self._minuteur.timeout.connect(self.liberer)
        self.etat = QLabel(_MESSAGE_CHOISIR)
        self.etat.setObjectName("discret")
        self.etat.setWordWrap(True)
        self.etat.setTextFormat(Qt.TextFormat.PlainText)
        self.visualiseur = VisualiseurVolume()
        self.visualiseur.entetes_images = self._entetes_images
        self.visualiseur.mesures_changees.connect(self._mesures_changees)
        disposition = QVBoxLayout(self)
        disposition.setContentsMargins(0, 0, 0, 0)
        disposition.addWidget(self.etat)
        disposition.addWidget(self.visualiseur, stretch=1)

    def montrer(
        self,
        archive: Archive,
        fichier: Fichier | None,
        voisins: Sequence[Fichier],
        superposee: Fichier | str = "automatique",
    ) -> None:
        """Choisit la série à afficher, et celle à superposer. L'ancienne quitte la mémoire
        avant la lecture."""
        self._demande = None
        self.liberer()
        if fichier is None:
            self.etat.setText(_MESSAGE_CHOISIR)
            return
        if fichier.dicom is None:
            self.etat.setText(
                "Cette série est seulement référencée : ses fichiers restent sur le PACS, et "
                "l'archive n'en a aucune image à afficher."
            )
            return
        self._demande = (archive, fichier, tuple(voisins), superposee)
        self.recharger()

    def recharger(self) -> None:
        """Relit la série choisie si elle n'est plus en mémoire et que le panneau est visible."""
        if (
            self._demande is None
            or self.en_cours
            or self.visualiseur.volume is not None
            or not self.isVisible()
        ):
            return
        self._prendre_la_place()
        self.en_cours = True
        self.etat.setText(f"Lecture de « {self._demande[1].nom} »…")
        self.etat.setVisible(True)
        if self._fil_occupe:
            # La lecture précédente s'arrête au prochain fichier : deux lectures à la fois
            # additionneraient leur mémoire.
            self._a_relancer = True
            return
        self._demarrer_la_lecture()

    def _demarrer_la_lecture(self) -> None:
        self._fil_occupe = True
        self._a_relancer = False
        _lancer(self._lire, self._generation, *self._demande)

    def _prendre_la_place(self) -> None:
        """Un seul volume en mémoire : celui d'un autre panneau s'en va."""
        global _panneau_actif  # noqa: PLW0603
        autre = _panneau_actif() if _panneau_actif is not None else None
        if autre is not None and autre is not self:
            with contextlib.suppress(RuntimeError):
                autre.liberer()
        _panneau_actif = weakref.ref(self)

    def liberer(self) -> None:
        """Retire la série de la mémoire. Elle reste choisie, et sera relue au besoin."""
        self._generation += 1
        self._minuteur.stop()
        self.en_cours = False
        self._a_relancer = False
        self.visualiseur.vider()
        if self._demande is not None:
            self.etat.setText(f"« {self._demande[1].nom} » sera relue à son affichage.")
        self.etat.setVisible(True)

    def oublier(self) -> None:
        """Libère la mémoire pour de bon : ce panneau ne relira plus rien."""
        self._demande = None
        self.liberer()

    def showEvent(self, evenement: QShowEvent) -> None:  # noqa: N802
        super().showEvent(evenement)
        self._minuteur.stop()
        self.recharger()

    def hideEvent(self, evenement: QHideEvent) -> None:  # noqa: N802
        super().hideEvent(evenement)
        if self.en_cours:
            self.liberer()
        elif self.visualiseur.volume is not None:
            self._minuteur.start(DELAI_LIBERATION_MS)

    def _lire(
        self,
        generation: int,
        archive: Archive,
        fichier: Fichier,
        voisins: tuple[Fichier, ...],
        superposee: Fichier | str,
    ) -> None:
        from medphystools.dicom import LectureAnnulee  # noqa: PLC0415
        from medphystools.volumes import assembler_contenu  # noqa: PLC0415

        def annule() -> bool:
            return generation != self._generation

        try:
            contenu = assembler_contenu(
                fichier, voisins, archive.emplacement_fichier, annule, superposee
            )
        except LectureAnnulee:
            pass
        except MemoryError:
            _emettre(
                self._signaux.charge_echec,
                generation,
                "Pas assez de mémoire pour afficher cette série.",
            )
        except _ERREURS_LECTURE as erreur:
            _emettre(self._signaux.charge_echec, generation, message_erreur(erreur))
        else:
            _emettre(self._signaux.charge, generation, contenu)
        finally:
            _emettre(self._signaux.lecture_finie)

    def _lecture_finie(self) -> None:
        self._fil_occupe = False
        if self._a_relancer and self._demande is not None:
            self._demarrer_la_lecture()

    def _charge(self, generation: int, contenu: object) -> None:
        if generation != self._generation:
            return
        self.en_cours = False
        self.etat.setVisible(False)
        self.visualiseur.afficher(
            contenu.volume,
            contenu.structures,
            contenu.dose,
            contenu.balises,
            contenu.remarques,
            forcer=self.visualiseur.case_forcer.isChecked(),
            nom_superposition=contenu.nom_superposition,
        )
        self._reprendre_mesures_gardees()
        if not self.isVisible():
            self._minuteur.start(DELAI_LIBERATION_MS)

    # --- Mesures gardées ----------------------------------------------------------------

    def _reprendre_mesures_gardees(self) -> None:
        """La série lue montre les mesures que son hôte garde pour son repère."""
        if self.hote is None or self._demande is None:
            return
        from medphystools.outils_image import lire_mesures_dicom  # noqa: PLC0415

        gardees = self.hote.mesures_de(self._demande[1])
        self.visualiseur.definir_mesures(
            *(lire_mesures_dicom(gardees) if gardees is not None else ([], [], []))
        )

    def _mesures_changees(self) -> None:
        visualiseur = self.visualiseur
        if self.hote is None or self._demande is None or visualiseur.volume is None:
            return
        self.hote.garder_mesures(
            self._demande[1],
            visualiseur.rois,
            visualiseur.profils,
            visualiseur.annotations,
        )

    def _entetes_images(self) -> list["Dataset"]:
        """Les en-têtes des images de la série affichée, pour un RTSTRUCT."""
        from medphystools.dicom import lire_entetes_des_images  # noqa: PLC0415

        if self._demande is None:
            return []
        archive, fichier = self._demande[:2]
        chemin = archive.emplacement_fichier(fichier)
        return lire_entetes_des_images(chemin) if chemin is not None else []

    def _charge_echec(self, generation: int, message: str) -> None:
        if generation != self._generation:
            return
        self.en_cours = False
        self.etat.setText(message)
        self.etat.setVisible(True)


class EditeurDicom(EditeurOnglet):
    """Liste les séries DICOM d'un onglet, en importe, et montre celle qui est choisie."""

    def __init__(
        self, onglet: Onglet, page: Page | None = None, parent: QWidget | None = None
    ) -> None:
        super().__init__(onglet, page, parent)
        from medphystools.dicom import LIMITE_TEXTE_INCRUSTE  # noqa: PLC0415

        assurer_ramasse_miettes_principal()
        self.archive: Archive | None = None
        self.liens: list[LienFichier] = []
        self._possedees: list[str] = []
        self._conservees: list[str] = []
        # Les séries à joindre, listées après les séries présentes.
        self.attendus: list[DicomAttendu] = []
        self._emplacement_vise: str | None = None
        # Les mesures du visualiseur, par repère (voir `cle_mesures`).
        self._mesures: dict[str, MesuresDicom] = {}
        self._remplissage = False
        self._generation_import = 0
        self.import_en_cours = False
        self._signaux = _Signaux(self)
        self._signaux.examen_fini.connect(self._examen_fini)
        self._signaux.import_fini.connect(self._import_fini)
        self._signaux.import_echec.connect(self._import_echec)
        self._signaux.avancement.connect(self._avancement)
        self._signaux.empreinte.connect(self._empreinte_calculee)

        self.choix_mode = QComboBox()
        self.choix_mode.addItem("Conserver tel quel (CQ, fantôme)", "fantome")
        self.choix_mode.addItem("Pseudonymiser (données de patient)", "pseudonymise")
        self.choix_mode.addItem("Référence : UID seuls, sans copie", _REFERENCE)
        self.choix_mode.setToolTip("Ce qui est fait des prochains fichiers importés")
        self.bouton_fichiers = QPushButton("Importer des fichiers…")
        self.bouton_fichiers.clicked.connect(self.demander_fichiers)
        self.bouton_dossier = QPushButton("Importer un dossier…")
        self.bouton_dossier.clicked.connect(self.demander_dossier)
        self.bouton_en_grand = QPushButton("Afficher en grand…")
        self.bouton_en_grand.setToolTip("Ouvre le visualiseur dans sa propre fenêtre")
        self.bouton_en_grand.clicked.connect(self.afficher_en_grand)
        self.bouton_retirer = QPushButton("Retirer")
        self.bouton_retirer.clicked.connect(self.demander_retrait)
        ligne = QHBoxLayout()
        ligne.addWidget(QLabel("Import"))
        ligne.addWidget(self.choix_mode)
        ligne.addWidget(self.bouton_fichiers)
        ligne.addWidget(self.bouton_dossier)
        ligne.addStretch()
        ligne.addWidget(self.bouton_en_grand)
        ligne.addWidget(self.bouton_retirer)

        self.limite = QLabel(LIMITE_TEXTE_INCRUSTE)
        self.limite.setObjectName("discret")
        self.limite.setWordWrap(True)
        self.message = QLabel("")
        self.message.setObjectName("alerte")
        self.message.setWordWrap(True)
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        self.message.setVisible(False)
        self.avancee = QProgressBar()
        self.avancee.setVisible(False)

        self.table = QTableWidget(0, len(_COLONNES))
        self.table.setHorizontalHeaderLabels(list(_COLONNES))
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        entete = self.table.horizontalHeader()
        entete.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        entete.setStretchLastSection(True)
        self.table.itemChanged.connect(self._cellule_changee)
        self.table.itemSelectionChanged.connect(self._selection_changee)
        afficher_en_grand_colonne(
            self.table, _COMMENTAIRE, "Commentaire"
        ).complement = self._completer_menu
        # De quoi voir au moins trois séries : image, dose et structures.
        self.table.setMinimumHeight(130)

        self.panneau = PanneauSerie(hote=self)
        self.panneau.visualiseur.mesures.definir_enregistreur(self)
        self.choix_superposition = QComboBox()
        self.choix_superposition.setToolTip(
            "La série posée en couleur sur l'image choisie : dose, TEP, TEMP…"
        )
        self.choix_superposition.activated.connect(self._superposition_choisie)
        ligne_superposition = QHBoxLayout()
        ligne_superposition.setContentsMargins(0, 0, 0, 0)
        ligne_superposition.addWidget(QLabel("Superposer"))
        ligne_superposition.addWidget(self.choix_superposition, stretch=1)
        ligne_superposition.addStretch(2)
        bas = QWidget()
        disposition_bas = QVBoxLayout(bas)
        disposition_bas.setContentsMargins(0, 0, 0, 0)
        disposition_bas.addLayout(ligne_superposition)
        disposition_bas.addWidget(self.panneau, stretch=1)
        separation = QSplitter(Qt.Orientation.Vertical)
        separation.addWidget(self.table)
        separation.addWidget(bas)
        separation.setStretchFactor(0, 1)
        separation.setStretchFactor(1, 6)
        separation.setSizes([150, 700])

        disposition = QVBoxLayout(self)
        disposition.addLayout(ligne)
        disposition.addWidget(self.limite)
        disposition.addWidget(self.message)
        disposition.addWidget(self.avancee)
        disposition.addWidget(separation, stretch=1)
        self.setAcceptDrops(True)

    # --- Chargement -----------------------------------------------------------------------

    def charger(self, archive: Archive) -> None:
        self.archive = archive
        for reference in getattr(self.onglet, "grandeurs", ()):
            grandeur = next((g for g in self.page.mesures if g.nom == reference), None)
            if isinstance(grandeur, Fichier):
                self.liens.append(
                    LienFichier(
                        grandeur,
                        grandeur.nom,
                        grandeur.commentaire,
                        self._etat_connu(grandeur),
                    )
                )
                self._possedees.append(grandeur.nom)
            else:
                self._conservees.append(reference)
        self.attendus = list(getattr(self.onglet, "attendus", ()))
        self._lire_mesures(getattr(self.onglet, "mesures", ()))
        self._remplir()
        self._remplir_superpositions()
        self._verifier_en_arriere_plan([lien.fichier for lien in self.liens])

    def _etat_connu(self, fichier: Fichier) -> str:
        """L'état sans relire le fichier : une grosse série se vérifie à part."""
        return self.archive.etat_fichier_brut(fichier, taille_max=0) or "—"

    def _verifier_en_arriere_plan(self, fichiers: Sequence[Fichier]) -> None:
        a_verifier = [f for f in fichiers if isinstance(f.stockage, Copie)]
        if a_verifier:
            _lancer(self._calculer_empreintes, self.archive, a_verifier)

    def _calculer_empreintes(
        self, archive: Archive, fichiers: Sequence[Fichier]
    ) -> None:
        for fichier in fichiers:
            chemin = archive.emplacement_fichier(fichier)
            if chemin is None or not chemin.is_file():
                continue
            with contextlib.suppress(OSError):
                calculee = archive.cache_empreintes.calculer(chemin)
                etat = "intact" if calculee == fichier.stockage.empreinte else "altéré"
                _emettre(self._signaux.empreinte, fichier.nom, etat)

    def _empreinte_calculee(self, nom: str, etat: str) -> None:
        for rang, lien in enumerate(self.liens):
            if lien.fichier.nom == nom:
                lien.etat = etat
                # Cette seule case : réécrire la table fermerait une saisie en cours.
                self._remplissage = True
                self.table.setItem(rang, _ETAT, self._element_etat(etat))
                self._remplissage = False

    # --- Contrat d'un éditeur -------------------------------------------------------------

    def grandeurs_possedees(self) -> list[str]:
        return list(self._possedees)

    def grandeurs(self) -> list[Grandeur]:
        return [lien.grandeur() for lien in self.liens]

    def erreurs(self) -> list[str]:
        return [
            f"DICOM : nom « {lien.nom} » invalide (lettres, chiffres et _ seulement)"
            for lien in self.liens
            if not lien.nom_valide()
        ]

    def valeur(self) -> Onglet:
        noms = tuple(lien.grandeur().nom for lien in self.liens)
        return self.onglet.model_copy(
            update={
                "grandeurs": noms + tuple(self._conservees),
                "mesures": self._mesures_a_garder(),
                "attendus": tuple(self.attendus),
            }
        )

    def prevus_sans_valeur(self) -> list[str]:
        return [f"{a.nom} (série DICOM)" for a in self.attendus]

    def enregistre(self, page: Page) -> None:
        super().enregistre(page)
        self.onglet = self.valeur()
        self._possedees = [lien.grandeur().nom for lien in self.liens]
        for lien in self.liens:
            lien.fichier = lien.grandeur()

    # --- Mesures du visualiseur gardées dans l'onglet -------------------------------------

    def _lire_mesures(self, mesures: Sequence[MesuresDicom]) -> None:
        for gardees in mesures:
            if gardees.cadre_reference is not None:
                self._mesures[gardees.cadre_reference] = gardees
                continue
            lien = next((x for x in self.liens if x.fichier.nom == gardees.serie), None)
            cle = cle_mesures(lien.fichier) if lien is not None else None
            if cle is not None:
                self._mesures[cle] = gardees

    def _mesures_a_garder(self) -> tuple[MesuresDicom, ...]:
        """Les mesures des séries encore dans l'onglet, sous le nom actuel de leur série."""
        resultat = []
        for cle, gardees in self._mesures.items():
            lien = next((x for x in self.liens if cle_mesures(x.fichier) == cle), None)
            if gardees.vide or lien is None:
                continue
            if gardees.serie is not None:
                gardees = gardees.model_copy(update={"serie": lien.grandeur().nom})
            resultat.append(gardees)
        return tuple(resultat)

    def mesures_de(self, fichier: Fichier) -> MesuresDicom | None:
        cle = cle_mesures(fichier)
        return self._mesures.get(cle) if cle is not None else None

    def garder_mesures(
        self,
        fichier: Fichier,
        rois: Sequence["ROI"],
        profils: Sequence["Profil"],
        annotations: Sequence["AnnotationImage"],
    ) -> None:
        """Le visualiseur a changé ses mesures : l'onglet les garde, la page est modifiée."""
        from medphystools.outils_image import mesures_dicom  # noqa: PLC0415

        cle = cle_mesures(fichier)
        if cle is None:
            return
        try:
            nouvelles = mesures_dicom(
                rois,
                profils,
                annotations,
                cadre_reference=fichier.dicom.frame_of_reference_uid,
                serie=fichier.nom,
            )
        except ValueError as erreur:
            self._signaler(f"Mesures du visualiseur non gardées : {erreur}")
            return
        anciennes = self._mesures.get(cle)
        if anciennes == nouvelles or (anciennes is None and nouvelles.vide):
            return
        self._mesures[cle] = nouvelles
        self.modifie.emit()

    # --- Table ----------------------------------------------------------------------------

    @staticmethod
    def _element(texte: str, modifiable: bool = False) -> QTableWidgetItem:
        element = QTableWidgetItem(texte)
        if not modifiable:
            element.setFlags(element.flags() & ~Qt.ItemFlag.ItemIsEditable)
        return element

    @classmethod
    def _element_etat(cls, etat: str) -> QTableWidgetItem:
        element = cls._element(etat)
        if etat in ETATS_ALERTE:
            element.setForeground(QColor(theme.ALERTE))
            element.setToolTip(message_etat(etat))
        return element

    @staticmethod
    def _decrire(fichier: Fichier) -> tuple[str, str, str]:
        if fichier.dicom is not None:
            return (
                fichier.dicom.modalite,
                str(fichier.dicom.fichiers),
                fichier.dicom.traitement,
            )
        if isinstance(fichier.stockage, ReferenceDicom):
            return (
                "",
                str(len(fichier.stockage.sop_instance_uids)),
                f"Référence : {fichier.stockage.noeud}",
            )
        return ("", "", "Autre fichier")

    def _attendu_de(self, rang: int) -> DicomAttendu | None:
        """L'emplacement montré à ce rang de la table, s'il en est un."""
        rang -= len(self.liens)
        return self.attendus[rang] if 0 <= rang < len(self.attendus) else None

    def _remplir_attendus(self) -> None:
        """Les séries à joindre, après les autres : en couleur d'alerte, sans fichier."""
        for rang, attendu in enumerate(self.attendus, start=len(self.liens)):
            aide = (
                "Série attendue, à importer : sélectionner cette ligne puis importer. "
                "La série importée prend son nom et son commentaire."
            )
            for colonne, texte in (
                (_NOM, attendu.nom),
                (_MODALITE, attendu.modalite),
                (_FICHIERS, "—"),
                (_TRAITEMENT, AUCUN_DICOM),
                (_ETAT, "attendue"),
                (_PACS, ""),
            ):
                element = self._element(texte)
                element.setToolTip(aide)
                if colonne in (_TRAITEMENT, _ETAT):
                    element.setForeground(QColor(theme.ALERTE))
                self.table.setItem(rang, colonne, element)
            self.table.setItem(
                rang, _COMMENTAIRE, self._element(attendu.commentaire, True)
            )

    def _remplir(self) -> None:
        rang_choisi = self.table.currentRow()
        self._remplissage = True
        self.table.setRowCount(len(self.liens) + len(self.attendus))
        for rang, lien in enumerate(self.liens):
            modalite, nombre, traitement = self._decrire(lien.fichier)
            self.table.setItem(rang, _NOM, self._element(lien.nom, True))
            self.table.setItem(rang, _MODALITE, self._element(modalite))
            self.table.setItem(rang, _FICHIERS, self._element(nombre))
            self.table.setItem(rang, _TRAITEMENT, self._element(traitement))
            self.table.setItem(rang, _ETAT, self._element_etat(lien.etat))
            identifiants = lien.fichier.identifiants_pacs
            pacs = self._element("" if identifiants is None else identifiants[1])
            pacs.setToolTip(lien.fichier.texte_identifiants_pacs)
            self.table.setItem(rang, _PACS, pacs)
            self.table.setItem(
                rang, _COMMENTAIRE, self._element(lien.commentaire, True)
            )
        self._remplir_attendus()
        if 0 <= rang_choisi < self.table.rowCount():
            self.table.selectRow(rang_choisi)
        self._remplissage = False
        self.table.resizeColumnsToContents()

    def _completer_menu(self, menu: QMenu, position: QPoint) -> None:
        """Le clic droit propose de copier le chemin et les identifiants de sa série."""
        element = self.table.itemAt(position)
        if element is not None and element.row() < len(self.liens):
            fichier = self.liens[element.row()].fichier
            ajouter_chemin_fichier(menu, self.archive, fichier, self.table)

    def _cellule_changee(self, element: QTableWidgetItem) -> None:
        if self._remplissage:
            return
        attendu = self._attendu_de(element.row())
        if attendu is not None:
            if element.column() == _COMMENTAIRE:
                rang = self.attendus.index(attendu)
                self.attendus[rang] = attendu.model_copy(
                    update={"commentaire": element.text()}
                )
                self.modifie.emit()
            return
        lien = self.liens[element.row()]
        if element.column() == _NOM:
            lien.nom = element.text().strip()
        elif element.column() == _COMMENTAIRE:
            lien.commentaire = element.text()
        self.modifie.emit()

    def _voisins(self) -> list[Fichier]:
        """Les séries auxquelles superposer : celles de l'onglet, et du reste de la page."""
        mes_noms = {lien.fichier.nom for lien in self.liens}
        autres = [
            g
            for g in (self.page.mesures if self.page is not None else ())
            if isinstance(g, Fichier) and g.dicom is not None and g.nom not in mes_noms
        ]
        return [lien.fichier for lien in self.liens] + autres

    def _fichier_choisi(self) -> Fichier | None:
        rang = self.table.currentRow()
        return self.liens[rang].fichier if 0 <= rang < len(self.liens) else None

    def _remplir_superpositions(self) -> None:
        """Les séries que l'on peut poser sur l'image choisie : les autres copies."""
        choisie = self.choix_superposition.currentData()
        fichier = self._fichier_choisi()
        self.choix_superposition.clear()
        self.choix_superposition.addItem(
            "Automatique : dose de même repère", _AUTOMATIQUE
        )
        self.choix_superposition.addItem("Aucune", _AUCUNE)
        for autre in self._voisins():
            if autre.dicom is not None and (
                fichier is None or autre.nom != fichier.nom
            ):
                self.choix_superposition.addItem(
                    f"{autre.nom} : {autre.dicom.resume}", autre.nom
                )
        rang = self.choix_superposition.findData(choisie)
        self.choix_superposition.setCurrentIndex(max(rang, 0))

    def superposition_choisie(self) -> Fichier | str:
        cle = self.choix_superposition.currentData() or _AUTOMATIQUE
        if cle in (_AUTOMATIQUE, _AUCUNE):
            return cle
        return next((f for f in self._voisins() if f.nom == cle), _AUTOMATIQUE)

    def _superposition_choisie(self, _rang: int) -> None:
        self._selection_changee()

    def _selection_changee(self) -> None:
        if self._remplissage or self.archive is None:
            return
        self._remplir_superpositions()
        self.panneau.montrer(
            self.archive,
            self._fichier_choisi(),
            self._voisins(),
            self.superposition_choisie(),
        )

    # --- Mesures du visualiseur dans la page ----------------------------------------------

    def _serie_affichee(self) -> str:
        demande = self.panneau._demande
        return demande[1].nom if demande is not None else "DICOM"

    def _serie_en_nom(self) -> str:
        return suggerer_nom(self._serie_affichee()) or "dicom"

    def enregistrer_profils(self, profils: Sequence["Profil"]) -> str:
        """Les profils vont dans un tableau de la page, avec un onglet de graphes."""
        from medphystools.importation import (  # noqa: PLC0415
            Grille,
            decouper_entete,
            noms_uniques,
        )
        from medphystools.interface.onglets import TableauPropose  # noqa: PLC0415
        from medphystools.outils_image import (  # noqa: PLC0415
            profils_sur_distance_commune,
        )

        tableau = profils_sur_distance_commune(profils)
        unites, notes = _unites_de_page(tableau.attrs["unites"])
        entetes = [f"{nom} ({unites[nom]})" for nom in tableau.columns]
        noms = noms_uniques([decouper_entete(e, i)[0] for i, e in enumerate(entetes)])
        nom = nom_libre(f"profils_{self._serie_en_nom()}", self._noms_pris())
        self.tableau_propose.emit(
            TableauPropose(
                "Profils DICOM",
                nom,
                Grille(entetes, _lignes_de_texte(tableau)),
                f"profils sur la série {self._serie_affichee()}{notes}",
                graphe_x=noms[0],
                graphe_y=tuple(noms[1:]),
            )
        )
        return (
            f"Profils enregistrés dans le tableau « {nom} », avec un onglet de graphes."
        )

    def enregistrer_rois(
        self,
        rois: Sequence["ROI"],
        lignes: Sequence[tuple["StatistiquesROI", "StatistiquesROI | None"]],
    ) -> str:
        """Les statistiques des ROI vont dans un tableau de la page, une ligne par ROI.

        La colonne `definition` garde chaque ROI en JSON : `ROI.depuis_dict` la refait
        depuis un script, sur la même série.
        """
        from medphystools.importation import Grille  # noqa: PLC0415
        from medphystools.interface.onglets import TableauPropose  # noqa: PLC0415

        image = lignes[0][0]
        autre = next((a for _i, a in lignes if a is not None), None)
        unites, notes = _unites_de_page(
            {"image": image.unite, "autre": autre.unite if autre is not None else "1"}
        )
        entetes = [
            "roi",
            "forme",
            "coupe",
            "voxels (1)",
            "volume (mL)",
            *(f"{n} ({unites['image']})" for n in _STATISTIQUES_ROI),
        ]
        suffixe = (suggerer_nom(autre.source) or "superposition") if autre else ""
        if autre is not None:
            entetes += [f"{n}_{suffixe} ({unites['autre']})" for n in _STATISTIQUES_ROI]
        entetes.append("definition")
        contenu = []
        for roi, (stat_image, stat_autre) in zip(rois, lignes, strict=True):
            ligne = [
                roi.nom,
                roi.forme,
                f"{roi.plan} {roi.indice + 1}" if roi.est_2d else "3D",
                str(stat_image.nombre_voxels),
                _texte_valeur(stat_image.volume_ml),
                *(_texte_valeur(getattr(stat_image, n)) for n in _STATISTIQUES_ROI),
            ]
            if autre is not None:
                ligne += [
                    _texte_valeur(getattr(stat_autre, n)) if stat_autre else ""
                    for n in _STATISTIQUES_ROI
                ]
            ligne.append(json.dumps(roi.vers_dict(), ensure_ascii=False))
            contenu.append(ligne)
        nom = nom_libre(f"roi_{self._serie_en_nom()}", self._noms_pris())
        self.tableau_propose.emit(
            TableauPropose(
                "ROI DICOM",
                nom,
                Grille(entetes, contenu),
                f"ROI sur la série {self._serie_affichee()}{notes}",
            )
        )
        return f"Statistiques enregistrées dans le tableau « {nom} »."

    def enregistrer_capture(self, chemin_svg: Path, titre: str) -> str:
        """La capture rejoint les pièces jointes, et s'affiche dans l'onglet de notes."""
        from medphystools.page import PhotoAnnotee  # noqa: PLC0415

        if self.pieces is None:
            raise ValueError("Cette page ne peut pas recevoir de pièce jointe.")
        maintenant = datetime.now()
        nom = f"capture_{self._serie_en_nom()}_{maintenant:%Y%m%d_%H%M%S}.svg"
        with tempfile.TemporaryDirectory() as dossier:
            copie = Path(dossier) / nom
            shutil.copyfile(chemin_svg, copie)
            piece = self.pieces.joindre(copie)
        self.capture_proposee.emit(
            PhotoAnnotee(
                chemin=piece.chemin,
                legende=f"{titre}, capturée le {maintenant:%d/%m/%Y %H:%M}",
            )
        )
        return "Capture ajoutée à l'onglet de notes. Le fichier SVG se modifie dans Inkscape."

    # --- Import ---------------------------------------------------------------------------

    def _signaler(self, message: str) -> None:
        self.message.setText(message)
        self.message.setVisible(bool(message))

    def _choisir_fichiers(self) -> list[str]:
        chemins, _filtre = QFileDialog.getOpenFileNames(
            self, "Fichiers DICOM à importer"
        )
        return chemins

    def _choisir_dossier(self) -> str:
        return QFileDialog.getExistingDirectory(
            self, "Dossier de fichiers DICOM à importer"
        )

    def _demander_noeud(self) -> str | None:
        noeud, accepte = QInputDialog.getText(
            self,
            "Référence DICOM",
            "Nœud où se trouvent ces séries (par exemple le nom du PACS) :",
        )
        return noeud.strip() if accepte and noeud.strip() else None

    def choisir_mode(self, mode: str) -> None:
        """Choisit ce qui sera fait des prochains fichiers importés."""
        self.choix_mode.setCurrentIndex(self.choix_mode.findData(mode))

    def _decider_devant_un_patient(self, balises: Sequence[str]) -> str | None:
        """Un fichier gardé tel quel garde ses balises : on ne le fait pas sans le dire.

        Renvoie `pseudonymise`, `fantome`, ou None pour annuler l'import.
        """
        boite = QMessageBox(self)
        boite.setIcon(QMessageBox.Icon.Warning)
        boite.setWindowTitle("Ces fichiers ressemblent à ceux d'un patient")
        boite.setText(
            "Ces balises ressemblent à celles d'un patient : "
            + ", ".join(balises)
            + ".\n\nConservés tels quels, ils entreraient dans l'archive avec ces "
            "données. Pour un CQ ou un fantôme, on peut les garder."
        )
        pseudonymiser = boite.addButton(
            "Pseudonymiser", QMessageBox.ButtonRole.AcceptRole
        )
        garder = boite.addButton(
            "Conserver tel quel", QMessageBox.ButtonRole.DestructiveRole
        )
        boite.addButton(QMessageBox.StandardButton.Cancel)
        boite.setDefaultButton(pseudonymiser)
        boite.exec()
        cliquee = boite.clickedButton()
        boite.deleteLater()
        if cliquee is pseudonymiser:
            return "pseudonymise"
        if cliquee is garder:
            return "fantome"
        return None

    def _confirmer_retrait(self, nom: str) -> bool:
        reponse = QMessageBox.question(
            self,
            "Retirer la série",
            f"Retirer « {nom} » de la page ? Le fichier lui-même n'est pas effacé, et "
            "l'historique garde son lien.",
        )
        return reponse == QMessageBox.StandardButton.Yes

    def demander_fichiers(self) -> None:
        chemins = self._choisir_fichiers()
        if chemins:
            self.importer(chemins)

    def demander_dossier(self) -> None:
        dossier = self._choisir_dossier()
        if dossier:
            self.importer([dossier])

    def _occuper(self, occupe: bool) -> None:
        self.import_en_cours = occupe
        self.bouton_fichiers.setEnabled(not occupe)
        self.bouton_dossier.setEnabled(not occupe)
        self.choix_mode.setEnabled(not occupe)
        self.avancee.setVisible(occupe)
        if occupe:
            self.avancee.setRange(0, 0)

    def _noms_pris(self) -> list[str]:
        page = [g.nom for g in self.page.mesures] if self.page is not None else []
        return page + [lien.nom for lien in self.liens] + [a.nom for a in self.attendus]

    def importer(self, chemins: Sequence[str | Path]) -> None:
        """Lance l'import des fichiers choisis, selon le mode en vigueur."""
        if self.import_en_cours or self.archive is None:
            return
        mode = self.choix_mode.currentData()
        noeud = None
        if mode == _REFERENCE:
            noeud = self._demander_noeud()
            if noeud is None:
                return
        self._signaler("")
        attendu = self._attendu_de(self.table.currentRow())
        self._emplacement_vise = attendu.nom if attendu is not None else None
        self._occuper(True)
        self._generation_import += 1
        generation = self._generation_import
        if mode == _REFERENCE:
            _lancer(
                self._travail_references,
                generation,
                list(chemins),
                noeud,
                self._noms_pris(),
            )
        else:
            _lancer(self._travail_examen, generation, list(chemins), mode)

    def _travail_examen(self, generation: int, chemins: list, mode: str) -> None:
        from medphystools.dicom import examiner  # noqa: PLC0415

        try:
            examen = examiner(chemins)
        except _ERREURS_LECTURE as erreur:
            _emettre(self._signaux.import_echec, generation, message_erreur(erreur))
            return
        _emettre(self._signaux.examen_fini, generation, (examen, mode))

    def _examen_fini(self, generation: int, resultat: tuple) -> None:
        """De retour dans l'interface : c'est le moment de demander une confirmation."""
        if generation != self._generation_import:
            return
        examen, mode = resultat
        if mode == "fantome" and examen.balises_patient:
            mode = self._decider_devant_un_patient(examen.balises_patient)
            if mode is None:
                self._occuper(False)
                self._signaler("Import annulé : rien n'a été copié.")
                return
        _lancer(self._travail_import, generation, examen, mode, self._noms_pris())

    def _travail_import(
        self, generation: int, examen: "ExamenFichiers", mode: str, noms_pris: list[str]
    ) -> None:
        from medphystools.dicom import importer_examen  # noqa: PLC0415

        def avancer(faits: int, total: int) -> None:
            _emettre(self._signaux.avancement, generation, faits, total)

        try:
            resultat = importer_examen(self.archive, examen, mode, noms_pris, avancer)
        except MemoryError:
            _emettre(
                self._signaux.import_echec,
                generation,
                "Pas assez de mémoire pour importer.",
            )
        except _ERREURS_LECTURE as erreur:
            _emettre(self._signaux.import_echec, generation, message_erreur(erreur))
        else:
            _emettre(self._signaux.import_fini, generation, resultat)

    def _travail_references(
        self, generation: int, chemins: list, noeud: str, noms_pris: list[str]
    ) -> None:
        from medphystools.dicom import creer_references  # noqa: PLC0415

        try:
            resultat = creer_references(chemins, noeud, noms_pris)
        except _ERREURS_LECTURE as erreur:
            _emettre(self._signaux.import_echec, generation, message_erreur(erreur))
        else:
            _emettre(self._signaux.import_fini, generation, resultat)

    def _avancement(self, generation: int, faits: int, total: int) -> None:
        if generation == self._generation_import:
            self.avancee.setRange(0, total)
            self.avancee.setValue(faits)

    def _import_echec(self, generation: int, message: str) -> None:
        if generation == self._generation_import:
            self._occuper(False)
            self._signaler(message)

    def _import_fini(self, generation: int, resultat: object) -> None:
        if generation != self._generation_import:
            return
        self._occuper(False)
        premier = len(self.liens)
        places = []
        for fichier in resultat.fichiers:
            attendu = self._emplacement_pour(fichier)
            if attendu is None:
                nom, commentaire = fichier.nom, ""
            else:
                self.attendus.remove(attendu)
                nom, commentaire = attendu.nom, attendu.commentaire
                places.append(nom)
            self.liens.append(
                LienFichier(fichier, nom, commentaire, self._etat_connu(fichier))
            )
        self._emplacement_vise = None
        messages = list(resultat.avertissements)
        if places:
            messages.insert(0, f"Série(s) attendue(s) jointe(s) : {', '.join(places)}.")
        for fichier in resultat.fichiers:
            if fichier.dicom is not None:
                messages.extend(fichier.dicom.avertissements)
        if resultat.ignores:
            messages.append(
                f"{resultat.ignores} fichier(s) ignoré(s) : ce ne sont pas des DICOM utilisables."
            )
        self._signaler(" ".join(messages))
        self._remplir()
        self.modifie.emit()
        self._verifier_en_arriere_plan(resultat.fichiers)
        if resultat.fichiers:
            self.table.selectRow(premier)

    def _emplacement_pour(self, fichier: Fichier) -> DicomAttendu | None:
        """L'emplacement qu'une série importée vient remplir, s'il y en a un.

        D'abord celui qui était choisi dans la table au moment d'importer ; sinon, le premier
        qui attend la même modalité. Une série sans emplacement s'ajoute simplement.
        """
        vise = next((a for a in self.attendus if a.nom == self._emplacement_vise), None)
        if vise is not None:
            self._emplacement_vise = None
            return vise
        modalite = fichier.dicom.modalite if fichier.dicom is not None else ""
        if not modalite:
            return None
        return next((a for a in self.attendus if a.modalite == modalite), None)

    # --- Grande fenêtre --------------------------------------------------------------------

    def afficher_en_grand(self) -> None:
        """Montre les séries dans une fenêtre entière : les coupes y gagnent toute la place."""
        fichiers = [
            lien.fichier for lien in self.liens if lien.fichier.dicom is not None
        ]
        if not fichiers or self.archive is None:
            self._signaler("Aucune série à afficher : importez d'abord des fichiers.")
            return
        rang = self.table.currentRow()
        choisi = self.liens[rang].fichier if 0 <= rang < len(self.liens) else None
        dialogue = DialogueSeries(
            self.archive,
            self.page,
            self,
            fichiers,
            choisi,
            hote=self,
            enregistreur=self,
        )
        dialogue.exec()
        dialogue.deleteLater()
        # Le dialogue a pris la place en mémoire : la série de l'onglet se relit.
        self.panneau.recharger()

    # --- Retrait --------------------------------------------------------------------------

    def demander_retrait(self) -> None:
        """Retire de la page la série choisie, sans effacer le fichier lui-même."""
        rang = self.table.currentRow()
        attendu = self._attendu_de(rang)
        if attendu is not None:
            if self._confirmer_retrait(attendu.nom):
                self.attendus.remove(attendu)
                self._remplir()
                self.modifie.emit()
            return
        if not 0 <= rang < len(self.liens):
            return
        if self._confirmer_retrait(self.liens[rang].nom):
            del self.liens[rang]
            self._remplir()
            self.modifie.emit()
            self._selection_changee()

    # --- Glisser-déposer ------------------------------------------------------------------

    def dragEnterEvent(self, evenement: QDragEnterEvent) -> None:  # noqa: N802
        if chemins_deposes(evenement.mimeData()):
            evenement.acceptProposedAction()

    def dragMoveEvent(self, evenement: QDragMoveEvent) -> None:  # noqa: N802
        if chemins_deposes(evenement.mimeData()):
            evenement.acceptProposedAction()

    def dropEvent(self, evenement: QDropEvent) -> None:  # noqa: N802
        chemins = chemins_deposes(evenement.mimeData())
        if chemins:
            evenement.acceptProposedAction()
            self.importer(chemins)


class DialogueSeries(QDialog):
    """Regarde des séries DICOM dans une grande fenêtre.

    Ouverte depuis l'onglet DICOM, ses mesures sont celles de l'onglet, et y restent. Sans
    hôte, comme depuis la fiche d'une page, elle montre les mesures gardées dans la page,
    et rien de ce qu'on y trace n'est enregistré.
    """

    def __init__(
        self,
        archive: Archive,
        page: Page,
        parent: QWidget | None = None,
        fichiers: Sequence[Fichier] | None = None,
        choisi: Fichier | None = None,
        hote: HoteMesures | None = None,
        enregistreur: "Enregistreur | None" = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Séries DICOM — {page.titre}")
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint)
        self.resize(1400, 900)
        self.archive = archive
        self.fichiers = (
            list(fichiers)
            if fichiers is not None
            else [
                g
                for g in page.mesures
                if isinstance(g, Fichier) and g.dicom is not None
            ]
        )
        self.liste = QListWidget()
        self.liste.setWordWrap(True)
        for fichier in self.fichiers:
            self.liste.addItem(f"{fichier.nom} : {fichier.dicom.resume}")
        self.liste.currentRowChanged.connect(self._choisie)
        self.panneau = PanneauSerie(
            hote=hote if hote is not None else MesuresEnLecture(page)
        )
        self.panneau.visualiseur.mesures.definir_enregistreur(enregistreur)
        separation = QSplitter(Qt.Orientation.Horizontal)
        separation.addWidget(self.liste)
        separation.addWidget(self.panneau)
        separation.setStretchFactor(1, 5)
        separation.setSizes([220, 1180])
        disposition = QVBoxLayout(self)
        disposition.addWidget(separation)
        if self.fichiers:
            noms = [f.nom for f in self.fichiers]
            depart = (
                noms.index(choisi.nom)
                if choisi is not None and choisi.nom in noms
                else 0
            )
            self.liste.setCurrentRow(depart)

    def done(self, resultat: int) -> None:
        # Fermé, le dialogue existe encore un instant : il ne garde pas son volume pour autant.
        self.panneau.oublier()
        super().done(resultat)

    def _choisie(self, rang: int) -> None:
        if 0 <= rang < len(self.fichiers):
            self.panneau.montrer(self.archive, self.fichiers[rang], self.fichiers)


declarer_onglet("dicom", "DICOM", OngletDicom, EditeurDicom)
