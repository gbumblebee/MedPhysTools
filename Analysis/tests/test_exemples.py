"""Chaque script d'exemple s'exécute sur la démonstration, et son rapport se compile."""

import pytest
from conftest import ids_par_tag

from medphysanalysis.archivage import enregistrer_analyse
from medphysanalysis.execution import executer
from medphysanalysis.rapport import compiler, latex_a_jour, preparer_rapport
from medphysanalysis.script import Coupe, Exclusion

LATEX = latex_a_jour()


def test_scanner_uniformite(demo):
    archive, scripts, cache = demo
    page = ids_par_tag(archive, "uniformite")[0]
    ex = executer(
        scripts / "scanner_uniformite.py",
        archive,
        [page],
        parametres={"coupe": Coupe(3), "rois_peripheriques": "8 ROI"},
        cache=cache,
    )
    assert ex.erreur is None, ex.erreur
    r = ex.resultats
    assert 4 < r.grandeurs["bruit"].valeur < 8
    assert len(r.tableaux["rois"]) == 9
    assert r.dicom["coupe_rois"].coupe == 3
    assert r.images["carte_bruit"].donnees.ndim == 2
    assert r.images["volume"].donnees.ndim == 3
    assert r.graphes["surface"].z is not None
    # Sans coupe choisie, celle du milieu.
    milieu = executer(scripts / "scanner_uniformite.py", archive, [page], cache=cache)
    assert milieu.parametres["coupe"].indice == 8


def test_carte_dose(demo):
    archive, scripts, cache = demo
    page = ids_par_tag(archive, "film")[0]
    ex = executer(scripts / "carte_dose_3d.py", archive, [page], cache=cache)
    assert ex.erreur is None, ex.erreur
    assert ex.resultats.images["volume"].donnees.ndim == 3
    assert ex.resultats.grandeurs["homogeneite"].unite == "%"


def test_constance_relit_les_analyses_enregistrees(demo):
    archive, scripts, cache = demo
    pages = ids_par_tag(archive, "linearite")
    for page in pages:
        ex = executer(
            scripts / "activimetre_linearite.py", archive, [page], cache=cache
        )
        enregistrer_analyse(archive, ex, "G.", ex.resultats.controles, "démo")
    ex = executer(scripts / "activimetre_constance.py", archive, pages, cache=cache)
    assert ex.erreur is None, ex.erreur
    assert ex.resultats.grandeurs["controles"].valeur == 3
    assert ex.resultats.grandeurs["analyses_relues"].valeur == 3
    assert set(ex.resultats.graphes) == {"constance", "carte", "linearite"}
    assert ex.resultats.grandeurs["carte_n_reference"].valeur == 3
    assert any("provisoires" in a for a in ex.resultats.avertissements)
    # L'analyse de constance est rangée dans la page la plus récente.
    archivee = enregistrer_analyse(archive, ex, "G.", ex.resultats.controles)
    assert archivee.id_page == pages[-1]


@pytest.mark.skipif(not LATEX, reason="LaTeX absent ou à mettre à jour")
def test_le_rapport_de_linearite_se_compile(demo, tmp_path):
    archive, scripts, cache = demo
    page = ids_par_tag(archive, "linearite")[-1]
    ex = executer(scripts / "activimetre_linearite.py", archive, [page], cache=cache)
    dossier = tmp_path / "rapport"
    bilan = preparer_rapport(archive, ex, dossier, auteur="G.")
    assert not bilan.cles_inconnues, bilan
    compilation = compiler(dossier, "activimetre_linearite.tex", scripts)
    assert compilation.reussie, compilation.journal


@pytest.mark.skipif(not LATEX, reason="LaTeX absent ou à mettre à jour")
def test_une_trame_par_defaut_se_compile(demo, tmp_path):
    archive, scripts, cache = demo
    page = ids_par_tag(archive, "uniformite")[0]
    ex = executer(scripts / "scanner_uniformite.py", archive, [page], cache=cache)
    dossier = tmp_path / "rapport"
    bilan = preparer_rapport(archive, ex, dossier, auteur="G.")
    assert not bilan.cles_inconnues, bilan
    compilation = compiler(dossier, "scanner_uniformite.tex", scripts)
    assert compilation.reussie, compilation.journal


def test_le_dossier_du_rapport_est_complet_meme_sans_latex(demo, tmp_path):
    archive, scripts, cache = demo
    page = ids_par_tag(archive, "uniformite")[0]
    ex = executer(scripts / "scanner_uniformite.py", archive, [page], cache=cache)
    dossier = tmp_path / "rapport"
    bilan = preparer_rapport(archive, ex, dossier, auteur="G.")
    assert not bilan.cles_inconnues, bilan
    texte = (dossier / "valeurs.tex").read_text(encoding="utf-8")
    for cle in ("bruit", "param.coupe", "coupe_rois", "volume", "page.id"):
        assert f"{{{cle}}}" in texte
    for figure in ("coupe_rois.png", "volume.png", "surface.pdf", "histogramme.pdf"):
        assert (dossier / "figures" / figure).is_file()
    assert (dossier / "scanner_uniformite.tex").is_file()


