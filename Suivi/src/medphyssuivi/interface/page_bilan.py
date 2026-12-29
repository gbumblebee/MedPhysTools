"""Préparation d'un bilan de suivi : un commentaire sous chaque carte, puis le PDF.

Les commentaires sont gardés à mesure dans un brouillon. La lecture des cahiers, la composition
du PDF et l'enregistrement se font dans un fil Python séparé.
"""

import contextlib
import tempfile
import threading
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from medphystools import Archive
from medphystools.disque import chemin_affichable
from medphystools.interface import theme
from medphystools.interface.messages import message_erreur
from PySide6.QtCore import QObject, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from medphyssuivi.bilan import (
    Bilan,
    Brouillon,
    Commentaire,
    GrandeurDuBilan,
    SectionBilan,
    constater,
    garder_brouillon,
    lire_brouillon,
    nettoyer_commentaire,
    periode_tracee,
    preparer_section,
    signature,
    signer,
)
from medphyssuivi.bilan_enregistrement import BilanEnregistre, enregistrer_bilan
from medphyssuivi.bilan_latex import composer
from medphyssuivi.extraits import CacheExtraits
from medphyssuivi.interface import preferences
from medphyssuivi.interface.carte import VueCarte
from medphyssuivi.interface.choix_periode import ChoixPeriode
from medphyssuivi.registre import Machine, Registre, examiner_cahier
from medphyssuivi.series import SeriesMachine, lire_series

DELAI_BROUILLON_MS = 1500
_HAUTEUR_COMMENTAIRE = 90


@dataclass(frozen=True)
class MachineLue:
    """Une machine du bilan : ses séries et son brouillon, ou la raison de leur absence."""

    machine: Machine
    archive: Archive | None = None
    series: SeriesMachine | None = None
    brouillon: Brouillon = Brouillon()
    probleme: str = ""
    brouillon_perdu: str = ""


def _lire_machine(
    registre: Registre, machine: Machine, cache: CacheExtraits
) -> MachineLue:
    """Lit une machine. Une erreur est expliquée, sans empêcher les autres."""
    try:
        cahier = examiner_cahier(registre, machine)
        if cahier.archive is None:
            return MachineLue(machine, probleme=cahier.probleme)
        series = lire_series(cahier.archive, cache)
        brouillon, perdu = Brouillon(), ""
        try:
            brouillon = lire_brouillon(cahier.archive)
        except ValueError as erreur:
            perdu = str(erreur)
        return MachineLue(
            machine, cahier.archive, series, brouillon, cahier.probleme, perdu
        )
    except Exception as erreur:  # noqa: BLE001 - affichée à la place des cartes
        return MachineLue(
            machine, probleme=f"Lecture impossible : {message_erreur(erreur)}"
        )


class _Signaux(QObject):
    """Résultats des fils de travail. Le jeton écarte ceux d'un bilan refermé."""

    lu = Signal(int, object)
    fini = Signal(int, object, object)
    brouillon_refuse = Signal(str)


