"""Pièces jointes de la page en cours de saisie, partagées entre ses onglets."""

from collections.abc import Callable, Iterable
from pathlib import Path

from PySide6.QtCore import QMimeData, QObject, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import QMainWindow, QMenu, QWidget

from medphystools.archive import TAILLE_MAX_VERIFICATION, Archive
from medphystools.disque import chemin_affichable
from medphystools.fichiers import EtatFichier, semble_dicom
from medphystools.page import Fichier, Page, PieceJointe

MESSAGE_DICOM = (
    "« {nom} » est un fichier DICOM : il pourrait contenir des données de patient. "
    "L'importer dans un onglet DICOM, qui le pseudonymise."
)
LIBELLE_CHEMIN = "Copier le chemin d'accès"
LIBELLE_CHEMIN_SERIE = "Copier le chemin d'accès (zip de la série)"
LIBELLE_SANS_CHEMIN = "Pas de chemin d'accès : série restée sur le PACS"
LIBELLE_IDENTIFIANTS_PACS = "Copier les identifiants PACS"


class FichierRefuse(ValueError):
    """Ce fichier ne peut pas entrer dans l'archive."""


def refuser_dicom(chemin: Path) -> None:
    """Refuse un DICOM : aucun fichier de patient n'entre avant la pseudonymisation."""
    if semble_dicom(chemin):
        raise FichierRefuse(MESSAGE_DICOM.format(nom=chemin.name))


def chemins_deposes(donnees: QMimeData) -> list[Path]:
    """Lit les fichiers locaux d'un glisser-déposer."""
    return [Path(url.toLocalFile()) for url in donnees.urls() if url.isLocalFile()]


def ouvrir_avec_le_systeme(chemin: Path) -> bool:
    """Ouvre un fichier avec le logiciel associé par le système."""
    return QDesktopServices.openUrl(QUrl.fromLocalFile(chemin_affichable(chemin)))


def copier_chemin(chemin: Path, widget: QWidget) -> str:
    """Copie le chemin complet, tel qu'on peut le coller, et l'annonce dans la barre d'état."""
    texte = chemin_affichable(chemin.resolve())
    QGuiApplication.clipboard().setText(texte)
    fenetre = widget.window()
    if isinstance(fenetre, QMainWindow):
        fenetre.statusBar().showMessage(f"Chemin copié : {texte}")
    return texte


def copier_identifiants(texte: str, fenetre: QWidget) -> None:
    """Met dans le presse-papiers les identifiants PACS d'une série."""
    QGuiApplication.clipboard().setText(texte)
    if isinstance(fenetre, QMainWindow):
        fenetre.statusBar().showMessage("Identifiants PACS copiés.")


def ajouter_chemin(
    menu: QMenu, chemin: Path, widget: QWidget, libelle: str = LIBELLE_CHEMIN
) -> None:
    """Ajoute au menu de clic droit l'action qui copie ce chemin.

    Elle retient la fenêtre : le widget peut être reconstruit tant que le menu est ouvert.
    """
    if menu.actions():
        menu.addSeparator()
    fenetre = widget.window()
    action = menu.addAction(libelle)
    action.triggered.connect(lambda: copier_chemin(chemin, fenetre))


def ajouter_chemin_fichier(
    menu: QMenu, archive: Archive, fichier: Fichier, widget: QWidget
) -> None:
    """Pareil pour un fichier brut. Une série sur le PACS n'a pas de chemin : c'est dit.

    Une série DICOM propose aussi de copier ses identifiants PACS.
    """
    chemin = archive.emplacement_fichier(fichier)
    if chemin is None:
        if menu.actions():
            menu.addSeparator()
        menu.addAction(LIBELLE_SANS_CHEMIN).setEnabled(False)
    else:
        libelle = LIBELLE_CHEMIN if fichier.dicom is None else LIBELLE_CHEMIN_SERIE
        ajouter_chemin(menu, chemin, widget, libelle)
    identifiants = fichier.texte_identifiants_pacs
    if identifiants:
        fenetre = widget.window()
        action = menu.addAction(LIBELLE_IDENTIFIANTS_PACS)
        action.triggered.connect(lambda: copier_identifiants(identifiants, fenetre))


class PiecesDeLaPage(QObject):
    """La liste des pièces jointes telle qu'elle est à l'écran, pas encore enregistrée.

    Le fichier est copié dès qu'on le joint. S'il n'est finalement pas enregistré, il reste
    dans le dossier de la page sans y être déclaré, et ne gêne rien.
    """

    changees = Signal()

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.archive: Archive | None = None
        self.id_page = ""
        self.pieces: tuple[PieceJointe, ...] = ()
        self._references: Callable[[], Iterable[str]] = tuple
        self._etats: dict[str, EtatFichier] = {}

    def charger(
        self, archive: Archive, page: Page, references: Callable[[], Iterable[str]]
    ) -> None:
        """Repart des pièces d'une page. `references` liste celles qu'un onglet affiche."""
        self.archive = archive
        self.id_page = page.id
        self.pieces = page.pieces_jointes
        self._references = references
        self._etats = {}

    def reprendre(self, pieces: tuple[PieceJointe, ...]) -> None:
        """Affiche les pièces enregistrées, dont celles qu'un autre logiciel a ajoutées."""
        if pieces != self.pieces:
            self.pieces = pieces
            self.changees.emit()

    def joindre(self, chemin: Path) -> PieceJointe:
        """Copie un fichier dans la page. Lève `ValueError` ou `OSError` s'il est refusé."""
        if not chemin.is_file():
            raise FichierRefuse(f"« {chemin.name} » n'est pas un fichier.")
        refuser_dicom(chemin)
        piece = self.archive.joindre_fichier(self.id_page, chemin)
        for existante in self.pieces:
            if existante.chemin == piece.chemin:
                return existante
        self.pieces = (*self.pieces, piece)
        self.changees.emit()
        return piece

    def commenter(self, chemin: str, commentaire: str) -> None:
        """Change le commentaire d'une pièce jointe."""
        self.pieces = tuple(
            p.model_copy(update={"commentaire": commentaire})
            if p.chemin == chemin
            else p
            for p in self.pieces
        )
        self.changees.emit()

    def identifier(self, chemin: str, identifiant: str) -> None:
        """Donne à une pièce jointe l'identifiant qui la retrouve depuis un script.

        Un identifiant vide le retire. Un identifiant invalide est gardé tel quel, pour que
        l'onglet le signale au lieu de l'effacer.
        """
        texte = identifiant.strip() or None
        self.pieces = tuple(
            p.model_copy(update={"identifiant": texte}) if p.chemin == chemin else p
            for p in self.pieces
        )
        self.changees.emit()

    def retirer(self, chemin: str) -> None:
        """Retire une pièce de la page. Le fichier reste : l'historique y renvoie encore."""
        if chemin in self._references():
            raise FichierRefuse(
                f"« {chemin} » est affichée dans un onglet de notes : l'y retirer d'abord."
            )
        self.pieces = tuple(p for p in self.pieces if p.chemin != chemin)
        self.changees.emit()

    def emplacement(self, chemin: str) -> Path:
        """Renvoie où se trouve une pièce jointe."""
        return self.archive.emplacement_piece_jointe(self.id_page, chemin)

    def etat(self, piece: PieceJointe) -> EtatFichier:
        """Vérifie une pièce une seule fois par ouverture de la page."""
        if piece.chemin not in self._etats:
            self._etats[piece.chemin] = self.archive.etat_piece_jointe(
                self.id_page, piece, TAILLE_MAX_VERIFICATION
            )
        return self._etats[piece.chemin]
