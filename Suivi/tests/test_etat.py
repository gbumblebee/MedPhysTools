"""Vérifie l'état d'une machine : chaque cas du tableau 7.1 du cahier des charges."""

from dataclasses import replace

import pytest
from creer_demo import ACCELERATEUR, ACTIVIMETRE, SCANNER

from medphyssuivi.enregistrement import enregistrer_reglages
from medphyssuivi.etat import Niveau, etat_des_grandeurs, lire_etat
from medphyssuivi.registre import lire_registre
from medphyssuivi.series import lire_series

NOM = "lin.a"
REFERENCE = (9.0, 10.0, 11.0)  # centre 10, σ 1


def afficher(archive, nom=NOM, **champs):
    machine = lire_series(archive)
    reglages = replace(
        machine.reglages_de(nom), **({"affichee": True, "nombre_reference": 3} | champs)
    )
    return enregistrer_reglages(
        archive,
        machine.series[nom],
        reglages,
        "G.",
        en_vigueur=machine.en_vigueur(nom),
    )


@pytest.mark.parametrize(
    ("derniere", "tolerance", "attendu"),
    [
        (11.5, None, Niveau.CONFORME),
        (12.5, None, Niveau.ALERTE),
        (13.5, None, Niveau.ACTION),
        (7.5, None, Niveau.ALERTE),
        (13.5, 3.0, Niveau.HORS_TOLERANCE),
        (13.5, 5.0, Niveau.ACTION),
        (11.5, 1.2, Niveau.HORS_TOLERANCE),
    ],
)
def test_l_etat_est_celui_de_la_derniere_mesure(
    cahier, controler, derniere, tolerance, attendu
):
    for jour, valeur in enumerate((*REFERENCE, 50.0, derniere)):
        controler(jour, valeur)
    afficher(cahier, tolerance=tolerance)

    ((etat,), avertissements) = etat_des_grandeurs(lire_series(cahier))

    assert etat.niveau is attendu
    assert (etat.valeur, etat.unite) == (derniere, "MBq")
    assert avertissements == ()


def test_sans_sigma_ni_tolerance_rien_n_est_juge(cahier, controler):
    controler(0, 10.0)
    afficher(cahier)
    ((etat,), _) = etat_des_grandeurs(lire_series(cahier))
    assert etat.niveau is Niveau.NON_JUGE

    # Une tolérance autour de la future moyenne ne se vérifie pas encore.
    afficher(cahier, tolerance=1.0)
    ((etat,), _) = etat_des_grandeurs(lire_series(cahier))
    assert etat.niveau is Niveau.NON_JUGE

    # Avec une valeur cible, elle suffit à juger.
    afficher(cahier, tolerance=1.0, cible=10.5)
    ((etat,), _) = etat_des_grandeurs(lire_series(cahier))
    assert etat.niveau is Niveau.CONFORME


def test_un_point_exclu_n_est_pas_la_derniere_mesure(cahier, controler):
    for jour, valeur in enumerate((*REFERENCE, 10.0, 50.0)):
        controler(jour, valeur)
    machine = lire_series(cahier)
    exclus = machine.reglages_de(NOM).exclure(machine.series[NOM].points[4], "bulle")
    afficher(cahier, exclus=exclus.exclus)

    ((etat,), _) = etat_des_grandeurs(lire_series(cahier))

    assert (etat.niveau, etat.valeur) == (Niveau.CONFORME, 10.0)


def test_une_grandeur_non_affichee_n_est_pas_jugee(cahier, controler):
    controler(0)
    assert etat_des_grandeurs(lire_series(cahier)) == ((), ())
    afficher(cahier)
    afficher(cahier, affichee=False)
    assert etat_des_grandeurs(lire_series(cahier)) == ((), ())


def test_une_grandeur_affichee_devenue_illisible_est_dite(cahier, controler):
    controler(0)
    afficher(cahier)
    controler(1, unite="keV")  # unités incompatibles : la série ne se trace plus

    ((etat,), (avertissement,)) = etat_des_grandeurs(lire_series(cahier))

    assert etat.niveau is Niveau.NON_JUGE
    assert "lin.a" in avertissement


def test_l_etat_d_une_machine_de_la_demonstration(demo, activimetre):
    noms = list(lire_series(activimetre).series)
    afficher(activimetre, noms[0], nombre_reference=10)
    registre = lire_registre(demo)

    etat = lire_etat(registre, ACTIVIMETRE)

    assert etat.accessible
    assert etat.probleme == ""
    assert f"{etat.dernier_controle:%d/%m/%Y}" == "12/12/2026"
    assert len(etat.grandeurs) == 1
    assert len(etat.nouvelles) == len(noms) - 1
    vide = lire_etat(registre, SCANNER)
    assert (vide.accessible, vide.niveau, vide.dernier_controle) == (
        True,
        Niveau.NON_JUGE,
        None,
    )
    absent = lire_etat(registre, ACCELERATEUR)
    assert not absent.accessible
    assert absent.probleme


def test_une_panne_imprevue_reste_celle_d_une_machine(demo, monkeypatch):
    from medphyssuivi import etat

    def panne(*_args, **_options):
        raise RuntimeError("disque en feu")

    monkeypatch.setattr(etat, "lire_series", panne)
    lu = lire_etat(lire_registre(demo), ACTIVIMETRE)
    assert not lu.accessible
    assert "disque en feu" in lu.probleme


def test_des_bornes_suffisent_a_juger(cahier, controler):
    controler(0, 10.0)
    for bornes, attendu in (
        ({"minimum": 9.0, "maximum": 11.0}, Niveau.CONFORME),
        ({"minimum": 10.5, "maximum": None}, Niveau.HORS_TOLERANCE),
    ):
        afficher(cahier, **bornes)
        ((etat,), _) = etat_des_grandeurs(lire_series(cahier))
        assert etat.niveau is attendu
