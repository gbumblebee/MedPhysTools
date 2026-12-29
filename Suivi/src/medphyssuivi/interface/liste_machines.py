"""Liste des machines du site, groupées par service, avec leur état.

La liste s'affiche tout de suite ; les cahiers sont lus en arrière-plan et chaque machine se
complète à son tour. Un cahier injoignable ne retarde donc pas les autres.

Ce sont des fils Python et non des QThread : Qt arrête brutalement le programme si un QThread
est détruit pendant son travail, ce que la fermeture d'une fenêtre peut provoquer.
"""

import contextlib
import html
import threading
from collections import deque

from medphystools.interface import theme
from PySide6.QtCore import QObject, QPoint, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QHeaderView,
    QLabel,
    QSplitter,
    QTextBrowser,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from medphyssuivi.dessin import COULEURS
from medphyssuivi.etat import LIBELLES, EtatMachine, Niveau, lire_etat
from medphyssuivi.extraits import CacheExtraits
from medphyssuivi.registre import Machine, Registre

LECTURES_SIMULTANEES = 4
COLONNES = ("Machine", "État", "Dernier contrôle", "Hors limites", "À signaler")
_ROLE_MACHINE = Qt.ItemDataRole.UserRole


class _Signaux(QObject):
    """Résultats des fils de lecture. Le jeton écarte ceux d'une lecture dépassée."""

    lue = Signal(int, object)


def pastille(niveau: Niveau) -> QIcon:
    """Un disque de la couleur d'un état."""
    image = QPixmap(24, 24)
    image.fill(Qt.GlobalColor.transparent)
    peintre = QPainter(image)
    peintre.setRenderHint(QPainter.RenderHint.Antialiasing)
    peintre.setPen(QPen(QColor("white"), 2))  # se détache aussi d'une ligne choisie
    peintre.setBrush(QColor(COULEURS[niveau]))
    peintre.drawEllipse(4, 4, 16, 16)
    peintre.end()
    icone = QIcon(image)
    # Sans cette seconde image, Qt teinte l'icône d'une ligne choisie : l'état se lirait mal.
    icone.addPixmap(image, QIcon.Mode.Selected)
    return icone


