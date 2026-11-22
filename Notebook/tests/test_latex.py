"""Vérifie l'export vers LaTeX : formats reconnus, garde-fou, traçabilité et compilation."""

import shutil
import subprocess
from datetime import date

import numpy as np
import pandas as pd
import pytest
from test_api import DONNEES, ID_PAGE, description_tableau, scalaire

from medphystools import Archive
from medphystools.latex import RapportLatex, echapper
from medphystools.page import Page

PDFLATEX = shutil.which("pdflatex")
avec_latex = pytest.mark.skipif(PDFLATEX is None, reason="pdflatex absent")


@pytest.fixture
def arc(tmp_path):
    archive = Archive.creer(tmp_path / "A", "Stage 1", "Resp.", date(2026, 11, 1))
    page = Page.model_validate(
        {
            "id": ID_PAGE,
            "titre": "Linéarité",
            "date_mesure": "2026-11-14T09:30:00+01:00",
            "date_saisie": "2026-11-14T09:30:00+01:00",
            "auteur": "G.",
            "mesures": [scalaire(), description_tableau()],
        }
    )
    archive.creer_page(page, tableaux={"decroissance": DONNEES})
    return archive


@pytest.fixture
def p(arc):
    return arc.page(ID_PAGE)


@pytest.fixture
def rapport(tmp_path):
    return RapportLatex(racine=tmp_path / "analyse")


def element(r, cle):
    return r._elements[cle]


# --- Formats reconnus ---------------------------------------------------------------------


def test_deux_nombres_donnent_u_depuis_U_a_k_2_par_defaut(rapport):
    rapport.valeur("a", 10.0, 0.4, unite="MBq")
    rapport.valeur("b", 10.0, 0.4, unite="MBq", k=1)
    rapport.valeur("c", (10.0, 0.6))
    rapport.valeur("d", 3)
    assert (element(rapport, "a").u, element(rapport, "a").unite) == (0.2, "MBq")
    assert element(rapport, "b").u == 0.4
    assert element(rapport, "c").u == pytest.approx(0.3)
    assert element(rapport, "d").u is None


def test_une_mesure_du_cahier_garde_sa_page(rapport, p):
    rapport.valeur("activite", p.mesures["activite"])
    rapport.valeur("activite_mci", p.mesures["activite"], unite="mCi")
    valeur = element(rapport, "activite")
    assert (valeur.x, valeur.u, valeur.unite) == (100.0, pytest.approx(1.0), "MBq")
    assert element(rapport, "activite_mci").x == pytest.approx(100 / 37)
    (source,) = rapport._sources.values()
    assert source.page == ID_PAGE
    assert source.titre == "Linéarité"
    assert source.statut == "brouillon"
    with pytest.raises(ValueError, match="déjà son incertitude"):
        rapport.valeur("x", p.mesures["activite"], 3.0)


def test_un_gummy_de_metrolopy_est_reconnu(rapport):
    uc = pytest.importorskip("metrolopy")
    rapport.valeur("g", uc.gummy(12.0, u=0.5, unit="mm"))
    valeur = element(rapport, "g")
    assert (valeur.x, valeur.u, valeur.unite) == (12.0, 0.5, "mm")


def test_une_grandeur_gtc_est_reconnue(rapport):
    from GTC import ureal

    rapport.valeur("t", ureal(5.0, 0.25))
    assert (element(rapport, "t").x, element(rapport, "t").u) == (5.0, 0.25)


def test_un_texte_et_une_valeur_non_reconnue(rapport):
    rapport.valeur("lot", "A_007 & co")
    assert element(rapport, "lot").texte == "A_007 & co"
    with pytest.raises(TypeError, match="non reconnue"):
        rapport.valeur("x", object())


def test_les_cles_sont_controlees(rapport):
    rapport.valeur("lin.pente_1", 1.0)
    with pytest.raises(ValueError, match="invalide"):
        rapport.valeur("deux mots", 1.0)
    with pytest.raises(ValueError, match="déjà utilisée"):
        rapport.valeur("lin.pente_1", 2.0)


# --- Tableaux -----------------------------------------------------------------------------


def test_un_tableau_du_cahier_donne_l_incertitude_composee_de_chaque_case(p):
    tableau = p.tableau_avec_incertitudes("decroissance")
    assert list(tableau.columns) == [
        "lot",
        "heure",
        "u_heure",
        "activite",
        "u_activite",
    ]
    assert list(tableau["u_heure"]) == pytest.approx([0.1, 0.1])
    # Certificat 3 MBq pour la colonne, afficheur 4 puis 0 MBq pour chaque ligne.
    assert list(tableau["u_activite"]) == pytest.approx([5.0, 3.0])
    assert tableau.attrs["unites"]["u_activite"] == "MBq"


