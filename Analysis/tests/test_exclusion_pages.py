"""Exclure un contrôle entier d'un suivi : une Exclusion sur une entrée ParPage."""

import textwrap

import pytest
from conftest import ids_par_tag

from medphysanalysis.declaration import ScriptInvalide, lire_script
from medphysanalysis.execution import executer
from medphysanalysis.rapport import preparer_rapport
from medphysanalysis.script import Exclusion


def test_une_exclusion_peut_porter_sur_des_pages(demo, tmp_path):
    _, scripts, _ = demo
    description = lire_script(scripts / "activimetre_constance.py", scripts)
    assert description.parametre("exclus").parametre.sur == "activites"
    # Mais pas sur un ParPage[Tableau] : quelle ligne de quelle page ?
    script = tmp_path / "mauvais.py"
    script.write_text(
        textwrap.dedent(
            """
            from typing import Annotated
            from medphysanalysis.script import *

            def analyser(
                t: Annotated[ParPage[Tableau], Cahier("decroissance")],
                e: Annotated[Exclusion, Parametre(sur="t")] = Exclusion(),
            ) -> Resultats:
                return Resultats()
            """
        ),
        encoding="utf-8",
    )
    with pytest.raises(ScriptInvalide, match="ParPage"):
        lire_script(script)


def test_un_controle_exclu_reste_trace_mais_ne_compte_plus(demo, tmp_path):
    archive, scripts, cache = demo
    pages = ids_par_tag(archive, "linearite")
    script = scripts / "activimetre_constance.py"
    complet = executer(script, archive, pages, cache=cache).resultats
    ex = executer(
        script,
        archive,
        pages,
        {"exclus": Exclusion({1: "source mal positionnée"})},
        cache=cache,
    )
    assert ex.erreur is None, ex.erreur
    assert ex.parametres["exclus"].taille == 3
    r = ex.resultats
    assert r.grandeurs["controles"].valeur == 2
    graphe = r.graphes["constance"]
    assert len(graphe.x.valeurs) == 3  # le contrôle exclu est toujours tracé
    assert list(graphe.points_exclus) == [False, True, False]
    assert list(r.tableaux["suivi"]["exclu"]) == ["", "source mal positionnée", ""]
    assert r.grandeurs["derive_max"].valeur != complet.grandeurs["derive_max"].valeur

    # Le rapport cite le contrôle par sa date.
    dossier = tmp_path / "rapport"
    preparer_rapport(archive, ex, dossier, auteur="G.")
    valeurs = (dossier / "valeurs.tex").read_text(encoding="utf-8")
    assert "contrôle du 14/11/2026 : source mal positionnée" in valeurs

    # Exclure jusqu'à n'en garder qu'un : le script le dit, sans planter.
    seul = executer(
        script, archive, pages, {"exclus": Exclusion({0: "a", 1: "b"})}, cache=cache
    )
    assert seul.erreur is None and seul.resultats.avertissements


def test_l_interface_lit_une_entree_par_page(demo):
    """Pour proposer les contrôles à exclure, l'entrée ParPage se lit seule."""
    from medphysanalysis.correspondance import correspondance_automatique
    from medphysanalysis.execution import lire_entree

    archive, scripts, _ = demo
    description = lire_script(scripts / "activimetre_constance.py", scripts)
    pages = [archive.lire_page(i) for i in ids_par_tag(archive, "linearite")]
    assignations = correspondance_automatique(description, pages)
    lue = lire_entree(
        archive, description, pages, assignations["activites"], "activites"
    )
    assert len(lue) == 3
    assert list(lue.tableau()["date"]) == ["15/10/2026", "14/11/2026", "12/12/2026"]
