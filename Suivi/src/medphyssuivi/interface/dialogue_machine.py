"""Dialogue pour ajouter ou modifier une machine du registre."""

from pathlib import Path

from medphystools import Archive
from medphystools.archive import (
    ArchiveIntrouvable,
    ArchiveInvalide,
    FormatNonPrisEnCharge,
)
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from medphyssuivi.registre import Machine, Registre, cahier_relatif


class DialogueMachine(QDialog):
    """Décrit une machine : son nom, son service, son cahier et son identifiant."""

    def __init__(
        self,
        registre: Registre,
        machine: Machine | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.registre = registre
        self.setWindowTitle("Modifier la machine" if machine else "Ajouter une machine")
        self.setMinimumWidth(560)
        self.champ_nom = QLineEdit()
        self.champ_service = QComboBox(editable=True)
        self.champ_service.addItems(
            list(dict.fromkeys(m.service for m in registre.machines))
        )
        self.champ_service.setCurrentText("")
        self.champ_cahier = QLineEdit()
        self.champ_cahier.editingFinished.connect(self._proposer_identifiants)
        parcourir = QPushButton("Parcourir…")
        parcourir.clicked.connect(self._parcourir)
        ligne_cahier = QHBoxLayout()
        ligne_cahier.addWidget(self.champ_cahier, stretch=1)
        ligne_cahier.addWidget(parcourir)
        self.champ_identifiant = QComboBox(editable=True)
        self.champ_identifiant.lineEdit().setPlaceholderText(
            "facultatif : vérifie que c'est le bon cahier"
        )

        formulaire = QFormLayout()
        formulaire.addRow("Nom", self.champ_nom)
        formulaire.addRow("Service", self.champ_service)
        formulaire.addRow("Cahier", ligne_cahier)
        formulaire.addRow("Identifiant", self.champ_identifiant)
        aide = QLabel(
            "Le cahier est le dossier de l'archive MedPhysNotebook de cette machine. Son "
            "chemin est écrit par rapport au registre quand c'est possible."
        )
        aide.setObjectName("discret")
        aide.setWordWrap(True)
        self.boutons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        self.boutons.accepted.connect(self.accept)
        self.boutons.rejected.connect(self.reject)
        disposition = QVBoxLayout(self)
        disposition.addLayout(formulaire)
        disposition.addWidget(aide)
        disposition.addWidget(self.boutons)

        if machine is not None:
            self.champ_nom.setText(machine.nom)
            self.champ_service.setCurrentText(machine.service)
            self.champ_cahier.setText(machine.cahier)
            self._proposer_identifiants()
            self.champ_identifiant.setCurrentText(machine.identifiant or "")

    def _parcourir(self) -> None:
        dossier = QFileDialog.getExistingDirectory(
            self, "Cahier de la machine", str(self.registre.chemin.parent)
        )
        if dossier:
            self.definir_cahier(Path(dossier))

    def definir_cahier(self, dossier: Path) -> None:
        self.champ_cahier.setText(cahier_relatif(self.registre.chemin, dossier))
        self._proposer_identifiants()

    def _proposer_identifiants(self) -> None:
        """Propose les machines que déclare le cahier ; choisit la seule, s'il n'y en a qu'une."""
        actuel = self.champ_identifiant.currentText()
        self.champ_identifiant.clear()
        cahier = self.champ_cahier.text().strip()
        if cahier:
            try:
                archive = Archive(
                    self.registre.chemin_cahier(Machine("", "", cahier=cahier))
                )
            except (
                ArchiveIntrouvable,
                ArchiveInvalide,
                FormatNonPrisEnCharge,
                OSError,
                ValueError,
            ):
                machines = ()
            else:
                machines = archive.configuration.machines
            self.champ_identifiant.addItems(machines)
            if not actuel and len(machines) == 1:
                actuel = machines[0]
        self.champ_identifiant.setCurrentText(actuel)

    def machine(self) -> Machine:
        """La machine décrite. Le registre la vérifie à l'enregistrement."""
        return Machine(
            nom=self.champ_nom.text().strip(),
            service=self.champ_service.currentText().strip(),
            cahier=self.champ_cahier.text().strip(),
            identifiant=self.champ_identifiant.currentText().strip() or None,
        )