def test_un_dataframe_associe_x_et_u_x(rapport):
    df = pd.DataFrame(
        {
            "dose": [1.0, 2.0],
            "u_dose": [0.1, 0.2],
            "nom": ["a", "b"],
            "u_seule": [1.0, 2.0],
        }
    )
    rapport.tableau("t", df, unites={"dose": "Gy"}, k=1)
    colonnes = {c.nom: c for c in element(rapport, "t").colonnes}
    assert list(colonnes) == ["dose", "nom", "u_seule"]
    assert colonnes["dose"].incertitudes == [0.1, 0.2]
    assert colonnes["dose"].unite == "Gy"
    assert colonnes["nom"].texte
    assert colonnes["u_seule"].incertitudes is None


def test_un_tableau_du_cahier_par_son_nom_ou_sa_description(rapport, p):
    rapport.tableau("par_nom", "decroissance", page=p)
    rapport.tableau("par_objet", p.mesures["decroissance"], page=p)
    for cle in ("par_nom", "par_objet"):
        colonnes = {c.nom: c for c in element(rapport, cle).colonnes}
        assert colonnes["activite"].incertitudes == pytest.approx([5.0, 3.0])
    with pytest.raises(ValueError, match="page=p"):
        rapport.tableau("sans_page", "decroissance")


def test_un_dataframe_relu_du_cahier_garde_les_incertitudes_des_colonnes_intactes(
    rapport, p
):
    df = p.tableau("decroissance")
    df["activite_kbq"] = df["activite"] * 1000
    df["heure"] = (
        df["heure"] * 60
    )  # convertie : son incertitude n'est plus celle du cahier
    rapport.tableau("t", df)
    colonnes = {c.nom: c for c in element(rapport, "t").colonnes}
    assert colonnes["activite"].incertitudes == pytest.approx([5.0, 3.0])
    assert colonnes["heure"].incertitudes is None
    assert colonnes["activite_kbq"].incertitudes is None
    assert rapport._sources


def test_exporter_toute_une_page(rapport, p):
    cles = rapport.page(p, prefixe="lin")
    assert cles == ["lin.activite", "lin.decroissance"]


# --- Figures et racine --------------------------------------------------------------------


def test_une_figure_est_relative_a_la_racine_et_la_racine_au_rapport(rapport, tmp_path):
    figure = tmp_path / "analyse" / "figures" / "profil.pdf_tex"
    figure.parent.mkdir(parents=True)
    figure.write_text("x", encoding="utf-8")
    rapport.figure("profil", "figures/profil.pdf_tex", legende="Profil 50 %")
    assert element(rapport, "profil").chemin == "figures/profil.pdf_tex"
    assert element(rapport, "profil").extension == "pdf_tex"
    rapport.ecrire(tmp_path / "rapport" / "valeurs.tex", silencieux=True)
    texte = (tmp_path / "rapport" / "valeurs.tex").read_text(encoding="utf-8")
    assert "\\providecommand{\\mptracine}{../analyse}" in texte
    assert (
        "\\mptdeffig{profil}{figures/profil.pdf_tex}{pdf_tex}{Profil 50 \\%}" in texte
    )


def test_une_figure_du_cahier_par_son_identifiant(arc, tmp_path):
    source = tmp_path / "photo.png"
    source.write_bytes(b"png")
    piece = arc.joindre_fichier(ID_PAGE, source).model_copy(
        update={"identifiant": "photo_montage"}
    )
    donnees = arc.lire_page(ID_PAGE).model_dump()
    donnees["pieces_jointes"] = [piece.model_dump()]
    arc.modifier_page(Page.model_validate(donnees))
    r = RapportLatex(racine=tmp_path)
    r.fichier("montage", arc.page(ID_PAGE), "photo_montage")
    assert element(r, "montage").chemin.endswith("pieces_jointes/photo.png")
    assert element(r, "montage").chemin.startswith("A/pages/")


# --- Garde-fou ----------------------------------------------------------------------------


def test_le_second_export_dit_ce_qui_a_change(tmp_path):
    chemin = tmp_path / "valeurs.tex"
    premier = RapportLatex(racine=tmp_path)
    premier.valeur("a", 1.0, 0.1)
    premier.valeur("b", 2.0)
    premier.valeur("c", 3.0)
    bilan = premier.ecrire(chemin, silencieux=True)
    assert bilan.nouvelles == ["a", "b", "c"]
    assert not bilan.a_verifier
    second = RapportLatex(racine=tmp_path)
    second.valeur("a", 1.0, 0.1)
    second.valeur("b", 2.5)
    second.valeur("d", 4.0)
    bilan = second.ecrire(chemin, silencieux=True)
    assert (bilan.nouvelles, bilan.modifiees, bilan.retirees) == (["d"], ["b"], ["c"])
    assert "Modifiées depuis le dernier export : b." in str(bilan)


