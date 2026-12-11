"""Vérifie la duplication d'une page, complète ou sans les valeurs."""

import math
from datetime import date, datetime, timedelta, timezone

import pytest
from menus_reels import clic_droit
from PySide6.QtCore import QDateTime

from medphystools import Archive
from medphystools.archive import PageRefusee
from medphystools.edition import modifier_champs
from medphystools.export import SansImages, page_en_html
from medphystools.incertitudes import Composante
from medphystools.interface.espace_archive import LIBELLE_DUPLIQUER
from medphystools.interface.espace_saisie import (
    DescriptionCopie,
    DescriptionPage,
    DialogueDuplication,
    EspaceSaisie,
)
from medphystools.interface.fenetre import FenetrePrincipale
from medphystools.interface.onglet_ajustements import EditeurAjustements
from medphystools.interface.onglet_calculs import EditeurCalculs
from medphystools.interface.onglet_scalaires import EditeurScalaires
from medphystools.interface.onglet_tableau import EditeurTableau
from medphystools.page import (
    Ajustement,
    ColonneCalculee,
    GrandeurDerivee,
    OngletAjustements,
    OngletCalculs,
    OngletGraphes,
    OngletNotes,
    OngletScalaires,
    PhotoAnnotee,
    Scalaire,
    Tableau,
)

PARIS = timezone(timedelta(hours=1))
HEURE = datetime(2026, 11, 14, 9, 30, tzinfo=PARIS)
PLUS_TARD = datetime(2026, 12, 3, 14, 0, tzinfo=PARIS)
CERTIFICAT = Composante(type="B", valeur=1.0, relative=True, source="certificat")
HEURES = [0.0, 1.0, 2.0, 3.0, 4.0, 6.0, 8.0]


def points(a0):
    return "\n".join(f"{t!r}\t{a0 * math.exp(-t / 9)!r}" for t in HEURES)


@pytest.fixture
def arc(tmp_path):
    return Archive.creer(tmp_path / "A", "CHU X", "Resp.", date(2026, 11, 1))


def creer_espace(qtbot, monkeypatch, arc):
    resultat = EspaceSaisie()
    qtbot.addWidget(resultat)
    resultat.installer(arc)
    monkeypatch.setattr(resultat, "afficher_erreur", pytest.fail)
    resultat.questions = []
    monkeypatch.setattr(
        resultat, "_confirmer", lambda _titre, q: resultat.questions.append(q) or True
    )
    return resultat


@pytest.fixture
def espace(qtbot, arc, monkeypatch):
    return creer_espace(qtbot, monkeypatch, arc)


def editeur(espace, classe):
    return next(e for e in espace.editeurs() if isinstance(e, classe))


@pytest.fixture
def source(espace, arc, tmp_path):
    """Une page validée avec tous les types de contenu."""
    assert espace.creer_page(DescriptionPage("CQ", HEURE, "G.", None, ("cq",)))
    scalaires = espace.ajouter_onglet("scalaires")
    ligne = scalaires.lignes[0]
    ligne.nom.setText("a")
    ligne.valeur.setText("100")
    ligne.unite.setText("MBq")
    ligne.composantes = (CERTIFICAT,)
    serie = scalaires.ajouter_ligne()
    serie.nature.setCurrentIndex(1)
    serie.nom.setText("lot")
    serie.valeur.setText("007")
    scalaires.ligne_modifiee()
    tableau = espace.ajouter_onglet("tableau")
    tableau.champ_nom.setText("t")
    for colonne, nom, unite in zip(tableau.colonnes, ("h", "act"), ("h", "MBq")):
        colonne.nom.setText(nom)
        colonne.unite.setText(unite)
        colonne.composantes = (CERTIFICAT,)
    tableau.coller(points(100))
    assert espace.enregistrer_maintenant()

    calculs = espace.ajouter_onglet("calculs")
    for i, (nom, formule) in enumerate((("double", "2 * a"), ("dbl_t", "2 * t.act"))):
        ligne = calculs.lignes[0] if i == 0 else calculs.ajouter_ligne()
        ligne.nom.setText(nom)
        ligne.formule.setText(formule)
    assert espace.enregistrer_maintenant()
    ajust = espace.ajouter_onglet("ajustements")
    ajust.champ_nom.setText("fit")
    ajust.champ_x.setCurrentText("h")
    ajust.champ_y.setCurrentText("dbl_t")
    ajust.champ_modele.setCurrentIndex(ajust.champ_modele.findData("decroissance"))
    assert ajust.demander_ajustement(), ajust.message.text()
    graphes = espace.ajouter_onglet("graphes")
    assert espace.enregistrer_maintenant()
    identifiant = espace.page.id

    photo = tmp_path / "photo.png"
    photo.write_bytes(b"contenu")
    brut = tmp_path / "export.txt"
    brut.write_text("brut")
    piece = arc.joindre_fichier(identifiant, photo)
    page = arc.lire_page(identifiant)
    onglets = [
        o.model_copy(
            update={
                "texte": "# Méthode",
                "photos": (PhotoAnnotee(chemin=piece.chemin),),
            }
        )
        if isinstance(o, OngletNotes)
        else o
        for o in page.onglets
    ]
    assert any(isinstance(o, OngletGraphes) for o in onglets), graphes
    arc.modifier_page(
        modifier_champs(
            page,
            onglets=onglets,
            pieces_jointes=[piece],
            mesures=[*page.mesures, arc.importer_copie(brut, "brut")],
        )
    )
    arc.valider_page(identifiant)
    espace.installer(arc)
    return arc.lire_page(identifiant)


