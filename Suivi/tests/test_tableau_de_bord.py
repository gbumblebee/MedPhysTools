"""Vérifie le tableau de bord : cartes, filtres, survol, et décisions à la souris."""

import sys
from dataclasses import replace
from datetime import datetime

import pytest
from medphystools import Archive
from medphystools.interface import theme
from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import QDialogButtonBox

from medphyssuivi.dessin import decrire_point
from medphyssuivi.enregistrement import enregistrer_reglages
from medphyssuivi.etat import Niveau
from medphyssuivi.extraits import CacheExtraits
from medphyssuivi.interface import preferences, tableau_de_bord
from medphyssuivi.interface.dialogues_reglages import (
    BORNES,
    RELATIVE,
    DialogueDecision,
    DialogueGrandeurs,
    DialogueReglages,
    lire_nombre,
)
from medphyssuivi.interface.fenetre import FenetreSuivi
from medphyssuivi.interface.tableau_de_bord import TableauDeBord
from medphyssuivi.registre import Machine, ajouter_machine, creer_registre
from medphyssuivi.series import lire_series

NOM = "lin.a"
VALEURS = (10.0, 10.2, 9.8, 10.1, 9.9, 12.0)
MACHINE = Machine("Activimètre", "MN", "cahier")


@pytest.fixture
def registre(cahier, controler, tmp_path):
    """Une machine, six contrôles du script « lin » et trois du script « autre »."""
    for jour, valeur in enumerate(VALEURS):
        controler(jour * 30, valeur)
    for jour in range(3):
        controler(jour * 30 + 1, 5.0 + jour, script="autre")
    creer_registre(tmp_path / "machines.toml", "CHU X")
    return ajouter_machine(tmp_path / "machines.toml", MACHINE)


def decider(archive, nom=NOM, **champs):
    machine = lire_series(archive)
    reglages = replace(machine.reglages_de(nom), affichee=True, **champs)
    serie = machine.series[nom]
    return enregistrer_reglages(
        archive, serie, reglages, "Alice", en_vigueur=machine.en_vigueur(nom)
    )


@pytest.fixture
def tableau(registre, cahier, qtbot, tmp_path):
    """Le tableau de bord ouvert, avec les deux grandeurs affichées."""
    decider(cahier, nombre_reference=5)
    decider(cahier, "autre.a", nombre_reference=3)
    tableau = TableauDeBord(CacheExtraits(tmp_path / "cache"))
    qtbot.addWidget(tableau)
    tableau.erreurs = []
    tableau.afficher_erreur = tableau.erreurs.append
    tableau.resize(1200, 900)
    tableau.show()
    tableau.ouvrir(registre, MACHINE)
    attendre(qtbot, tableau)
    return tableau


def attendre(qtbot, tableau):
    qtbot.waitUntil(tableau.au_repos, timeout=20000)


def repondre(tableau, remplir):
    """Remplace l'attente de l'utilisateur : remplit le dialogue, puis clique sur OK."""

    def accepter(dialogue):
        dialogue.champ_auteur.setText("Bob")
        remplir(dialogue)
        bouton = dialogue.boutons.button(QDialogButtonBox.StandardButton.Ok)
        bouton.click()
        return dialogue.result() == DialogueDecision.DialogCode.Accepted

    tableau._accepte = accepter


def montrees(tableau):
    return [nom for nom, carte in tableau.cartes.items() if not carte.isHidden()]


# --- Cartes et filtres ---------------------------------------------------------------------


def test_une_carte_par_grandeur_affichee_sur_le_meme_axe(tableau):
    assert set(tableau.cartes) == {NOM, "autre.a"}
    limites = {c.canevas.axes.get_xlim() for c in tableau.cartes.values()}
    assert len(limites) == 1
    assert tableau.cartes[NOM].niveau is Niveau.ACTION
    assert "Alice" in tableau.cartes[NOM].decision.text()


