"""Vérifie le bilan de suivi : constats, brouillon, PDF, et page créée dans le cahier."""

import csv
import json
import math
import shutil
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from conftest import DEBUT, importer
from medphysanalysis.rapport import Compilation, programme_latex
from medphystools import Archive
from medphystools.donnees_historiques import lire_historique

from medphyssuivi import bilan_enregistrement, bilan_latex
from medphyssuivi.bilan import (
    Bilan,
    BilanImpossible,
    Brouillon,
    Commentaire,
    chemin_brouillon,
    constater,
    ecrire_mesure,
    ecrire_nombre,
    garder_brouillon,
    lire_brouillon,
    preparer_section,
)
from medphyssuivi.bilan_enregistrement import TAG_BILAN, enregistrer_bilan
from medphyssuivi.bilan_latex import composer, texte_latex
from medphyssuivi.enregistrement import enregistrer_reglages
from medphyssuivi.etat import Niveau
from medphyssuivi.registre import Machine
from medphyssuivi.series import lire_series

VALEURS = (10.0, 10.2, 9.8, 10.1, 9.9, 12.0, 10.0)
MACHINE = Machine("Activimètre", "MN", "cahier")
QUAND = datetime(2026, 12, 1, 9, tzinfo=timezone.utc)
MISE_EN_PAGE = Path(__file__).parents[1] / "exemples" / "mise_en_page_bilan.tex"
avec_latex = pytest.mark.skipif(programme_latex() is None, reason="LaTeX absent")


def afficher(archive, nom="lin.a", **champs):
    machine = lire_series(archive)
    serie = machine.series[nom]
    reglages = replace(machine.reglages_de(nom), affichee=True, **champs)
    return enregistrer_reglages(
        archive, serie, reglages, "Alice", en_vigueur=machine.en_vigueur(nom)
    )


@pytest.fixture
def suivi(cahier, controler):
    """Sept contrôles du script « lin », dont un hors limites, et un script affiché de plus."""
    for jour, valeur in enumerate(VALEURS):
        controler(jour * 30, valeur)
    controler(5, 3.0, script="autre")
    afficher(cahier, nombre_reference=5, tolerance=1.0, cible=10.0, source="NF 1 & 2")
    afficher(cahier, "autre.a")
    return cahier


def section_de(archive, machine=MACHINE, commentaires=None, non_retenues=()):
    return preparer_section(
        machine, archive, lire_series(archive), commentaires, non_retenues
    )


@pytest.fixture
def sans_latex(monkeypatch):
    """Remplace la compilation, lente, par un PDF factice."""
    composes = []

    def compiler(dossier, nom):
        composes.append((dossier / nom).read_text("utf-8"))
        (dossier / "bilan.pdf").write_bytes(b"%PDF " + str(len(composes)).encode())
        (dossier / "bilan.log").write_text("journal")
        return Compilation(dossier / "bilan.pdf", "")

    monkeypatch.setattr(bilan_latex, "compiler", compiler)
    return composes


# --- Contenu --------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("valeur", "ecart", "attendu"),
    [
        (10.123456, 0.0234, "10,123"),
        (-1.5, 0.1, "−1,50"),
        (1234.0, 150.0, "1230"),
        (3.0, math.nan, "3"),
        (math.nan, 1.0, "—"),
        (1.23456e-8, 2e-10, "1,235e−08"),
        (2.5e8, 1e6, "2,500e+08"),
        (0.0, 1e-9, "0,0e+00"),
    ],
)
def test_nombres_arrondis_selon_leur_ecart(valeur, ecart, attendu):
    assert ecrire_nombre(valeur, ecart) == attendu


def test_mesure_avec_incertitude_elargie():
    assert ecrire_mesure(10.0, 0.1) == "10,00 ± 0,20"
    assert ecrire_mesure(10.0, 0.0) == "10"
    assert ecrire_mesure(10.0, math.nan) == "10"


