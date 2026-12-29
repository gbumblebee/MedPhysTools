"""Vérifie la fenêtre : liste des machines, états affichés, registre modifié."""

import subprocess
import sys
import threading

import pytest
from creer_demo import ACCELERATEUR, ACTIVIMETRE, SCANNER

from medphyssuivi.etat import LIBELLES, EtatGrandeur, EtatMachine, Niveau
from medphyssuivi.interface import liste_machines, preferences
from medphyssuivi.interface.dialogue_machine import DialogueMachine
from medphyssuivi.interface.fenetre import FenetreSuivi, demarrer
from medphyssuivi.registre import Machine, lire_registre, retirer_machine


@pytest.fixture
def fenetre(qtbot):
    fenetre = FenetreSuivi()
    qtbot.addWidget(fenetre)
    fenetre.erreurs = []
    fenetre.afficher_erreur = fenetre.erreurs.append
    return fenetre


@pytest.fixture
def ouverte(fenetre, demo, qtbot):
    assert fenetre.ouvrir_registre(demo)
    qtbot.waitUntil(fenetre.liste.au_repos, timeout=20000)
    return fenetre


def textes(fenetre, nom):
    ligne = fenetre.liste.lignes()[nom]
    return [ligne.text(colonne) for colonne in range(ligne.columnCount())]


def test_la_liste_montre_les_machines_par_service(ouverte):
    arbre = ouverte.liste.arbre
    services = [arbre.topLevelItem(i).text(0) for i in range(arbre.topLevelItemCount())]
    assert services == [m.service for m in (ACTIVIMETRE, SCANNER, ACCELERATEUR)]
    assert textes(ouverte, "Activimètre 1")[1:4] == ["Non jugé", "12/12/2026", ""]
    assert "à choisir" in textes(ouverte, "Activimètre 1")[4]
    assert textes(ouverte, "Scanner 1")[1:3] == ["Non jugé", ""]
    # Le cahier absent est expliqué, et n'a pas empêché de lire les autres.
    inaccessible = textes(ouverte, "Accélérateur 1")
    assert inaccessible[1] == "Cahier inaccessible"
    assert inaccessible[4]
    assert ouverte.etat.text() == "3 machine(s)."
    assert ouverte.erreurs == []


@pytest.mark.parametrize("niveau", list(Niveau))
def test_chaque_etat_s_affiche_en_couleur_et_en_texte(ouverte, niveau):
    grandeur = EtatGrandeur("lin.a", "Activité <A>", niveau, "MBq")
    etat = EtatMachine(ACTIVIMETRE, True, grandeurs=(grandeur,))
    liste = ouverte.liste
    liste.choisir("Activimètre 1")

    liste._sur_machine_lue(liste._jeton, etat)

    ligne = textes(ouverte, "Activimètre 1")
    assert ligne[1] == LIBELLES[niveau]
    assert ligne[3] == ("1" if niveau >= Niveau.ALERTE else "0")
    image = liste.lignes()["Activimètre 1"].icon(1).pixmap(24, 24).toImage()
    assert image.pixelColor(12, 12).name() == liste_machines.COULEURS[niveau]
    detail = liste.detail.toPlainText()
    assert LIBELLES[niveau] in detail
    assert "Activité <A>" in detail


def test_les_couleurs_des_etats_sont_distinctes():
    assert set(liste_machines.COULEURS) == set(LIBELLES) == set(Niveau)
    assert len(set(liste_machines.COULEURS.values())) == len(Niveau)


def test_un_cahier_lent_ne_retarde_pas_les_autres(fenetre, demo, qtbot, monkeypatch):
    liberer = threading.Event()
    lire = liste_machines.lire_etat

    def lire_lentement(registre, machine, cache):
        if machine == ACTIVIMETRE:
            liberer.wait(20)
        return lire(registre, machine, cache)

    monkeypatch.setattr(liste_machines, "lire_etat", lire_lentement)
    try:
        fenetre.ouvrir_registre(demo)
        assert len(fenetre.liste.lignes()) == 3  # affichée avant toute lecture
        qtbot.waitUntil(lambda: len(fenetre.liste.etats) == 2, timeout=20000)
        assert textes(fenetre, "Activimètre 1")[1] == "Lecture…"
        assert "2 sur 3" in fenetre.etat.text()
    finally:
        liberer.set()
    qtbot.waitUntil(fenetre.liste.au_repos, timeout=20000)
    assert textes(fenetre, "Activimètre 1")[1] == "Non jugé"


def test_une_lecture_depassee_est_ignoree(ouverte):
    liste = ouverte.liste
    liste._sur_machine_lue(liste._jeton - 1, EtatMachine(SCANNER, False, "vieux"))
    assert textes(ouverte, "Scanner 1")[1] == "Non jugé"