def test_les_filtres(tableau, cahier):
    tableau.filtre_hors_limites.setChecked(True)
    assert montrees(tableau) == [NOM]
    tableau.filtre_script.setCurrentIndex(tableau.filtre_script.findData("autre"))
    assert montrees(tableau) == []
    assert not tableau.message.isHidden()
    tableau.filtre_hors_limites.setChecked(False)
    assert montrees(tableau) == ["autre.a"]
    tableau.filtre_script.setCurrentIndex(0)

    tableau.filtre_periode.setCurrentIndex(tableau.filtre_periode.findData(0))
    tableau.filtre_debut.setDate(datetime(2026, 1, 1).date())
    tableau.filtre_fin.setDate(datetime(2026, 2, 15).date())
    carte = tableau.cartes[NOM]
    assert carte._visibles == [0, 1]
    # La période ne change que le dessin : la référence reste celle des réglages.
    assert carte.suivie.carte.nombre_reference == 5


def test_sans_grandeur_affichee_l_ecran_dit_quoi_faire(registre, qtbot, tmp_path):
    tableau = TableauDeBord(CacheExtraits(tmp_path / "cache"))
    qtbot.addWidget(tableau)
    tableau.ouvrir(registre, MACHINE)
    attendre(qtbot, tableau)
    assert "Aucune grandeur affichée" in tableau.message.text()
    assert "2 nouvelle(s)" in tableau.bouton_grandeurs.text()


def test_un_cahier_absent_est_explique(registre, qtbot, tmp_path):
    tableau = TableauDeBord(CacheExtraits(tmp_path / "cache"))
    qtbot.addWidget(tableau)
    tableau.ouvrir(registre, Machine("X", "S", "absent"))
    attendre(qtbot, tableau)
    assert tableau.avertissements.text()
    assert not tableau.bouton_grandeurs.isEnabled()


def test_le_theme_redessine_les_cartes(tableau, qapp):
    try:
        theme.appliquer_theme(qapp, "sombre")
        couleur = tableau.cartes[NOM].canevas.axes.get_facecolor()
        assert couleur[0] < 0.3
    finally:
        theme.appliquer_theme(qapp, "clair")


# --- Points ----------------------------------------------------------------------------------


def test_un_point_se_trouve_a_la_souris(tableau, qtbot):
    carte = tableau.cartes[NOM]
    x, y = carte.pixels(3)
    assert carte.point_proche(x + 5, y - 5) == 3
    assert carte.point_proche(x, y + 60) is None

    clics = []
    carte.point_clique.disconnect()
    carte.point_clique.connect(lambda nom, position, _ou: clics.append((nom, position)))
    ou = QPoint(round(x), round(carte.canevas.height() - y))
    qtbot.mouseClick(carte.canevas, Qt.MouseButton.LeftButton, pos=ou)
    qtbot.mouseClick(carte.canevas, Qt.MouseButton.RightButton, pos=ou)
    assert clics == [(NOM, 3)] * 2


def test_l_info_bulle_dit_tout(tableau):
    carte = tableau.cartes[NOM]
    texte = decrire_point(carte.serie, carte.suivie, 5)
    for attendu in (
        "09/06/2026",
        "12 ± 0.2 MBq (k = 2)",
        "Action (> 3σ)",
        "σ",
        "Contrôle 150 (brouillon)",
        "Script version 1.0",
    ):
        assert attendu in texte


# --- Décisions -------------------------------------------------------------------------------


def test_choisir_les_grandeurs(registre, cahier, qtbot, tmp_path):
    tableau = TableauDeBord(CacheExtraits(tmp_path / "cache"))
    qtbot.addWidget(tableau)
    tableau.ouvrir(registre, MACHINE)
    attendre(qtbot, tableau)
    repondre(tableau, lambda dialogue: dialogue.cocher(NOM))

    tableau.demander_grandeurs()
    attendre(qtbot, tableau)

    assert list(tableau.cartes) == [NOM]
    relues = lire_series(cahier)
    assert relues.nouvelles == []  # l'autre a été écartée, et n'est plus signalée
    assert not relues.reglages_de("autre.a").affichee
    assert relues.en_vigueur(NOM).auteur == "Bob"

    # Rouvrir et valider sans rien changer n'écrit rien.
    commit = cahier.dernier_commit()
    repondre(tableau, lambda dialogue: None)
    tableau.demander_grandeurs()
    attendre(qtbot, tableau)
    assert cahier.dernier_commit() == commit


