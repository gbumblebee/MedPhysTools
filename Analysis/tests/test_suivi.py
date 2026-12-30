"""Carte de contrôle : référence, limites à 2σ et 3σ, tolérance, exclusions."""

from datetime import date, datetime, timedelta

import numpy as np
import pytest

from medphysanalysis.dessins import dessiner_graphe
from medphysanalysis.resultats import (
    ResultatsInvalides,
    ecrire_resultats,
    lire_resultats,
    normaliser,
)
from medphysanalysis.script import Exclusion, Graphe, Repere, Resultats, Serie
from medphysanalysis.suivi import (
    ACTION,
    ALERTE,
    CONFORME,
    EXCLU,
    ORANGE,
    ROUGE,
    SANS_LIMITE,
    SANS_VALEUR,
    VIOLET,
    carte_de_controle,
    lire_date,
)

# Moyenne 10, somme des carrés des écarts 4 sur 5 mesures : σ = √(4/4) = 1.
REFERENCE = [9.0, 11.0, 9.0, 11.0, 10.0]


def dates(nombre):
    return [datetime(2026, 1, 1, 9) + timedelta(days=30 * i) for i in range(nombre)]


def carte(valeurs, **options):
    options = {"nombre_reference": 5} | options
    return carte_de_controle(dates(len(valeurs)), valeurs, **options)


def test_centre_sigma_et_statuts_sont_ceux_du_calcul_a_la_main():
    c = carte([*REFERENCE, 11.9, 12.5, 7.5, 13.5, 6.0])
    assert (c.centre, c.sigma, c.nombre_reference) == (10.0, 1.0, 5)
    assert list(c.tableau["statut"]) == [CONFORME] * 6 + [ALERTE] * 2 + [ACTION] * 2
    assert c.tableau["ecart_sigma"].iloc[-1] == pytest.approx(-4.0)
    assert list(c.tableau["reference"]) == [True] * 5 + [False] * 5
    assert c.dernier_statut == ACTION
    assert c.avertissements == []
    grandeurs = c.grandeurs("c")
    assert grandeurs["c_alertes"].valeur == grandeurs["c_actions"].valeur == 2
    assert grandeurs["c_centre"].u == pytest.approx(1 / np.sqrt(5))
    assert "c_hors_tolerance" not in grandeurs


def test_une_limite_exactement_atteinte_n_est_pas_depassee():
    assert list(carte([*REFERENCE, 12.0, 13.0]).tableau["statut"][5:]) == [
        CONFORME,
        ALERTE,
    ]


def test_la_reference_commence_a_la_date_choisie():
    valeurs = [50.0, 50.0, *REFERENCE, 14.0]
    debut = dates(8)[2]
    for reference in (debut, debut.date(), debut.strftime("%d/%m/%Y"), "2026-03-01"):
        c = carte(valeurs, reference=reference)
        assert (c.centre, c.sigma) == (10.0, 1.0)
        # Avant la référence : tracé, mais pas jugé.
        assert list(c.tableau["statut"][:2]) == [SANS_LIMITE] * 2
        assert c.dernier_statut == ACTION
    assert len(c.graphe.x.valeurs) == 8


def test_un_point_exclu_ou_absent_laisse_sa_place_au_suivant():
    valeurs = [9.0, 99.0, 11.0, float("nan"), 9.0, 11.0, 10.0, 14.0]
    c = carte(valeurs, exclus=Exclusion({1: "source mal placée"}, 8), exclusion="e")
    assert (c.centre, c.sigma, c.nombre_reference) == (10.0, 1.0, 5)
    assert c.tableau["statut"][1] == EXCLU
    assert c.tableau["statut"][3] == SANS_VALEUR
    assert list(np.flatnonzero(c.graphe.points_exclus)) == [1]
    assert c.graphe.exclusion == "e"


def test_la_tolerance_est_distincte_des_sigmas():
    # 12.5 dépasse 2σ mais respecte la tolérance ; 9.0 fait l'inverse.
    c = carte([*REFERENCE, 12.5], tolerance=2.5, cible=12.0)
    assert c.tableau["statut"].iloc[-1] == ALERTE
    assert not c.tableau["hors_tolerance"].iloc[-1]
    assert list(c.tableau["hors_tolerance"][:5]) == [True, False, True, False, False]
    assert c.grandeurs()["carte_hors_tolerance"].valeur == 2
    # Sans cible, autour du centre.
    assert carte(REFERENCE, tolerance=0.5).cible == 10.0


def test_une_reference_insuffisante_est_signalee():
    provisoire = carte([9.0, 11.0, 10.0])
    assert provisoire.sigma == 1.0
    assert "provisoires" in provisoire.avertissements[0]
    courte = carte([9.0, 11.0], tolerance=1.0)
    assert np.isnan(courte.sigma) and np.isnan(courte.centre)
    assert set(courte.tableau["statut"]) == {SANS_LIMITE}
    assert len(courte.avertissements) == 2  # ni limites, ni tolérance sans cible
    assert courte.graphe.reperes == []
    constante = carte([10.0] * 5 + [11.0], tolerance=0.5)
    assert np.isnan(constante.sigma) and constante.centre == 10.0
    assert "σ est nul" in constante.avertissements[0]
    assert constante.tableau["hors_tolerance"].iloc[-1]
    # Une référence choisie après toutes les mesures, ou aucune mesure.
    assert np.isnan(carte(REFERENCE, reference=date(2030, 1, 1)).sigma)
    assert carte([]).dernier_statut == SANS_VALEUR


