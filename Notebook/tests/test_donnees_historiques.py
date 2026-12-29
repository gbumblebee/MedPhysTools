"""Import de mesures antérieures au cahier : lecture, refus, page créée, menu."""

from datetime import date, datetime

import openpyxl
import pytest
from PySide6.QtWidgets import QApplication

from medphystools import Archive
from medphystools.donnees_historiques import (
    TAG_HISTORIQUE,
    HistoriqueInvalide,
    creer_page_historique,
    lire_date_de_mesure,
    lire_historique,
    pages_historiques,
)
from medphystools.interface.fenetre import FenetrePrincipale
from medphystools.interface.import_historique import DialogueHistorique, message_refus

ENTETE = "date;grandeur;valeur;u;unite;commentaire\n"
MACHINE = "chu.mednuc.activimetre.capintec-crc55.123"


@pytest.fixture
def arc(tmp_path):
    return Archive.creer(tmp_path / "A", "CHU", "G. Démo", date(2026, 1, 1))


def ecrire(dossier, texte, nom="ancien.csv", codage="utf-8"):
    chemin = dossier / nom
    chemin.write_text(texte, encoding=codage)
    return chemin


CORRECT = (
    ENTETE + "12/02/2025;ecart_max;2,1;0,4;%;après réparation\n"
    "15/01/2025 09:30;ecart_max;1,8;;%;\n"
    ";;;;;\n"
    "2025-01-15;linearite.fond;0.02;0.01;MBq;\n"
)


def test_un_fichier_correct_redonne_ses_valeurs(arc, tmp_path):
    donnees = lire_historique(ecrire(tmp_path, CORRECT, codage="cp1252"))
    assert donnees.nombre == 3
    assert donnees.avertissements == [
        "« ecart_max » : 1 mesure(s) sans incertitude, comptée nulle."
    ]
    page = creer_page_historique(arc, donnees, "G.", MACHINE)
    assert page.statut == "brouillon" and page.tags == (TAG_HISTORIQUE,)
    assert page.machine == MACHINE
    assert [p.id for p in pages_historiques(arc)] == [page.id]
    # Trié par date ; l'heure inconnue est midi ; l'incertitude absente reste vide.
    tableau = arc.page(page.id).tableau("ecart_max")
    dates = [datetime.fromisoformat(d) for d in tableau["date"]]
    assert [(d.day, d.month, d.hour, d.minute) for d in dates] == [
        (15, 1, 9, 30),
        (12, 2, 12, 0),
    ]
    assert list(tableau["valeur"]) == [1.8, 2.1]
    assert tableau["u"].isna().tolist() == [True, False]
    assert tableau["commentaire"].tolist() == [None, "après réparation"]
    avec_u = arc.page(page.id).tableau_avec_incertitudes("ecart_max")
    assert avec_u["u_valeur"].tolist() == pytest.approx([0.0, 0.4])
    assert avec_u.attrs["unites"]["valeur"] == "%"
    # Le nom du script fait partie du nom du tableau.
    assert "linearite__fond" in [g.nom for g in page.mesures]
    # Le fichier d'origine est joint, à l'identique.
    (piece,) = page.pieces_jointes
    joint = arc.chemin_piece_jointe(page.id, piece.chemin)
    assert joint.read_bytes() == (tmp_path / "ancien.csv").read_bytes()
    assert arc.modifications_non_tracees() == []


def test_un_classeur_excel_se_lit_aussi(tmp_path):
    classeur = openpyxl.Workbook()
    classeur.active.append(["Date", "Grandeur", "Valeur", "Unité"])
    classeur.active.append([datetime(2025, 3, 1), "bruit", 5.25, "HU"])
    classeur.save(tmp_path / "ancien.xlsx")
    (serie,) = lire_historique(tmp_path / "ancien.xlsx").series
    assert (serie.nom, serie.unite) == ("bruit", "HU")
    assert (serie.mesures[0].valeur, serie.mesures[0].u) == (5.25, None)
    assert serie.mesures[0].date.replace(tzinfo=None) == datetime(2025, 3, 1, 12)


def test_toutes_les_erreurs_sont_listees_avec_leur_ligne(tmp_path):
    chemin = ecrire(
        tmp_path,
        ENTETE + "31/02/2025;bruit;5;;HU;\n"
        "01/03/2025;bruit;cinq;-1;HU;\n"
        "01/03/2025;écart max;5;;HU;\n"
        "01/03/2099;bruit;5;;HU;\n"
        "01/03/2025;bruit;5;;;\n"
        "01/03/2025;bruit;5;;HU;\n"
        "02/03/2025;bruit;5;;mm;\n"
        "02/03/2025;Bruit;5;;HU;\n"
        "02/03/2025;bruit;5;;patate;\n",
    )
    with pytest.raises(HistoriqueInvalide) as refus:
        lire_historique(chemin)
    texte = str(refus.value)
    for attendu in (
        "Ligne 2 : date « 31/02/2025 » illisible",
        "Ligne 3 : « cinq » n'est pas un nombre. incertitude u négative.",
        "Ligne 4 : grandeur « écart max » invalide",
        "« écart_max »",
        "Ligne 5 : date « 01/03/2099 » dans le futur",
        "Ligne 6 : case(s) vide(s) : unite",
        "Ligne 8 : « bruit » est en mm, mais en HU",
        "Ligne 10 :",
        "trop proches",
    ):
        assert attendu in texte, texte
    assert "Ligne 7 " not in texte


