"""Les points exclus restent sur les graphes, marqués « exclu », jusque dans le rapport."""

import numpy as np
import pytest

from medphysanalysis.dessins import dessiner_graphe, sans_exclus
from medphysanalysis.resultats import (
    ResultatsInvalides,
    ecrire_resultats,
    lire_resultats,
    normaliser,
)
from medphysanalysis.script import Exclusion, Graphe, Resultats, Serie


def graphe(**options):
    return Graphe(
        x=Serie("profondeur", [10.0, 20.0, 30.0, 40.0], "mm"),
        y=Serie("dose", [1.0, 2.0, 3.0, 4.0], "%", [0.1] * 4),
        relier=False,
        **options,
    )


def test_les_points_exclus_suivent_les_lignes_du_tableau():
    exclusion = Exclusion({1: "bulle", 5: "hors champ"}, 8)
    assert list(graphe(exclus=exclusion).points_exclus) == [False, True, False, False]
    # Un graphe qui ne montre que les lignes 3 à 6 du tableau.
    partiel = graphe(exclus=exclusion, lignes=[3, 4, 5, 6])
    assert list(partiel.points_exclus) == [False, False, True, False]
    assert partiel.ligne(2) == 5


def test_l_exclusion_se_garde_a_l_enregistrement(tmp_path):
    resultats = normaliser(
        Resultats(
            graphes={
                "pdd": graphe(
                    exclus=Exclusion({2: "bulle"}, 4),
                    exclusion="exclus",
                    lignes=np.array([0, 1, 2, 3]),
                )
            }
        )
    )
    ecrire_resultats(resultats, tmp_path)
    relu = lire_resultats(tmp_path).graphes["pdd"]
    assert relu.lignes_exclues == (2,)
    assert relu.exclusion == "exclus"
    assert relu.lignes == (0, 1, 2, 3)
    assert list(relu.points_exclus) == [False, False, True, False]


def test_lignes_doit_avoir_un_element_par_point():
    with pytest.raises(ResultatsInvalides, match="lignes"):
        normaliser(Resultats(graphes={"g": graphe(lignes=[0, 1])}))


def test_le_dessin_du_rapport_montre_le_point_exclu():
    exclu = graphe(exclus=[2])
    # La série ordinaire n'a plus le point : il est tracé à part, et toujours visible.
    assert np.isnan(sans_exclus(exclu).series[0].valeurs[2])
    figure = dessiner_graphe(exclu)
    axes = figure.axes[0]
    assert [t.get_text() for t in axes.texts] == ["exclu"]
    assert "point exclu" in [t.get_text() for t in axes.get_legend().get_texts()]
    # Sans exclusion, rien de plus.
    assert not dessiner_graphe(graphe()).axes[0].texts