def test_des_mesures_incoherentes_sont_refusees():
    with pytest.raises(ValueError, match="ancienne"):
        carte_de_controle(dates(3)[::-1], [1.0, 2.0, 3.0])
    with pytest.raises(ValueError, match="autant"):
        carte_de_controle(dates(3), [1.0, 2.0])
    with pytest.raises(ValueError, match="au moins 3"):
        carte(REFERENCE, nombre_reference=2)
    with pytest.raises(ValueError, match="positive"):
        carte(REFERENCE, tolerance=0)
    with pytest.raises(ValueError, match="exclu"):
        carte(REFERENCE, exclus=Exclusion({9: "?"}, 10))
    with pytest.raises(ValueError, match="illisible"):
        lire_date("novembre")
    assert lire_date("  ") is None


def test_les_couleurs_se_gardent_a_l_enregistrement_et_dans_le_dessin(tmp_path):
    c = carte([*REFERENCE, 12.5, 14.0], tolerance=6.0)
    resultats = normaliser(
        Resultats(
            graphes={"carte": c.graphe},
            tableaux={"points": c.tableau},
            grandeurs=c.grandeurs(),
        )
    )
    ecrire_resultats(resultats, tmp_path)
    relu = lire_resultats(tmp_path).graphes["carte"]
    couleurs = {r.nom: r.couleur for r in relu.reperes if r.x is None}
    assert couleurs == {
        "centre": "",
        "+2σ": ORANGE,
        "−2σ": ORANGE,
        "+3σ": ROUGE,
        "−3σ": ROUGE,
        "tolérance": VIOLET,
    }
    assert [r.couleur for r in relu.reperes if r.x is not None] == [ORANGE, ROUGE]
    lignes = {ligne.get_color() for ligne in dessiner_graphe(relu).axes[0].lines}
    assert {ORANGE, ROUGE, VIOLET} <= lignes


def test_une_couleur_inconnue_est_refusee():
    graphe = Graphe(
        Serie("x", [1.0]), Serie("y", [1.0]), reperes=[Repere("r", 1.0, couleur="oups")]
    )
    with pytest.raises(ResultatsInvalides, match="oups"):
        normaliser(Resultats(graphes={"g": graphe}))


def test_le_depart_distingue_deux_mesures_du_meme_jour():
    dates = [datetime(2026, 1, 1, heure) for heure in (8, 9, 10, 11)]
    valeurs = [5.0, 10.0, 10.1, 9.9]
    carte = carte_de_controle(dates, valeurs, depart=1, nombre_reference=3)
    assert carte.tableau["reference"].tolist() == [False, True, True, True]
    with pytest.raises(ValueError):
        carte_de_controle(dates, valeurs, depart=1, reference="01/01/2026")
    with pytest.raises(ValueError):
        carte_de_controle(dates, valeurs, depart=4)


def test_une_tolerance_relative_est_un_pourcentage_de_la_cible():
    c = carte(
        [*REFERENCE, 189.0, 191.0], tolerance=5, tolerance_relative=True, cible=200
    )
    assert (c.tolerance, c.bornes) == (10.0, (190.0, 210.0))
    assert list(c.tableau["hors_tolerance"][-2:]) == [True, False]
    # Sans cible, un pourcentage du centre (10) ; une valeur négative ne change pas le sens.
    assert carte(REFERENCE, tolerance=5, tolerance_relative=True).bornes == (9.5, 10.5)
    negative = carte(REFERENCE, tolerance=5, tolerance_relative=True, cible=-200)
    assert negative.bornes == (-210.0, -190.0)


def test_un_pourcentage_d_un_centre_nul_n_est_pas_verifie():
    c = carte([-1.0, 0.0, 1.0, -1.0, 1.0], tolerance=5, tolerance_relative=True)
    assert c.bornes == (None, None)
    assert not c.tableau["hors_tolerance"].any()
    assert "centre nul" in c.avertissements[-1]


@pytest.mark.parametrize(
    ("bornes", "attendu"),
    [
        ({"minimum": 9.5, "maximum": 11.0}, [True, False, False, True]),
        ({"minimum": 10.0}, [True, False, False, False]),
        ({"maximum": 11.0}, [False, False, False, True]),
    ],
)
def test_des_bornes_se_verifient_sans_reference(bornes, attendu):
    """Une limite atteinte exactement est admise ; aucun centre n'est nécessaire."""
    c = carte([9.0, 10.0, 11.0, 12.0], reference=date(2030, 1, 1), **bornes)
    assert np.isnan(c.centre)
    assert list(c.tableau["hors_tolerance"]) == attendu
    assert c.grandeurs()["carte_hors_tolerance"].valeur == sum(attendu)
    reperes = [r.y for r in c.graphe.reperes if r.nom == "tolérance"]
    assert sorted(reperes) == sorted(bornes.values())


@pytest.mark.parametrize(
    ("champs", "message"),
    [
        ({"tolerance": 1, "minimum": 1}, "pas les deux"),
        ({"minimum": 2, "maximum": 2}, "inférieur"),
        ({"minimum": float("nan")}, "nombre"),
        ({"tolerance": 5, "tolerance_relative": True, "cible": 0}, "nulle"),
        ({"tolerance_relative": True}, "relative"),
    ],
)
def test_une_tolerance_incoherente_est_refusee(champs, message):
    with pytest.raises(ValueError, match=message):
        carte(REFERENCE, **champs)