def test_les_cles_du_rapport_qui_n_existent_plus_sont_signalees(tmp_path):
    (tmp_path / "criteres.tex").write_text(
        "\\mptdefval{autre}{1}{}{}\n% \\mptval{commentee}\n", encoding="utf-8"
    )
    (tmp_path / "rapport.tex").write_text(
        "\\input{valeurs}\\input{criteres}\n"
        "\\mptval[k=3]{a} \\mptval{absente} \\mptconforme{a}{<}{2} "
        "\\mptconforme{12.5}{<}{13} \\mptfigure{fig} \\mptval{autre}\n",
        encoding="utf-8",
    )
    r = RapportLatex(racine=tmp_path)
    r.valeur("a", 1.0)
    bilan = r.ecrire(
        tmp_path / "valeurs.tex", rapport=tmp_path / "rapport.tex", silencieux=True
    )
    assert bilan.cles_inconnues == ["absente", "fig"]


def test_brouillon_et_figure_absente_sont_signales(rapport, p, tmp_path):
    rapport.valeur("activite", p.mesures["activite"])
    rapport.figure("manque", "figures/absente.pdf")
    bilan = rapport.ecrire(tmp_path / "valeurs.tex", silencieux=True)
    texte = str(bilan)
    assert f"La page {ID_PAGE} est encore un brouillon" in texte
    assert "« manque » est introuvable" in texte


# --- Traçabilité --------------------------------------------------------------------------


def test_le_script_appelant_est_trouve_et_cite(tmp_path, p):
    script = tmp_path / "analyse_cq.py"
    script.write_text("# analyse\n", encoding="utf-8")
    r = RapportLatex(script=script)
    assert r.racine == tmp_path
    r.valeur("activite", p.mesures["activite"])
    r.ecrire(tmp_path / "valeurs.tex", silencieux=True)
    texte = (tmp_path / "valeurs.tex").read_text(encoding="utf-8")
    assert f"% Script : {script}" in texte
    assert "\\mptdeftraitement{Script \\texttt{" in texte
    assert "analyse\\_cq.py" in texte
    assert f"page « Linéarité » (\\texttt{{{echapper(ID_PAGE)}}})" in texte
    assert "% activite : page " + ID_PAGE in texte


def test_sans_script_la_racine_est_le_dossier_de_ce_test():
    r = RapportLatex()
    assert r.script is not None and r.script.name == "test_latex.py"


# --- Compilation --------------------------------------------------------------------------


def compiler(dossier, corps, preambule=""):
    (dossier / "rapport.tex").write_text(
        "\\documentclass{article}\n\\usepackage[T1]{fontenc}\n"
        f"{preambule}\\input{{valeurs}}\n\\begin{{document}}\n{corps}\n\\end{{document}}\n",
        encoding="utf-8",
    )
    resultat = subprocess.run(
        [PDFLATEX, "-interaction=nonstopmode", "-halt-on-error", "rapport.tex"],
        cwd=dossier,
        capture_output=True,
        timeout=120,
    )
    journal = (dossier / "rapport.log").read_text(encoding="latin-1")
    erreurs = [ligne for ligne in journal.splitlines() if ligne.startswith("!")]
    assert resultat.returncode == 0, erreurs or journal[-2000:]
    from pypdf import PdfReader

    texte = " ".join(
        page.extract_text() for page in PdfReader(dossier / "rapport.pdf").pages
    )
    # Les espaces fines de siunitx disparaissent à l'extraction : on compare sans espaces.
    return "".join(texte.split()), journal