@pytest.mark.parametrize(
    ("entete", "message"),
    [
        ("date;grandeur;valeur;U;unite", "divisée par son facteur k"),
        ("date;grandeur;valeur", "absente(s) : unite"),
        ("date;grandeur;valeur;unite;operateur", "« operateur » inconnue"),
        ("date;date;grandeur;valeur;unite", "deux fois"),
    ],
)
def test_un_entete_faux_est_explique(tmp_path, entete, message):
    chemin = ecrire(tmp_path, f"{entete}\n01/03/2025;bruit;5;1;HU\n")
    with pytest.raises(HistoriqueInvalide) as refus:
        lire_historique(chemin)
    assert message in str(refus.value)
    assert "Première ligne attendue : date;grandeur" in str(refus.value)


def test_un_fichier_vide_ou_illisible_est_explique(tmp_path):
    for nom, texte, message in (
        ("vide.csv", "", "vide"),
        ("entete.csv", ENTETE, "aucune mesure"),
        ("notes.pdf", "x", "non pris en charge"),
    ):
        with pytest.raises(HistoriqueInvalide, match=message):
            lire_historique(ecrire(tmp_path, texte, nom))
    with pytest.raises(ValueError, match="illisible"):
        lire_date_de_mesure("mars 2025")


def test_une_mesure_ne_s_importe_pas_deux_fois(arc, tmp_path):
    page = creer_page_historique(arc, lire_historique(ecrire(tmp_path, CORRECT)), "G.")
    suite = CORRECT + "12/03/2025;ecart_max;1,9;0,4;%;\n"
    with pytest.raises(HistoriqueInvalide) as refus:
        creer_page_historique(
            arc, lire_historique(ecrire(tmp_path, suite, "suite.csv")), "G."
        )
    assert "« ecart_max » : 2 mesure(s) déjà importée(s)" in str(refus.value)
    assert page.id in str(refus.value)
    assert len(arc.identifiants()) == 1
    # Les seules mesures nouvelles passent.
    nouvelles = ENTETE + "12/03/2025;ecart_max;1,9;0,4;%;\n"
    creer_page_historique(
        arc, lire_historique(ecrire(tmp_path, nouvelles, "suite.csv")), "G."
    )
    assert len(pages_historiques(arc)) == 2


def test_une_mesure_repetee_dans_le_fichier_est_signalee(tmp_path):
    ligne = "12/03/2025;bruit;5;1;HU;\n"
    donnees = lire_historique(ecrire(tmp_path, ENTETE + ligne * 2))
    assert "1 mesure(s) répétée(s)" in donnees.avertissements[0]


def test_le_message_de_refus_reste_court():
    texte = message_refus([f"Ligne {i}" for i in range(40)])
    assert "Ligne 14" in texte and "Ligne 15" not in texte
    assert "25 autre(s) erreur(s)" in texte


@pytest.fixture
def fenetre(qtbot, arc, monkeypatch):
    fenetre = FenetrePrincipale()
    qtbot.addWidget(fenetre)
    assert not fenetre.action_historique.isEnabled()
    fenetre.erreurs = []
    monkeypatch.setattr(fenetre, "afficher_erreur", fenetre.erreurs.append)
    assert fenetre.ouvrir_archive(arc.racine)
    qtbot.waitUntil(fenetre.action_historique.isEnabled, timeout=30000)
    yield fenetre
    fenetre.espace_archive.arreter()


def test_le_menu_importe_et_montre_la_page(fenetre, tmp_path, monkeypatch):
    chemin = ecrire(tmp_path, CORRECT)
    monkeypatch.setattr(fenetre, "_choisir_fichier_historique", lambda: str(chemin))
    vus = []

    def accepter(donnees):
        dialogue = DialogueHistorique(fenetre.archive, donnees, fenetre)
        vus.append([dialogue.table.item(0, c).text() for c in range(5)])
        assert "sans incertitude" in dialogue.avertissements.text()
        assert dialogue.auteur() == "G. Démo"
        dialogue.champ_titre.clear()
        assert not dialogue.bouton_importer.isEnabled()
        dialogue.champ_titre.setText("Ancien tableur")
        return dialogue

    monkeypatch.setattr(fenetre, "_decrire_historique", accepter)
    assert fenetre.demander_import_historique()
    assert vus == [["ecart_max", "%", "2", "15/01/2025", "12/02/2025"]]
    (page,) = pages_historiques(fenetre.archive)
    assert page.titre == "Ancien tableur"
    assert fenetre.espace_archive.fiche.page.id == page.id
    assert fenetre.espaces.currentWidget() is fenetre.espace_archive
    QApplication.processEvents()
    # Une seconde fois : refusé, sans nouvelle page.
    assert not fenetre.demander_import_historique()
    assert "déjà importée" in fenetre.erreurs[0]
    assert len(fenetre.archive.identifiants()) == 1


def test_un_import_annule_ou_faux_n_ecrit_rien(fenetre, tmp_path, monkeypatch):
    monkeypatch.setattr(fenetre, "_choisir_fichier_historique", lambda: "")
    assert not fenetre.demander_import_historique()
    chemin = ecrire(tmp_path, CORRECT)
    monkeypatch.setattr(fenetre, "_choisir_fichier_historique", lambda: str(chemin))
    monkeypatch.setattr(fenetre, "_decrire_historique", lambda _d: None)
    assert not fenetre.demander_import_historique()
    assert fenetre.erreurs == []
    ecrire(tmp_path, ENTETE + "hier;bruit;5;;HU;\n")
    assert not fenetre.demander_import_historique()
    assert "Rien n'a été importé" in fenetre.erreurs[0]
    assert fenetre.archive.identifiants() == []