def contenu(arc, page):
    dossier = arc.emplacement_page(page.id)
    return {
        f.relative_to(dossier).as_posix(): f.read_bytes()
        for f in dossier.rglob("*")
        if f.is_file()
    }


def dupliquer(arc, source, avec_valeurs):
    return arc.dupliquer_page(source.id, "Suite", PLUS_TARD, "B.", avec_valeurs)


def test_la_copie_complete_reprend_tout_et_redevient_un_brouillon(arc, source):
    avant = contenu(arc, source)
    copie = arc.lire_page(dupliquer(arc, source, True).id)
    changes = {"id", "titre", "date_mesure", "date_saisie", "auteur", "statut"}
    assert copie.model_dump(exclude=changes) == source.model_dump(exclude=changes)
    assert copie.id == "2026-12-03_suite_0002"
    assert (copie.titre, copie.date_mesure, copie.auteur, copie.statut) == (
        "Suite",
        PLUS_TARD,
        "B.",
        "brouillon",
    )
    assert copie.date_saisie > source.date_saisie
    apres = contenu(arc, copie)
    assert {k: v for k, v in apres.items() if k != "page.json"} == {
        k: v for k, v in avant.items() if k != "page.json"
    }
    assert contenu(arc, source) == avant
    assert set(arc.etats_fichiers(copie).values()) == {"intact"}
    (entree,) = arc.historique(copie.id)
    assert entree.nature == "création"
    assert entree.motif == f"dupliquée depuis {source.id}, avec ses valeurs"
    assert arc.modifications_externes() == []


def test_la_copie_ne_depend_pas_de_l_original(arc, source):
    copie = dupliquer(arc, source, True)
    arc.supprimer_page(source.id, "essai")
    assert set(arc.etats_fichiers(copie).values()) == {"intact"}
    assert len(arc.lire_tableau(copie.id, "t")) == len(HEURES)


def test_sans_les_valeurs_seule_l_organisation_reste(arc, source):
    copie = arc.lire_page(dupliquer(arc, source, False).id)
    assert copie.pieces_jointes == ()
    assert [g.nom for g in copie.mesures] == ["t"]
    assert copie.grandeur("t") == source.grandeur("t")
    assert len(arc.lire_tableau(copie.id, "t")) == 0
    assert sorted(contenu(arc, copie)) == ["brut/t.csv", "page.json"]
    assert [o.titre for o in copie.onglets] == [o.titre for o in source.onglets]
    par_type = {type(o): o for o in copie.onglets}
    assert par_type[OngletNotes].texte == "# Méthode"
    assert par_type[OngletNotes].photos == ()
    assert [(p.nature, p.nom, p.unite) for p in par_type[OngletScalaires].prevus] == [
        ("scalaire", "a", "MBq"),
        ("identifiant", "lot", None),
    ]
    assert [(p.nom, p.formule) for p in par_type[OngletCalculs].prevus] == [
        ("double", "2 * a"),
        ("dbl_t", "2 * t.act"),
    ]
    assert par_type[OngletAjustements].prereglage.y == "dbl_t"
    # La valeur de l'identifiant, entre guillemets : une heure peut contenir « 007 ».
    assert '"007"' not in (arc.emplacement_page(copie.id) / "page.json").read_text()


