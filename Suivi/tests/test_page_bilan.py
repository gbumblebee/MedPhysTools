"""Vérifie l'écran du bilan : commentaires, brouillon, aperçu, enregistrement, machines."""

from dataclasses import replace
from datetime import date

import pytest
from conftest import importer
from medphysanalysis.rapport import Compilation
from medphystools import Archive
from PySide6.QtWidgets import QDialogButtonBox

from medphyssuivi import bilan_latex
from medphyssuivi.bilan import chemin_brouillon, lire_brouillon
from medphyssuivi.bilan_enregistrement import TAG_BILAN
from medphyssuivi.enregistrement import enregistrer_reglages
from medphyssuivi.interface import fenetre as module_fenetre
from medphyssuivi.interface import preferences
from medphyssuivi.interface.fenetre import FenetreSuivi, demarrer
from medphyssuivi.interface.page_bilan import DialogueMachines
from medphyssuivi.registre import (
    Machine,
    ajouter_machine,
    creer_registre,
    lire_registre,
)
from medphyssuivi.series import lire_series

ACTIVIMETRE = Machine("Activimètre", "MN", "cahier")
SCANNER = Machine("Scanner", "RX", "scanner")
ABSENTE = Machine("Accélérateur", "RT", "absent")


def afficher(archive, nom, **champs):
    machine = lire_series(archive)
    serie = machine.series[nom]
    reglages = replace(machine.reglages_de(nom), affichee=True, **champs)
    enregistrer_reglages(archive, serie, reglages, "Alice")


@pytest.fixture
def registre(cahier, controler, tmp_path):
    for jour, valeur in enumerate((10.0, 10.2, 9.8)):
        page = controler(jour * 30, valeur)
        controler(jour, valeur, script="autre", page=page)
    afficher(cahier, "lin.a", nombre_reference=3)
    afficher(cahier, "autre.a", nombre_reference=3)
    scanner = Archive.creer(tmp_path / "scanner", "CHU X", "G.", date(2026, 1, 1))
    importer(
        scanner,
        tmp_path,
        "2026-01-05;bruit;1,0;;HU;\n2026-02-05;bruit;1,1;;HU;\n2026-03-05;bruit;0,9;;HU;\n",
    )
    afficher(scanner, "bruit", nombre_reference=3)
    chemin = tmp_path / "machines.toml"
    creer_registre(chemin, "CHU X")
    for machine in (ACTIVIMETRE, SCANNER, ABSENTE):
        ajouter_machine(chemin, machine)
    return chemin


@pytest.fixture
def composes(monkeypatch):
    """Remplace la compilation, lente, par un PDF factice."""
    sources = []

    def compiler(dossier, nom):
        sources.append((dossier / nom).read_text("utf-8"))
        (dossier / "bilan.pdf").write_bytes(b"%PDF")
        return Compilation(dossier / "bilan.pdf", "")

    monkeypatch.setattr(bilan_latex, "compiler", compiler)
    return sources


@pytest.fixture
def fenetre(registre, composes, qtbot, tmp_path):
    preferences.retenir("auteur", "Bob")
    preferences.retenir("mise_en_page_bilan", "")
    fenetre = FenetreSuivi()
    qtbot.addWidget(fenetre)
    page = fenetre.bilan
    page.erreurs, page.messages, page.questions, page.ouverts = [], [], [], []
    page.afficher_erreur = page.erreurs.append
    page.informer = page.messages.append
    page._confirmer = lambda question: page.questions.append(question) or True
    page._choisir_dossier = lambda: str(tmp_path)
    page._ouvrir_fichier = lambda f: page.ouverts.append(f.exists()) or True
    fenetre.resize(1200, 900)
    fenetre.show()
    assert fenetre.ouvrir_registre(registre)
    qtbot.waitUntil(fenetre.liste.au_repos, timeout=20000)
    return fenetre


def attendre(qtbot, page):
    qtbot.waitUntil(page.au_repos, timeout=20000)


def ouvrir(fenetre, qtbot, *machines):
    fenetre._choisir_machines = lambda: list(machines)
    fenetre.action_bilan.trigger()
    attendre(qtbot, fenetre.bilan)
    return fenetre.bilan


def quitter(page, qtbot):
    """Quitte le bilan, et attend que son brouillon soit écrit."""
    page.bouton_retour.click()
    page._ecrivain.submit(lambda: None).result()


def pages_de_bilan(archive):
    pages = [archive.lire_page(i) for i in archive.identifiants()]
    return [p for p in pages if TAG_BILAN in p.tags]


