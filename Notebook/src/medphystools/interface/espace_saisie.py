"""Espace Saisie : créer une page libre, organiser ses onglets, valider et corriger.

Un brouillon s'enregistre tout seul, peu après chaque modification. Une page validée ne
s'enregistre que par une correction motivée, à la demande de l'utilisateur.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from pydantic import ValidationError
from PySide6.QtCore import QDateTime, Qt, QTimer, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QComboBox,
    QDateTimeEdit,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from medphystools.archive import Archive, EtatPage, PageRefusee
from medphystools.edition import (
    conflits_de_noms,
    date_saisie_vers_mesure,
    decouper_tags,
    fusionner_grandeurs,
    modifier_champs,
    nouvel_id_onglet,
    nouvelle_page,
)
from medphystools.gabarit import (
    AjustementPrevu,
    DicomPrevu,
    Ecart,
    Gabarit,
    GraphePrevu,
    NotesPrevues,
    VariableFichier,
    VariableIdentifiant,
    VariableScalaire,
    VariableTableau,
    decrire_attendu,
    onglet_depuis_gabarit,
    verifier_conformite,
)
from medphystools.graphes import tableaux_tracables
from medphystools.importation import ResultatImport, ValeurImportee
from medphystools.interface import (  # noqa: F401 - déclarent leur type d'onglet
    onglet_ajustements,
    onglet_calculs,
    onglet_dicom,
    onglet_fichiers,
    onglet_graphes,
    onglet_tableau,
    theme,
)
from medphystools.interface.barre_onglets import LARGEUR_ENTREE, OngletsLateraux
from medphystools.interface.dialogue_gabarit import DialogueGabarit
from medphystools.interface.icones import icone
from medphystools.interface.messages import message_erreur
from medphystools.interface.onglet_calculs import EditeurCalculs, choisir_decroissance
from medphystools.interface.onglet_scalaires import EditeurScalaires
from medphystools.interface.onglet_tableau import EditeurTableau
from medphystools.interface.onglets import (
    EditeurNotes,
    EditeurOnglet,
    TableauPropose,
    creer_editeur,
    creer_onglet,
    types_connus,
    types_disponibles,
)
from medphystools.interface.pieces import PiecesDeLaPage
from medphystools.interface.texte_en_grand import afficher_en_grand
from medphystools.page import (
    Onglet,
    OngletGraphes,
    Page,
    PhotoAnnotee,
    ReglagesGraphe,
    Scalaire,
)

_DELAI_ENREGISTREMENT_MS = 800
_DATE_VIDE = QDateTime(1900, 1, 1, 0, 0, 0)
_FORMAT_DATE = "dd/MM/yyyy HH:mm"
_ERREURS_ENREGISTREMENT = (PageRefusee, ValueError, KeyError, OSError)


def _en_qdatetime(date: datetime) -> QDateTime:
    """Affiche une date dans son propre fuseau."""
    return QDateTime(date.year, date.month, date.day, date.hour, date.minute, 0)


def _creer_champ_date() -> QDateTimeEdit:
    champ = QDateTimeEdit()
    champ.setDisplayFormat(_FORMAT_DATE)
    champ.setCalendarPopup(True)
    return champ


def remplir_liste_machines(
    liste: QComboBox, archive: Archive, machine: str | None
) -> None:
    """Propose les machines de l'archive et sélectionne celle de la page."""
    liste.clear()
    liste.addItem("")
    liste.addItems(archive.configuration.machines)
    liste.setCurrentText(machine or "")


def bouton_logo(logo: str, bulle: str) -> QToolButton:
    """Un bouton réduit à son logo, expliqué par une info-bulle."""
    bouton = QToolButton()
    bouton.setObjectName("logo")
    bouton.setProperty("logo", logo)  # Le thème redessine le logo à ses couleurs.
    bouton.setIcon(icone(logo, theme.TEXTE_DISCRET))
    bouton.setToolTip(bulle)
    bouton.setAutoRaise(True)
    return bouton


def creer_liste_machines() -> QComboBox:
    liste = QComboBox()
    liste.setEditable(True)
    liste.lineEdit().setPlaceholderText(
        "site.service.modalite.fabricant-modele.numero-serie"
    )
    return liste


@dataclass(frozen=True)
class DescriptionPage:
    """Ce que l'utilisateur renseigne pour créer une page."""

    titre: str
    date_mesure: datetime
    auteur: str
    machine: str | None
    tags: tuple[str, ...]
    gabarit: str | None = None