def test_scanner_linearite_hu(demo):
    archive, scripts, cache = demo
    page = ids_par_tag(archive, "HU")[0]
    script = scripts / "scanner_linearite_hu.py"
    ex = executer(script, archive, [page], cache=cache)
    assert ex.erreur is None, ex.erreur
    r = ex.resultats
    inserts = r.tableaux["inserts"]
    assert len(inserts) == 8 and len(r.dicom["inserts_rois"].rois) == 8
    # Le Téflon est simulé à −27 HU de son nominal : seul hors de ±20 HU.
    assert list(inserts.loc[inserts["conforme"] == "NON", "insert"]) == ["Téflon"]
    assert {"pente_basse", "pente_haute"} <= set(r.grandeurs)
    # Exclure l'air (ligne 0) change la branche basse ; une droite unique n'a qu'une pente.
    sans_air = executer(
        script,
        archive,
        [page],
        {"exclus": Exclusion({0: "hors gamme"}, 8)},
        cache=cache,
    )
    assert (
        sans_air.resultats.grandeurs["pente_basse"].valeur
        != r.grandeurs["pente_basse"].valeur
    )
    droite = executer(
        script, archive, [page], {"ajustement": "droite unique"}, cache=cache
    )
    assert "pente" in droite.resultats.grandeurs


def test_rendement_profondeur(demo):
    archive, scripts, cache = demo
    page = ids_par_tag(archive, "rendement")[0]
    script = scripts / "rendement_profondeur.py"
    ex = executer(script, archive, [page], cache=cache)
    assert ex.erreur is None, ex.erreur
    g = ex.resultats.grandeurs
    assert 14 < g["d_max"].valeur < 20 and g["d_max"].u > 0
    assert abs(g["tpr2010"].valeur - 0.68) < 0.01
    assert abs(g["pdd10"].valeur - 65.6) < 1
    assert list(ex.resultats.tableaux["indices"]["conforme"]) == ["oui", "oui"]
    # Le point aberrant à 120 mm se voit dans les résidus, et disparaît une fois exclu.
    points = ex.resultats.tableaux["points"]
    rang = int(points.index[points["profondeur"] == 120.0][0])
    exclu = executer(
        script,
        archive,
        [page],
        {"exclus": Exclusion({rang: "bulle"}, len(points))},
        cache=cache,
    )
    assert exclu.resultats.tableaux["points"]["exclu"].iloc[rang] == "oui"
    spline = executer(
        script, archive, [page], {"methode_dmax": "spline lissante"}, cache=cache
    )
    assert abs(spline.resultats.grandeurs["d_max"].valeur - g["d_max"].valeur) < 2


EXEMPLES = [
    ("activimetre_linearite", "linearite", False),
    ("activimetre_constance", "linearite", True),
    ("scanner_uniformite", "uniformite", False),
    ("scanner_linearite_hu", "HU", False),
    ("carte_dose_3d", "film", False),
    ("rendement_profondeur", "rendement", False),
]


@pytest.mark.skipif(not LATEX, reason="LaTeX absent ou à mettre à jour")
@pytest.mark.parametrize(("script", "tag", "toutes"), EXEMPLES)
def test_chaque_trame_d_exemple_se_compile(demo, tmp_path, script, tag, toutes):
    archive, scripts, cache = demo
    assert (scripts / f"{script}.tex").is_file(), "chaque exemple a sa trame"
    pages = ids_par_tag(archive, tag)
    ex = executer(
        scripts / f"{script}.py", archive, pages if toutes else pages[-1:], cache=cache
    )
    assert ex.erreur is None, ex.erreur
    dossier = tmp_path / "rapport"
    bilan = preparer_rapport(archive, ex, dossier, auteur="G.")
    compilation = compiler(dossier, f"{script}.tex", scripts)
    assert compilation.reussie, compilation.journal
    journal = (dossier / f"{script}.log").read_text(encoding="utf-8", errors="replace")
    assert "inconnue" not in journal.lower(), bilan


def test_la_demo_complete_enregistre_les_analyses_dans_l_archive(tmp_path, monkeypatch):
    """Sans MEDPHYSANALYSIS_CACHE, le travail en cours est rangé dans l'archive même."""
    from creer_demo import creer_demo

    from medphysanalysis.archivage import lister_analyses

    monkeypatch.delenv("MEDPHYSANALYSIS_CACHE")
    from medphystools import Archive

    chemin, scripts = creer_demo(tmp_path / "demo", rapports=LATEX)
    archive = Archive(chemin)
    pages = ids_par_tag(archive, "linearite")
    assert [len(lister_analyses(archive, p)) for p in pages] == [1, 1, 1]
    assert (chemin / "analyses_en_cours" / "activimetre_linearite").is_dir()
    ex = executer(scripts / "activimetre_constance.py", archive, pages)
    assert ex.dossier.is_relative_to(chemin / "analyses_en_cours")
    if LATEX:  # le rapport compilé dans l'archive est joint à chaque analyse
        assert list(
            (derniere_dossier := lister_analyses(archive, pages[0])[0].dossier).rglob(
                "*.pdf"
            )
        )
        assert (derniere_dossier / "rapport" / "activimetre_linearite.pdf").is_file()
    assert ex.resultats.grandeurs["analyses_relues"].valeur == 3
    # L'exclusion du point aberrant est gardée avec l'analyse du dernier contrôle.
    derniere = lister_analyses(archive, pages[-1])[0]
    assert "bulle" in str(derniere.analyse["parametres"]["exclus"])