def test_du_tableau_de_bord_au_cahier(fenetre, cahier, composes, qtbot):
    fenetre.liste.choisir("Activimètre")
    fenetre.ouvrir_machine()
    attendre(qtbot, fenetre.tableau)
    fenetre.tableau.filtre_periode.setCurrentIndex(3)
    fenetre.tableau.bouton_bilan.click()
    page = fenetre.bilan
    attendre(qtbot, page)
    assert fenetre.sur_bilan()
    assert not fenetre.action_actualiser.isEnabled()
    assert page.choix_periode.liste.currentIndex() == 3
    assert [nom for _, nom in page.blocs] == ["autre.a", "lin.a"]

    page.blocs["Activimètre", "lin.a"].champ.setPlainText("Rien à dire.")
    page.bouton_enregistrer.click()
    assert not page.bouton_retour.isEnabled()
    attendre(qtbot, page)

    assert page.erreurs == []
    # Une grandeur sans commentaire est signalée avant d'écrire, sans rien empêcher.
    assert "Sans commentaire" in page.questions[0]
    (creee,) = pages_de_bilan(cahier)
    assert creee.auteur == "Bob"
    assert "Rien à dire.\n— Bob" in creee.onglets[0].texte
    assert "Activimètre" in page.messages[0]
    # Retour d'où l'on venait, et plus de brouillon.
    assert fenetre.sur_tableau()
    assert not chemin_brouillon(cahier).exists()


def test_brouillon_repris(fenetre, cahier, qtbot):
    page = ouvrir(fenetre, qtbot, ACTIVIMETRE)
    page.blocs["Activimètre", "lin.a"].champ.setPlainText("À finir")
    page.blocs["Activimètre", "autre.a"].case.setChecked(False)
    quitter(page, qtbot)
    assert page.blocs == {}
    assert not fenetre.sur_bilan()
    assert lire_brouillon(cahier).commentaires["lin.a"].auteur == "Bob"

    preferences.retenir("auteur", "Carole")
    page = ouvrir(fenetre, qtbot, ACTIVIMETRE)
    bloc = page.blocs["Activimètre", "lin.a"]
    assert bloc.champ.toPlainText() == "À finir"
    assert page.etat.text() == "Brouillon repris."
    assert not page.blocs["Activimètre", "autre.a"].case.isChecked()
    assert not page.blocs["Activimètre", "autre.a"].champ.isEnabled()
    # Relire ne signe pas : le commentaire reste de Bob dans un bilan de Carole.
    bilan = page.bilan()
    (grandeur,) = bilan.sections[0].grandeurs
    assert (bilan.auteur, grandeur.commentaire.auteur) == ("Carole", "Bob")
    bloc.champ.appendPlainText("fini")
    assert bloc.commentaire.auteur == "Carole"


def test_brouillon_ecrit_pendant_la_saisie(fenetre, cahier, qtbot):
    page = ouvrir(fenetre, qtbot, ACTIVIMETRE)
    page._minuterie.setInterval(10)
    page.blocs["Activimètre", "lin.a"].champ.setPlainText("Texte")
    qtbot.waitUntil(lambda: "lin.a" in lire_brouillon(cahier).commentaires)
    page.blocs["Activimètre", "lin.a"].champ.clear()
    qtbot.waitUntil(lambda: not chemin_brouillon(cahier).exists())


def test_brouillon_refuse_signale(fenetre, monkeypatch, qtbot):
    def refuser(*_arguments):
        raise OSError("partage débranché")

    monkeypatch.setattr("medphyssuivi.interface.page_bilan.garder_brouillon", refuser)
    page = ouvrir(fenetre, qtbot, ACTIVIMETRE)
    page.blocs["Activimètre", "lin.a"].champ.setPlainText("Texte")
    page.garder()
    qtbot.waitUntil(lambda: "débranché" in page.etat.text())


def test_brouillon_abime_explique_mais_pas_imprime(fenetre, cahier, qtbot):
    chemin = chemin_brouillon(cahier)
    chemin.parent.mkdir(exist_ok=True)
    chemin.write_text("{", "utf-8")
    page = ouvrir(fenetre, qtbot, ACTIVIMETRE)
    assert "illisible" in page.lues[0].brouillon_perdu
    assert page.bilan().sections[0].a_signaler == ()


def test_apercu_n_ecrit_rien(fenetre, cahier, composes, qtbot):
    commit = cahier.dernier_commit()
    page = ouvrir(fenetre, qtbot, ACTIVIMETRE)
    page.bouton_apercu.click()
    attendre(qtbot, page)
    assert page.ouverts == [True]
    assert len(composes) == 1
    assert cahier.dernier_commit() == commit


def test_erreur_du_pdf_affichee_sans_rien_perdre(fenetre, cahier, monkeypatch, qtbot):
    monkeypatch.setattr(
        bilan_latex, "compiler", lambda *_: Compilation(None, "Aucun LaTeX trouvé")
    )
    page = ouvrir(fenetre, qtbot, ACTIVIMETRE)
    page.blocs["Activimètre", "lin.a"].champ.setPlainText("Texte")
    page.enregistrer()
    attendre(qtbot, page)
    assert "Aucun LaTeX trouvé" in page.erreurs[0]
    assert pages_de_bilan(cahier) == []
    assert fenetre.sur_bilan()
    assert page.bouton_retour.isEnabled()
    assert page.blocs["Activimètre", "lin.a"].champ.toPlainText() == "Texte"
    assert "lin.a" in lire_brouillon(cahier).commentaires


