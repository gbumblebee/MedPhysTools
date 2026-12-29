"""Fenêtre principale de MedPhysSuivi : la liste des machines, et le tableau de bord."""

from collections.abc import Callable, Sequence
from pathlib import Path

from medphystools.interface import theme
from medphystools.interface.messages import message_erreur
from medphystools.interface.ramasse_miettes import assurer_ramasse_miettes_principal
from medphystools.interface.theme import appliquer_theme
from PySide6.QtCore import QPoint
from PySide6.QtGui import QAction, QActionGroup, QCloseEvent, QKeySequence
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from medphyssuivi.extraits import CacheExtraits
from medphyssuivi.interface import preferences
from medphyssuivi.interface.dialogue_machine import DialogueMachine
from medphyssuivi.interface.liste_machines import ListeMachines
from medphyssuivi.interface.tableau_de_bord import TableauDeBord
from medphyssuivi.registre import (
    Machine,
    Registre,
    ajouter_machine,
    creer_registre,
    lire_registre,
    modifier_machine,
    retirer_machine,
)

_FILTRE = "Registre des machines (*.toml)"


class FenetreSuivi(QMainWindow):
    """La fenêtre de MedPhysSuivi."""

    def __init__(self, cache: CacheExtraits | None = None) -> None:
        super().__init__()
        # Les cahiers se lisent dans d'autres fils : voir `ramasse_miettes`.
        assurer_ramasse_miettes_principal()
        self.setWindowTitle("MedPhysSuivi")
        self.resize(1200, 800)
        self.registre: Registre | None = None

        self.titre = QLabel("MedPhysSuivi")
        self.titre.setObjectName("titre")
        self.etat = QLabel("Ouvrir ou créer un registre des machines : menu Fichier.")
        self.etat.setObjectName("discret")
        self.bouton_actualiser = QPushButton("Actualiser")
        self.bouton_actualiser.setToolTip("Relit le registre et les cahiers (F5).")
        self.bouton_actualiser.clicked.connect(self.actualiser)
        textes = QVBoxLayout()
        textes.addWidget(self.titre)
        textes.addWidget(self.etat)
        entete = QHBoxLayout()
        entete.addLayout(textes, stretch=1)
        self.bouton_ouvrir = QPushButton("Tableau de bord")
        self.bouton_ouvrir.setObjectName("principal")
        self.bouton_ouvrir.setToolTip(
            "Les cartes de contrôle de la machine choisie (double-clic)."
        )
        self.bouton_ouvrir.clicked.connect(self.ouvrir_machine)
        entete.addWidget(self.bouton_actualiser)
        entete.addWidget(self.bouton_ouvrir)

        self.liste = ListeMachines(cache)
        self.liste.avancement.connect(self._montrer_avancement)
        self.liste.choix_change.connect(self._actualiser_actions)
        self.liste.menu_demande.connect(self._ouvrir_menu_machine)
        self.liste.ouverture_demandee.connect(self.ouvrir_machine)
        accueil = QWidget()
        disposition = QVBoxLayout(accueil)
        disposition.setContentsMargins(0, 0, 0, 0)
        disposition.addLayout(entete)
        disposition.addWidget(self.liste, stretch=1)
        self.tableau = TableauDeBord(self.liste.cache)
        self.tableau.retour_demande.connect(self.revenir_a_la_liste)
        self.tableau.etat_relu.connect(self.liste.remplacer_etat)
        self.pages = QStackedWidget()
        self.pages.addWidget(accueil)
        self.pages.addWidget(self.tableau)
        contenu = QWidget()
        QVBoxLayout(contenu).addWidget(self.pages)
        self.setCentralWidget(contenu)
        self._creer_menus()
        self._actualiser_actions()

    # --- Menus ------------------------------------------------------------------------------

    def _action(
        self,
        texte: str,
        fonction: Callable[[], object],
        raccourci: QKeySequence | QKeySequence.StandardKey | None = None,
    ) -> QAction:
        action = QAction(texte, self)
        action.triggered.connect(lambda _coche=False: fonction())
        if raccourci is not None:
            action.setShortcut(raccourci)
        return action

    def _creer_menus(self) -> None:
        fichier = self.menuBar().addMenu("&Fichier")
        self.action_actualiser = self._action(
            "Actualiser", self.actualiser, QKeySequence("F5")
        )
        fichier.addActions(
            [
                self._action(
                    "Ouvrir un registre…",
                    self.demander_registre,
                    QKeySequence.StandardKey.Open,
                ),
                self._action("Nouveau registre…", self.demander_nouveau_registre),
                self.action_actualiser,
            ]
        )
        fichier.addSeparator()
        fichier.addAction(
            self._action("Quitter", self.close, QKeySequence.StandardKey.Quit)
        )

        self.menu_machine = self.menuBar().addMenu("&Machine")
        self.action_ouvrir = self._action("Tableau de bord", self.ouvrir_machine)
        self.action_ajouter = self._action("Ajouter une machine…", self.demander_ajout)
        self.action_modifier = self._action("Modifier…", self.demander_modification)
        self.action_retirer = self._action(
            "Retirer du registre…", self.demander_retrait
        )
        self.menu_machine.addActions(
            [
                self.action_ouvrir,
                self.action_ajouter,
                self.action_modifier,
                self.action_retirer,
            ]
        )

        affichage = self.menuBar().addMenu("&Affichage")
        groupe = QActionGroup(self)
        for nom, libelle in theme.NOMS_THEMES.items():
            action = QAction(f"Thème {libelle.lower()}", self, checkable=True)
            action.setChecked(nom == theme.NOM)
            action.triggered.connect(lambda _c=False, n=nom: self.choisir_theme(n))
            groupe.addAction(action)
            affichage.addAction(action)

    def choisir_theme(self, nom: str) -> None:
        appliquer_theme(QApplication.instance(), nom)
        preferences.retenir("theme", nom)

    def _ouvrir_menu_machine(self, position: QPoint) -> None:
        menu = QMenu(self)
        menu.addActions(self.menu_machine.actions())
        menu.exec(position)

    def _actualiser_actions(self) -> None:
        ouvert = self.registre is not None
        # Sur le tableau de bord, le registre ne se modifie pas.
        en_liste = not self.sur_tableau()
        choisie = en_liste and self.liste.machine_choisie() is not None
        self.bouton_ouvrir.setEnabled(choisie)
        self.action_ouvrir.setEnabled(choisie)
        self.bouton_actualiser.setEnabled(ouvert)
        self.action_actualiser.setEnabled(ouvert)
        self.action_ajouter.setEnabled(ouvert and en_liste)
        self.action_modifier.setEnabled(choisie)
        self.action_retirer.setEnabled(choisie)

    # --- Questions, remplacées dans les tests --------------------------------------------------

    def afficher_erreur(self, message: str) -> None:
        QMessageBox.critical(self, "MedPhysSuivi", message)

    def _confirmer(self, question: str) -> bool:
        reponse = QMessageBox.question(self, "MedPhysSuivi", question)
        return reponse == QMessageBox.StandardButton.Yes

    def _decrire_machine(self, machine: Machine | None) -> Machine | None:
        dialogue = DialogueMachine(self.registre, machine, self)
        if dialogue.exec() == QDialog.DialogCode.Accepted:
            return dialogue.machine()
        return None

    # --- Registre -----------------------------------------------------------------------------

    def demander_registre(self) -> None:
        chemin, _ = QFileDialog.getOpenFileName(
            self, "Ouvrir un registre", filter=_FILTRE
        )
        if chemin:
            self.ouvrir_registre(Path(chemin))

    def demander_nouveau_registre(self) -> None:
        chemin, _ = QFileDialog.getSaveFileName(
            self, "Nouveau registre", "machines.toml", _FILTRE
        )
        if not chemin:
            return
        site, accepte = QInputDialog.getText(
            self, "Nouveau registre", "Nom du site ou de l'hôpital :"
        )
        if accepte:
            self.creer_registre(Path(chemin), site.strip())

    def creer_registre(self, chemin: Path, site: str) -> bool:
        try:
            creer_registre(chemin, site)
        except (OSError, ValueError) as erreur:
            self.afficher_erreur(message_erreur(erreur))
            return False
        return self.ouvrir_registre(chemin)

    def ouvrir_registre(self, chemin: Path) -> bool:
        """Lit un registre et affiche ses machines. Une erreur garde l'affichage actuel."""
        try:
            registre = lire_registre(chemin)
        except (OSError, ValueError) as erreur:
            self.afficher_erreur(message_erreur(erreur))
            return False
        self._installer(registre)
        preferences.retenir("dernier_registre", str(chemin))
        return True

    # --- Tableau de bord ----------------------------------------------------------------------

    def sur_tableau(self) -> bool:
        return self.pages.currentWidget() is self.tableau

    def ouvrir_machine(self) -> None:
        """Montre les cartes de contrôle de la machine choisie."""
        machine = self.liste.machine_choisie()
        if machine is None or self.registre is None:
            return
        self.pages.setCurrentWidget(self.tableau)
        self.tableau.ouvrir(self.registre, machine)
        self._actualiser_actions()

    def revenir_a_la_liste(self) -> None:
        self.tableau.fermer()
        self.pages.setCurrentIndex(0)
        self._actualiser_actions()

    def _installer(self, registre: Registre) -> None:
        if self.sur_tableau():
            self.revenir_a_la_liste()
        self.registre = registre
        self.titre.setText(registre.site or registre.chemin.stem)
        self.titre.setToolTip(str(registre.chemin))
        self.liste.afficher(registre)
        self._actualiser_actions()

    def actualiser(self) -> bool:
        """Relit ce qui est affiché : le tableau de bord, ou le registre et ses cahiers."""
        if self.sur_tableau():
            self.tableau.actualiser()
            return True
        return self.registre is not None and self.ouvrir_registre(self.registre.chemin)

    def _montrer_avancement(self, lues: int, total: int) -> None:
        if total == 0:
            self.etat.setText("Aucune machine : menu Machine > Ajouter une machine.")
        elif lues < total:
            self.etat.setText(f"Lecture des cahiers : {lues} sur {total}…")
        else:
            self.etat.setText(f"{total} machine(s).")

    # --- Machines -----------------------------------------------------------------------------

    def demander_ajout(self) -> bool:
        machine = self._decrire_machine(None)
        if machine is None:
            return False
        chemin = self.registre.chemin
        return self._modifier(lambda: ajouter_machine(chemin, machine), machine.nom)

    def demander_modification(self) -> bool:
        ancienne = self.liste.machine_choisie()
        nouvelle = None if ancienne is None else self._decrire_machine(ancienne)
        if nouvelle is None or nouvelle == ancienne:
            return False
        chemin = self.registre.chemin
        return self._modifier(
            lambda: modifier_machine(chemin, ancienne, nouvelle), nouvelle.nom
        )

    def demander_retrait(self) -> bool:
        machine = self.liste.machine_choisie()
        if machine is None or not self._confirmer(
            f"Retirer « {machine.nom} » du registre ? Son cahier n'est pas touché."
        ):
            return False
        chemin = self.registre.chemin
        return self._modifier(lambda: retirer_machine(chemin, machine))

    def _modifier(self, changement: Callable[[], Registre], choisir: str = "") -> bool:
        try:
            registre = changement()
        except (OSError, ValueError) as erreur:
            self.afficher_erreur(message_erreur(erreur))
            return False
        self._installer(registre)
        if choisir:
            self.liste.choisir(choisir)
        return True

    def closeEvent(self, evenement: QCloseEvent) -> None:  # noqa: N802 - nom imposé par Qt
        self.liste.arreter()
        self.tableau.fermer()
        super().closeEvent(evenement)


def demarrer(arguments: Sequence[str]) -> FenetreSuivi:
    """Crée la fenêtre, avec le registre donné ou le dernier ouvert."""
    fenetre = FenetreSuivi()
    if arguments:
        fenetre.ouvrir_registre(Path(arguments[0]).expanduser())
        return fenetre
    retenu = preferences.lire("dernier_registre")
    if retenu is not None:
        try:
            fenetre._installer(lire_registre(retenu))
        except (OSError, ValueError) as erreur:
            # Au démarrage, un partage débranché s'explique sans boîte de dialogue.
            fenetre.etat.setText(message_erreur(erreur))
    return fenetre