def test_constat_limite_a_la_periode(suivi):
    lin = section_de(suivi).grandeurs[1]
    assert lin.serie.nom == "lin.a"

    tout = constater(lin, None)
    assert (tout.mesures, tout.niveaux) == (
        7,
        {Niveau.CONFORME: 6, Niveau.HORS_TOLERANCE: 1},
    )
    assert (tout.niveau, tout.position) == (Niveau.CONFORME, 6)
    assert tout.brouillons == 7

    # La période s'arrête au contrôle hors tolérance : c'est lui qui donne l'état.
    debut = DEBUT.replace(tzinfo=None)
    constat = constater(lin, (debut, debut + timedelta(days=160)))
    assert (constat.niveau, constat.position) == (Niveau.HORS_TOLERANCE, 5)

    vide = constater(lin, (debut - timedelta(days=9), debut - timedelta(days=5)))
    assert (vide.niveau, vide.position, vide.mesures) == (Niveau.NON_JUGE, None, 0)


def test_ce_qui_manque_au_bilan_est_ecrit(suivi):
    section = section_de(suivi, non_retenues=["autre.a"])
    assert [g.serie.nom for g in section.grandeurs] == ["lin.a"]
    assert "non retenues" in section.a_signaler[0]


def test_grandeurs_sans_commentaire(suivi):
    dit = {"lin.a": Commentaire("Stable.", "Bob", QUAND)}
    bilan = Bilan("CHU", "Bob", (section_de(suivi, commentaires=dit),))
    assert len(bilan.sans_commentaire) == 1


# --- Brouillon ------------------------------------------------------------------------------------


def test_brouillon_relu_a_l_identique_hors_de_git(cahier):
    assert lire_brouillon(cahier) == Brouillon()
    brouillon = Brouillon(
        {"lin.a": Commentaire("Été : 2σ\nligne 2", "", QUAND)}, frozenset({"b"})
    )
    commit = cahier.dernier_commit()
    garder_brouillon(cahier, brouillon)
    assert lire_brouillon(cahier) == brouillon
    assert chemin_brouillon(cahier).parent.name == "analyses_en_cours"
    assert cahier.dernier_commit() == commit
    assert cahier.modifications_non_tracees() == []

    garder_brouillon(cahier, Brouillon())
    assert not chemin_brouillon(cahier).exists()


@pytest.mark.parametrize("contenu", ["{", "[]", '{"format": 9}', '{"format": 1}'])
def test_brouillon_abime_mis_de_cote(cahier, contenu):
    chemin = chemin_brouillon(cahier)
    chemin.parent.mkdir(exist_ok=True)
    chemin.write_text(contenu, "utf-8")
    with pytest.raises(ValueError, match="illisible"):
        lire_brouillon(cahier)
    assert chemin.with_suffix(".illisible").read_text("utf-8") == contenu
    assert lire_brouillon(cahier) == Brouillon()


# --- Mise en forme --------------------------------------------------------------------------------


def test_texte_libre_sans_commande_latex():
    assert texte_latex(r"5 % & \input{x}") == r"5~\% \& \textbackslash{}input\{x\}"
    assert texte_latex("a ≤ 2σ") == r"a \ensuremath{\leq} 2\ensuremath{\sigma}"
    assert texte_latex("un\n\ndeux") == "un\\par\n\\par\ndeux"
    assert "--" not in texte_latex("----")


def test_document_complet(suivi, sans_latex, tmp_path):
    enregistre = lire_series(suivi)
    serie = enregistre.series["lin.a"]
    reglages = enregistre.reglages_de("lin.a").exclure(
        serie.points[5], "source mal posée"
    )
    enregistrer_reglages(
        suivi, serie, reglages, "Alice", en_vigueur=enregistre.en_vigueur("lin.a")
    )
    dit = {"lin.a": Commentaire("Rien à dire.", "Bob", QUAND)}
    bilan = Bilan("CHU X", "Bob", (section_de(suivi, commentaires=dit),))

    composer(bilan, tmp_path / "sortie")

    (source,) = sans_latex
    for attendu in (
        "CHU X",
        "Activimètre",
        "Rien à dire.",
        "Bob, le 01/12/2026",
        "source mal posée",
        r"NF 1 \& 2",
        "Sans commentaire.",
        "(brouillon)",
        "10,00~± 0,20",
        "toutes les mesures, du 10/01/2026 au 09/07/2026",
    ):
        assert attendu in source, attendu
    figures = sorted(p.name for p in (tmp_path / "sortie" / "figures").iterdir())
    assert figures == ["01_autre_a.pdf", "02_lin_a.pdf"]