@avec_latex
def test_le_rapport_compile_et_ecrit_les_valeurs_attendues(tmp_path, p):
    dossier = tmp_path / "rapport"
    r = RapportLatex(racine=tmp_path)
    r.valeur("activite", p.mesures["activite"])
    r.valeur("petit", 1.23456e-5, 3.2e-7, unite="Gy")
    r.valeur("lot", "A_007")
    r.tableau("decroissance", "decroissance", page=p, legende="Décroissance")
    r.ecrire(dossier / "valeurs.tex", silencieux=True)
    texte, journal = compiler(
        dossier,
        "A:\\mptval{activite}|B:\\mptval[k=1]{activite}|C:\\mptval[valeur]{activite}|"
        "D:\\mptval[incertitude, relatif]{activite}|E:\\mptval{petit}|F:\\mptval{lot}|"
        "G:\\mptval{absente}|"
        "\\mpttab{decroissance}\\mptsources",
    )
    assert "A:100,0±2,0MBq" in texte
    assert "B:100,0±1,0MBq" in texte
    assert "C:100,0MBq" in texte
    assert "D:2,0%" in texte
    assert "E:(1,235±0,032)×10−5Gy" in texte
    assert "F:A_007" in texte
    assert "G:??absente??" in texte
    journal = journal.replace("\n", "")
    assert "absente" in journal and "inconnue" in journal
    # Le tableau : incertitude composée de chaque case, à k = 2.
    assert "activite(MBq)" in texte
    assert "100±10" in texte and "50,0±6,0" in texte
    assert "Donnéesprimaires" in texte and "Linéarité" in texte
    assert "Post-traitements" in texte and "MedPhysTools" in texte


@avec_latex
def test_la_conformite_tient_compte_de_k(tmp_path):
    r = RapportLatex(racine=tmp_path)
    r.valeur("ecart", 4.0, 1.2, unite="%")  # u = 0,6
    r.ecrire(tmp_path / "valeurs.tex", decimale=".", silencieux=True)
    texte, _journal = compiler(
        tmp_path,
        "A:\\mptstatut{ecart}{<=}{5}|B:\\mptstatut[k=1]{ecart}{<=}{5}|"
        "C:\\mptstatut[k=0]{ecart}{<=}{4.5}|D:\\mptstatutentre[k=1]{ecart}{3}{5}|"
        "E:\\mptstatut{3}{<}{2}|F:\\mptconforme[k=1]{ecart}{<=}{5}|"
        "\\newcommand\\critereEcart{4.5}G:\\mptstatut[k=0]{ecart}{<}{\\critereEcart}",
    )
    assert "A:nonconforme" in texte  # 4 + 1,2 > 5
    assert "B:conforme" in texte  # 4 + 0,6 ≤ 5
    assert "C:conforme" in texte
    assert "D:conforme" in texte
    assert "E:nonconforme" in texte
    assert "F:4.00±0.60%" in texte
    assert "G:conforme" in texte


@avec_latex
def test_une_figure_s_insere_avec_sa_legende(tmp_path):
    import matplotlib

    matplotlib.use("Agg")
    from matplotlib import pyplot as plt

    analyse = tmp_path / "analyse"
    (analyse / "figures").mkdir(parents=True)
    figure, axe = plt.subplots()
    axe.plot(np.arange(3))
    figure.savefig(analyse / "figures" / "profil.pdf")
    plt.close(figure)
    r = RapportLatex(racine=analyse)
    r.figure("profil", "figures/profil.pdf", legende="Profil central")
    dossier = tmp_path / "rapport"
    r.ecrire(dossier / "valeurs.tex", silencieux=True)
    texte, journal = compiler(
        dossier,
        "\\mptfigure[largeur=5cm]{profil} Chemin : \\texttt{\\mptchemin{profil}}",
    )
    assert "Figure1:Profilcentral" in texte
    assert "Chemin:../analyse/figures/profil.pdf" in texte
    assert "profil.pdf" in journal  # l'image a bien été lue


def figure_pdf(chemin):
    import matplotlib

    matplotlib.use("Agg")
    from matplotlib import pyplot as plt

    chemin.parent.mkdir(parents=True, exist_ok=True)
    figure, axe = plt.subplots(figsize=(2, 1.5))
    axe.plot([0, 1], [0, 1])
    figure.savefig(chemin)
    plt.close(figure)


@avec_latex
def test_une_figure_pdf_tex_trouve_son_pdf(tmp_path):
    """Inkscape écrit un .pdf_tex qui appelle son PDF par son seul nom."""
    analyse = tmp_path / "analyse"
    figure_pdf(analyse / "figures" / "schema.pdf")
    (analyse / "figures" / "schema.pdf_tex").write_text(
        "\\begingroup\\setlength{\\unitlength}{\\svgwidth}"
        "\\begin{picture}(1,0.75)\\put(0,0){\\includegraphics[width=\\unitlength]"
        "{schema.pdf}}\\put(0.1,0.1){Texte LaTeX}\\end{picture}\\endgroup\n",
        encoding="utf-8",
    )
    r = RapportLatex(racine=analyse)
    r.figure("schema", "figures/schema.pdf_tex", legende="Schéma")
    r.ecrire(tmp_path / "rapport" / "valeurs.tex", silencieux=True)
    texte, journal = compiler(tmp_path / "rapport", "\\mptfigure{schema}")
    assert "TexteLaTeX" in texte
    assert "Figure1:Schéma" in texte
    assert "figures/schema.pdf" in journal.replace("\n", "")