class ListeMachines(QWidget):
    """Les machines du registre, et le détail de celle qui est choisie."""

    choix_change = Signal()
    menu_demande = Signal(QPoint)
    ouverture_demandee = Signal()
    avancement = Signal(int, int)

    def __init__(self, cache: CacheExtraits | None = None) -> None:
        super().__init__()
        self.cache = cache or CacheExtraits()
        self.registre: Registre | None = None
        self.etats: dict[str, EtatMachine] = {}
        self._jeton = 0
        self._attendues: set[str] = set()
        self._signaux = _Signaux()
        self._signaux.lue.connect(self._sur_machine_lue)

        self.a_corriger = QLabel()
        self.a_corriger.setObjectName("alerte")
        self.a_corriger.setWordWrap(True)
        self.a_corriger.setTextFormat(Qt.TextFormat.PlainText)
        self.a_corriger.hide()

        self.arbre = QTreeWidget()
        self.arbre.setHeaderLabels(COLONNES)
        self.arbre.setRootIsDecorated(True)
        self.arbre.setUniformRowHeights(True)
        self.arbre.setStyleSheet("QTreeWidget::item { padding: 5px 4px; }")
        self.arbre.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.arbre.customContextMenuRequested.connect(
            lambda p: self.menu_demande.emit(self.arbre.viewport().mapToGlobal(p))
        )
        self.arbre.currentItemChanged.connect(lambda *_: self._sur_choix())
        # `itemActivated` : double-clic, ou touche Entrée.
        self.arbre.itemActivated.connect(self._sur_activation)
        entete = self.arbre.header()
        entete.setStretchLastSection(True)
        for colonne in range(len(COLONNES) - 1):
            entete.setSectionResizeMode(
                colonne, QHeaderView.ResizeMode.ResizeToContents
            )

        self.detail = QTextBrowser()
        separateur = QSplitter(Qt.Orientation.Vertical)
        separateur.addWidget(self.arbre)
        separateur.addWidget(self.detail)
        separateur.setStretchFactor(0, 1)
        separateur.setSizes([520, 240])
        disposition = QVBoxLayout(self)
        disposition.setContentsMargins(0, 0, 0, 0)
        disposition.addWidget(self.a_corriger)
        disposition.addWidget(separateur, stretch=1)

    # --- Contenu ----------------------------------------------------------------------------

    def afficher(self, registre: Registre) -> None:
        """Montre les machines d'un registre et lance la lecture de leurs cahiers.

        Un état déjà connu reste affiché jusqu'à sa nouvelle lecture.
        """
        choisie = self.machine_choisie()
        self.registre = registre
        self.etats = {
            m.nom: self.etats[m.nom]
            for m in registre.machines
            if m.nom in self.etats and self.etats[m.nom].machine == m
        }
        self._montrer_entrees_refusees(registre)
        self._remplir(registre)
        if choisie is not None:
            self.choisir(choisie.nom)
        self._lancer_lecture(registre)

    def _montrer_entrees_refusees(self, registre: Registre) -> None:
        lignes = [
            f"Entrée {r.position} du registre à corriger"
            + (f" (« {r.nom} »)" if r.nom else "")
            + f" : {r.raison}."
            for r in registre.refusees
        ]
        self.a_corriger.setText("\n".join(lignes))
        self.a_corriger.setVisible(bool(lignes))

    def _remplir(self, registre: Registre) -> None:
        self.arbre.clear()
        services: dict[str, QTreeWidgetItem] = {}
        for machine in registre.machines:
            service = services.get(machine.service)
            if service is None:
                service = QTreeWidgetItem([machine.service])
                service.setFlags(Qt.ItemFlag.ItemIsEnabled)
                police = service.font(0)
                police.setBold(True)
                service.setFont(0, police)
                self.arbre.addTopLevelItem(service)
                service.setFirstColumnSpanned(True)
                services[machine.service] = service
            ligne = QTreeWidgetItem([machine.nom])
            ligne.setData(0, _ROLE_MACHINE, machine)
            service.addChild(ligne)
            self._ecrire_etat(ligne, self.etats.get(machine.nom))
        self.arbre.expandAll()

    def lignes(self) -> dict[str, QTreeWidgetItem]:
        """Les lignes des machines, par nom."""
        resultat = {}
        for rang in range(self.arbre.topLevelItemCount()):
            service = self.arbre.topLevelItem(rang)
            for position in range(service.childCount()):
                ligne = service.child(position)
                resultat[ligne.data(0, _ROLE_MACHINE).nom] = ligne
        return resultat

    def _ecrire_etat(self, ligne: QTreeWidgetItem, etat: EtatMachine | None) -> None:
        if etat is None:
            ligne.setText(1, "Lecture…")
            return
        if not etat.accessible:
            textes = ("Cahier inaccessible", "", "", etat.probleme)
            ligne.setIcon(1, QIcon())
        else:
            textes = (
                LIBELLES[etat.niveau],
                ""
                if etat.dernier_controle is None
                else f"{etat.dernier_controle:%d/%m/%Y}",
                str(etat.hors_limites) if etat.grandeurs else "",
                " · ".join(self._a_signaler(etat)),
            )
            ligne.setIcon(1, pastille(etat.niveau))
        gris = QBrush() if etat.accessible else QBrush(QColor(theme.DESACTIVE))
        for colonne, texte in enumerate(textes, start=1):
            ligne.setText(colonne, texte)
        for colonne in range(len(COLONNES)):
            ligne.setForeground(colonne, gris)
        ligne.setToolTip(4, "\n".join((etat.probleme, *etat.avertissements)).strip())

    @staticmethod
    def _a_signaler(etat: EtatMachine) -> list[str]:
        textes = []
        if etat.probleme:
            textes.append("cahier à vérifier")
        non_jugees = sum(g.niveau is Niveau.NON_JUGE for g in etat.grandeurs)
        if non_jugees:
            textes.append(f"{non_jugees} grandeur(s) non jugée(s)")
        if etat.avertissements or any(g.avertissements for g in etat.grandeurs):
            textes.append("avertissements")
        if etat.nouvelles:
            textes.append(f"{len(etat.nouvelles)} grandeur(s) à choisir")
        return textes

    # --- Lecture en arrière-plan --------------------------------------------------------------

    def _lancer_lecture(self, registre: Registre) -> None:
        self._jeton += 1
        jeton = self._jeton
        self._attendues = {m.nom for m in registre.machines}
        self.avancement.emit(0, len(registre.machines))
        restantes = deque(registre.machines)

        def travailler() -> None:
            while jeton == self._jeton:
                try:
                    machine = restantes.popleft()
                except IndexError:
                    return
                etat = lire_etat(registre, machine, self.cache)
                # La fenêtre a pu être fermée entre-temps.
                with contextlib.suppress(RuntimeError):
                    self._signaux.lue.emit(jeton, etat)

        for _ in range(min(LECTURES_SIMULTANEES, len(registre.machines))):
            threading.Thread(target=travailler, daemon=True).start()

    def _sur_machine_lue(self, jeton: int, etat: EtatMachine) -> None:
        if jeton != self._jeton:
            return
        nom = etat.machine.nom
        self.etats[nom] = etat
        self._attendues.discard(nom)
        self._ecrire_etat(self.lignes()[nom], etat)
        choisie = self.machine_choisie()
        if choisie is not None and choisie.nom == nom:
            self._montrer_detail()
        total = len(self.registre.machines)
        self.avancement.emit(total - len(self._attendues), total)

    def remplacer_etat(self, etat: EtatMachine) -> None:
        """Met à jour une machine relue par le tableau de bord."""
        ligne = self.lignes().get(etat.machine.nom)
        if ligne is not None and ligne.data(0, _ROLE_MACHINE) == etat.machine:
            self.etats[etat.machine.nom] = etat
            self._ecrire_etat(ligne, etat)
            self._montrer_detail()

    def au_repos(self) -> bool:
        """Indique que toutes les machines ont été lues."""
        return not self._attendues

    def arreter(self) -> None:
        """Abandonne les lectures en attente, à la fermeture."""
        self._jeton += 1

    # --- Machine choisie ----------------------------------------------------------------------

    def machine_choisie(self) -> Machine | None:
        ligne = self.arbre.currentItem()
        return None if ligne is None else ligne.data(0, _ROLE_MACHINE)

    def choisir(self, nom: str) -> None:
        ligne = self.lignes().get(nom)
        if ligne is not None:
            self.arbre.setCurrentItem(ligne)

    def _sur_activation(self, ligne: QTreeWidgetItem) -> None:
        if ligne.data(0, _ROLE_MACHINE) is not None:
            self.ouverture_demandee.emit()

    def _sur_choix(self) -> None:
        self._montrer_detail()
        self.choix_change.emit()

    def _montrer_detail(self) -> None:
        machine = self.machine_choisie()
        etat = None if machine is None else self.etats.get(machine.nom)
        self.detail.setHtml("" if etat is None else detail_html(etat))