def test_une_reference_choisie_sur_un_point_change_les_limites(
    tableau, cahier, qtbot, registre
):
    avant = tableau.cartes[NOM].suivie.carte.centre
    repondre(tableau, lambda dialogue: dialogue.champ_nombre.setValue(3))
    menu = tableau.menu_du_point(NOM, 3)
    debut = next(a for a in menu.actions() if "référence" in a.text())

    debut.trigger()
    attendre(qtbot, tableau)

    carte = tableau.cartes[NOM].suivie.carte
    assert carte.centre == pytest.approx((10.1 + 9.9 + 12.0) / 3)
    assert carte.centre != avant
    # À la réouverture, depuis un autre PC par exemple, les limites sont les mêmes.
    assert lire_series(Archive(cahier.racine)).carte(NOM).carte.centre == carte.centre


def test_exclure_puis_reintegrer(tableau, cahier, qtbot):
    repondre(tableau, lambda dialogue: None)
    commit = cahier.dernier_commit()
    tableau.demander_exclusion(NOM, 5)  # sans motif : OK reste gris
    assert tableau.au_repos()
    assert cahier.dernier_commit() == commit

    repondre(tableau, lambda dialogue: dialogue.champ_motif.setText("bulle d'air"))
    tableau.demander_exclusion(NOM, 5)
    attendre(qtbot, tableau)
    carte = tableau.cartes[NOM]
    assert carte.suivie.positions_exclues == {5: "bulle d'air"}
    assert carte.niveau is Niveau.CONFORME
    assert "Exclu : bulle d'air" in decrire_point(carte.serie, carte.suivie, 5)
    decision = lire_series(cahier).en_vigueur(NOM)
    assert decision.motif.count("bulle d'air") == 1

    actions = {a.text(): a.isEnabled() for a in tableau.menu_du_point(NOM, 5).actions()}
    assert actions["Commencer la référence ici…"] is False
    assert actions["Réintégrer ce point…"] is True

    tableau.demander_exclusion(NOM, 5)
    attendre(qtbot, tableau)
    assert tableau.cartes[NOM].suivie.positions_exclues == {}
    assert tableau.erreurs == []


def test_regler_la_tolerance(tableau, cahier, qtbot):
    def remplir(dialogue):
        dialogue.champ_tolerance.setText("1,5")
        dialogue.champ_cible.setText("10")
        dialogue.champ_source.setText("norme")

    repondre(tableau, remplir)
    tableau.cartes[NOM].bouton_reglages.click()
    attendre(qtbot, tableau)
    assert tableau.cartes[NOM].niveau is Niveau.HORS_TOLERANCE
    reglages = lire_series(cahier).reglages_de(NOM)
    assert (reglages.tolerance, reglages.cible, reglages.source) == (1.5, 10, "norme")


def test_une_decision_prise_ailleurs_est_signalee_et_relue(tableau, cahier, qtbot):
    decider(cahier, nombre_reference=4)
    repondre(tableau, lambda dialogue: dialogue.champ_nombre.setValue(3))
    tableau.demander_reglages(NOM)
    attendre(qtbot, tableau)
    assert "Alice" in tableau.erreurs[0]
    # L'écran montre la décision de l'autre PC : on peut refaire la sienne.
    assert tableau.cartes[NOM].suivie.carte.nombre_reference == 4
    tableau.demander_reglages(NOM)
    attendre(qtbot, tableau)
    assert tableau.cartes[NOM].suivie.carte.nombre_reference == 3
    assert len(tableau.erreurs) == 1


def test_accepter_un_centre_recalcule(tableau, cahier, controler, qtbot):
    page = tableau.cartes[NOM].serie.points[1].page
    controler(30, 10.6, page=page, rang=1)
    tableau.actualiser()
    attendre(qtbot, tableau)
    assert "ont changé" in tableau.cartes[NOM].avertissements.text()

    repondre(tableau, lambda dialogue: dialogue.case_accepter.setChecked(True))
    tableau.demander_reglages(NOM)
    attendre(qtbot, tableau)

    assert tableau.cartes[NOM].avertissements.text() == ""
    assert "acceptés" in lire_series(cahier).en_vigueur(NOM).motif