class DialogueNouvellePage(QDialog):
    """Demande le minimum pour créer une page : tout reste modifiable ensuite."""

    def __init__(self, archive: Archive, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Nouvelle page")
        self.setMinimumWidth(520)
        self.champ_titre = QLineEdit()
        self.champ_titre.setPlaceholderText("Linéarité de l'activimètre")
        self.champ_date = _creer_champ_date()
        self.champ_date.setDateTime(QDateTime.currentDateTime())
        self.champ_auteur = QLineEdit(archive.configuration.responsable)
        self.champ_machine = creer_liste_machines()
        remplir_liste_machines(self.champ_machine, archive, None)
        self.champ_tags = QLineEdit()
        self.champ_tags.setPlaceholderText("activimetre, Tc99m")
        self.archive = archive
        self.champ_gabarit = QComboBox()
        self.champ_gabarit.addItem("Page libre", None)
        for reference in archive.gabarits():
            self.champ_gabarit.addItem(reference, reference)
        self.attendus = QLabel("")
        self.attendus.setObjectName("discret")
        self.attendus.setWordWrap(True)
        self.attendus.setTextFormat(Qt.TextFormat.PlainText)
        self.champ_gabarit.currentIndexChanged.connect(self._afficher_attendus)

        formulaire = QFormLayout()
        formulaire.addRow("Titre", self.champ_titre)
        formulaire.addRow("Gabarit", self.champ_gabarit)
        formulaire.addRow("", self.attendus)
        formulaire.addRow("Date de mesure", self.champ_date)
        formulaire.addRow("Auteur", self.champ_auteur)
        formulaire.addRow("Machine", self.champ_machine)
        formulaire.addRow("Tags", self.champ_tags)

        boutons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        self.bouton_creer = boutons.button(QDialogButtonBox.StandardButton.Ok)
        self.bouton_creer.setText("Créer")
        self.bouton_creer.setObjectName("principal")
        boutons.button(QDialogButtonBox.StandardButton.Cancel).setText("Annuler")
        boutons.accepted.connect(self.accept)
        boutons.rejected.connect(self.reject)

        disposition = QVBoxLayout(self)
        disposition.addLayout(formulaire)
        disposition.addWidget(boutons)

        self.champ_titre.textChanged.connect(self._actualiser)
        self.champ_auteur.textChanged.connect(self._actualiser)
        self._afficher_attendus()
        self._actualiser()

    def _actualiser(self) -> None:
        self.bouton_creer.setEnabled(
            bool(self.champ_titre.text().strip() and self.champ_auteur.text().strip())
        )

    def _afficher_attendus(self) -> None:
        """Montre les grandeurs attendues par le gabarit choisi, avec leurs unités."""
        reference = self.champ_gabarit.currentData()
        self.attendus.setVisible(reference is not None)
        if reference is None:
            return
        try:
            gabarit = self.archive.lire_gabarit(reference)
        except (ValueError, KeyError, OSError) as erreur:
            self.attendus.setText(f"Gabarit illisible : {message_erreur(erreur)}")
            return
        variables = (decrire_attendu(gabarit, v.nom) for v in gabarit.variables)
        texte = "Attendu : " + " ; ".join(variables)
        if gabarit.onglets:
            texte += "\nDéjà prêt : " + ", ".join(o.titre for o in gabarit.onglets)
        self.attendus.setText(texte)

    def description(self) -> DescriptionPage:
        """Renvoie les informations saisies."""
        return DescriptionPage(
            titre=self.champ_titre.text().strip(),
            date_mesure=date_saisie_vers_mesure(self.champ_date.dateTime().toPython()),
            auteur=self.champ_auteur.text().strip(),
            machine=self.champ_machine.currentText().strip() or None,
            tags=decouper_tags(self.champ_tags.text()),
            gabarit=self.champ_gabarit.currentData(),
        )


@dataclass(frozen=True)
class DescriptionCopie:
    """Ce que l'utilisateur choisit pour dupliquer une page."""

    titre: str
    date_mesure: datetime
    auteur: str
    avec_valeurs: bool


class DialogueDuplication(QDialog):
    """Demande ce qu'il faut copier. La date de mesure n'est jamais reprise de l'original."""

    def __init__(
        self, page: Page, responsable: str, parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Dupliquer la page")
        self.setMinimumWidth(520)
        self.champ_titre = QLineEdit(f"{page.titre} (copie)")
        self.champ_date = _creer_champ_date()
        self.champ_date.setMinimumDateTime(_DATE_VIDE)
        self.champ_date.setSpecialValueText("à renseigner")
        self.champ_date.setDateTime(_DATE_VIDE)
        self.bouton_maintenant = QPushButton("Maintenant")
        self.bouton_maintenant.setAutoDefault(False)
        self.bouton_maintenant.clicked.connect(
            lambda: self.champ_date.setDateTime(QDateTime.currentDateTime())
        )
        ligne_date = QHBoxLayout()
        ligne_date.addWidget(self.champ_date, stretch=1)
        ligne_date.addWidget(self.bouton_maintenant)
        self.champ_auteur = QLineEdit(responsable)
        self.choix_complet = QRadioButton("Tout copier")
        self.choix_complet.setChecked(True)
        self.choix_sans_valeurs = QRadioButton("Copier sans les valeurs")
        self.explication = QLabel("")
        self.explication.setObjectName("discret")
        self.explication.setWordWrap(True)

        formulaire = QFormLayout()
        formulaire.addRow("Titre", self.champ_titre)
        formulaire.addRow("Date de mesure", ligne_date)
        formulaire.addRow("Auteur", self.champ_auteur)
        formulaire.addRow("Contenu", self.choix_complet)
        formulaire.addRow("", self.choix_sans_valeurs)
        formulaire.addRow("", self.explication)

        boutons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        self.bouton_dupliquer = boutons.button(QDialogButtonBox.StandardButton.Ok)
        self.bouton_dupliquer.setText("Dupliquer")
        self.bouton_dupliquer.setObjectName("principal")
        boutons.button(QDialogButtonBox.StandardButton.Cancel).setText("Annuler")
        boutons.accepted.connect(self.accept)
        boutons.rejected.connect(self.reject)
        disposition = QVBoxLayout(self)
        disposition.addLayout(formulaire)
        disposition.addWidget(boutons)

        self.champ_titre.textChanged.connect(self._actualiser)
        self.champ_auteur.textChanged.connect(self._actualiser)
        self.champ_date.dateTimeChanged.connect(self._actualiser)
        self.choix_complet.toggled.connect(self._actualiser)
        self._actualiser()

    def _actualiser(self) -> None:
        self.bouton_dupliquer.setEnabled(
            bool(self.champ_titre.text().strip() and self.champ_auteur.text().strip())
            and self.champ_date.dateTime() != _DATE_VIDE
        )
        self.explication.setText(
            "Valeurs, calculs, graphes, photos et fichiers sont copiés."
            if self.choix_complet.isChecked()
            else "Le texte des notes, les noms, unités, colonnes, formules et réglages "
            "sont gardés. Les valeurs, photos, fichiers et résultats ne le sont pas."
        )

    def description(self) -> DescriptionCopie:
        """Renvoie les choix faits."""
        return DescriptionCopie(
            titre=self.champ_titre.text().strip(),
            date_mesure=date_saisie_vers_mesure(self.champ_date.dateTime().toPython()),
            auteur=self.champ_auteur.text().strip(),
            avec_valeurs=self.choix_complet.isChecked(),
        )


class EspaceSaisie(QWidget):
    """Édite une page : ses informations et ses onglets."""

    page_modifiee = Signal(str)
    fiche_demandee = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.archive: Archive | None = None
        self.page: Page | None = None
        self._etat_lu: EtatPage | None = None
        self.gabarit: Gabarit | None = None
        self._chargement = False
        self.pieces = PiecesDeLaPage(self)
        self.pieces.changees.connect(self._sur_modification)

        self._minuteur = QTimer(self)
        self._minuteur.setSingleShot(True)
        self._minuteur.setInterval(_DELAI_ENREGISTREMENT_MS)
        self._minuteur.timeout.connect(self.enregistrer_maintenant)

        self.bouton_nouvelle_vide = QPushButton("Nouvelle page…")
        self.bouton_nouvelle_vide.setObjectName("principal")
        self.bouton_nouvelle_vide.clicked.connect(self.demander_nouvelle_page)
        message_vide = QLabel(
            "Créez une page, ou choisissez « Modifier » sur une page de l'espace Archive."
        )
        message_vide.setObjectName("discret")
        self.vide = QWidget()
        disposition_vide = QVBoxLayout(self.vide)
        disposition_vide.addStretch()
        disposition_vide.addWidget(message_vide, alignment=Qt.AlignmentFlag.AlignCenter)
        disposition_vide.addWidget(
            self.bouton_nouvelle_vide, alignment=Qt.AlignmentFlag.AlignCenter
        )
        disposition_vide.addStretch()

        self.edition = self._creer_edition()
        self.pile = QStackedWidget()
        self.pile.addWidget(self.vide)
        self.pile.addWidget(self.edition)
        disposition = QVBoxLayout(self)
        disposition.setContentsMargins(0, 0, 0, 0)
        disposition.addWidget(self.pile)

    def _creer_edition(self) -> QWidget:
        self.identifiant = QLabel("")
        self.identifiant.setObjectName("titre_page")
        self.identifiant.setTextFormat(Qt.TextFormat.PlainText)
        self.etat = QLabel("")
        self.etat.setObjectName("discret")
        self.etat.setTextFormat(Qt.TextFormat.PlainText)
        self.etat.setWordWrap(True)
        self.reste = QLabel("")
        self.reste.setObjectName("discret")
        self.reste.setWordWrap(True)
        self.reste.setTextFormat(Qt.TextFormat.PlainText)
        self.reste.setVisible(False)

        self.bouton_nouvelle = bouton_logo("nouvelle", "Nouvelle page…")
        self.bouton_nouvelle.clicked.connect(self.demander_nouvelle_page)
        self.bouton_valider = QPushButton("Valider la page…")
        self.bouton_valider.setObjectName("principal")
        self.bouton_valider.clicked.connect(self.demander_validation)
        self.bouton_corriger = QPushButton("Enregistrer la correction…")
        self.bouton_corriger.setObjectName("principal")
        self.bouton_corriger.clicked.connect(self.demander_correction)
        self.bouton_annuler = bouton_logo(
            "annuler", "Annuler les modifications : revenir à la version enregistrée"
        )
        self.bouton_annuler.clicked.connect(self.annuler_modifications)
        self.bouton_fiche = bouton_logo(
            "fiche", "Voir la fiche : vue d'ensemble de la page, dans l'espace Archive"
        )
        self.bouton_fiche.clicked.connect(self.demander_fiche)
        self.bouton_plus = bouton_logo("menu", "Autres actions")
        self.bouton_plus.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.menu_plus = QMenu(self.bouton_plus)
        self.action_gabarit = self.menu_plus.addAction("Créer un gabarit…")
        self.action_gabarit.setToolTip(
            "Crée un gabarit à partir de cette page, en choisissant ses variables"
        )
        self.action_gabarit.triggered.connect(self.demander_gabarit)
        self.bouton_plus.setMenu(self.menu_plus)

        ligne_haut = QHBoxLayout()
        ligne_haut.addWidget(self.identifiant, stretch=1)
        ligne_haut.addWidget(self.bouton_annuler)
        ligne_haut.addWidget(self.bouton_fiche)
        ligne_haut.addWidget(self.bouton_nouvelle)
        ligne_haut.addWidget(self.bouton_plus)
        ligne_haut.addSpacing(6)
        ligne_haut.addWidget(self.bouton_corriger)
        ligne_haut.addWidget(self.bouton_valider)

        self.champ_titre = QLineEdit()
        self.champ_description = QLineEdit()
        afficher_en_grand(self.champ_description, "Description de la page")
        self.champ_tags = QLineEdit()
        self.champ_tags.setPlaceholderText("activimetre, Tc99m")
        self.champ_date = _creer_champ_date()
        self.bouton_maintenant = QPushButton("Maintenant")
        self.bouton_maintenant.clicked.connect(
            lambda: self.champ_date.setDateTime(QDateTime.currentDateTime())
        )
        self.champ_machine = creer_liste_machines()
        ligne_date = QHBoxLayout()
        ligne_date.addWidget(self.champ_date, stretch=1)
        ligne_date.addWidget(self.bouton_maintenant)

        self.formulaire = QFormLayout()
        self.formulaire.addRow("Titre", self.champ_titre)
        self.formulaire.addRow("Description", self.champ_description)
        self.formulaire.addRow("Date de mesure", ligne_date)
        self.formulaire.addRow("Machine", self.champ_machine)
        self.formulaire.addRow("Tags", self.champ_tags)

        self.bloc_informations = QWidget()
        disposition_informations = QVBoxLayout(self.bloc_informations)
        disposition_informations.addLayout(self.formulaire)
        disposition_informations.addStretch()

        # Les onglets sont à gauche ; « Infos » en tête montre les informations de la page.
        self.onglets = OngletsLateraux()
        self.onglets.definir_infos(self.bloc_informations)
        self.bouton_informations = self.onglets.entree_infos
        self.onglets.tabBar().tabMoved.connect(self._sur_modification)
        self.onglets.tabCloseRequested.connect(self.demander_retrait_onglet)
        self.onglets.tabBarDoubleClicked.connect(self.demander_renommage_onglet)
        self.bouton_ajouter = bouton_logo("plus", "Ajouter un onglet")
        self.bouton_ajouter.setText("Ajouter")
        self.bouton_ajouter.setToolButtonStyle(
            Qt.ToolButtonStyle.ToolButtonTextUnderIcon
        )
        self.bouton_ajouter.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.bouton_ajouter.setFixedWidth(LARGEUR_ENTREE)
        self.menu_ajouter = QMenu(self.bouton_ajouter)
        self.menu_ajouter.aboutToShow.connect(self._remplir_menu_ajouter)
        self.bouton_ajouter.setMenu(self.menu_ajouter)
        self.onglets.ajouter_en_bas(self.bouton_ajouter)

        self.champ_titre.textEdited.connect(self._sur_modification)
        self.champ_description.textEdited.connect(self._sur_modification)
        self.champ_tags.textEdited.connect(self._sur_modification)
        self.champ_date.dateTimeChanged.connect(self._sur_modification)
        self.champ_machine.currentTextChanged.connect(self._sur_modification)

        edition = QWidget()
        disposition = QVBoxLayout(edition)
        disposition.addLayout(ligne_haut)
        disposition.addWidget(self.etat)
        disposition.addWidget(self.reste)
        disposition.addWidget(self.onglets, stretch=1)
        self._creer_raccourcis(edition)
        return edition

    def _creer_raccourcis(self, edition: QWidget) -> None:
        """Ctrl+I montre les informations, Ctrl+1 à Ctrl+9 les onglets dans l'ordre."""
        infos = QShortcut(QKeySequence("Ctrl+I"), edition)
        infos.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        infos.activated.connect(self.onglets.afficher_infos)
        for rang in range(1, 10):
            raccourci = QShortcut(QKeySequence(f"Ctrl+{rang}"), edition)
            raccourci.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            raccourci.activated.connect(
                lambda position=rang - 1: self.onglets.setCurrentIndex(position)
            )

    # --- Dialogues : isolés ici pour pouvoir les remplacer dans les tests --------------

    def afficher_erreur(self, message: str) -> None:
        """Explique une erreur à l'utilisateur."""
        QMessageBox.critical(self, "MedPhysNotebook", message)

    def _decrire_nouvelle_page(self) -> DescriptionPage | None:
        dialogue = DialogueNouvellePage(self.archive, self)
        if dialogue.exec() == QDialog.DialogCode.Accepted:
            return dialogue.description()
        return None

    def _decrire_copie(self, page: Page) -> DescriptionCopie | None:
        dialogue = DialogueDuplication(
            page, self.archive.configuration.responsable, self
        )
        if dialogue.exec() == QDialog.DialogCode.Accepted:
            return dialogue.description()
        return None

    def _choisir_gabarit(self) -> Gabarit | None:
        dialogue = DialogueGabarit(self.page, self.archive.gabarits(), self)
        if dialogue.exec() == QDialog.DialogCode.Accepted:
            return dialogue.gabarit()
        return None

    def _demander_motif(self) -> str | None:
        motif, accepte = QInputDialog.getText(
            self, "Correction", "Motif de la correction (obligatoire) :"
        )
        return motif if accepte else None

    def _demander_titre_onglet(self, actuel: str) -> str | None:
        titre, accepte = QInputDialog.getText(
            self, "Renommer l'onglet", "Titre de l'onglet :", text=actuel
        )
        return titre if accepte else None

    def _confirmer(self, titre: str, question: str) -> bool:
        reponse = QMessageBox.question(self, titre, question)
        return reponse == QMessageBox.StandardButton.Yes

    # --- Archive et page ouvertes -------------------------------------------------------

    def installer(self, archive: Archive) -> None:
        """Change d'archive : aucune page n'est ouverte."""
        self.archive = archive
        self.page = None
        self._minuteur.stop()
        self.pile.setCurrentWidget(self.vide)

    def demander_nouvelle_page(self) -> None:
        """Demande les informations d'une page, puis la crée et l'ouvre."""
        if self.archive is None or not self.peut_quitter_la_page():
            return
        description = self._decrire_nouvelle_page()
        if description is not None:
            self.creer_page(description)

    def creer_page(self, description: DescriptionPage) -> bool:
        """Crée une page libre avec un premier onglet de notes, puis l'ouvre."""
        try:
            if description.machine is not None:
                self.archive.declarer_machine(description.machine)
            page = nouvelle_page(
                self.archive,
                description.titre,
                description.date_mesure,
                description.auteur,
                description.machine,
                description.tags,
                onglets=self._premiers_onglets(description.gabarit),
                gabarit=description.gabarit,
            )
            self.archive.creer_page(page)
        except (*_ERREURS_ENREGISTREMENT, FileExistsError) as erreur:
            self.afficher_erreur(message_erreur(erreur))
            return False
        self.page_modifiee.emit(page.id)
        self._charger(self.archive.lire_page(page.id))
        return True

    def demander_duplication(self, id_page: str) -> bool:
        """Duplique une page selon les choix de l'utilisateur, puis ouvre la copie."""
        if self.archive is None or not self.peut_quitter_la_page():
            return False
        try:
            choix = self._decrire_copie(self.archive.lire_page(id_page))
            if choix is None:
                return False
            copie = self.archive.dupliquer_page(
                id_page,
                choix.titre,
                choix.date_mesure,
                choix.auteur,
                choix.avec_valeurs,
            )
        except _ERREURS_ENREGISTREMENT as erreur:
            self.afficher_erreur(message_erreur(erreur))
            return False
        self.page_modifiee.emit(copie.id)
        self._charger(self.archive.lire_page(copie.id))
        return True

    def _premiers_onglets(self, reference: str | None) -> list[Onglet]:
        """Les onglets d'une nouvelle page : des notes, et ce que son gabarit attend.

        Viennent les notes, qui expliquent la méthode, puis les données à saisir, et enfin
        les ajustements et les graphes qui en découlent.
        """
        onglets: list[Onglet] = []
        if reference is None:
            return [creer_onglet("notes", nouvel_id_onglet(()))]
        gabarit = self.archive.lire_gabarit(reference)
        variables = gabarit.variables

        def ajouter_prevus(classe: type) -> None:
            for prevu in gabarit.onglets:
                if isinstance(prevu, classe):
                    onglets.append(
                        onglet_depuis_gabarit(prevu, nouvel_id_onglet(onglets))
                    )

        ajouter_prevus(NotesPrevues)
        if not onglets:
            onglets.append(creer_onglet("notes", nouvel_id_onglet(())))

        def ajouter(nom_type: str, titre: str | None = None) -> None:
            onglet = creer_onglet(nom_type, nouvel_id_onglet(onglets))
            onglets.append(onglet.model_copy(update={"titre": titre or onglet.titre}))

        if any(
            isinstance(v, (VariableScalaire, VariableIdentifiant)) for v in variables
        ):
            ajouter("scalaires")
        for variable in variables:
            if isinstance(variable, VariableTableau):
                ajouter("tableau", variable.nom)
        # Une série DICOM attendue a sa place dans son onglet DICOM, pas dans les fichiers.
        series = {
            a.nom
            for prevu in gabarit.onglets
            if isinstance(prevu, DicomPrevu)
            for a in prevu.attendus
        }
        if any(
            isinstance(v, VariableFichier) and v.nom not in series for v in variables
        ):
            ajouter("fichiers")
        ajouter_prevus(DicomPrevu)
        ajouter_prevus(AjustementPrevu)
        ajouter_prevus(GraphePrevu)
        return onglets

    def ouvrir_page(self, id_page: str) -> bool:
        """Ouvre une page existante, après avoir enregistré la page en cours."""
        if self.archive is None or not self.peut_quitter_la_page():
            return False
        try:
            self._charger(self.archive.lire_page(id_page))
        except _ERREURS_ENREGISTREMENT as erreur:
            self.afficher_erreur(
                f"Page « {id_page} » illisible : {message_erreur(erreur)}"
            )
            return False
        return True

    def recharger(self) -> None:
        """Relit la page ouverte, après une reprise qui a pu la changer sur le disque."""
        if self.page is None:
            return
        try:
            self._charger(self.archive.lire_page(self.page.id))
        except _ERREURS_ENREGISTREMENT:
            self.installer(self.archive)

    def page_supprimee(self, id_page: str) -> None:
        """Referme la page si c'est celle qui vient d'être supprimée."""
        if self.page is not None and self.page.id == id_page:
            self.installer(self.archive)

    def _charger(self, page: Page) -> None:
        """Affiche une page, sans considérer cet affichage comme une modification."""
        self._minuteur.stop()
        self._etat_lu = self.archive.etat_page(page.id)
        page = self._etat_lu.page
        self._chargement = True
        self.page = page
        self.pieces.charger(self.archive, page, self._pieces_affichees)
        self.identifiant.setText(page.id)
        self.champ_titre.setText(page.titre)
        self.champ_description.setText(page.description)
        self.champ_tags.setText(", ".join(page.tags))
        self.champ_date.setDateTime(_en_qdatetime(page.date_mesure))

        remplir_liste_machines(self.champ_machine, self.archive, page.machine)

        while self.onglets.count():
            editeur = self.onglets.widget(0)
            self.onglets.removeTab(0)
            editeur.deleteLater()
        self.gabarit = self._lire_gabarit(page)
        for onglet in page.onglets:
            self._ajouter_editeur(onglet)
        if self.gabarit is not None and page.statut == "brouillon":
            for editeur in self.editeurs():
                editeur.noter_gabarit(self.gabarit, preremplir=True)
        self.pile.setCurrentWidget(self.edition)
        self._chargement = False
        self._actualiser_etat()

    def _lire_gabarit(self, page: Page) -> Gabarit | None:
        """Le gabarit de la page. S'il manque, l'archive refusera d'enregistrer en le disant."""
        if page.gabarit is None:
            return None
        try:
            return self.archive.lire_gabarit(page.gabarit)
        except (ValueError, KeyError, OSError):
            return None

    def _ajouter_editeur(self, onglet: object) -> EditeurOnglet:
        editeur = creer_editeur(onglet, self.page)
        editeur.attacher_pieces(self.pieces)
        editeur.charger(self.archive)
        if self.gabarit is not None:
            editeur.noter_gabarit(self.gabarit, preremplir=False)
        editeur.modifie.connect(self._sur_modification)
        editeur.mesure_proposee.connect(self.ajouter_mesure_proposee)
        editeur.valeurs_importees.connect(self.ajouter_valeurs_importees)
        editeur.capture_proposee.connect(self.ajouter_capture)
        editeur.tableau_propose.connect(self.ajouter_tableau_propose)
        if isinstance(editeur, EditeurScalaires):
            editeur.import_avec_tableau.connect(self._importer_dans_un_nouveau_tableau)
        if isinstance(editeur, EditeurTableau):
            editeur.decroissance_demandee.connect(self.demander_decroissance_colonne)
        logo = onglet.type if onglet.type in types_connus() else "inconnu"
        self.onglets.addTab(editeur, onglet.titre or onglet.type, logo)
        return editeur

    def demander_decroissance_colonne(self, colonne: str) -> bool:
        """Corrige la décroissance de toute une colonne, depuis le clic droit du tableau.

        Le calcul va dans l'onglet de calculs, créé s'il n'existe pas. On reste sur le tableau,
        où la colonne calculée apparaît.
        """
        depart = self.onglets.currentWidget()
        self.enregistrer_maintenant()
        tableau, nom = colonne.split(".", 1)
        if nom not in tableaux_tracables(self.page).get(tableau, ()):
            self.afficher_erreur(
                f"La colonne « {colonne} » n'est pas encore enregistrée : compléter d'abord "
                "le tableau."
            )
            return False
        formule = choisir_decroissance(self.page, self, colonne)
        if formule is None:
            return False
        calculs = next(
            (e for e in self.editeurs() if isinstance(e, EditeurCalculs)), None
        ) or self.ajouter_onglet("calculs")
        calculs.ajouter_decroissance(formule)
        self.enregistrer_maintenant()
        self.onglets.setCurrentWidget(depart)
        return True

    def _pieces_affichees(self) -> list[str]:
        """Les pièces jointes que les onglets affichent : elles ne peuvent pas être retirées."""
        return [
            chemin
            for editeur in self.editeurs()
            for chemin in editeur.valeur().pieces_jointes_referencees()
        ]

    def editeurs(self) -> list[EditeurOnglet]:
        """Les éditeurs d'onglets, dans l'ordre affiché."""
        return [self.onglets.widget(i) for i in range(self.onglets.count())]

    def _page_saisie(self) -> Page:
        """Construit la page telle qu'elle est à l'écran, en vérifiant ses règles."""
        date_mesure = date_saisie_vers_mesure(
            self.champ_date.dateTime().toPython(), self.page.date_mesure
        )
        return modifier_champs(
            self.page,
            titre=self.champ_titre.text().strip(),
            description=self.champ_description.text(),
            tags=decouper_tags(self.champ_tags.text()),
            date_mesure=date_mesure,
            machine=self.champ_machine.currentText().strip() or None,
            onglets=[editeur.valeur() for editeur in self.editeurs()],
            pieces_jointes=self.pieces.pieces,
            mesures=fusionner_grandeurs(
                self.page.mesures,
                [nom for e in self.editeurs() for nom in e.grandeurs_possedees()],
                [grandeur for e in self.editeurs() for grandeur in e.grandeurs()],
            ),
        )

    def saisies_incompletes(self) -> list[str]:
        """Ce qu'il manque dans les onglets : ces saisies ne sont pas enregistrées."""
        conflits = [
            f"le nom « {nom} » est déjà utilisé dans cette page"
            for nom in self._conflits()
        ]
        return (
            conflits
            + [erreur for editeur in self.editeurs() for erreur in editeur.erreurs()]
            + self._ecarts_bloquants()
        )

    def _ecarts_du_gabarit(self) -> list[Ecart]:
        if self.page is None or self.gabarit is None:
            return []
        try:
            return verifier_conformite(self._page_saisie(), self.gabarit)
        except ValidationError:
            return verifier_conformite(self.page, self.gabarit)

    def _ecarts_bloquants(self) -> list[str]:
        """Les erreurs de saisie par rapport au gabarit : la page ne s'enregistre pas."""
        return [e.message for e in self._ecarts_du_gabarit() if e.probleme != "absente"]

    def reste_a_remplir(self) -> list[str]:
        """Ce que le gabarit attend encore, avec les unités : rien pour une page libre."""
        if self.gabarit is None:
            return []
        reste = [
            decrire_attendu(self.gabarit, ecart.variable)
            for ecart in self._ecarts_du_gabarit()
            if ecart.probleme == "absente"
        ]
        attendus = {v.nom for v in self.gabarit.variables}
        vides = [nom for e in self.editeurs() for nom in e.tableaux_vides()]
        presents = {g.nom for g in (self.page.mesures if self.page else ())}
        reste += [
            f"{nom} (lignes du tableau)"
            for nom in vides
            if nom in attendus and nom in presents
        ]
        reste += [
            f"{colonne} (colonne du tableau)"
            for e in self.editeurs()
            for colonne in e.colonnes_attendues_vides()
        ]
        return reste

    def _afficher_reste(self) -> None:
        self.reste.setVisible(self.page is not None and self.page.gabarit is not None)
        if self.page is None or self.page.gabarit is None:
            return
        if self.gabarit is None:
            self.reste.setText(
                f"Gabarit {self.page.gabarit} introuvable dans l'archive."
            )
            return
        reste = self.reste_a_remplir()
        self.reste.setText(
            f"Gabarit {self.gabarit.reference} · à remplir : {' ; '.join(reste)}"
            if reste
            else f"Gabarit {self.gabarit.reference} · tout est rempli"
        )

    def _conflits(self) -> list[str]:
        """Noms qui écraseraient une autre grandeur : rien n'est enregistré dans ce cas.

        L'identifiant d'une pièce jointe partage l'espace des noms de la page.
        """
        if self.page is None:
            return []
        possedees = [nom for e in self.editeurs() for nom in e.grandeurs_possedees()]
        nouvelles = [grandeur for e in self.editeurs() for grandeur in e.grandeurs()]
        conflits = conflits_de_noms(self.page.mesures, possedees, nouvelles)
        noms = {g.nom for g in self.page.mesures if g.nom not in possedees}
        noms |= {g.nom for g in nouvelles}
        vus: set[str] = set()
        for piece in self.pieces.pieces:
            identifiant = piece.identifiant
            if identifiant and (identifiant in noms or identifiant in vus):
                if identifiant not in conflits:
                    conflits.append(identifiant)
            vus.add(identifiant)
        return conflits

    def modifications_en_attente(self) -> bool:
        """Indique si l'écran diffère de la page enregistrée, ou s'il est invalide."""
        if self.page is None:
            return False
        if self.saisies_incompletes():
            return True
        if any(editeur.tableau_modifie() for editeur in self.editeurs()):
            return True
        try:
            return self._page_saisie() != self.page
        except ValidationError:
            return True

    def _sur_modification(self) -> None:
        if self._chargement or self.page is None:
            return
        self._actualiser_etat()
        if self.page.statut == "brouillon" and self._erreur_de_saisie() is None:
            # Une ligne incomplète ne retarde pas l'enregistrement des autres.
            self._minuteur.start()
        else:
            self._minuteur.stop()

    def _erreur_de_saisie(self) -> str | None:
        try:
            self._page_saisie()
        except ValidationError as erreur:
            return message_erreur(erreur)
        return None

    def _actualiser_etat(self) -> None:
        if self.page is None:
            return
        self._afficher_reste()
        brouillon = self.page.statut == "brouillon"
        attente = self.modifications_en_attente()
        erreur = self._erreur_de_saisie()
        incompletes = self.saisies_incompletes()
        for editeur in self.editeurs():
            editeur.noter_saisies_incompletes(incompletes)
            # Le point d'alerte : une saisie à corriger, ou ce qui attend encore sa valeur.
            self.onglets.noter_alerte(
                editeur, bool(editeur.erreurs() or editeur.prevus_sans_valeur())
            )
        self.bouton_valider.setVisible(brouillon)
        self.bouton_corriger.setVisible(not brouillon)
        # Annuler n'apparaît que s'il y a quelque chose à annuler.
        self.bouton_annuler.setVisible(not brouillon and attente)
        self.bouton_corriger.setEnabled(attente and erreur is None and not incompletes)
        self.bouton_annuler.setEnabled(attente)
        self.bouton_valider.setEnabled(erreur is None and not incompletes)

        statut = f"Statut : {self.page.statut}"
        if erreur is not None:
            self.etat.setText(f"{statut} · Non enregistré : {erreur}")
        elif incompletes:
            self.etat.setText(f"{statut} · À compléter : {incompletes[0]}")
        elif brouillon:
            suite = "enregistrement en attente…" if attente else "enregistré"
            self.etat.setText(f"{statut} · {suite}")
        elif attente:
            self.etat.setText(f"{statut} · modifications à enregistrer avec un motif")
        else:
            self.etat.setText(f"{statut} · toute modification demandera un motif")

    # --- Enregistrement -----------------------------------------------------------------

    def _ecrire(self, page: Page, motif: str | None = None) -> bool:
        """Écrit la page. Une erreur est expliquée, et l'écran garde la saisie."""
        try:
            if page.machine is not None:
                self.archive.declarer_machine(page.machine)
            tableaux = {
                nom: donnees
                for editeur in self.editeurs()
                for nom, donnees in editeur.donnees_tableaux().items()
            }
            self.archive.modifier_page(
                page, motif=motif, tableaux=tableaux, depuis=self._etat_lu
            )
            self._etat_lu = self.archive.etat_page(page.id)
            self.page = self._etat_lu.page
        except _ERREURS_ENREGISTREMENT as erreur:
            self.afficher_erreur(message_erreur(erreur))
            self._actualiser_etat()
            return False
        # Ces pièces viennent de l'archive : ce n'est pas une saisie à enregistrer.
        self._chargement = True
        self.pieces.reprendre(self.page.pieces_jointes)
        self._chargement = False
        for editeur in self.editeurs():
            editeur.enregistre(self.page)
        self._actualiser_etat()
        self.page_modifiee.emit(page.id)
        return True

    def enregistrer_maintenant(self) -> bool:
        """Enregistre un brouillon sans attendre. Une page validée n'est pas concernée."""
        self._minuteur.stop()
        if self.page is None or self.page.statut != "brouillon":
            return True
        if self._conflits() or self._ecarts_bloquants():
            self._actualiser_etat()
            return False
        try:
            page = self._page_saisie()
        except ValidationError:
            return False
        if page == self.page and not any(e.tableau_modifie() for e in self.editeurs()):
            return True
        return self._ecrire(page)

    def demander_correction(self) -> bool:
        """Demande un motif, puis enregistre la correction d'une page validée."""
        if self.saisies_incompletes():
            self.afficher_erreur(self.saisies_incompletes()[0])
            return False
        try:
            page = self._page_saisie()
        except ValidationError as erreur:
            self.afficher_erreur(message_erreur(erreur))
            return False
        motif = self._demander_motif()
        if motif is None:
            return False
        if not self._ecrire(page, motif):
            return False
        self._charger(self.page)
        return True

    def demander_gabarit(self) -> bool:
        """Crée un gabarit à partir de la page, sans changer la page elle-même."""
        if self.page is None:
            return False
        self.enregistrer_maintenant()
        try:
            gabarit = self._choisir_gabarit()
            if gabarit is None:
                return False
            self.archive.enregistrer_gabarit(gabarit)
        except (*_ERREURS_ENREGISTREMENT, FileExistsError) as erreur:
            self.afficher_erreur(message_erreur(erreur))
            return False
        self.etat.setText(f"Gabarit {gabarit.reference} créé.")
        return True

    def demander_fiche(self) -> None:
        """Enregistre un brouillon, puis demande la vue d'ensemble de la page."""
        if self.page is not None:
            self.enregistrer_maintenant()
            self.fiche_demandee.emit(self.page.id)

    def annuler_modifications(self) -> None:
        """Revient à la dernière version enregistrée."""
        if self.page is not None:
            self.recharger()

    def demander_validation(self) -> bool:
        """Enregistre le brouillon, demande confirmation, puis valide la page."""
        if self.page is None or not self.enregistrer_maintenant():
            return False
        reste = self.reste_a_remplir()
        if reste:
            self.afficher_erreur(
                "Le gabarit attend encore, avant de valider : " + " ; ".join(reste)
            )
            return False
        question = (
            "Une fois validée, cette page ne se modifiera plus que par une correction "
            "motivée. Valider ?"
        )
        prevus = [nom for e in self.editeurs() for nom in e.prevus_sans_valeur()]
        if prevus:
            question = f"Restent sans valeur : {', '.join(prevus)}.\n\n{question}"
        if not self._confirmer("Valider la page", question):
            return False
        try:
            page = self.archive.valider_page(self.page.id, depuis=self._etat_lu)
        except _ERREURS_ENREGISTREMENT as erreur:
            self.afficher_erreur(message_erreur(erreur))
            return False
        self._charger(page)
        self.page_modifiee.emit(page.id)
        return True

    def peut_quitter_la_page(self) -> bool:
        """Enregistre un brouillon, ou demande quoi faire des modifications en attente."""
        if self.page is None:
            return True
        if self.page.statut == "brouillon":
            self.enregistrer_maintenant()
        if not self.modifications_en_attente():
            return True
        return self._confirmer(
            "Modifications non enregistrées",
            "Cette page a des modifications qui ne sont pas enregistrées. Les abandonner ?",
        )

    # --- Onglets ------------------------------------------------------------------------

    def _remplir_menu_ajouter(self) -> None:
        self.menu_ajouter.clear()
        for declaration in types_disponibles():
            action = self.menu_ajouter.addAction(declaration.libelle)
            action.triggered.connect(
                lambda _coche=False, nom=declaration.nom_type: self.ajouter_onglet(nom)
            )

    def ajouter_mesure_proposee(self, mesure: Scalaire) -> None:
        """Ajoute une mesure à l'onglet de scalaires, en le créant s'il n'existe pas."""
        scalaires = next(
            (e for e in self.editeurs() if isinstance(e, EditeurScalaires)), None
        )
        if scalaires is None:
            scalaires = self.ajouter_onglet("scalaires")
        scalaires.ajouter_mesure(mesure)
        self.onglets.setCurrentWidget(scalaires)

    def ajouter_valeurs_importees(
        self, valeurs: Sequence[ValeurImportee], montrer: bool
    ) -> None:
        """Range les valeurs d'un import dans un onglet de scalaires, créé s'il n'existe pas."""
        courant = self.onglets.currentWidget()
        scalaires = (
            courant
            if isinstance(courant, EditeurScalaires)
            else next(
                (e for e in self.editeurs() if isinstance(e, EditeurScalaires)), None
            )
        )
        if scalaires is None:
            scalaires = self.ajouter_onglet("scalaires")
        pris = {grandeur.nom for grandeur in self.page.mesures}
        pris.update(nom for e in self.editeurs() for nom in e.noms_utilises())
        scalaires.ajouter_valeurs_importees(valeurs, pris)
        self.onglets.setCurrentWidget(scalaires if montrer else courant)

    def _importer_dans_un_nouveau_tableau(
        self, resultat: ResultatImport, source: Path
    ) -> None:
        """Depuis un onglet de scalaires, un tableau importé reçoit son propre onglet."""
        self.ajouter_onglet("tableau").appliquer_resultat(resultat, source)

    def ajouter_capture(self, photo: PhotoAnnotee) -> None:
        """Range une capture dans le premier onglet de notes, créé s'il n'existe pas."""
        courant = self.onglets.currentWidget()
        notes = next((e for e in self.editeurs() if isinstance(e, EditeurNotes)), None)
        if notes is None:
            notes = self.ajouter_onglet("notes")
        notes.ajouter_photo(photo)
        self.onglets.setCurrentWidget(courant)

    def ajouter_tableau_propose(self, proposition: TableauPropose) -> None:
        """Range des résultats dans un nouvel onglet de tableau, et trace leur graphe.

        Le tableau est enregistré tout de suite : un graphe ne montre que des colonnes
        enregistrées. On reste sur l'onglet d'où viennent les résultats.
        """
        depart = self.onglets.currentWidget()
        tableau = self.ajouter_onglet("tableau")
        if not tableau.appliquer_grille(proposition.grille, proposition.origine):
            return
        tableau.champ_nom.setText(proposition.nom)
        self.onglets.setTabText(self.onglets.indexOf(tableau), proposition.titre)
        tableau.renommer(proposition.titre)
        if proposition.graphe_x is not None and self.enregistrer_maintenant():
            onglets = [editeur.valeur() for editeur in self.editeurs()]
            graphe = self._ajouter_editeur(
                OngletGraphes(
                    id=nouvel_id_onglet(onglets),
                    type="graphes",
                    titre=f"Graphe {proposition.titre}",
                    reglages=ReglagesGraphe(
                        tableau=proposition.nom,
                        x=proposition.graphe_x,
                        y=proposition.graphe_y,
                        barres=False,
                    ),
                )
            )
            graphe.modifie.emit()
            self._sur_modification()
        self.onglets.setCurrentWidget(depart)

    def ajouter_onglet(self, nom_type: str) -> EditeurOnglet:
        """Ajoute un onglet vide à la page et l'affiche."""
        onglets = [editeur.valeur() for editeur in self.editeurs()]
        editeur = self._ajouter_editeur(
            creer_onglet(nom_type, nouvel_id_onglet(onglets))
        )
        self.onglets.setCurrentWidget(editeur)
        self._sur_modification()
        return editeur

    def demander_retrait_onglet(self, position: int) -> bool:
        """Retire un onglet après confirmation. Les grandeurs de la page restent."""
        editeur = self.onglets.widget(position)
        question = (
            f"Retirer l'onglet « {self.onglets.tabText(position)} » ? Son texte sera retiré "
            "de la page mais restera lisible dans l'historique. Les mesures et les pièces "
            "jointes restent."
        )
        if not self._confirmer("Retirer l'onglet", question):
            return False
        self.onglets.removeTab(position)
        editeur.deleteLater()
        self._sur_modification()
        return True

    def demander_renommage_onglet(self, position: int) -> bool:
        """Renomme un onglet."""
        if position < 0:
            return False
        titre = self._demander_titre_onglet(self.onglets.tabText(position))
        if titre is None or not titre.strip():
            return False
        self.onglets.setTabText(position, titre.strip())
        self.onglets.widget(position).renommer(titre.strip())
        return True