def detail_html(etat: EtatMachine) -> str:
    """Le détail d'une machine : ses grandeurs affichées et tout ce qui est à signaler."""
    lignes = [f"<h3>{html.escape(etat.machine.nom)}</h3>"]
    if etat.probleme:
        lignes.append(f"<p><b>{html.escape(etat.probleme)}</b></p>")
    if etat.grandeurs:
        lignes.append("<table cellpadding='4'>")
        for g in sorted(etat.grandeurs, key=lambda g: -g.niveau):
            mesure = (
                ""
                if g.valeur is None or g.date is None
                else f"{g.valeur:.4g} {g.unite} le {g.date:%d/%m/%Y}"
            )
            lignes.append(
                f"<tr><td><font color='{COULEURS[g.niveau]}'>●</font> "
                f"{html.escape(LIBELLES[g.niveau])}</td>"
                f"<td>{html.escape(g.libelle)}</td><td>{html.escape(mesure)}</td></tr>"
            )
        lignes.append("</table>")
    elif etat.accessible:
        lignes.append("<p>Aucune grandeur n'est affichée : rien n'est jugé.</p>")
    messages = [
        *etat.avertissements,
        *(f"{g.libelle} : {a}" for g in etat.grandeurs for a in g.avertissements),
    ]
    if messages:
        lignes.append("<p>À signaler :</p><ul>")
        lignes += [f"<li>{html.escape(message)}</li>" for message in messages]
        lignes.append("</ul>")
    if etat.nouvelles:
        noms = ", ".join(html.escape(nom) for nom in etat.nouvelles)
        lignes.append(f"<p>Grandeurs dont l'affichage reste à choisir : {noms}.</p>")
    return "".join(lignes)
