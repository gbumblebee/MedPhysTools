"""Dialogue « Importer des données historiques » : ce qui sera importé, avant de l'écrire."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from medphystools.archive import Archive
from medphystools.donnees_historiques import TITRE_PAR_DEFAUT, DonneesHistoriques
from medphystools.interface.espace_saisie import (
    creer_liste_machines,
    remplir_liste_machines,
)

_ERREURS_AFFICHEES = 15


def message_refus(erreurs: list[str]) -> str:
    """Les raisons d'un refus, sans déborder de l'écran."""
    texte = "Rien n'a été importé.\n\n" + "\n".join(erreurs[:_ERREURS_AFFICHEES])
    if len(erreurs) > _ERREURS_AFFICHEES:
        texte += f"\n… et {len(erreurs) - _ERREURS_AFFICHEES} autre(s) erreur(s)."
    return texte


class DialogueHistorique(QDialog):
    """Montre les séries lues dans le fichier, et demande de quoi créer la page."""

    def __init__(
        self,
        archive: Archive,
        donnees: DonneesHistoriques,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Importer des données historiques")
        self.setMinimumSize(640, 460)
        resume = QLabel(
            f"{donnees.source.name} : {donnees.nombre} mesure(s), "
            f"{len(donnees.series)} grandeur(s)"
        )
        resume.setTextFormat(Qt.TextFormat.PlainText)
        entetes = ("Grandeur", "Unité", "Mesures", "Première", "Dernière")
        self.table = QTableWidget(len(donnees.series), len(entetes))
        self.table.setHorizontalHeaderLabels(entetes)
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(
            0, QHeaderView.ResizeMode.Stretch
        )
        for ligne, serie in enumerate(donnees.series):
            textes = (
                serie.nom,
                serie.unite,
                str(len(serie.mesures)),
                serie.mesures[0].date.strftime("%d/%m/%Y"),
                serie.mesures[-1].date.strftime("%d/%m/%Y"),
            )
            for colonne, texte in enumerate(textes):
                self.table.setItem(ligne, colonne, QTableWidgetItem(texte))
        self.avertissements = QLabel(
            "\n".join(f"⚠ {a}" for a in donnees.avertissements)
        )
        self.avertissements.setWordWrap(True)
        self.avertissements.setTextFormat(Qt.TextFormat.PlainText)
        self.avertissements.setVisible(bool(donnees.avertissements))
        explication = QLabel(
            "Une page « données historiques » sera créée, en brouillon, avec un tableau "
            "par grandeur et le fichier d'origine en pièce jointe. MedPhysAnalysis y "
            "retrouve ces mesures pour les suivis."
        )
        explication.setObjectName("discret")
        explication.setWordWrap(True)

        self.champ_titre = QLineEdit(TITRE_PAR_DEFAUT)
        self.champ_auteur = QLineEdit(archive.configuration.responsable)
        self.champ_machine = creer_liste_machines()
        remplir_liste_machines(self.champ_machine, archive, None)
        formulaire = QFormLayout()
        formulaire.addRow("Titre", self.champ_titre)
        formulaire.addRow("Auteur", self.champ_auteur)
        formulaire.addRow("Machine", self.champ_machine)

        boutons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        self.bouton_importer = boutons.button(QDialogButtonBox.StandardButton.Ok)
        self.bouton_importer.setText("Importer")
        self.bouton_importer.setObjectName("principal")
        boutons.button(QDialogButtonBox.StandardButton.Cancel).setText("Annuler")
        boutons.accepted.connect(self.accept)
        boutons.rejected.connect(self.reject)

        disposition = QVBoxLayout(self)
        disposition.addWidget(resume)
        disposition.addWidget(self.table, stretch=1)
        disposition.addWidget(self.avertissements)
        disposition.addLayout(formulaire)
        disposition.addWidget(explication)
        disposition.addWidget(boutons)
        for champ in (self.champ_titre, self.champ_auteur):
            champ.textChanged.connect(self._actualiser)
        self._actualiser()

    def _actualiser(self) -> None:
        self.bouton_importer.setEnabled(bool(self.titre() and self.auteur()))

    def titre(self) -> str:
        return self.champ_titre.text().strip()

    def auteur(self) -> str:
        return self.champ_auteur.text().strip()

    def machine(self) -> str | None:
        return self.champ_machine.currentText().strip() or None
