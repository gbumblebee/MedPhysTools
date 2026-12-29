"""Tableau de bord d'une machine : une carte de contrôle par grandeur affichée.

La lecture du cahier et l'enregistrement d'une décision se font dans un fil Python séparé.
Une décision est toujours suivie d'une relecture : l'écran montre ce qui est dans le cahier.
"""

import contextlib
import html
import threading
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime, time, timedelta
from pathlib import Path

from medphystools import Archive
from medphystools.disque import chemin_affichable
from medphystools.interface import theme
from medphystools.interface.messages import message_erreur
from PySide6.QtCore import QDate, QObject, QPoint, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDateEdit,
    QDialog,
    QHBoxLayout,
    QLabel,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from medphyssuivi.dessin import (
    COULEURS,
    SYMBOLES,
    Periode,
    decrire_point,
    etendue,
)
from medphyssuivi.enregistrement import Choix, enregistrer_choix
from medphyssuivi.etat import LIBELLES, EtatMachine, Niveau, etat_de
from medphyssuivi.extraits import CacheExtraits
from medphyssuivi.interface.carte import VueCarte
from medphyssuivi.interface.dialogues_reglages import (
    DialogueDecision,
    DialogueGrandeurs,
    DialogueHistorique,
    DialogueReglages,
)
from medphyssuivi.registre import Machine, Registre, examiner_cahier
from medphyssuivi.reglages import Reglages, designer, tracer
from medphyssuivi.retour import NotebookLance, commande_notebook, rapports_du_point
from medphyssuivi.series import Point, SeriesMachine, lire_series

# Libellé, et nombre de jours jusqu'à aujourd'hui ; None pour tout, 0 pour un choix de dates.
PERIODES = (
    ("Toutes les mesures", None),
    ("12 derniers mois", 365),
    ("3 dernières années", 1096),
    ("5 dernières années", 1826),
    ("Du… au…", 0),
)
_AVERTISSEMENTS_MONTRES = 4
# Le temps de constater que MedPhysNotebook s'est bien lancé.
DELAI_LANCEMENT_MS = 5000


@dataclass(frozen=True)
class Lecture:
    """Le résultat d'une lecture : les séries, ou la raison de leur absence."""

    archive: Archive | None = None
    probleme: str = ""
    series: SeriesMachine | None = None


class _Signaux(QObject):
    """Résultats des fils de travail. Le jeton écarte ceux d'une machine refermée."""

    lu = Signal(int, object, str)


