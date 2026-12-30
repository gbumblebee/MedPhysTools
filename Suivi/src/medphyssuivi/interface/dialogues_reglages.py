"""Dialogues des décisions de suivi : grandeurs affichées, réglages, motif d'un point.

Chacun demande l'auteur, retenu d'une fois sur l'autre, et un motif. Aucun n'écrit dans le
cahier : ils rendent seulement ce qui a été choisi.
"""

import math
from dataclasses import replace

from medphysanalysis.suivi import MINIMUM_REFERENCE
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QSpinBox,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from medphyssuivi.interface import preferences
from medphyssuivi.reglages import CarteSuivie, Reglages, ReglagesEnregistres
from medphyssuivi.series import SeriesMachine, SerieSuivie


def lire_nombre(texte: str) -> float | None:
    """Un nombre écrit avec une virgule ou un point ; None si le champ est vide."""
    texte = "".join(texte.split()).replace(",", ".")
    if not texte:
        return None
    try:
        nombre = float(texte)
    except ValueError:
        nombre = math.nan
    if not math.isfinite(nombre):
        raise ValueError(f"« {texte} » n'est pas un nombre.")
    return nombre


def _ecrire_nombre(valeur: float | None) -> str:
    return "" if valeur is None else f"{valeur:.10g}".replace(".", ",")