def test_mise_en_page_copiee_avec_son_logo(suivi, sans_latex, tmp_path):
    commune = tmp_path / "commune"
    commune.mkdir()
    (commune / "logo.png").write_bytes(b"image")
    (commune / "autre.png").write_bytes(b"image")
    trame = commune / "chu.tex"
    trame.write_text(r"\lhead{\includegraphics[height=8mm]{logo}}", "utf-8")
    composer(Bilan("", "Bob", (section_de(suivi),)), tmp_path / "s", trame)
    assert r"\input{mise_en_page}" in sans_latex[0]
    assert (tmp_path / "s" / "logo.png").exists()
    assert not (tmp_path / "s" / "autre.png").exists()

    with pytest.raises(BilanImpossible, match="illisible"):
        composer(
            Bilan("", "Bob", (section_de(suivi),)), tmp_path / "t", commune / "x.tex"
        )


@avec_latex
def test_pdf_compile_avec_des_caracteres_speciaux(suivi, tmp_path):
    texte = (
        "Dérive ≤ 2σ : 50 % à 10:30, µ_1 & #3 {ok} \\relax ~ ^2 -- « fin »\n\nSuite 漢"
    )
    section = section_de(
        suivi, commentaires={"lin.a": Commentaire(texte, "Bob", QUAND)}
    )
    periode = (datetime(2026, 1, 1), datetime(2026, 12, 31))
    bilan = Bilan("CHU <X>", "Bob", (section, section), periode)
    compose = composer(bilan, tmp_path / "sortie", MISE_EN_PAGE)
    assert compose.pdf.read_bytes().startswith(b"%PDF")
    # Seul le caractère impossible à imprimer est signalé.
    (avertissement,) = compose.avertissements
    assert avertissement.endswith(": 漢")


@avec_latex
def test_erreur_latex_expliquee(suivi, tmp_path):
    fausse = tmp_path / "fausse.tex"
    fausse.write_text(r"\commandeinconnue", "utf-8")
    with pytest.raises(BilanImpossible, match="Undefined control sequence"):
        composer(Bilan("", "Bob", (section_de(suivi),)), tmp_path / "s", fausse)


# --- Enregistrement -------------------------------------------------------------------------------


def pages_de_bilan(archive):
    pages = [archive.lire_page(i) for i in archive.identifiants()]
    return [p for p in pages if TAG_BILAN in p.tags]


def test_page_creee_avec_tout_le_bilan(suivi, sans_latex):
    dit = {"lin.a": Commentaire("Stable.", "", QUAND)}
    avant = {i: suivi.lire_page(i) for i in suivi.identifiants()}
    points = len(lire_series(suivi).series["lin.a"].points)
    bilan = Bilan("CHU", " Bob ", (section_de(suivi, commentaires=dit),))

    resultat = enregistrer_bilan(bilan)

    (page,) = pages_de_bilan(suivi)
    assert resultat.pages[0].page == page.id
    assert resultat.export is None
    assert page.titre == f"Bilan de suivi du {datetime.now():%d/%m/%Y}"
    assert (page.statut, page.auteur) == ("brouillon", "Bob")
    # Un commentaire écrit sans nom prend celui de l'auteur du bilan.
    assert "Stable.\n— Bob, le 01/12/2026" in page.onglets[0].texte
    joints = {
        p.chemin.removeprefix("pieces_jointes/bilan/") for p in page.pieces_jointes
    }
    assert joints == {
        "bilan.pdf",
        "bilan.tex",
        "figures/01_autre_a.pdf",
        "figures/02_lin_a.pdf",
        "points.csv",
        "reglages.json",
    }
    # Rien d'autre n'a changé dans le cahier, et le bilan n'ajoute aucune mesure.
    assert {i: suivi.lire_page(i) for i in avant} == avant
    assert suivi.modifications_non_tracees() == []
    relues = lire_series(suivi)
    assert len(relues.series["lin.a"].points) == points
    assert relues.problemes == ()