class BlocGrandeur(QWidget):
    """Une carte de contrôle et son commentaire."""

    modifie = Signal()

    def __init__(
        self,
        grandeur: GrandeurDuBilan,
        commentaire: Commentaire | None,
        retenue: bool,
        auteur: Callable[[], str],
    ) -> None:
        super().__init__()
        self.grandeur = grandeur
        self.commentaire = commentaire
        self._auteur = auteur
        self.case = QCheckBox("Dans le bilan")
        self.case.setChecked(retenue)
        self.case.setToolTip("Une grandeur non retenue est nommée dans le bilan.")
        self.carte = VueCarte(grandeur.serie, grandeur.suivie, grandeur.decision)
        # Les décisions se prennent sur le tableau de bord.
        self.carte.bouton_reglages.hide()
        self.carte.bouton_historique.hide()
        self.champ = QPlainTextEdit(commentaire.texte if commentaire else "")
        self.champ.setPlaceholderText(f"Commentaire : {grandeur.libelle}")
        self.champ.setFixedHeight(_HAUTEUR_COMMENTAIRE)
        self.champ.setTabChangesFocus(True)
        self.signature = QLabel()
        self.signature.setObjectName("discret")
        self.signature.setTextFormat(Qt.TextFormat.PlainText)
        disposition = QVBoxLayout(self)
        disposition.addWidget(self.case)
        disposition.addWidget(self.carte)
        disposition.addWidget(self.champ)
        disposition.addWidget(self.signature)
        self.case.toggled.connect(self._sur_case)
        self.champ.textChanged.connect(self._sur_texte)
        self._montrer()

    def _montrer(self) -> None:
        self.champ.setEnabled(self.case.isChecked())
        self.signature.setText(signature(self.commentaire) if self.commentaire else "")

    def _sur_case(self) -> None:
        self._montrer()
        self.modifie.emit()

    def _sur_texte(self) -> None:
        # Seule la personne qui change le texte le signe.
        self.commentaire = nettoyer_commentaire(
            self.champ.toPlainText(), self._auteur()
        )
        self._montrer()
        self.modifie.emit()