def test_oublier_une_exclusion_perdue(tableau, cahier, controler, qtbot):
    repondre(tableau, lambda dialogue: dialogue.champ_motif.setText("bulle"))
    tableau.demander_exclusion(NOM, 5)
    attendre(qtbot, tableau)
    page = tableau.cartes[NOM].serie.points[5].page
    controler(150, 10.0, page=page, rang=1)
    tableau.actualiser()
    attendre(qtbot, tableau)
    assert "changé de valeur" in tableau.cartes[NOM].avertissements.text()

    def oublier(dialogue):
        dialogue.case_oublier.setChecked(True)
        assert dialogue.manque()
        dialogue.champ_motif.setText("mesure refaite")

    repondre(tableau, oublier)
    tableau.demander_reglages(NOM)
    attendre(qtbot, tableau)
    assert tableau.cartes[NOM].avertissements.text() == ""


# --- Dialogues et fenêtre ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("tolerance", "cible", "manque"),
    [
        ("abc", "", "nombre"),
        ("-1", "", "positif"),
        ("", "10", "tolérance"),
        ("1,5", "", ""),
        ("", "", ""),
    ],
)
def test_les_reglages_faux_sont_expliques(tableau, qtbot, tolerance, cible, manque):
    carte = tableau.cartes[NOM]
    reglages = tableau.lecture.series.reglages_de(NOM)
    dialogue = DialogueReglages(carte.serie, reglages, carte.suivie)
    qtbot.addWidget(dialogue)
    dialogue.champ_auteur.setText("Bob")
    dialogue.champ_tolerance.setText(tolerance)
    dialogue.champ_cible.setText(cible)
    assert manque in dialogue.message.text()
    ok = dialogue.boutons.button(QDialogButtonBox.StandardButton.Ok)
    assert ok.isEnabled() is (not manque)


def test_l_auteur_est_obligatoire_et_retenu(qtbot, tmp_path, monkeypatch, tableau):
    monkeypatch.setenv("MEDPHYSSUIVI_CONFIG", str(tmp_path / "config"))
    dialogue = DialogueGrandeurs(tableau.lecture.series)
    qtbot.addWidget(dialogue)
    assert "auteur" in dialogue.message.text()
    dialogue.champ_auteur.setText("Bob")
    dialogue.accept()
    assert preferences.lire("auteur") == "Bob"


def test_lire_nombre():
    assert lire_nombre(" 1 234,5 ") == 1234.5
    assert lire_nombre("") is None
    for faux in ("1,2,3", "nan", "inf"):
        with pytest.raises(ValueError):
            lire_nombre(faux)


def test_de_la_liste_au_tableau_et_retour(registre, cahier, qtbot):
    fenetre = FenetreSuivi()
    qtbot.addWidget(fenetre)
    fenetre.ouvrir_registre(registre.chemin)
    qtbot.waitUntil(fenetre.liste.au_repos, timeout=20000)
    fenetre.liste.choisir(MACHINE.nom)
    ligne = fenetre.liste.lignes()[MACHINE.nom]
    assert ligne.text(1) == "Non jugé"

    fenetre.liste.arbre.itemActivated.emit(ligne, 0)
    assert fenetre.sur_tableau()
    assert not fenetre.action_retirer.isEnabled()
    attendre(qtbot, fenetre.tableau)
    decider(cahier, nombre_reference=5)
    fenetre.actualiser()
    attendre(qtbot, fenetre.tableau)
    fenetre.tableau.bouton_retour.click()

    assert not fenetre.sur_tableau()
    # La liste a suivi, sans relire toutes les machines.
    assert fenetre.liste.lignes()[MACHINE.nom].text(1) == "Action (> 3σ)"


# --- Retour au contrôle --------------------------------------------------------------------------


def actions(menu):
    return {a.text(): a for a in menu.actions() if a.text()}