def test_points_et_reglages_permettent_de_refaire_le_bilan(suivi, sans_latex, tmp_path):
    periode = (datetime(2026, 1, 1), datetime(2026, 2, 15))
    enregistrer_bilan(Bilan("CHU", "Bob", (section_de(suivi),), periode))
    (page,) = pages_de_bilan(suivi)
    dossier = suivi.emplacement_page(page.id) / "pieces_jointes" / "bilan"
    with (dossier / "points.csv").open(encoding="utf-8-sig", newline="") as fichier:
        lignes = [x for x in csv.DictReader(fichier, delimiter=";")]
    lin = [x for x in lignes if x["grandeur"] == "lin.a"]
    assert [float(x["valeur"]) for x in lin] == list(VALEURS)
    assert [x["dans_la_periode"] for x in lin] == ["oui"] * 2 + ["non"] * 5
    assert [x["reference"] for x in lin] == ["oui"] * 5 + ["non"] * 2
    assert lin[5]["statut"] == "hors_tolerance"

    reglages = json.loads((dossier / "reglages.json").read_text("utf-8"))
    decrite = reglages["grandeurs"]["lin.a"]
    assert decrite["decision"]["tolerance"] == 1.0
    assert decrite["centre"] == pytest.approx(10.0)
    assert reglages["periode"] == ["2026-01-01T00:00:00", "2026-02-15T00:00:00"]


@pytest.fixture
def seconde(tmp_path):
    """Le cahier d'une seconde machine, avec des données historiques affichées."""
    archive = Archive.creer(tmp_path / "second", "CHU X", "G.", date(2026, 1, 1))
    importer(
        archive,
        tmp_path,
        "2026-01-05;bruit;1,0;;HU;\n2026-02-05;bruit;1,1;;HU;\n"
        "2026-03-05;bruit;0,9;;HU;\n",
    )
    afficher(archive, "bruit", nombre_reference=3)
    return archive


def test_un_cahier_ne_recoit_que_sa_machine(suivi, seconde, sans_latex, tmp_path):
    sections = (section_de(suivi), section_de(seconde, Machine("Scanner", "RX", "s")))
    export = tmp_path / "export"
    export.mkdir()

    resultat = enregistrer_bilan(Bilan("CHU", "Bob", sections), dossier_export=export)
    enregistrer_bilan(Bilan("CHU", "Bob", sections), dossier_export=export)

    assert [p.machine.nom for p in resultat.pages] == ["Activimètre", "Scanner"]
    complet = next(s for s in sans_latex if "Scanner" in s and "Activimètre" in s)
    assert "bruit" in complet
    # Un second export le même jour ne remplace pas le premier.
    assert len(list(export.glob("Bilan_de_suivi_*.pdf"))) == 2
    assert resultat.export.exists()
    for archive, absents in (
        (suivi, ("Scanner", "bruit")),
        (seconde, ("Activimètre", "lin.a")),
    ):
        dossier = archive.emplacement_page(pages_de_bilan(archive)[0].id)
        textes = [
            f.read_text("utf-8")
            for f in dossier.rglob("*")
            if f.suffix in (".tex", ".csv", ".json")
        ]
        assert len(textes) == 4
        assert not any(absent in texte for absent in absents for texte in textes)


def test_un_cahier_en_panne_n_empeche_pas_les_autres(suivi, seconde, sans_latex):
    sections = (section_de(suivi), section_de(seconde, Machine("Scanner", "RX", "s")))
    shutil.rmtree(suivi.racine / "pages")
    resultat = enregistrer_bilan(Bilan("CHU", "Bob", sections))
    assert resultat.pages[0].erreur
    assert resultat.pages[1].page == pages_de_bilan(seconde)[0].id


