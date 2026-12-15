"""Thème clair ou sombre : toute l'application change, le papier reste clair."""

from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from matplotlib.colors import to_hex
from PySide6.QtGui import QColor, QImage, QPalette
from PySide6.QtWidgets import QTableWidget, QTableWidgetItem

from medphystools.archive import Archive
from medphystools.graphes import Axe, DonneesGraphe
from medphystools.interface import preferences, theme
from medphystools.interface.espace_saisie import DescriptionPage, EspaceSaisie
from medphystools.interface.fenetre import FenetrePrincipale
from medphystools.interface.onglet_graphes import creer_toile
from medphystools.page import ReglagesGraphe
from medphystools.tags import Morceau, note_en_html

HEURE = datetime(2026, 11, 14, 9, 30, tzinfo=timezone(timedelta(hours=1)))


@pytest.fixture
def clair_a_la_fin(qapp):
    """Chaque test repart du thème clair, quoi qu'il ait changé."""
    yield qapp
    theme.appliquer_theme(qapp, "clair")


def test_le_theme_par_defaut_est_clair(clair_a_la_fin):
    theme.appliquer_theme(clair_a_la_fin)
    assert theme.NOM == "clair"
    assert theme.FOND == theme.CLAIR.fond


def test_le_theme_sombre_change_les_couleurs_et_la_palette(clair_a_la_fin):
    theme.appliquer_theme(clair_a_la_fin, "sombre")
    assert theme.FOND == theme.SOMBRE.fond
    assert theme.TEXTE == theme.SOMBRE.texte
    palette = clair_a_la_fin.palette()
    assert palette.color(QPalette.ColorRole.Window) == QColor(theme.SOMBRE.fond)
    assert palette.color(QPalette.ColorRole.Text) == QColor(theme.SOMBRE.texte)
    assert theme.SOMBRE.surface in clair_a_la_fin.styleSheet()


def test_un_nom_inconnu_donne_le_theme_clair(clair_a_la_fin):
    theme.appliquer_theme(clair_a_la_fin, "fluo")
    assert theme.NOM == "clair"


def test_le_choix_est_retenu_d_une_fois_sur_l_autre(clair_a_la_fin):
    assert preferences.theme_choisi() == "clair"
    preferences.memoriser_theme("sombre")
    try:
        assert preferences.theme_choisi() == "sombre"
        theme.appliquer_theme(clair_a_la_fin)
        assert theme.NOM == "sombre"
    finally:
        preferences.memoriser_theme("clair")


def test_le_menu_affichage_change_le_theme(qtbot, clair_a_la_fin):
    fenetre = FenetrePrincipale()
    qtbot.addWidget(fenetre)
    assert fenetre.actions_theme["clair"].isChecked()
    try:
        fenetre.actions_theme["sombre"].trigger()
        assert theme.NOM == "sombre"
        assert fenetre.actions_theme["sombre"].isChecked()
        assert not fenetre.actions_theme["clair"].isChecked()
        assert preferences.theme_choisi() == "sombre"
    finally:
        preferences.memoriser_theme("clair")


def test_les_cases_colorees_suivent_le_theme(qtbot, clair_a_la_fin):
    table = QTableWidget(1, 2)
    qtbot.addWidget(table)
    calculee = QTableWidgetItem("1,2")
    calculee.setBackground(QColor(theme.FOND))
    table.setItem(0, 0, calculee)
    alerte = QTableWidgetItem("absent")
    alerte.setForeground(QColor(theme.ALERTE))
    table.setItem(0, 1, alerte)
    theme.appliquer_theme(clair_a_la_fin, "sombre")
    assert table.item(0, 0).background().color() == QColor(theme.SOMBRE.fond)
    assert table.item(0, 1).foreground().color() == QColor(theme.SOMBRE.alerte)
    theme.appliquer_theme(clair_a_la_fin, "clair")
    assert table.item(0, 0).background().color() == QColor(theme.CLAIR.fond)


def test_les_logos_de_la_saisie_suivent_le_theme(qtbot, tmp_path, clair_a_la_fin):
    espace = EspaceSaisie()
    qtbot.addWidget(espace)
    espace.installer(Archive.creer(tmp_path / "A", "CHU X", "Resp.", date(2026, 11, 1)))
    espace.creer_page(DescriptionPage("CQ", HEURE, "G.", None, ()))
    avant = espace.bouton_fiche.icon().pixmap(24).toImage()
    theme.appliquer_theme(clair_a_la_fin, "sombre")
    apres = espace.bouton_fiche.icon().pixmap(24).toImage()
    assert avant != apres


def fond(toile) -> str:
    return to_hex(toile.figure.get_facecolor())


def _pixel_du_coin(chemin: Path) -> QColor:
    return QImage(str(chemin)).pixelColor(2, 2)


def test_une_capture_de_graphe_reste_claire_en_theme_sombre(
    qtbot, tmp_path, clair_a_la_fin
):
    toile = creer_toile(interactif=True)
    qtbot.addWidget(toile)
    theme.appliquer_theme(clair_a_la_fin, "sombre")
    toile.tracer(_donnees_simples())
    assert fond(toile) == theme.SOMBRE.surface
    chemin = tmp_path / "capture.png"
    toile.enregistrer_image(chemin)
    assert _pixel_du_coin(chemin) == QColor(theme.CLAIR.surface)
    # L'écran, lui, reste dans le thème choisi.
    assert theme.NOM == "sombre"
    assert fond(toile) == theme.SOMBRE.surface


def test_un_graphe_affiche_change_de_couleurs_avec_le_theme(qtbot, clair_a_la_fin):
    toile = creer_toile(interactif=True)
    qtbot.addWidget(toile)
    toile.tracer(_donnees_simples())
    toile.axes.set_xlim(1.5, 2.5)
    theme.appliquer_theme(clair_a_la_fin, "sombre")
    assert fond(toile) == theme.SOMBRE.surface
    assert toile.axes.get_xlim() == (1.5, 2.5)


def _donnees_simples() -> DonneesGraphe:
    return DonneesGraphe(
        reglages=ReglagesGraphe(tableau="t", x="x", y=("y",)),
        k=2.0,
        x=Axe("x", "", (1.0, 2.0, 3.0), (0.0, 0.0, 0.0)),
        y=(Axe("y", "", (2.0, 4.0, 5.0), (0.0, 0.0, 0.0)),),
        z=None,
        avertissements=(),
    )


def test_les_equations_prennent_la_couleur_demandee():
    morceaux = [Morceau("$x^2$")]
    sombre = note_en_html(morceaux, couleur_texte="#ffffff")
    clair = note_en_html(morceaux)
    assert sombre != clair
    assert "<img" in sombre


def test_le_texte_par_defaut_des_equations_ne_change_pas():
    """Le PDF et l'export gardent le texte foncé du papier."""
    morceaux = [Morceau("$x^2$")]
    assert note_en_html(morceaux) == note_en_html(
        morceaux, couleur_texte=theme.CLAIR.texte
    )