def test_dupliquer_deux_fois_sans_les_valeurs_ne_perd_rien(arc, source):
    copie = dupliquer(arc, source, False)
    seconde = dupliquer(arc, copie, False)
    assert seconde.onglets == copie.onglets
    assert seconde.mesures == copie.mesures


def test_ouvrir_la_copie_vide_ne_la_modifie_pas(espace, arc, source):
    copie = dupliquer(arc, source, False)
    assert espace.ouvrir_page(copie.id)
    assert espace.saisies_incompletes() == []
    assert not espace.modifications_en_attente()
    assert espace.enregistrer_maintenant()
    assert len(arc.historique(copie.id)) == 1
    assert espace.peut_quitter_la_page()
    assert espace.questions == []


def test_remplir_la_copie_vide_refait_calculs_et_ajustement(
    qtbot, monkeypatch, espace, arc, source
):
    copie = dupliquer(arc, source, False)
    assert espace.ouvrir_page(copie.id)
    ligne = editeur(espace, EditeurScalaires).lignes[0]
    assert (ligne.nom.text(), ligne.unite.text()) == ("a", "MBq")
    ligne.valeur.setText("30")
    ligne.composantes = (CERTIFICAT,)
    tableau = editeur(espace, EditeurTableau)
    tableau.coller(points(50))
    assert espace.enregistrer_maintenant()

    def refait():
        assert {"double", "dbl_t", "fit"} <= {
            g.nom for g in arc.lire_page(copie.id).mesures
        }

    qtbot.waitUntil(lambda: _passe(refait), timeout=8000)
    page = arc.lire_page(copie.id)
    assert page.grandeur("a").valeur == 30
    assert isinstance(page.grandeur("double"), GrandeurDerivee)
    assert page.grandeur("double").valeur == pytest.approx(60)
    assert isinstance(page.grandeur("dbl_t"), ColonneCalculee)
    fit = page.grandeur("fit")
    assert isinstance(fit, Ajustement)
    assert (fit.x, fit.y) == ("h", "dbl_t")
    assert 100 == pytest.approx(
        next(p.valeur for p in fit.parametres if p.unite == "MBq"), rel=1e-3
    )
    par_type = {type(o): o for o in page.onglets}
    assert par_type[OngletCalculs].prevus == ()
    assert [p.nom for p in par_type[OngletScalaires].prevus] == ["lot"]
    # Ce qui n'est pas rempli survit à une fermeture, et la validation le dit.
    autre = creer_espace(qtbot, monkeypatch, arc)
    assert autre.ouvrir_page(copie.id)
    noms = [x.nom.text() for x in editeur(autre, EditeurScalaires).lignes]
    assert noms == ["a", "lot"]
    assert autre.demander_validation()
    assert "Restent sans valeur : lot." in autre.questions[-1]


def _passe(verification):
    try:
        verification()
    except AssertionError:
        return False
    return True


def test_un_ajustement_prepare_attend_sa_colonne_calculee(espace, arc, source):
    copie = dupliquer(arc, source, False)
    assert espace.ouvrir_page(copie.id)
    ajust = editeur(espace, EditeurAjustements)
    ajust._ajuster_tout_seul()
    assert ajust.ajustement is None
    assert ajust.message.isHidden()


def test_une_ligne_incomplete_reste_prevue(espace, arc, source):
    copie = dupliquer(arc, source, False)
    assert espace.ouvrir_page(copie.id)
    scalaires = editeur(espace, EditeurScalaires)
    scalaires.lignes[0].valeur.setText("illisible")
    assert espace.enregistrer_maintenant()
    assert scalaires.prevus_sans_valeur() == ["a", "lot"]


def test_retirer_une_ligne_prevue_la_retire_vraiment(espace, arc, source):
    copie = dupliquer(arc, source, False)
    assert espace.ouvrir_page(copie.id)
    scalaires = editeur(espace, EditeurScalaires)
    scalaires.retirer_ligne(scalaires.lignes[0])
    calculs = editeur(espace, EditeurCalculs)
    calculs.retirer_ligne(calculs.lignes[0])
    assert espace.enregistrer_maintenant()
    par_type = {type(o): o for o in arc.lire_page(copie.id).onglets}
    assert [p.nom for p in par_type[OngletScalaires].prevus] == ["lot"]
    assert [p.nom for p in par_type[OngletCalculs].prevus] == ["dbl_t"]