class PageBilan(QWidget):
    """Les cartes retenues d'une ou plusieurs machines, chacune avec son commentaire."""

    retour_demande = Signal()

    def __init__(self, cache: CacheExtraits) -> None:
        super().__init__()
        self.cache = cache
        self.registre: Registre | None = None
        self.machines: tuple[Machine, ...] = ()
        self.lues: list[MachineLue] = []
        self.blocs: dict[tuple[str, str], BlocGrandeur] = {}
        self._jeton = 0
        self._occupe = False
        self._a_garder: set[str] = set()
        self._apercus: list[tempfile.TemporaryDirectory] = []
        # Un seul fil : les brouillons s'écrivent dans l'ordre.
        self._ecrivain = ThreadPoolExecutor(max_workers=1)
        self._signaux = _Signaux()
        self._signaux.lu.connect(self._sur_lecture)
        self._signaux.fini.connect(self._sur_fin)
        self._signaux.brouillon_refuse.connect(self._sur_brouillon_refuse)
        self._minuterie = QTimer(self)
        self._minuterie.setSingleShot(True)
        self._minuterie.setInterval(DELAI_BROUILLON_MS)
        self._minuterie.timeout.connect(self.garder)
        theme.annonceur().change.connect(self.tracer)

        self.bouton_retour = QPushButton("← Retour")
        self.bouton_retour.clicked.connect(self.retour_demande)
        self.titre = QLabel("Bilan de suivi")
        self.titre.setObjectName("titre")
        self.titre.setTextFormat(Qt.TextFormat.PlainText)
        self.etat = QLabel()
        self.etat.setObjectName("discret")
        self.etat.setTextFormat(Qt.TextFormat.PlainText)
        self.bouton_apercu = QPushButton("Aperçu du PDF")
        self.bouton_apercu.setToolTip("Compose le PDF et l'ouvre, sans rien écrire.")
        self.bouton_apercu.clicked.connect(self.montrer_apercu)
        self.bouton_enregistrer = QPushButton("Enregistrer dans le cahier…")
        self.bouton_enregistrer.setObjectName("principal")
        self.bouton_enregistrer.clicked.connect(self.enregistrer)
        entete = QHBoxLayout()
        entete.addWidget(self.bouton_retour)
        entete.addSpacing(8)
        entete.addWidget(self.titre)
        entete.addSpacing(8)
        entete.addWidget(self.etat, stretch=1)
        entete.addWidget(self.bouton_apercu)
        entete.addWidget(self.bouton_enregistrer)

        self.choix_periode = ChoixPeriode()
        self.choix_periode.change.connect(self.tracer)
        self.champ_auteur = QLineEdit(preferences.lire("auteur") or "")
        self.champ_auteur.setPlaceholderText("Votre nom")
        self.champ_auteur.setMaximumWidth(260)
        options = QHBoxLayout()
        options.addWidget(QLabel("Période"))
        options.addWidget(self.choix_periode)
        options.addSpacing(16)
        options.addWidget(QLabel("Auteur"))
        options.addWidget(self.champ_auteur)
        options.addStretch()

        self.zone = QScrollArea()
        self.zone.setWidgetResizable(True)
        disposition = QVBoxLayout(self)
        disposition.setContentsMargins(0, 0, 0, 0)
        disposition.addLayout(entete)
        disposition.addLayout(options)
        disposition.addWidget(self.zone, stretch=1)
        self._montrer([])

    # --- Questions, remplacées dans les tests ---------------------------------------------------

    def afficher_erreur(self, message: str) -> None:
        QMessageBox.critical(self, "MedPhysSuivi", message)

    def informer(self, message: str) -> None:
        QMessageBox.information(self, "MedPhysSuivi", message)

    def _confirmer(self, question: str) -> bool:
        reponse = QMessageBox.question(self, "MedPhysSuivi", question)
        return reponse == QMessageBox.StandardButton.Yes

    def _choisir_dossier(self) -> str:
        return QFileDialog.getExistingDirectory(
            self, "Dossier du PDF complet, toutes machines réunies"
        )

    def _ouvrir_fichier(self, fichier: Path) -> bool:
        return QDesktopServices.openUrl(QUrl.fromLocalFile(str(fichier)))

    # --- Lecture ------------------------------------------------------------------------------

    def ouvrir(
        self,
        registre: Registre,
        machines: Sequence[Machine],
        periode: ChoixPeriode | None = None,
    ) -> None:
        """Commence le bilan de ces machines, ou reprend leur brouillon."""
        self.registre, self.machines = registre, tuple(machines)
        self.titre.setText(
            f"Bilan de suivi : {machines[0].nom}"
            if len(machines) == 1
            else f"Bilan de suivi : {len(machines)} machines"
        )
        self.champ_auteur.setText(preferences.lire("auteur") or "")
        if periode is not None:
            self.choix_periode.reprendre(periode)
        self._montrer([])
        self.etat.setText("Lecture…")
        jeton = self._commencer()
        cache = self.cache

        def travailler() -> None:
            # Un brouillon tout juste quitté finit d'abord de s'écrire.
            lues = [_lire_machine(registre, m, cache) for m in machines]
            with contextlib.suppress(RuntimeError):
                self._signaux.lu.emit(jeton, lues)

        def lancer() -> None:
            threading.Thread(target=travailler, daemon=True).start()

        self._ecrivain.submit(lancer)

    def au_repos(self) -> bool:
        return not self._occupe

    def fermer(self) -> None:
        """Quitte le bilan ; le brouillon reste."""
        self.garder()
        self._jeton += 1
        self._occupe = False
        self._montrer([])

    def arreter(self) -> None:
        """Avant de fermer le programme : attend que le brouillon soit écrit."""
        self.fermer()
        self._ecrivain.shutdown(wait=True)
        for dossier in self._apercus:
            dossier.cleanup()

    def _commencer(self) -> int:
        self._jeton += 1
        self._occupe = True
        self._activer()
        return self._jeton

    def _sur_lecture(self, jeton: int, lues: list[MachineLue]) -> None:
        if jeton != self._jeton:
            return
        self._occupe = False
        self._montrer(lues)
        repris = any(lue.brouillon != Brouillon() for lue in lues)
        self.etat.setText("Brouillon repris." if repris else "")

    # --- Affichage ----------------------------------------------------------------------------

    def _montrer(self, lues: list[MachineLue]) -> None:
        self.lues = lues
        self.blocs = {}
        contenu = QWidget()
        disposition = QVBoxLayout(contenu)
        for lue in lues:
            if len(lues) > 1:
                nom = QLabel(lue.machine.nom)
                nom.setObjectName("titre")
                nom.setTextFormat(Qt.TextFormat.PlainText)
                disposition.addWidget(nom)
            section = self._section_complete(lue)
            messages = [lue.probleme] if section is None else [*section.a_signaler]
            if lue.brouillon_perdu:
                messages.append(lue.brouillon_perdu)
            if section is not None and not section.grandeurs:
                messages.append(
                    "Aucune grandeur affichée : les choisir sur le tableau de bord."
                )
            if any(messages):
                avertissement = QLabel("\n".join(messages))
                avertissement.setObjectName("alerte")
                avertissement.setTextFormat(Qt.TextFormat.PlainText)
                avertissement.setWordWrap(True)
                disposition.addWidget(avertissement)
            for grandeur in section.grandeurs if section else ():
                nom = grandeur.serie.nom
                bloc = BlocGrandeur(
                    grandeur,
                    lue.brouillon.commentaires.get(nom),
                    nom not in lue.brouillon.non_retenues,
                    lambda: self.champ_auteur.text(),
                )
                bloc.modifie.connect(
                    lambda m=lue.machine.nom: self._sur_modification(m)
                )
                self.blocs[lue.machine.nom, nom] = bloc
                disposition.addWidget(bloc)
        disposition.addStretch()
        self.zone.setWidget(contenu)  # l'ancien contenu est détruit par Qt
        self._activer()
        self.tracer()

    @staticmethod
    def _section_complete(lue: MachineLue) -> SectionBilan | None:
        if lue.series is None:
            return None
        return preparer_section(
            lue.machine, lue.archive, lue.series, probleme=lue.probleme
        )

    def _activer(self) -> None:
        pret = not self._occupe and bool(self.blocs)
        self.bouton_apercu.setEnabled(pret)
        self.bouton_enregistrer.setEnabled(pret)
        self.zone.setEnabled(not self._occupe)
        self.choix_periode.setEnabled(not self._occupe)
        self.champ_auteur.setEnabled(not self._occupe)

    def tracer(self) -> None:
        """Redessine les cartes, toutes avec la même période en abscisse."""
        grandeurs = tuple(bloc.grandeur for bloc in self.blocs.values())
        if not grandeurs:
            return
        section = SectionBilan(self.lues[0].machine, self.lues[0].archive, grandeurs)
        choisie = self.choix_periode.periode()
        periode = periode_tracee(Bilan("", "", (section,), choisie))
        for bloc in self.blocs.values():
            bloc.carte.tracer(periode)
            # Comme dans le PDF : l'état à la fin de la période.
            bloc.carte.montrer_niveau(constater(bloc.grandeur, choisie).niveau)

    # --- Brouillon ----------------------------------------------------------------------------

    def _sur_modification(self, machine: str) -> None:
        self._a_garder.add(machine)
        self._minuterie.start()

    def _brouillon(self, lue: MachineLue) -> Brouillon:
        """Ce qui est à l'écran, et les commentaires de grandeurs qui n'y sont plus."""
        blocs = {
            nom: bloc
            for (machine, nom), bloc in self.blocs.items()
            if machine == lue.machine.nom
        }
        commentaires = {
            nom: c for nom, c in lue.brouillon.commentaires.items() if nom not in blocs
        }
        for nom, bloc in blocs.items():
            if bloc.commentaire is not None:
                commentaires[nom] = bloc.commentaire
        non_retenues = lue.brouillon.non_retenues - set(blocs)
        non_retenues |= {n for n, bloc in blocs.items() if not bloc.case.isChecked()}
        return Brouillon(commentaires, frozenset(non_retenues))

    def garder(self) -> None:
        """Écrit les brouillons modifiés, sans attendre."""
        self._minuterie.stop()
        for lue in self.lues:
            if lue.machine.nom in self._a_garder and lue.archive is not None:
                self._ecrire(garder_brouillon, lue.archive, self._brouillon(lue))
        self._a_garder.clear()

    def _ecrire(self, fonction: Callable[..., None], *arguments: object) -> None:
        def ecrire() -> None:
            try:
                fonction(*arguments)
            except Exception as erreur:  # noqa: BLE001 - montrée dans l'en-tête
                with contextlib.suppress(RuntimeError):
                    self._signaux.brouillon_refuse.emit(message_erreur(erreur))

        self._ecrivain.submit(ecrire)

    def _sur_brouillon_refuse(self, message: str) -> None:
        self.etat.setText(f"Le brouillon n'a pas pu être écrit. {message}")

    # --- PDF et enregistrement ------------------------------------------------------------------

    def bilan(self) -> Bilan:
        """Le bilan tel qu'il est à l'écran. Une machine sans grandeur retenue n'y est pas."""
        sections = []
        for lue in self.lues:
            if lue.series is None:
                continue
            brouillon = self._brouillon(lue)
            section = preparer_section(
                lue.machine,
                lue.archive,
                lue.series,
                brouillon.commentaires,
                brouillon.non_retenues,
                lue.probleme,
            )
            if section.grandeurs:
                sections.append(section)
        return signer(
            Bilan(
                self.registre.site,
                self.champ_auteur.text(),
                tuple(sections),
                self.choix_periode.periode(),
            )
        )

    @staticmethod
    def mise_en_page() -> Path | None:
        retenue = preferences.lire("mise_en_page_bilan")
        return Path(retenue) if retenue else None

    def _preparer(self) -> Bilan | None:
        """Le bilan, ou None après avoir expliqué ce qui manque."""
        if self._occupe:
            return None
        bilan = self.bilan()
        if not bilan.sections:
            self.afficher_erreur("Aucune grandeur n'est retenue dans ce bilan.")
            return None
        if not bilan.auteur:
            self.afficher_erreur("Écrire le nom de l'auteur.")
            self.champ_auteur.setFocus()
            return None
        preferences.retenir("auteur", bilan.auteur)
        self.garder()
        return bilan

    def montrer_apercu(self) -> None:
        bilan = self._preparer()
        if bilan is None:
            return
        # Gardé jusqu'à la fermeture : le lecteur de PDF peut encore le lire.
        dossier = tempfile.TemporaryDirectory(
            prefix="medphyssuivi_apercu_", ignore_cleanup_errors=True
        )
        self._apercus.append(dossier)
        mise_en_page = self.mise_en_page()
        self.etat.setText("Composition du PDF…")
        self._travailler(
            lambda: composer(bilan, Path(dossier.name) / "bilan", mise_en_page),
            daemon=True,
        )

    def enregistrer(self) -> None:
        bilan = self._preparer()
        if bilan is None:
            return
        export = None
        if len(self.machines) > 1:
            choisi = self._choisir_dossier()
            if not choisi:
                return
            export = Path(choisi)
        if not self._confirmer(self._question(bilan, export)):
            return
        mise_en_page = self.mise_en_page()
        self.etat.setText("Enregistrement…")
        # Le brouillon finit de s'écrire avant d'être effacé par l'enregistrement.
        brouillon_ecrit = self._ecrivain.submit(lambda: None)

        def ecrire() -> BilanEnregistre:
            brouillon_ecrit.result()
            return enregistrer_bilan(bilan, mise_en_page, export)

        self._travailler(ecrire, daemon=False)
        # Rester là jusqu'au résultat : il faut savoir si le bilan est dans le cahier.
        self.bouton_retour.setEnabled(False)

    def _question(self, bilan: Bilan, export: Path | None) -> str:
        """Ce qui va être écrit, et ce qui manque : rien n'est bloqué."""
        noms = [s.machine.nom for s in bilan.sections]
        parties = [
            f"Créer la page « {bilan.titre} », en brouillon, dans "
            f"le cahier de « {' », « '.join(noms)} » ?"
        ]
        if export is not None:
            parties.append(f"Le PDF complet ira dans « {chemin_affichable(export)} ».")
        absentes = [m.nom for m in self.machines if m.nom not in noms]
        if absentes:
            parties.append(
                "Absente(s) du bilan, faute de grandeur retenue ou lisible : "
                f"{', '.join(absentes)}."
            )
        if bilan.sans_commentaire:
            parties.append(
                "Sans commentaire :\n- " + "\n- ".join(bilan.sans_commentaire)
            )
        return "\n\n".join(parties)

    def _travailler(self, fonction: Callable[[], object], daemon: bool) -> None:
        jeton = self._commencer()

        def travailler() -> None:
            resultat, erreur = None, None
            try:
                resultat = fonction()
            except Exception as e:  # noqa: BLE001 - montrée à l'utilisateur
                erreur = e
            with contextlib.suppress(RuntimeError):
                self._signaux.fini.emit(jeton, resultat, erreur)

        # Fermer la fenêtre n'interrompt pas un enregistrement : le programme l'attend.
        threading.Thread(target=travailler, daemon=daemon).start()

    def _sur_fin(self, jeton: int, resultat: object, erreur: Exception | None) -> None:
        self.bouton_retour.setEnabled(True)
        if jeton != self._jeton:
            return
        self._occupe = False
        self._activer()
        self.etat.setText("")
        if erreur is not None:
            self.afficher_erreur(message_erreur(erreur))
        elif isinstance(resultat, BilanEnregistre):
            self._conclure(resultat)
        else:
            if resultat.avertissements:
                self.etat.setText(" ".join(resultat.avertissements))
            if not self._ouvrir_fichier(resultat.pdf):
                self.afficher_erreur("Aucun logiciel n'a pu ouvrir le PDF.")

    def _conclure(self, resultat: BilanEnregistre) -> None:
        """Dit ce qui est écrit. S'il reste des cahiers en échec, eux seuls restent à l'écran."""
        faites = [p.machine.nom for p in resultat.pages if not p.erreur]
        echecs = [p for p in resultat.pages if p.erreur]
        parties = []
        if faites:
            parties.append(
                f"Bilan enregistré en brouillon dans le cahier de "
                f"« {' », « '.join(faites)} »."
            )
        if resultat.export is not None:
            parties.append(f"PDF complet : {chemin_affichable(resultat.export)}")
        parties += resultat.avertissements
        if not echecs:
            self.informer("\n\n".join(parties))
            self.retour_demande.emit()
            return
        parties += [f"{p.machine.nom} : non enregistré. {p.erreur}" for p in echecs]
        self.afficher_erreur("\n\n".join(parties))
        if faites:
            self.ouvrir(self.registre, [p.machine for p in echecs])


