"""Thème de l'application : sobre, moderne et lisible, en clair ou en sombre.

Toutes les couleurs sont définies ici, pour pouvoir les ajuster en un seul endroit. Le
reste de l'interface les lit au moment de dessiner (`theme.TEXTE`, etc.) : changer de thème
les remplace pour toute l'application. Les captures et le PDF restent toujours en clair.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication, QTableWidget, QToolButton

from medphystools.interface.icones import icone
from medphystools.interface.preferences import theme_choisi


@dataclass(frozen=True)
class Couleurs:
    """Les couleurs d'un thème."""

    fond: str
    surface: str
    bordure: str
    texte: str
    texte_discret: str
    accent: str
    accent_fonce: str
    desactive: str
    alerte: str


CLAIR = Couleurs(
    fond="#f6f7f9",
    surface="#ffffff",
    bordure="#d9dde3",
    texte="#1f2933",
    texte_discret="#5f6b7a",
    accent="#1f6f8b",
    accent_fonce="#185a71",
    desactive="#a7b0bb",
    alerte="#a4372a",
)
SOMBRE = Couleurs(
    fond="#181b20",
    surface="#22262d",
    bordure="#3a414b",
    texte="#e4e7eb",
    texte_discret="#9aa5b1",
    accent="#2f86a6",
    accent_fonce="#256e89",
    desactive="#5d6773",
    alerte="#e5735f",
)
THEMES = {"clair": CLAIR, "sombre": SOMBRE}
NOMS_THEMES = {"clair": "Clair", "sombre": "Sombre"}

# Les couleurs du thème en cours : remplacées par `appliquer_theme`.
NOM = "clair"
FOND = CLAIR.fond
SURFACE = CLAIR.surface
BORDURE = CLAIR.bordure
TEXTE = CLAIR.texte
TEXTE_DISCRET = CLAIR.texte_discret
ACCENT = CLAIR.accent
ACCENT_FONCE = CLAIR.accent_fonce
DESACTIVE = CLAIR.desactive
ALERTE = CLAIR.alerte
# Ces couleurs se voient sur les deux fonds : elles ne changent pas avec le thème.
ANNOTATION = "#d7263d"
ANNOTATION_CHOISIE = "#e08e00"
# Ordre fixe des séries d'un graphe : une série garde sa couleur, quel que soit le filtre.
SERIES = (
    "#2a78d6",
    "#eb6834",
    "#1baf7a",
    "#eda100",
    "#e87ba4",
    "#008300",
    "#6250d6",
    "#e34948",
)


def feuille_de_style(c: Couleurs) -> str:
    """La feuille de style Qt d'un thème."""
    return f"""
QWidget {{ font-size: 10pt; }}
QMainWindow, QDialog {{ background: {c.fond}; }}
QStatusBar {{ color: {c.texte_discret}; }}
QLabel#titre {{ font-size: 20pt; font-weight: 600; }}
QLabel#sous_titre, QLabel#discret {{ color: {c.texte_discret}; }}
QLabel#titre_page {{ font-size: 13pt; font-weight: 600; }}
QLabel#section {{ font-weight: 600; margin-top: 10px; }}
QLabel#alerte {{ color: {c.alerte}; font-weight: 600; }}
QHeaderView::section {{
    padding: 5px 7px;
    background: {c.fond};
    border: none;
    border-bottom: 1px solid {c.bordure};
    font-weight: 600;
}}
QTableView, QTableWidget {{
    border: 1px solid {c.bordure};
    gridline-color: {c.bordure};
}}
QComboBox {{
    padding: 4px 7px;
    background: {c.surface};
    border: 1px solid {c.bordure};
    border-radius: 4px;
}}
QStackedWidget#contenu_onglets {{ border: 1px solid {c.bordure}; background: {c.surface}; }}
QTabWidget::pane {{ border: 1px solid {c.bordure}; background: {c.surface}; }}
QTabBar::tab {{
    padding: 8px 20px;
    border: 1px solid transparent;
    color: {c.texte_discret};
}}
QTabBar::tab:selected {{
    color: {c.texte};
    font-weight: 600;
    border-bottom: 2px solid {c.accent};
}}
QPushButton {{
    padding: 7px 16px;
    background: {c.surface};
    border: 1px solid {c.bordure};
    border-radius: 4px;
}}
QPushButton:hover {{ border-color: {c.accent}; }}
QPushButton:disabled {{ color: {c.desactive}; }}
QPushButton#outil:checked {{
    background: {c.accent};
    border-color: {c.accent};
    color: white;
}}
QPushButton#principal {{
    background: {c.accent};
    border-color: {c.accent};
    color: white;
    font-weight: 600;
}}
QPushButton#principal:hover {{ background: {c.accent_fonce}; }}
QPushButton#principal:disabled {{ background: {c.bordure}; border-color: {c.bordure}; }}
QToolButton#logo {{
    padding: 4px;
    border: 1px solid transparent;
    border-radius: 4px;
}}
QToolButton#logo:hover {{ border-color: {c.bordure}; background: {c.surface}; }}
QToolButton#logo::menu-indicator {{ image: none; }}
QFrame#trait {{ color: {c.bordure}; margin: 2px 10px; }}
QLineEdit, QDateEdit {{
    padding: 5px 7px;
    background: {c.surface};
    border: 1px solid {c.bordure};
    border-radius: 4px;
}}
QLineEdit:focus, QDateEdit:focus {{ border-color: {c.accent}; }}
QLineEdit[invalide="true"] {{ border: 1px solid {c.alerte}; }}
"""