def test_une_mesure_ajoutee_ne_retire_pas_les_lignes_prevues(espace, arc, source):
    copie = dupliquer(arc, source, False)
    assert espace.ouvrir_page(copie.id)
    scalaires = editeur(espace, EditeurScalaires)
    scalaires.ajouter_mesure(
        Scalaire(nom="a", valeur=1.0, unite="MBq", composantes=(CERTIFICAT,))
    )
    assert sorted(x.nom.text() for x in scalaires.lignes) == ["a", "lot"]


def test_une_piece_jointe_alteree_refuse_la_copie_sans_rien_laisser(arc, source):
    piece = source.pieces_jointes[0].chemin
    (arc.emplacement_page(source.id) / piece).write_bytes(b"autre")
    with pytest.raises(ValueError, match="a changé"):
        dupliquer(arc, source, True)
    assert arc.identifiants() == [source.id]
    assert len(list((arc.racine / "pages").iterdir())) == 1


def test_un_original_modifie_a_la_main_est_refuse(arc, source):
    tableau = next(g for g in source.mesures if isinstance(g, Tableau))
    chemin = arc.emplacement_page(source.id) / tableau.fichier
    chemin.write_text(chemin.read_text() + "9.0,1.0\n")
    with pytest.raises(PageRefusee, match="hors du logiciel"):
        dupliquer(arc, source, True)


def test_le_dialogue_exige_une_date_et_propose_les_deux_copies(qtbot, source):
    dialogue = DialogueDuplication(source, "Resp.")
    qtbot.addWidget(dialogue)
    assert dialogue.champ_date.text() == "à renseigner"
    assert not dialogue.bouton_dupliquer.isEnabled()
    dialogue.champ_date.setDateTime(QDateTime(2026, 12, 3, 14, 0, 0))
    assert dialogue.bouton_dupliquer.isEnabled()
    assert dialogue.description().avec_valeurs
    dialogue.choix_sans_valeurs.setChecked(True)
    assert not dialogue.description().avec_valeurs
    assert "ne le sont pas" in dialogue.explication.text()
    dialogue.champ_titre.setText(" ")
    assert not dialogue.bouton_dupliquer.isEnabled()


@pytest.mark.parametrize("avec_valeurs", [True, False])
def test_le_clic_droit_duplique_puis_ouvre_la_copie(
    qtbot, monkeypatch, menus, arc, source, avec_valeurs
):
    fenetre = FenetrePrincipale()
    qtbot.addWidget(fenetre)
    fenetre.show()
    saisie, archive = fenetre.espace_saisie, fenetre.espace_archive
    monkeypatch.setattr(saisie, "afficher_erreur", pytest.fail)
    monkeypatch.setattr(
        saisie,
        "_decrire_copie",
        lambda _page: DescriptionCopie("Suite", PLUS_TARD, "B.", avec_valeurs),
    )
    assert fenetre.ouvrir_archive(arc.racine)
    qtbot.waitUntil(
        lambda: saisie.isEnabled() and archive.modele.rowCount() == 1, timeout=8000
    )
    menus.action_a_lancer = LIBELLE_DUPLIQUER
    rectangle = archive.liste.visualRect(archive.modele.index(0, 0))
    clic_droit(archive.liste.viewport(), rectangle.center())
    qtbot.waitUntil(lambda: saisie.page is not None, timeout=8000)
    assert saisie.page.titre == "Suite"
    assert fenetre.espaces.currentWidget() is saisie
    qtbot.waitUntil(lambda: archive.modele.rowCount() == 2, timeout=8000)
    # La fiche d'une copie vide s'affiche aussi.
    archive.afficher_page(saisie.page.id)
    fenetre.close()


def test_le_pdf_d_une_copie_vide_se_prepare(arc, source):
    copie = dupliquer(arc, source, False)
    html = page_en_html(arc, copie.id, SansImages())
    assert "Suite" in html
    assert "illisible" not in html


def test_une_modification_en_attente_est_copiee(espace, arc, monkeypatch):
    assert espace.creer_page(DescriptionPage("CQ", HEURE, "G.", None, ()))
    origine = espace.page.id
    espace.champ_description.setText("nouvelle")
    monkeypatch.setattr(
        espace,
        "_decrire_copie",
        lambda _page: DescriptionCopie("Suite", PLUS_TARD, "B.", True),
    )
    assert espace.demander_duplication(origine)
    assert espace.page.id != origine
    assert espace.page.description == "nouvelle"