@avec_latex
@pytest.mark.skipif(shutil.which("inkscape") is None, reason="Inkscape absent")
def test_une_figure_svg_passe_par_le_paquet_svg(tmp_path):
    (tmp_path / "carre.svg").write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="20" height="20">'
        '<rect width="20" height="20" fill="red"/></svg>',
        encoding="utf-8",
    )
    r = RapportLatex(racine=tmp_path)
    r.figure("carre", "carre.svg")
    r.ecrire(tmp_path / "valeurs.tex", silencieux=True)
    assert "\\RequirePackage{svg}" in (tmp_path / "valeurs.tex").read_text(
        encoding="utf-8"
    )
    (tmp_path / "rapport.tex").write_text(
        "\\documentclass{article}\\input{valeurs}\\begin{document}"
        "\\mptfigure[largeur=2cm]{carre}\\end{document}\n",
        encoding="utf-8",
    )
    resultat = subprocess.run(
        [PDFLATEX, "-shell-escape", "-interaction=nonstopmode", "rapport.tex"],
        cwd=tmp_path,
        capture_output=True,
        timeout=180,
    )
    assert resultat.returncode == 0
    assert (tmp_path / "svg-inkscape").is_dir()


@avec_latex
def test_deux_scripts_alimentent_le_meme_rapport(tmp_path, p):
    dossier = tmp_path / "rapport"
    premier = RapportLatex(racine=tmp_path, script=tmp_path / "activite.py")
    premier.valeur("activite", p.mesures["activite"])
    premier.ecrire(dossier / "valeurs_activite.tex", silencieux=True)
    second = RapportLatex(racine=tmp_path, script=tmp_path / "image.py")
    second.valeur("contraste", 0.81, 0.04)
    second.ecrire(dossier / "valeurs_image.tex", silencieux=True)
    (dossier / "rapport.tex").write_text(
        "\\documentclass{article}\\usepackage[T1]{fontenc}\n"
        "\\input{valeurs_activite}\\input{valeurs_image}\n"
        "\\begin{document}\\mptval{activite}|\\mptval{contraste}|"
        "\\mpttab[relatif]{x}\\mptsources\\end{document}\n",
        encoding="utf-8",
    )
    resultat = subprocess.run(
        [PDFLATEX, "-interaction=nonstopmode", "rapport.tex"],
        cwd=dossier,
        capture_output=True,
        timeout=120,
    )
    assert resultat.returncode == 0
    from pypdf import PdfReader

    texte = "".join(
        "".join(page.extract_text().split())
        for page in PdfReader(dossier / "rapport.pdf").pages
    )
    assert "100,0±2,0MBq|0,810±0,040|" in texte
    assert "activite.py" in texte and "image.py" in texte
    assert texte.count("Donnéesprimaires") == 1


@avec_latex
def test_le_rapport_d_exemple_du_tutoriel_compile(tmp_path):
    from pathlib import Path

    tutoriel = Path(__file__).parent.parent / "docs" / "tutoriel"
    shutil.copy(tutoriel / "archive_demo.py", tmp_path / "archive_demo.py")
    exemple = tmp_path / "rapport_exemple"
    exemple.mkdir()
    for nom in ("exporter_valeurs.py", "rapport.tex", "criteres.tex"):
        shutil.copy(tutoriel / "rapport_exemple" / nom, exemple / nom)
    import sys

    execution = subprocess.run(
        [sys.executable, "exporter_valeurs.py"],
        cwd=exemple,
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert execution.returncode == 0, execution.stderr
    assert "définies nulle part" not in execution.stdout
    resultat = subprocess.run(
        [PDFLATEX, "-interaction=nonstopmode", "-halt-on-error", "rapport.tex"],
        cwd=exemple,
        capture_output=True,
        timeout=120,
    )
    assert resultat.returncode == 0
    from pypdf import PdfReader

    texte = "".join(
        "".join(page.extract_text().split())
        for page in PdfReader(exemple / "rapport.pdf").pages
    )
    assert "100,0±2,1MBq" in texte
    assert "6,010±0,020h,estconforme" in texte
    assert "2,83±0,80%(nonconforme" in texte
    assert "Figure1–Profildedosetransverse." in texte
    assert "exporter_valeurs.py" in texte and "Décroissance" in texte