def test_piece_jointe_refusee_ne_laisse_pas_de_page_vide(
    suivi, sans_latex, monkeypatch
):
    def refuser(*_args, **_options):
        raise OSError("disque plein")

    monkeypatch.setattr(suivi, "joindre_dossier", refuser)
    resultat = enregistrer_bilan(Bilan("CHU", "Bob", (section_de(suivi),)))
    assert "disque plein" in resultat.pages[0].erreur
    assert pages_de_bilan(suivi) == []


def test_rien_n_est_ecrit_si_un_pdf_echoue(suivi, seconde, monkeypatch, tmp_path):
    def compiler(dossier, nom):
        if "Scanner" in (dossier / nom).read_text("utf-8"):
            return Compilation(None, "! Erreur")
        (dossier / "bilan.pdf").write_bytes(b"%PDF")
        return Compilation(dossier / "bilan.pdf", "")

    monkeypatch.setattr(bilan_latex, "compiler", compiler)
    sections = (section_de(suivi), section_de(seconde, Machine("Scanner", "RX", "s")))
    commits = suivi.dernier_commit(), seconde.dernier_commit()
    with pytest.raises(BilanImpossible, match="Erreur"):
        enregistrer_bilan(Bilan("CHU", "Bob", sections), dossier_export=tmp_path)
    assert (suivi.dernier_commit(), seconde.dernier_commit()) == commits
    assert list(tmp_path.glob("*.pdf")) == []


def test_bilan_refuse(suivi):
    vide = section_de(suivi, non_retenues=["lin.a", "autre.a"])
    with pytest.raises(BilanImpossible, match="auteur"):
        enregistrer_bilan(Bilan("CHU", " ", (section_de(suivi),)))
    with pytest.raises(BilanImpossible, match="aucune grandeur"):
        enregistrer_bilan(Bilan("CHU", "Bob", (vide,)))
    with pytest.raises(BilanImpossible, match="Aucune machine"):
        enregistrer_bilan(Bilan("CHU", "Bob", ()))


def test_le_csv_se_reimporte(suivi, sans_latex):
    """Ses six premières colonnes sont celles d'un import de données historiques."""
    enregistrer_bilan(Bilan("CHU", "Bob", (section_de(suivi),)))
    (page,) = pages_de_bilan(suivi)
    chemin = suivi.emplacement_page(page.id) / "pieces_jointes/bilan/points.csv"
    lignes = chemin.read_text("utf-8-sig").splitlines()
    copie = chemin.parents[4] / "copie.csv"
    copie.write_text("\n".join(";".join(x.split(";")[:6]) for x in lignes), "utf-8")
    donnees = lire_historique(copie)
    assert sum(len(s.mesures) for s in donnees.series) == len(VALEURS) + 1


def test_modules_sans_qt():
    for module in (bilan_enregistrement, bilan_latex):
        assert "PySide6" not in Path(module.__file__).read_text("utf-8")


@pytest.mark.parametrize(
    ("champs", "tableau", "detail"),
    [
        (
            {"tolerance": 5.0, "relative": True, "cible": 10.0},
            "10 ± 0,5",
            "10 ± 0,5 MBq, soit 5 % de la valeur cible (NF 1 & 2).",
        ),
        ({"minimum": 9.0, "maximum": 11.0}, "9 à 11", "9 à 11 MBq (NF 1 & 2)."),
        ({"maximum": 11.0}, "≤ 11", "≤ 11 MBq (NF 1 & 2)."),
    ],
)
def test_le_bilan_ecrit_chaque_forme_de_tolerance(suivi, champs, tableau, detail):
    from medphyssuivi.bilan_latex import _reglages, _tolerance

    afficher(suivi, **({"tolerance": None, "cible": None} | champs))
    grandeur = next(g for g in section_de(suivi).grandeurs if g.serie.nom == "lin.a")
    assert _tolerance(grandeur) == tableau
    assert f"Tolérance : {detail}" in _reglages(grandeur)
