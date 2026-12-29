"""Proposition automatique des scripts d'une page, et leur exécution groupée."""

from conftest import ids_par_tag

from medphysanalysis.proposition import (
    DescriptionsScripts,
    executer_groupe,
    proposer,
)


def _pages(archive, tag, toutes=False):
    ids = ids_par_tag(archive, tag)
    return [archive.lire_page(i) for i in (ids if toutes else ids[-1:])]


def _noms(proposes):
    return [p.description.nom for p in proposes]


def test_une_page_propose_les_scripts_dont_elle_a_les_entrees(demo):
    archive, scripts, _ = demo
    descriptions = DescriptionsScripts(scripts).toutes()
    assert _noms(proposer(descriptions, _pages(archive, "uniformite"))) == [
        "scanner_uniformite"
    ]
    assert _noms(proposer(descriptions, _pages(archive, "rendement"))) == [
        "rendement_profondeur"
    ]
    # Une page de linéarité : la linéarité, et la constance (une entrée par page).
    linearite = _noms(proposer(descriptions, _pages(archive, "linearite")))
    assert "activimetre_linearite" in linearite
    assert "scanner_uniformite" not in linearite


def test_sans_page_rien_n_est_propose(demo):
    _, scripts, _ = demo
    assert proposer(DescriptionsScripts(scripts).toutes(), []) == []


def test_un_script_casse_n_empeche_pas_les_autres(demo):
    archive, scripts, _ = demo
    (scripts / "casse.py").write_text(
        "def analyser(x: int) -> None:\n    raise\nsyntaxe invalide (\n", "utf-8"
    )
    descriptions = DescriptionsScripts(scripts)
    assert "casse" not in [d.nom for d in descriptions.toutes()]
    assert _noms(proposer(descriptions.toutes(), _pages(archive, "uniformite")))


def test_les_descriptions_ne_sont_relues_que_si_le_fichier_change(demo):
    _, scripts, _ = demo
    descriptions = DescriptionsScripts(scripts)
    premiere = {d.nom: d for d in descriptions.toutes()}
    seconde = {d.nom: d for d in descriptions.toutes()}
    assert premiere["scanner_uniformite"] is seconde["scanner_uniformite"]
    chemin = scripts / "scanner_uniformite.py"
    texte = chemin.read_text("utf-8").replace('VERSION = "1.0.0"', 'VERSION = "1.0.1"')
    chemin.write_text(texte, "utf-8")
    troisieme = {d.nom: d for d in descriptions.toutes()}
    assert troisieme["scanner_uniformite"].version == "1.0.1"


def test_l_execution_groupee_continue_apres_une_erreur(demo):
    archive, scripts, cache = demo
    (scripts / "en_erreur.py").write_text(
        "from typing import Annotated\n"
        "from medphysanalysis.script import Cahier, SerieDICOM\n"
        "TITRE = 'En erreur'\n"
        "def analyser(serie: Annotated[SerieDICOM, Cahier('serie_ct')]) -> None:\n"
        "    raise RuntimeError('panne volontaire')\n",
        "utf-8",
    )
    pages = _pages(archive, "uniformite")
    proposes = proposer(DescriptionsScripts(scripts).toutes(), pages)
    assert set(_noms(proposes)) == {"en_erreur", "scanner_uniformite"}
    vus = []
    resultats = executer_groupe(
        archive, proposes, pages, cache, lambda r, t, p: vus.append((r, t))
    )
    assert vus == [(0, 2), (1, 2)]
    par_nom = {r.propose.description.nom: r for r in resultats}
    assert not par_nom["en_erreur"].reussi
    assert "panne volontaire" in par_nom["en_erreur"].resume
    assert par_nom["scanner_uniformite"].reussi
    assert par_nom["scanner_uniformite"].resume.startswith("réussi : 4 grandeur(s)")
    # Le résultat est dans le cache : la même exécution le relit sans recalcul.
    scanner = [p for p in proposes if p.description.nom == "scanner_uniformite"]
    encore = executer_groupe(archive, scanner, pages, cache)
    assert encore[0].execution.depuis_cache