FEUILLE_DE_STYLE = feuille_de_style(CLAIR)


class _Annonceur(QObject):
    change = Signal(str)


_annonceur: _Annonceur | None = None


def annonceur() -> _Annonceur:
    """Émet `change` après un changement de thème : un dessin fait à la main se refait."""
    global _annonceur  # noqa: PLW0603
    if _annonceur is None:
        _annonceur = _Annonceur()
    return _annonceur


def _installer(nom: str) -> None:
    """Remplace les couleurs du thème en cours."""
    global NOM, FOND, SURFACE, BORDURE, TEXTE, TEXTE_DISCRET  # noqa: PLW0603
    global ACCENT, ACCENT_FONCE, DESACTIVE, ALERTE  # noqa: PLW0603
    c = THEMES[nom]
    NOM = nom
    FOND, SURFACE, BORDURE = c.fond, c.surface, c.bordure
    TEXTE, TEXTE_DISCRET = c.texte, c.texte_discret
    ACCENT, ACCENT_FONCE = c.accent, c.accent_fonce
    DESACTIVE, ALERTE = c.desactive, c.alerte


@contextmanager
def couleurs_claires() -> Iterator[None]:
    """Le temps d'un dessin destiné au papier : capture, export, PDF."""
    precedent = NOM
    _installer("clair")
    try:
        yield
    finally:
        _installer(precedent)


def _palette(c: Couleurs) -> QPalette:
    palette = QPalette()
    roles = QPalette.ColorRole
    for role, couleur in (
        (roles.Window, c.fond),
        (roles.WindowText, c.texte),
        (roles.Base, c.surface),
        (roles.AlternateBase, c.fond),
        (roles.Text, c.texte),
        (roles.Button, c.surface),
        (roles.ButtonText, c.texte),
        (roles.Highlight, c.accent),
        (roles.HighlightedText, "white"),
        (roles.ToolTipBase, c.surface),
        (roles.ToolTipText, c.texte),
        (roles.PlaceholderText, c.texte_discret),
        (roles.Link, c.accent),
        (roles.BrightText, c.alerte),
        (roles.Light, c.surface),
        (roles.Midlight, c.bordure),
        (roles.Mid, c.bordure),
        (roles.Dark, c.texte_discret),
        (roles.Shadow, c.fond),
    ):
        palette.setColor(role, QColor(couleur))
    groupe = QPalette.ColorGroup.Disabled
    for role in (roles.WindowText, roles.Text, roles.ButtonText):
        palette.setColor(groupe, role, QColor(c.desactive))
    return palette


def appliquer_theme(application: QApplication, nom: str | None = None) -> None:
    """Applique un thème, avec une apparence identique sous Windows et Linux.

    Sans nom, c'est celui retenu dans les préférences de l'utilisateur, clair par défaut.
    """
    if nom is None:
        nom = theme_choisi()
    if nom not in THEMES:
        nom = "clair"
    _installer(nom)
    c = THEMES[nom]
    application.setStyle("Fusion")
    application.setPalette(_palette(c))
    application.setStyleSheet(feuille_de_style(c))
    for widget in application.allWidgets():
        try:
            if isinstance(widget, QTableWidget):
                _recolorer_table(widget)
            elif isinstance(widget, QToolButton) and widget.property("logo"):
                widget.setIcon(icone(widget.property("logo"), TEXTE_DISCRET))
        except RuntimeError:
            continue  # Un widget en cours de destruction : il ne sera plus affiché.
    annonceur().change.emit(nom)


def _recolorer_table(table: QTableWidget) -> None:
    """Les cases colorées par le thème précédent prennent les couleurs du nouveau."""
    fonds = {c.fond for c in THEMES.values()}
    alertes = {c.alerte for c in THEMES.values()}
    for i in range(table.rowCount()):
        for j in range(table.columnCount()):
            element = table.item(i, j)
            if element is None:
                continue
            if element.background().color().name() in fonds:
                element.setBackground(QColor(FOND))
            if element.foreground().color().name() in alertes:
                element.setForeground(QColor(ALERTE))