class TableauDeBord(QWidget):
    """Les cartes de contrôle d'une machine, leurs filtres et leurs réglages."""

    retour_demande = Signal()
    etat_relu = Signal(object)

    def __init__(self, cache: CacheExtraits) -> None:
        super().__init__()
        self.cache = cache
        self.registre: Registre | None = None
        self.machine: Machine | None = None
        self.lecture = Lecture()
        self.cartes: dict[str, VueCarte] = {}
        self._jeton = 0
        self._occupe = False
        self._signaux = _Signaux()
        self._signaux.lu.connect(self._sur_lecture)
        theme.annonceur().change.connect(self._sur_theme)

        self.bouton_retour = QPushButton("← Machines")
        self.bouton_retour.clicked.connect(self.retour_demande)
        self.titre = QLabel()
        self.titre.setObjectName("titre")
        self.titre.setTextFormat(Qt.TextFormat.PlainText)
        self.etat = QLabel()
        self.etat.setObjectName("discret")
        self.bouton_grandeurs = QPushButton("Grandeurs à afficher…")
        self.bouton_grandeurs.clicked.connect(self.demander_grandeurs)
        entete = QHBoxLayout()
        entete.addWidget(self.bouton_retour)
        entete.addSpacing(8)
        entete.addWidget(self.titre)
        entete.addSpacing(8)
        entete.addWidget(self.etat, stretch=1)
        entete.addWidget(self.bouton_grandeurs)

        self.avertissements = QLabel()
        self.avertissements.setObjectName("alerte")
        self.avertissements.setTextFormat(Qt.TextFormat.PlainText)
        self.avertissements.setWordWrap(True)
        self.message = QLabel()
        self.message.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        self.message.setWordWrap(True)
        self._pile = QWidget()
        self._disposition_cartes = QVBoxLayout(self._pile)
        self._disposition_cartes.addWidget(self.message)
        self._disposition_cartes.addStretch()
        self.zone = QScrollArea()
        self.zone.setWidgetResizable(True)
        self.zone.setWidget(self._pile)
        disposition = QVBoxLayout(self)
        disposition.setContentsMargins(0, 0, 0, 0)
        disposition.addLayout(entete)
        disposition.addLayout(self._creer_filtres())
        disposition.addWidget(self.avertissements)
        disposition.addWidget(self.zone, stretch=1)

    def _creer_filtres(self) -> QHBoxLayout:
        self.filtre_periode = QComboBox()
        for libelle, jours in PERIODES:
            self.filtre_periode.addItem(libelle, jours)
        aujourd_hui = QDate.currentDate()
        self.filtre_debut = QDateEdit(aujourd_hui.addYears(-1))
        self.filtre_fin = QDateEdit(aujourd_hui)
        for champ in (self.filtre_debut, self.filtre_fin):
            champ.setCalendarPopup(True)
            champ.setDisplayFormat("dd/MM/yyyy")
            champ.hide()
            champ.dateChanged.connect(self.filtrer)
        self.filtre_script = QComboBox()
        self.filtre_script.addItem("Tous les scripts", None)
        self.filtre_hors_limites = QCheckBox("Hors limites seulement")
        self.filtre_hors_limites.setToolTip(
            "Garde les grandeurs dont la dernière mesure dépasse 2σ, 3σ ou la tolérance."
        )
        self.filtre_periode.currentIndexChanged.connect(self.filtrer)
        self.filtre_script.currentIndexChanged.connect(self.filtrer)
        self.filtre_hors_limites.toggled.connect(self.filtrer)
        legende = QLabel(
            "   ".join(
                f"<font color='{COULEURS[n]}'>{SYMBOLES[n]}</font> {html.escape(LIBELLES[n])}"
                for n in sorted(Niveau, key=lambda n: (n is Niveau.NON_JUGE, n))
            )
            + "   ○ historique   ✕ exclu"
        )
        legende.setObjectName("discret")
        ligne = QHBoxLayout()
        for champ in (
            self.filtre_periode,
            self.filtre_debut,
            self.filtre_fin,
            self.filtre_script,
            self.filtre_hors_limites,
        ):
            ligne.addWidget(champ)
        ligne.addStretch()
        ligne.addWidget(legende)
        return ligne

    # --- Questions, remplacées dans les tests ---------------------------------------------------

    def afficher_erreur(self, message: str) -> None:
        QMessageBox.critical(self, "MedPhysSuivi", message)

    def _accepte(self, dialogue: QDialog) -> bool:
        return dialogue.exec() == QDialog.DialogCode.Accepted

    # --- Lecture ------------------------------------------------------------------------------

    def ouvrir(self, registre: Registre, machine: Machine) -> None:
        """Affiche une machine : son cahier se lit en arrière-plan."""
        self.registre, self.machine = registre, machine
        self.titre.setText(machine.nom)
        self._montrer(Lecture())
        self.message.setText("Lecture du cahier…")
        self.message.show()
        self.actualiser(rapide=True)

    def actualiser(self, rapide: bool = False) -> None:
        """Relit le cahier. Sans `rapide`, retrouve aussi les fichiers changés à la main."""
        if self.machine is not None and not self._occupe:
            self._travailler(None, rapide)

    def au_repos(self) -> bool:
        return not self._occupe

    def fermer(self) -> None:
        """Quitte la machine : une lecture en cours sera ignorée."""
        self._jeton += 1
        self._occupe = False
        self.machine = None
        self._activer()

    def _travailler(self, ecrire: Callable[[], object] | None, rapide: bool) -> None:
        """Enregistre si demandé, puis relit, hors du fil de l'interface."""
        self._jeton += 1
        jeton, registre, machine = self._jeton, self.registre, self.machine
        self._occupe = True
        self._activer()
        self.etat.setText("Lecture…" if ecrire is None else "Enregistrement…")

        def travailler() -> None:
            erreur = ""
            if ecrire is not None:
                try:
                    ecrire()
                except Exception as e:  # noqa: BLE001 - montrée, et la relecture suit
                    erreur = f"La décision n'a pas été enregistrée. {message_erreur(e)}"
            try:
                cahier = examiner_cahier(registre, machine)
                lecture = Lecture(cahier.archive, cahier.probleme)
                if cahier.archive is not None:
                    series = lire_series(cahier.archive, self.cache, rapide)
                    lecture = replace(lecture, series=series)
            except Exception as e:  # noqa: BLE001 - affichée à la place des cartes
                lecture = Lecture(probleme=f"Lecture impossible : {message_erreur(e)}")
            # La fenêtre a pu être fermée entre-temps.
            with contextlib.suppress(RuntimeError):
                self._signaux.lu.emit(jeton, lecture, erreur)

        # Fermer la fenêtre n'interrompt pas une écriture : le programme l'attend.
        threading.Thread(target=travailler, daemon=ecrire is None).start()

    def _sur_lecture(self, jeton: int, lecture: Lecture, erreur: str) -> None:
        if jeton != self._jeton:
            return
        self._occupe = False
        self._montrer(lecture)
        if lecture.series is not None:
            self.etat_relu.emit(self.etat_machine())
        if erreur:
            self.afficher_erreur(erreur)

    def etat_machine(self) -> EtatMachine:
        return etat_de(self.machine, self.lecture.probleme, self.lecture.series)

    def _activer(self) -> None:
        """Pendant un travail, l'écran reste lisible mais rien ne se décide."""
        # Revenir à la liste reste permis pendant une lecture.
        self.bouton_grandeurs.setEnabled(
            not self._occupe and self.lecture.series is not None
        )
        for carte in self.cartes.values():
            carte.bouton_reglages.setEnabled(not self._occupe)

    # --- Affichage ----------------------------------------------------------------------------

    def _montrer(self, lecture: Lecture) -> None:
        self.lecture = lecture
        defilement = self.zone.verticalScrollBar().value()
        for carte in self.cartes.values():
            self._disposition_cartes.removeWidget(carte)
            carte.hide()
            carte.deleteLater()
        self.cartes = {}
        problemes = [lecture.probleme] if lecture.probleme else []
        if lecture.series is not None:
            etat = self.etat_machine()
            problemes += etat.avertissements
            self.etat.setText(LIBELLES[etat.niveau])
            nouvelles = len(etat.nouvelles)
            self.bouton_grandeurs.setText(
                "Grandeurs à afficher…"
                + (f" ({nouvelles} nouvelle(s))" if nouvelles else "")
            )
            for nom, serie in lecture.series.series.items():
                decision = lecture.series.en_vigueur(nom)
                if decision is None or not decision.reglages.affichee:
                    continue
                try:
                    suivie = lecture.series.carte(nom)
                except ValueError:
                    continue  # déjà expliqué dans les avertissements
                carte = VueCarte(serie, suivie, decision)
                carte.point_clique.connect(self._ouvrir_menu)
                carte.reglages_demandes.connect(self.demander_reglages)
                carte.historique_demande.connect(self.montrer_decisions)
                self.cartes[nom] = carte
                self._disposition_cartes.insertWidget(
                    self._disposition_cartes.count() - 1, carte
                )
        else:
            self.etat.setText("")
        self._montrer_avertissements(problemes)
        self._remplir_scripts()
        self._activer()
        self.filtrer()
        self._pile.adjustSize()
        self.zone.verticalScrollBar().setValue(defilement)

    def _montrer_avertissements(self, problemes: list[str]) -> None:
        montres = problemes[:_AVERTISSEMENTS_MONTRES]
        if len(problemes) > len(montres):
            montres.append(f"… et {len(problemes) - len(montres)} autre(s).")
        self.avertissements.setText("\n".join(montres))
        self.avertissements.setToolTip("\n".join(problemes))
        self.avertissements.setVisible(bool(problemes))

    def _remplir_scripts(self) -> None:
        choisi = self.filtre_script.currentData()
        scripts = sorted({carte.serie.script for carte in self.cartes.values()})
        self.filtre_script.blockSignals(True)
        self.filtre_script.clear()
        self.filtre_script.addItem("Tous les scripts", None)
        for script in scripts:
            self.filtre_script.addItem(script or "Sans script", script)
        self.filtre_script.setCurrentIndex(max(self.filtre_script.findData(choisi), 0))
        self.filtre_script.blockSignals(False)

    def periode(self) -> Periode | None:
        """La période choisie, None pour toutes les mesures."""
        jours = self.filtre_periode.currentData()
        if jours is None:
            return None
        if jours:
            fin = datetime.combine(datetime.now().date(), time.max)
            return fin - timedelta(days=jours), fin
        debut, fin = self.filtre_debut.date(), self.filtre_fin.date()
        debut, fin = min(debut, fin), max(debut, fin)
        return (
            datetime.combine(debut.toPython(), time.min),
            datetime.combine(fin.toPython(), time.max),
        )

    def filtrer(self) -> None:
        """Applique les filtres. Toutes les cartes gardent la même période en abscisse."""
        dates_choisies = self.filtre_periode.currentData() == 0
        self.filtre_debut.setVisible(dates_choisies)
        self.filtre_fin.setVisible(dates_choisies)
        script = self.filtre_script.currentData()
        hors_limites = self.filtre_hors_limites.isChecked()
        montrees = [
            carte
            for carte in self.cartes.values()
            if (script is None or carte.serie.script == script)
            and (not hors_limites or carte.niveau >= Niveau.ALERTE)
        ]
        periode = self.periode() or etendue([c.serie for c in montrees])
        for carte in self.cartes.values():
            montree = carte in montrees
            carte.setVisible(montree)
            if montree:
                carte.tracer(periode)
        if self.lecture.series is None:
            self.message.setText("Ce cahier n'a pas pu être lu.")
        elif not self.lecture.series.series:
            self.message.setText(
                "Aucune mesure à suivre dans ce cahier : enregistrer des analyses avec "
                "MedPhysAnalysis, ou importer des données historiques."
            )
        elif not self.cartes:
            self.message.setText(
                "Aucune grandeur affichée. Les choisir avec « Grandeurs à afficher… »."
            )
        else:
            self.message.setText("Aucune carte ne correspond aux filtres.")
        self.message.setVisible(not montrees)

    def _sur_theme(self) -> None:
        if self.cartes:
            self._montrer(self.lecture)

    # --- Décisions ----------------------------------------------------------------------------

    def _enregistrer(
        self, choix: list[Choix], dialogue: DialogueDecision, confirmer: bool = False
    ) -> None:
        archive, auteur, motif = self.lecture.archive, dialogue.auteur, dialogue.motif
        self._travailler(
            lambda: enregistrer_choix(
                archive, choix, auteur, motif, self.cache, confirmer
            ),
            rapide=True,
        )

    def _choix(self, nom: str, reglages: Reglages) -> Choix:
        series = self.lecture.series
        return Choix(series.series[nom], reglages, series.en_vigueur(nom))

    def demander_grandeurs(self) -> None:
        series = self.lecture.series
        if self._occupe or series is None:
            return
        dialogue = DialogueGrandeurs(series, self)
        if not self._accepte(dialogue):
            return
        choix = []
        for nom, affichee in dialogue.choix().items():
            try:
                reglages = series.reglages_de(nom)
            except ValueError:
                continue  # unité inconciliable : déjà expliqué
            choix.append(self._choix(nom, replace(reglages, affichee=affichee)))
        self._enregistrer(choix, dialogue)

    def demander_reglages(self, nom: str, depart: int | None = None) -> None:
        """Ouvre les réglages ; `depart` propose un point comme début de la référence."""
        if self._occupe:
            return
        carte = self.cartes[nom]
        reglages, suivie = self.lecture.series.reglages_de(nom), carte.suivie
        if depart is not None:
            reglages = reglages.commencer_a(carte.serie.points[depart])
            suivie = tracer(carte.serie, reglages, None)
        dialogue = DialogueReglages(carte.serie, reglages, suivie, self)
        if self._accepte(dialogue):
            choix = self._choix(nom, dialogue.reglages())
            self._enregistrer([choix], dialogue, dialogue.confirmer)

    def demander_exclusion(self, nom: str, position: int) -> None:
        """Exclut un point, ou le réintègre s'il l'est déjà ; le motif est obligatoire."""
        if self._occupe:
            return
        carte = self.cartes[nom]
        exclu = position in carte.suivie.positions_exclues
        dialogue = DialogueDecision(
            "Réintégrer ce point" if exclu else "Exclure ce point",
            decrire_point(carte.serie, carte.suivie, position)
            + "\n\nLe point reste tracé, et la mesure n'est pas modifiée.",
            motif_obligatoire=True,
            parent=self,
        )
        if not self._accepte(dialogue):
            return
        reglages = self.lecture.series.reglages_de(nom)
        point = carte.serie.points[position]
        if exclu:
            reglages = reglages.reintegrer(designer(point))
        else:
            reglages = reglages.exclure(point, dialogue.motif)
            # Le motif est déjà dans la description de l'exclusion.
            dialogue.champ_motif.clear()
        self._enregistrer([self._choix(nom, reglages)], dialogue)

    def montrer_decisions(self, nom: str) -> None:
        decisions = self.lecture.series.reglages.get(nom, ())
        serie = self.cartes[nom].serie
        DialogueHistorique(serie.libelle or nom, decisions, self).exec()

    def menu_du_point(self, nom: str, position: int) -> QMenu:
        """Les actions possibles sur un point."""
        carte = self.cartes[nom]
        exclu = position in carte.suivie.positions_exclues
        menu = QMenu(self)
        point = carte.serie.points[position]
        entete = menu.addAction(f"{point.date:%d/%m/%Y} : {point.valeur:.5g}")
        entete.setEnabled(False)
        menu.addSeparator()
        self._ajouter_retour(menu, point)
        menu.addSeparator()
        debut = menu.addAction("Commencer la référence ici…")
        debut.setEnabled(not exclu and not self._occupe)
        debut.triggered.connect(lambda: self.demander_reglages(nom, position))
        exclusion = menu.addAction(
            "Réintégrer ce point…" if exclu else "Exclure ce point…"
        )
        exclusion.setEnabled(not self._occupe)
        exclusion.triggered.connect(lambda: self.demander_exclusion(nom, position))
        return menu

    # --- Retour au contrôle ---------------------------------------------------------------------

    def _ajouter_retour(self, menu: QMenu, point: Point) -> None:
        """Le rapport du contrôle, et sa page dans le cahier."""
        rapports = rapports_du_point(self.lecture.archive, point)
        if len(rapports.fichiers) > 1:
            choix = menu.addMenu("Ouvrir le rapport de CQ")
            for fichier in rapports.fichiers:
                choix.addAction(fichier.name).triggered.connect(
                    lambda _coche=False, f=fichier: self.ouvrir_rapport(f)
                )
        else:
            raison = f" ({rapports.raison})" if rapports.raison else ""
            action = menu.addAction(f"Ouvrir le rapport de CQ{raison}")
            action.setEnabled(bool(rapports.fichiers))
            if rapports.fichiers:
                action.triggered.connect(
                    lambda: self.ouvrir_rapport(rapports.fichiers[0])
                )
        cahier = menu.addAction("Ouvrir le cahier de labo")
        cahier.triggered.connect(lambda: self.ouvrir_cahier(point.page))

    def _ouvrir_fichier(self, fichier: Path) -> bool:
        return QDesktopServices.openUrl(
            QUrl.fromLocalFile(chemin_affichable(fichier.absolute()))
        )

    def ouvrir_rapport(self, fichier: Path) -> None:
        """Ouvre un PDF avec le logiciel du système."""
        if not self._ouvrir_fichier(fichier):
            self.afficher_erreur(
                f"Aucun logiciel n'a pu ouvrir « {chemin_affichable(fichier)} »."
            )

    def ouvrir_cahier(self, id_page: str) -> None:
        """Lance MedPhysNotebook à la page d'un contrôle."""
        try:
            lance = NotebookLance(commande_notebook(self.lecture.archive, id_page))
        except OSError as erreur:
            self.afficher_erreur(
                f"MedPhysNotebook ne se lance pas. {message_erreur(erreur)}"
            )
            return
        self.etat.setText("MedPhysNotebook se lance…")
        QTimer.singleShot(DELAI_LANCEMENT_MS, self, lambda: self._verifier(lance))

    def _verifier(self, lance: NotebookLance) -> None:
        """Un Notebook arrêté dès son lancement ne laisserait rien à l'écran."""
        if self.lecture.series is not None and not self._occupe:
            self.etat.setText(LIBELLES[self.etat_machine().niveau])
        erreur = lance.erreur()
        if erreur:
            self.afficher_erreur(erreur)

    def _ouvrir_menu(self, nom: str, position: int, ou: QPoint) -> None:
        menu = self.menu_du_point(nom, position)
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        menu.popup(ou)