class DialogueMachines(QDialog):
    """Choisit les machines d'un bilan."""

    def __init__(
        self,
        registre: Registre,
        choisie: Machine | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Préparer un bilan de suivi")
        self.setMinimumSize(460, 380)
        self._machines = registre.machines
        texte = QLabel(
            "Chaque cahier reçoit une page avec sa seule machine. Avec plusieurs machines, "
            "un PDF complet est aussi enregistré dans un dossier à choisir."
        )
        texte.setWordWrap(True)
        self.liste = QListWidget()
        for machine in self._machines:
            ligne = QListWidgetItem(f"{machine.nom} ({machine.service})")
            ligne.setFlags(ligne.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            coche = Qt.CheckState.Checked if machine == choisie else None
            ligne.setCheckState(coche or Qt.CheckState.Unchecked)
            self.liste.addItem(ligne)
        self.boutons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        self.boutons.button(QDialogButtonBox.StandardButton.Ok).setText("Préparer")
        self.boutons.button(QDialogButtonBox.StandardButton.Cancel).setText("Annuler")
        self.boutons.accepted.connect(self.accept)
        self.boutons.rejected.connect(self.reject)
        disposition = QVBoxLayout(self)
        disposition.addWidget(texte)
        disposition.addWidget(self.liste)
        disposition.addWidget(self.boutons)
        self.liste.itemChanged.connect(self._verifier)
        self._verifier()

    def machines(self) -> list[Machine]:
        return [
            machine
            for rang, machine in enumerate(self._machines)
            if self.liste.item(rang).checkState() == Qt.CheckState.Checked
        ]

    def _verifier(self) -> None:
        bouton = self.boutons.button(QDialogButtonBox.StandardButton.Ok)
        bouton.setEnabled(bool(self.machines()))