def test_actualiser_relit_le_registre_et_garde_le_choix(ouverte, demo, qtbot):
    ouverte.liste.choisir("Scanner 1")
    retirer_machine(demo, ACCELERATEUR)  # depuis un autre PC

    assert ouverte.actualiser()

    assert list(ouverte.liste.lignes()) == ["Activimètre 1", "Scanner 1"]
    assert ouverte.liste.machine_choisie() == SCANNER
    qtbot.waitUntil(ouverte.liste.au_repos, timeout=20000)


def test_une_entree_fausse_est_montree(fenetre, demo, qtbot):
    with demo.open("a", encoding="utf-8") as fichier:
        fichier.write('\n[[machine]]\nnom = "Sans cahier"\nservice = "Radio"\n')
    fenetre.ouvrir_registre(demo)
    assert not fenetre.liste.a_corriger.isHidden()
    assert "Sans cahier" in fenetre.liste.a_corriger.text()
    assert len(fenetre.liste.lignes()) == 3
    qtbot.waitUntil(fenetre.liste.au_repos, timeout=20000)


def test_un_registre_illisible_garde_l_affichage(ouverte, tmp_path):
    assert not ouverte.ouvrir_registre(tmp_path / "absent.toml")
    assert len(ouverte.erreurs) == 1
    assert len(ouverte.liste.lignes()) == 3


def test_ajouter_modifier_et_retirer_une_machine(ouverte, demo, qtbot):
    nouvelle = Machine("Scanner 2", "Radiologie", "archives/scanner_2")
    ouverte._decrire_machine = lambda _machine: nouvelle
    assert ouverte.demander_ajout()
    assert ouverte.liste.machine_choisie() == nouvelle
    assert nouvelle in lire_registre(demo).machines

    renommee = Machine("Scanner B", "Urgences", "archives/scanner_2")
    ouverte._decrire_machine = lambda _machine: renommee
    assert ouverte.demander_modification()
    assert ouverte.liste.machine_choisie() == renommee

    ouverte._confirmer = lambda _question: False
    assert not ouverte.demander_retrait()
    ouverte._confirmer = lambda _question: True
    assert ouverte.demander_retrait()
    assert len(lire_registre(demo).machines) == 3
    assert ouverte.erreurs == []
    qtbot.waitUntil(ouverte.liste.au_repos, timeout=20000)


def test_une_machine_refusee_est_expliquee(ouverte, demo):
    ouverte._decrire_machine = lambda _machine: ACTIVIMETRE
    assert not ouverte.demander_ajout()
    assert "existe déjà" in ouverte.erreurs[0]


def test_les_actions_impossibles_sont_grisees(fenetre, demo, qtbot):
    assert not fenetre.action_ajouter.isEnabled()
    fenetre.ouvrir_registre(demo)
    assert fenetre.action_ajouter.isEnabled()
    assert not fenetre.action_retirer.isEnabled()
    fenetre.liste.choisir("Scanner 1")
    assert fenetre.action_retirer.isEnabled()
    qtbot.waitUntil(fenetre.liste.au_repos, timeout=20000)


def test_le_dialogue_propose_l_identifiant_du_cahier(demo, qtbot):
    registre = lire_registre(demo)
    dialogue = DialogueMachine(registre)
    qtbot.addWidget(dialogue)
    dialogue.champ_nom.setText(" Scanner bis ")
    dialogue.champ_service.setCurrentText("Radiologie")
    dialogue.definir_cahier(registre.chemin_cahier(SCANNER))
    assert dialogue.machine() == Machine(
        "Scanner bis", "Radiologie", SCANNER.cahier, SCANNER.identifiant
    )
    modification = DialogueMachine(registre, ACCELERATEUR)  # cahier absent
    qtbot.addWidget(modification)
    assert modification.machine() == ACCELERATEUR


def test_nouveau_registre(fenetre, tmp_path):
    assert fenetre.creer_registre(tmp_path / "machines.toml", "CHU X")
    assert fenetre.titre.text() == "CHU X"
    assert "Aucune machine" in fenetre.etat.text()


def test_le_dernier_registre_se_rouvre(qtbot, demo, tmp_path, monkeypatch):
    monkeypatch.setenv("MEDPHYSSUIVI_CONFIG", str(tmp_path / "config"))
    premiere = demarrer([str(demo)])
    qtbot.addWidget(premiere)
    seconde = demarrer([])
    qtbot.addWidget(seconde)
    assert len(seconde.liste.lignes()) == 3
    for f in (premiere, seconde):
        qtbot.waitUntil(f.liste.au_repos, timeout=20000)
    # Un partage débranché n'ouvre pas de boîte de dialogue au démarrage.
    preferences.retenir("dernier_registre", str(tmp_path / "absent.toml"))
    troisieme = demarrer([])
    qtbot.addWidget(troisieme)
    assert "introuvable" in troisieme.etat.text()


def test_le_coeur_ne_charge_pas_qt():
    code = (
        "import sys, medphyssuivi.etat, medphyssuivi.enregistrement; "
        "sys.exit(any(m.startswith('PySide6') for m in sys.modules))"
    )
    assert subprocess.run([sys.executable, "-c", code], check=False).returncode == 0