class DialogueDecision(QDialog):
    """La base commune : un formulaire, le motif, l'auteur et les boutons.

    OK reste gris tant qu'il manque quelque chose ; `manque` dit quoi.
    """

    def __init__(
        self,
        titre: str,
        texte: str = "",
        motif_obligatoire: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(titre)
        self.setMinimumWidth(520)
        self.motif_obligatoire = motif_obligatoire
        explication = QLabel(texte)
        explication.setTextFormat(Qt.TextFormat.PlainText)
        explication.setWordWrap(True)
        explication.setVisible(bool(texte))
        self.corps = QVBoxLayout()
        self.champ_motif = QLineEdit()
        self.champ_motif.setPlaceholderText(
            "obligatoire" if motif_obligatoire else "facultatif : complète la trace"
        )
        self.champ_auteur = QLineEdit(preferences.lire("auteur") or "")
        self.champ_auteur.setPlaceholderText("Votre nom")
        formulaire = QFormLayout()
        formulaire.addRow("Motif", self.champ_motif)
        formulaire.addRow("Auteur", self.champ_auteur)
        self.message = QLabel()
        self.message.setObjectName("discret")
        self.message.setWordWrap(True)
        self.boutons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        self.boutons.button(QDialogButtonBox.StandardButton.Ok).setText(
            "Enregistrer dans le cahier"
        )
        self.boutons.button(QDialogButtonBox.StandardButton.Cancel).setText("Annuler")
        self.boutons.accepted.connect(self.accept)
        self.boutons.rejected.connect(self.reject)
        disposition = QVBoxLayout(self)
        disposition.addWidget(explication)
        disposition.addLayout(self.corps)
        disposition.addLayout(formulaire)
        disposition.addWidget(self.message)
        disposition.addWidget(self.boutons)
        self.champ_motif.textChanged.connect(self.verifier)
        self.champ_auteur.textChanged.connect(self.verifier)
        self.verifier()

    @property
    def motif(self) -> str:
        return self.champ_motif.text().strip()

    @property
    def auteur(self) -> str:
        return self.champ_auteur.text().strip()

    def manque(self) -> str:
        """Ce qui empêche d'enregistrer ; vide si tout est là."""
        if self.motif_obligatoire and not self.motif:
            return "Écrire un motif."
        return "" if self.auteur else "Écrire le nom de l'auteur."

    def verifier(self) -> None:
        manque = self.manque()
        self.message.setText(manque)
        self.boutons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(not manque)

    def accept(self) -> None:
        if self.manque():
            return
        preferences.retenir("auteur", self.auteur)
        super().accept()


class DialogueGrandeurs(DialogueDecision):
    """Choisit les grandeurs à suivre, parmi celles que contient le cahier."""

    def __init__(self, series: SeriesMachine, parent: QWidget | None = None) -> None:
        self.series = series
        self.liste = QListWidget()
        super().__init__(
            "Grandeurs à afficher",
            "Seules les grandeurs cochées sont affichées et jugées. Celles laissées non "
            "cochées ne seront plus signalées comme nouvelles.",
            parent=parent,
        )
        for nom, serie in series.series.items():
            nouvelle = nom in series.nouvelles
            element = QListWidgetItem(
                f"{serie.libelle or nom}  —  {nom}, {len(serie.points)} mesure(s)"
                + ("  (nouvelle)" if nouvelle else "")
            )
            element.setData(Qt.ItemDataRole.UserRole, nom)
            decision = series.en_vigueur(nom)
            affichee = decision is not None and decision.reglages.affichee
            element.setCheckState(
                Qt.CheckState.Checked if affichee else Qt.CheckState.Unchecked
            )
            self.liste.addItem(element)
        self.corps.addWidget(self.liste)

    def cocher(self, nom: str, coche: bool = True) -> None:
        for rang in range(self.liste.count()):
            if self.liste.item(rang).data(Qt.ItemDataRole.UserRole) == nom:
                self.liste.item(rang).setCheckState(
                    Qt.CheckState.Checked if coche else Qt.CheckState.Unchecked
                )

    def choix(self) -> dict[str, bool]:
        """Pour chaque série, si elle doit être affichée."""
        elements = [self.liste.item(rang) for rang in range(self.liste.count())]
        return {
            e.data(Qt.ItemDataRole.UserRole): e.checkState() == Qt.CheckState.Checked
            for e in elements
        }


ABSOLUE, RELATIVE, BORNES = range(3)


class DialogueReglages(DialogueDecision):
    """Référence et tolérance d'une grandeur.

    La tolérance s'écrit de trois façons, au choix : seuls les champs de la façon choisie sont
    montrés, et comptent.
    """

    def __init__(
        self,
        serie: SerieSuivie,
        reglages: Reglages,
        suivie: CarteSuivie,
        parent: QWidget | None = None,
    ) -> None:
        self._reglages = reglages
        self._suivie = suivie
        unite = "" if serie.unite in ("", "1") else serie.unite
        debut = reglages.reference
        self.champ_premiere = QCheckBox("Revenir à la première mesure de la série")
        self.champ_nombre = QSpinBox()
        self.champ_nombre.setRange(MINIMUM_REFERENCE, 999)
        self.champ_nombre.setValue(reglages.nombre_reference)
        self.choix_tolerance = QComboBox()
        self.choix_tolerance.addItems(
            [
                "Écart absolu, autour d'une valeur",
                "Écart relatif, en % d'une valeur",
                "Bornes : minimum et maximum",
            ]
        )
        if reglages.relative:
            self.choix_tolerance.setCurrentIndex(RELATIVE)
        elif (reglages.minimum, reglages.maximum) != (None, None):
            self.choix_tolerance.setCurrentIndex(BORNES)
        self.champ_minimum = QLineEdit(_ecrire_nombre(reglages.minimum))
        self.champ_minimum.setPlaceholderText("vide : pas de minimum")
        self.champ_maximum = QLineEdit(_ecrire_nombre(reglages.maximum))
        self.champ_maximum.setPlaceholderText("vide : pas de maximum")
        self.champ_tolerance = QLineEdit(_ecrire_nombre(reglages.tolerance))
        self.champ_tolerance.setPlaceholderText("vide : pas de tolérance")
        self.champ_cible = QLineEdit(_ecrire_nombre(reglages.cible))
        self.champ_cible.setPlaceholderText("vide : le centre de la référence")
        self.champ_source = QLineEdit(reglages.source)
        self.champ_source.setPlaceholderText("norme, décision, procédure…")
        self.case_accepter = QCheckBox("Accepter le centre et σ recalculés")
        self.case_oublier = QCheckBox(
            f"Oublier les {len(suivie.exclus_perdus)} exclusion(s) dont le point ne se "
            "retrouve plus (motif obligatoire)"
        )
        super().__init__(f"Réglages : {serie.libelle or serie.nom}", parent=parent)
        self.formulaire = formulaire = QFormLayout()
        formulaire.addRow(
            "Début de la référence",
            QLabel(
                "à la première mesure"
                if debut is None
                else f"au {debut.date:%d/%m/%Y %H:%M}"
            ),
        )
        if debut is not None:
            formulaire.addRow("", self.champ_premiere)
        formulaire.addRow("Mesures de référence", self.champ_nombre)
        suffixe = f" ({unite})" if unite else ""
        self._suffixe = suffixe
        formulaire.addRow("Tolérance", self.choix_tolerance)
        formulaire.addRow("Écart ±", self.champ_tolerance)
        formulaire.addRow(f"Autour de{suffixe}", self.champ_cible)
        formulaire.addRow(f"Minimum admis{suffixe}", self.champ_minimum)
        formulaire.addRow(f"Maximum admis{suffixe}", self.champ_maximum)
        formulaire.addRow("Source de la tolérance", self.champ_source)
        self.corps.addLayout(formulaire)
        aide = QLabel(
            "Pour changer le début de la référence, cliquer sur un point de la carte."
        )
        aide.setObjectName("discret")
        self.corps.addWidget(aide)
        # Seules les cases utiles se montrent.
        for case, utile in (
            (self.case_accepter, suivie.reference_changee),
            (self.case_oublier, bool(suivie.exclus_perdus)),
        ):
            self.corps.addWidget(case)
            case.setVisible(utile)
        for champ in (
            self.champ_tolerance,
            self.champ_cible,
            self.champ_minimum,
            self.champ_maximum,
        ):
            champ.textChanged.connect(self.verifier)
        self.choix_tolerance.currentIndexChanged.connect(self._montrer_tolerance)
        self.case_oublier.toggled.connect(self.verifier)
        self._montrer_tolerance()

    def _montrer_tolerance(self) -> None:
        """Ne montre que les champs de la façon choisie d'écrire la tolérance."""
        facon = self.choix_tolerance.currentIndex()
        for champ in (self.champ_tolerance, self.champ_cible):
            self.formulaire.setRowVisible(champ, facon != BORNES)
        for champ in (self.champ_minimum, self.champ_maximum):
            self.formulaire.setRowVisible(champ, facon == BORNES)
        self.formulaire.labelForField(self.champ_tolerance).setText(
            "Écart ± (% de la valeur)"
            if facon == RELATIVE
            else f"Écart ±{self._suffixe}"
        )
        self.verifier()

    def _tolerance(self) -> dict[str, float | bool | None]:
        """La tolérance choisie, en champs de `Reglages`. Lève `ValueError` si illisible."""
        choisie: dict[str, float | bool | None] = {
            "tolerance": None,
            "relative": False,
            "cible": None,
            "minimum": None,
            "maximum": None,
        }
        facon = self.choix_tolerance.currentIndex()
        if facon == BORNES:
            choisie["minimum"] = lire_nombre(self.champ_minimum.text())
            choisie["maximum"] = lire_nombre(self.champ_maximum.text())
        else:
            choisie["tolerance"] = lire_nombre(self.champ_tolerance.text())
            choisie["cible"] = lire_nombre(self.champ_cible.text())
            choisie["relative"] = facon == RELATIVE and choisie["tolerance"] is not None
        return choisie

    def manque(self) -> str:
        try:
            choisie = self._tolerance()
        except ValueError as erreur:
            return str(erreur)
        tolerance, cible = choisie["tolerance"], choisie["cible"]
        minimum, maximum = choisie["minimum"], choisie["maximum"]
        if minimum is not None and maximum is not None and minimum >= maximum:
            return "Le minimum doit être inférieur au maximum."
        if choisie["relative"] and cible == 0:
            return (
                "Un pourcentage de zéro n'a pas de sens : choisir un écart absolu ou des "
                "bornes."
            )
        if tolerance is not None and tolerance <= 0:
            return "La tolérance est un écart : écrire un nombre positif."
        if cible is not None and tolerance is None:
            return "Une valeur cible ne sert qu'avec une tolérance."
        if self.case_oublier.isChecked() and not self.motif:
            return "Écrire un motif."
        return super().manque()

    @property
    def confirmer(self) -> bool:
        return self.case_accepter.isChecked()

    def reglages(self) -> Reglages:
        """Les réglages choisis, dans l'unité de la série."""
        reglages = replace(
            self._reglages,
            nombre_reference=self.champ_nombre.value(),
            **self._tolerance(),
            source=self.champ_source.text().strip(),
        )
        if self.champ_premiere.isChecked():
            reglages = replace(reglages, reference=None)
        if self.case_oublier.isChecked():
            for exclu in self._suivie.exclus_perdus:
                reglages = reglages.reintegrer(exclu.point)
        return reglages


class DialogueHistorique(QDialog):
    """Les décisions enregistrées pour une grandeur, la plus récente en premier."""

    def __init__(
        self,
        titre: str,
        decisions: tuple[ReglagesEnregistres, ...],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Décisions : {titre}")
        self.resize(680, 420)
        self.texte = QTextBrowser()
        self.texte.setPlainText(
            "\n\n".join(
                f"{d.date:%d/%m/%Y %H:%M} — {d.auteur}\n{d.motif}"
                + (
                    f"\nCentre {d.centre:.5g} {d.reglages.unite}, σ {d.sigma:.3g} "
                    f"({d.nombre_obtenu} mesures)"
                    if math.isfinite(d.sigma)
                    else ""
                )
                for d in reversed(decisions)
            )
            or "Aucune décision : ce sont les réglages par défaut."
        )
        disposition = QVBoxLayout(self)
        disposition.addWidget(self.texte)