def test_auteur_et_grandeur_obligatoires(fenetre, cahier, qtbot):
    page = ouvrir(fenetre, qtbot, ACTIVIMETRE)
    page.champ_auteur.clear()
    page.enregistrer()
    assert "auteur" in page.erreurs.pop()
    page.champ_auteur.setText("Bob")
    for bloc in page.blocs.values():
        bloc.case.setChecked(False)
    page.enregistrer()
    assert "Aucune grandeur" in page.erreurs.pop()
    assert page.au_repos()
    assert pages_de_bilan(cahier) == []


def test_plusieurs_machines(fenetre, cahier, composes, qtbot, tmp_path):
    page = ouvrir(fenetre, qtbot, ACTIVIMETRE, SCANNER, ABSENTE)
    assert len(page.blocs) == 3
    page.enregistrer()
    attendre(qtbot, page)
    assert page.erreurs == []
    assert "Absente(s) du bilan" in page.questions[0]
    assert "Accélérateur" in page.questions[0]
    assert len(pages_de_bilan(cahier)) == 1
    assert len(pages_de_bilan(Archive(tmp_path / "scanner"))) == 1
    assert len(list(tmp_path.glob("Bilan_de_suivi_*.pdf"))) == 1
    assert not fenetre.sur_bilan()


def test_seules_les_machines_en_echec_restent(fenetre, cahier, qtbot, tmp_path):
    page = ouvrir(fenetre, qtbot, ACTIVIMETRE, SCANNER)
    page.blocs["Scanner", "bruit"].champ.setPlainText("À garder")
    archive = next(lue.archive for lue in page.lues if lue.machine == SCANNER)

    def refuser(*_arguments, **_options):
        raise OSError("disque plein")

    archive.joindre_dossier = refuser
    page.enregistrer()
    qtbot.waitUntil(lambda: page.machines == (SCANNER,), timeout=20000)
    attendre(qtbot, page)
    assert "disque plein" in page.erreurs[0]
    assert len(pages_de_bilan(cahier)) == 1
    assert page.blocs["Scanner", "bruit"].champ.toPlainText() == "À garder"


def test_refuser_la_question_n_ecrit_rien(fenetre, cahier, qtbot):
    page = ouvrir(fenetre, qtbot, ACTIVIMETRE, SCANNER)
    page._confirmer = lambda _question: False
    page.enregistrer()
    page._choisir_dossier = lambda: ""
    page.enregistrer()
    assert page.au_repos()
    assert pages_de_bilan(cahier) == []


def test_fermer_la_fenetre_garde_le_brouillon(fenetre, cahier, qtbot):
    page = ouvrir(fenetre, qtbot, ACTIVIMETRE)
    page.blocs["Activimètre", "lin.a"].champ.setPlainText("Dernier mot")
    fenetre.close()
    assert lire_brouillon(cahier).commentaires["lin.a"].texte == "Dernier mot"


def test_etat_a_la_fin_de_la_periode(fenetre, controler, qtbot):
    """L'écran et le PDF jugent la même mesure : la dernière de la période choisie."""
    controler(150, 20.0)
    page = ouvrir(fenetre, qtbot, ACTIVIMETRE)
    etat = page.blocs["Activimètre", "lin.a"].carte.etat
    assert "Action" in etat.text()
    page.choix_periode.debut.setDate(date(2026, 1, 1))
    page.choix_periode.fin.setDate(date(2026, 4, 1))
    page.choix_periode.liste.setCurrentIndex(page.choix_periode.liste.findData(0))
    assert "Conforme" in etat.text()


def test_choix_des_machines(registre, qtbot):
    dialogue = DialogueMachines(lire_registre(registre), SCANNER)
    qtbot.addWidget(dialogue)
    assert dialogue.machines() == [SCANNER]
    dialogue.liste.item(1).setCheckState(dialogue.liste.item(0).checkState())
    assert dialogue.machines() == []
    bouton = dialogue.boutons.button(QDialogButtonBox.StandardButton.Ok)
    assert not bouton.isEnabled()


def test_distribution_latex_retenue(fenetre, monkeypatch, tmp_path, qtbot):
    choisis = []
    monkeypatch.setattr(module_fenetre, "definir_dossier_latex", choisis.append)
    erreurs = []
    fenetre.afficher_erreur = erreurs.append
    fenetre.choisir_latex(tmp_path)
    assert "lualatex" in erreurs[0]
    assert choisis == []

    monkeypatch.setattr(module_fenetre, "dossier_bin_latex", lambda dossier: dossier)
    fenetre.choisir_latex(tmp_path)
    try:
        qtbot.addWidget(demarrer([]))
    finally:
        preferences.retenir("dossier_latex", "")
    assert choisis == [tmp_path, tmp_path]


def test_mise_en_page_commune(fenetre, composes, tmp_path, qtbot):
    trame = tmp_path / "chu.tex"
    trame.write_text("% CHU", "utf-8")
    fenetre.choisir_mise_en_page(trame)
    page = ouvrir(fenetre, qtbot, ACTIVIMETRE)
    page.montrer_apercu()
    attendre(qtbot, page)
    fenetre.choisir_mise_en_page(None)
    page.montrer_apercu()
    attendre(qtbot, page)
    assert [r"\input{mise_en_page}" in source for source in composes] == [True, False]