def test_les_actions_de_retour(tableau, cahier, tmp_path, qtbot):
    carte = tableau.cartes[NOM]
    grisee = actions(tableau.menu_du_point(NOM, 0))
    (rapport,) = [a for texte, a in grisee.items() if "rapport" in texte]
    assert not rapport.isEnabled()
    assert "aucun PDF" in rapport.text()

    ouverts = []
    tableau._ouvrir_fichier = lambda fichier: ouverts.append(fichier.name) or True
    tableau.ouvrir_cahier = ouverts.append
    dossier = carte.serie.points[0].dossier / "rapport"
    dossier.mkdir()
    (dossier / "un.pdf").write_bytes(b"%PDF")
    menu = actions(tableau.menu_du_point(NOM, 0))
    menu["Ouvrir le rapport de CQ"].trigger()
    menu["Ouvrir le cahier de labo"].trigger()
    assert ouverts == ["un.pdf", carte.serie.points[0].page]

    (dossier / "deux.pdf").write_bytes(b"%PDF")
    menu_du_point = tableau.menu_du_point(NOM, 0)
    choix = actions(menu_du_point)["Ouvrir le rapport de CQ"].menu()
    actions(choix)["deux.pdf"].trigger()
    assert ouverts[-1] == "deux.pdf"

    tableau._ouvrir_fichier = lambda _fichier: False
    tableau.ouvrir_rapport(dossier / "un.pdf")
    assert "un.pdf" in tableau.erreurs[0]


def test_un_notebook_qui_ne_demarre_pas_est_signale(tableau, monkeypatch, qtbot):
    monkeypatch.setattr(tableau_de_bord, "DELAI_LANCEMENT_MS", 1500)
    monkeypatch.setattr(
        tableau_de_bord,
        "commande_notebook",
        lambda *_: [sys.executable, "-c", "raise SystemExit('panne')"],
    )
    tableau.ouvrir_cahier("page")
    qtbot.waitUntil(lambda: bool(tableau.erreurs), timeout=20000)
    assert "panne" in tableau.erreurs[0]


# --- Façons d'écrire la tolérance --------------------------------------------------------------


def dialogue_reglages(tableau, qtbot, **champs):
    carte = tableau.cartes[NOM]
    reglages = replace(tableau.lecture.series.reglages_de(NOM), **champs)
    dialogue = DialogueReglages(carte.serie, reglages, carte.suivie)
    qtbot.addWidget(dialogue)
    dialogue.champ_auteur.setText("Bob")
    return dialogue


def test_regler_des_bornes(tableau, cahier, qtbot):
    def remplir(dialogue):
        dialogue.champ_tolerance.setText("3")  # abandonné en changeant de façon
        dialogue.choix_tolerance.setCurrentIndex(BORNES)
        dialogue.champ_minimum.setText("9,5")
        dialogue.champ_maximum.setText("10,5")

    repondre(tableau, remplir)
    tableau.demander_reglages(NOM)
    attendre(qtbot, tableau)
    assert tableau.erreurs == []
    reglages = lire_series(cahier).reglages_de(NOM)
    assert (reglages.minimum, reglages.maximum) == (9.5, 10.5)
    assert reglages.tolerance is None
    assert tableau.cartes[NOM].niveau is Niveau.HORS_TOLERANCE


@pytest.mark.parametrize(
    "champs",
    [
        {"tolerance": 2.0, "cible": 10.0},
        {"tolerance": 5.0, "relative": True},
        {"minimum": 9.0},
        {},
    ],
)
def test_le_dialogue_rouvre_la_tolerance_enregistree(tableau, qtbot, champs):
    dialogue = dialogue_reglages(tableau, qtbot, **champs)
    assert dialogue.manque() == ""
    assert dialogue.reglages() == dialogue._reglages
    bornes = dialogue.choix_tolerance.currentIndex() == BORNES
    assert bornes is ("minimum" in champs)
    assert dialogue.formulaire.isRowVisible(dialogue.champ_minimum) is bornes
    assert dialogue.formulaire.isRowVisible(dialogue.champ_tolerance) is not bornes


def test_les_tolerances_incoherentes_sont_expliquees(tableau, qtbot):
    dialogue = dialogue_reglages(tableau, qtbot)
    dialogue.choix_tolerance.setCurrentIndex(BORNES)
    dialogue.champ_minimum.setText("5")
    dialogue.champ_maximum.setText("4")
    assert "inférieur" in dialogue.message.text()
    dialogue.choix_tolerance.setCurrentIndex(RELATIVE)
    dialogue.champ_tolerance.setText("5")
    dialogue.champ_cible.setText("0")
    assert "zéro" in dialogue.message.text()
