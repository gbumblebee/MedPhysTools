"""Vérifie les réglages tracés : relecture, points désignés, écarts signalés, cahier intact."""

import json
import math
from dataclasses import replace

import pytest
from conftest import DEBUT, importer
from medphysanalysis.suivi import ACTION, EXCLU, SANS_LIMITE
from medphystools import Archive

from medphyssuivi.enregistrement import (
    Choix,
    ReglagesModifiesAilleurs,
    enregistrer_choix,
    enregistrer_reglages,
)
from medphyssuivi.extraits import CacheExtraits
from medphyssuivi.reglages import Reglages, dans_l_unite, vers_json
from medphyssuivi.series import lire_series

NOM = "lin.a"
VALEURS = (10.0, 10.2, 9.8, 10.1, 9.9, 12.0)


@pytest.fixture
def suivi(cahier, controler):
    """Six contrôles, dont le dernier s'écarte ; donne leurs pages."""
    return [controler(jour, valeur) for jour, valeur in enumerate(VALEURS)]


def decider(archive, changement, auteur="G.", motif="", cache=None):
    """Applique un changement aux réglages en vigueur, et l'enregistre."""
    machine = lire_series(archive, cache)
    serie = machine.series[NOM]
    return enregistrer_reglages(
        archive,
        serie,
        changement(machine.reglages_de(NOM), serie.points),
        auteur,
        motif,
        machine.en_vigueur(NOM),
        cache,
    )


def reference_courte(reglages, _points):
    return replace(reglages, nombre_reference=5, affichee=True)


# --- Relecture ---------------------------------------------------------------------------


def test_sans_decision_les_reglages_sont_par_defaut(cahier, suivi):
    machine = lire_series(cahier)

    assert machine.nouvelles == [NOM]
    assert machine.reglages_de(NOM) == Reglages("MBq")
    assert machine.carte(NOM).par_defaut


@pytest.mark.parametrize("avec_cache", [False, True])
def test_un_reglage_relu_redonne_la_meme_carte(cahier, suivi, tmp_path, avec_cache):
    cache = CacheExtraits(tmp_path / "cache") if avec_cache else None

    def tout(reglages, points):
        return replace(
            reglages.exclure(points[2], "bulle d'air").commencer_a(points[1]),
            affichee=True,
            nombre_reference=3,
            tolerance=1.5,
            cible=10.0,
            source="décision du 21/11/2016",
        )

    enregistree = decider(cahier, tout, cache=cache)

    for _ in range(2):
        machine = lire_series(cahier, cache, rapide=True)
        assert machine.en_vigueur(NOM) == enregistree
        assert machine.nouvelles == []
        suivie = machine.carte(NOM)
        assert suivie.avertissements == ()
        assert not suivie.par_defaut
        assert suivie.positions_exclues == {2: "bulle d'air"}
        carte = suivie.carte
        assert (carte.centre, carte.sigma) == (enregistree.centre, enregistree.sigma)
        assert carte.tableau["reference"].tolist() == [0, 1, 0, 1, 1, 0]
        statuts = carte.tableau["statut"].tolist()
        assert (statuts[0], statuts[2], statuts[5]) == (SANS_LIMITE, EXCLU, ACTION)
        assert carte.tableau["hors_tolerance"].tolist() == [False] * 5 + [True]


def test_la_derniere_decision_fait_foi_et_les_autres_restent(cahier, suivi):
    decider(cahier, reference_courte, "Alice")
    decider(cahier, lambda r, _p: replace(r, tolerance=2.0, source="norme"), "Bob")

    decisions = lire_series(cahier).reglages[NOM]

    assert [(d.rang, d.auteur) for d in decisions] == [(1, "Alice"), (2, "Bob")]
    assert decisions[1].reglages.nombre_reference == 5
    assert "affichée" in decisions[0].motif
    assert "tolérance de 2 MBq autour du centre (norme)" in decisions[1].motif


def test_l_ordre_ne_depend_pas_de_l_horloge(cahier, suivi, monkeypatch):
    decider(cahier, reference_courte)
    from medphyssuivi import enregistrement

    class HorlogeEnRetard:
        @staticmethod
        def now():
            return DEBUT

    monkeypatch.setattr(enregistrement, "datetime", HorlogeEnRetard)
    decider(cahier, lambda r, _p: replace(r, nombre_reference=4))

    assert lire_series(cahier).reglages_de(NOM).nombre_reference == 4


def test_enregistrer_sans_rien_changer_n_ecrit_rien(cahier, suivi):
    decider(cahier, reference_courte)
    commit = cahier.dernier_commit()

    assert decider(cahier, lambda r, _p: r) is None
    assert cahier.dernier_commit() == commit


# --- Le cahier ---------------------------------------------------------------------------


def test_seules_des_pieces_jointes_s_ajoutent(cahier, suivi):
    cahier.valider_page(suivi[1])
    avant = {p: cahier.lire_page(p) for p in cahier.identifiants()}

    decider(cahier, lambda r, points: r.commencer_a(points[1]), motif="étalonnage")

    for id_page, page in avant.items():
        apres = cahier.lire_page(id_page)
        ajoutees = apres.pieces_jointes[len(page.pieces_jointes) :]
        assert replace_pieces(apres, page) == page
        # La décision va à la page de la première mesure de référence, et à elle seule.
        assert len(ajoutees) == (1 if id_page == suivi[1] else 0)
    entree = cahier.historique(suivi[1])[-1]
    assert "étalonnage" in entree.motif
    assert "référence commençant au 11/01/2026" in entree.motif
    contenu = json.loads(
        next(cahier.emplacement_page(suivi[1]).rglob("suivi.json")).read_text("utf-8")
    )
    assert {"medphyssuivi", "medphysanalysis", "medphystools"} <= set(
        contenu["versions"]
    )


def replace_pieces(page, modele):
    return page.model_copy(update={"pieces_jointes": modele.pieces_jointes})


def test_une_reference_historique_s_enregistre_dans_sa_page(cahier, suivi, tmp_path):
    page = importer(cahier, tmp_path, "01/02/2025;lin.a;10;0,1;MBq;\n")
    decider(cahier, reference_courte)
    assert any(cahier.emplacement_page(page.id).rglob("suivi.json"))


def test_deux_decisions_dans_la_meme_seconde(cahier, suivi):
    for nombre in (3, 4, 5, 6):
        decider(cahier, lambda r, _p, n=nombre: replace(r, nombre_reference=n))
    assert len(lire_series(cahier).reglages[NOM]) == 4


def test_une_decision_prise_ailleurs_n_est_pas_ecrasee(cahier, suivi):
    machine = lire_series(cahier)
    decider(Archive(cahier.racine), reference_courte, "Alice")

    with pytest.raises(ReglagesModifiesAilleurs, match="Alice"):
        enregistrer_reglages(
            cahier,
            machine.series[NOM],
            replace(machine.reglages_de(NOM), nombre_reference=4),
            "Bob",
            en_vigueur=machine.en_vigueur(NOM),
        )

    assert len(lire_series(cahier).reglages[NOM]) == 1


def test_enchainer_deux_decisions_sans_relire(cahier, controler):
    controler(0)  # une seule mesure : ni centre ni σ
    machine = lire_series(cahier)
    serie = machine.series[NOM]
    premiere = enregistrer_reglages(
        cahier, serie, replace(machine.reglages_de(NOM), affichee=True), "G."
    )
    assert math.isnan(premiere.sigma)
    seconde = enregistrer_reglages(
        cahier,
        serie,
        replace(premiere.reglages, tolerance=1.0),
        "G.",
        en_vigueur=premiere,
    )
    assert seconde.rang == 2


# --- Règles ------------------------------------------------------------------------------


def test_les_motifs_et_l_auteur_sont_obligatoires(cahier, suivi):
    serie = lire_series(cahier).series[NOM]
    with pytest.raises(ValueError, match="motif"):
        Reglages("MBq").exclure(serie.points[0], "  ")
    with pytest.raises(ValueError, match="auteur"):
        decider(cahier, reference_courte, auteur=" ")
    decider(cahier, lambda r, points: r.exclure(points[2], "bulle"))

    def reintegrer(reglages, _points):
        return reglages.reintegrer(reglages.exclus[0].point)

    with pytest.raises(ValueError, match="motif"):
        decider(cahier, reintegrer)
    decision = decider(cahier, reintegrer, motif="exclu par erreur")
    assert decision.motif == "point du 12/01/2026 réintégré. exclu par erreur"
    assert decision.reglages.exclus == ()


def test_la_reference_ne_commence_pas_a_un_point_exclu(cahier, suivi):
    points = lire_series(cahier).series[NOM].points
    with pytest.raises(ValueError, match="exclu"):
        Reglages("MBq").exclure(points[1], "bulle").commencer_a(points[1])


@pytest.mark.parametrize("champs", [{"nombre_reference": 2}, {"tolerance": -1.0}])
def test_un_reglage_invalide_n_est_pas_ecrit(cahier, suivi, champs):
    commit = cahier.dernier_commit()
    with pytest.raises(ValueError):
        decider(cahier, lambda r, _p: replace(r, **champs))
    assert cahier.dernier_commit() == commit


# --- Le cahier change ensuite -------------------------------------------------------------


def test_une_mesure_ajoutee_ne_decale_ni_exclusion_ni_reference(
    cahier, suivi, controler
):
    decider(
        cahier,
        lambda r, p: replace(
            r.exclure(p[2], "bulle").commencer_a(p[1]), nombre_reference=3
        ),
    )
    controler(-5, 50.0)
    controler(30, 10.0)

    suivie = lire_series(cahier).carte(NOM)

    assert suivie.positions_exclues == {3: "bulle"}
    assert suivie.carte.tableau["reference"].tolist() == [0, 0, 1, 0, 1, 1, 0, 0]
    assert suivie.avertissements == ()


def test_un_point_exclu_qui_change_de_valeur_est_signale(cahier, suivi, controler):
    decider(cahier, lambda r, p: r.exclure(p[5], "source renversée"))
    controler(5, 10.05, page=suivi[5], rang=1)

    suivie = lire_series(cahier).carte(NOM)

    assert suivie.positions_exclues == {}
    assert any("a changé de valeur" in a for a in suivie.avertissements)


def test_une_page_de_reference_supprimee_est_signalee(cahier, suivi):
    decider(cahier, reference_courte)
    decision = lire_series(cahier).en_vigueur(NOM)
    points = lire_series(cahier).series[NOM].points
    reglages = decision.reglages.commencer_a(points[2]).exclure(points[4], "bulle")
    cahier.supprimer_page(suivi[2])
    cahier.supprimer_page(suivi[4])

    from medphyssuivi.reglages import tracer

    suivie = tracer(lire_series(cahier).series[NOM], reglages, None)

    textes = " ".join(suivie.avertissements)
    assert "10/01/2026" not in textes
    assert "référence du 12/01/2026 est introuvable" in textes
    assert "14/01/2026 (bulle) est introuvable" in textes
    assert suivie.carte.tableau["reference"].tolist() == [0, 0, 1, 1]


def test_une_reference_recalculee_est_signalee(cahier, suivi, controler):
    decider(cahier, reference_courte)
    controler(30, 10.0)
    assert lire_series(cahier).carte(NOM).avertissements == ()

    controler(1, 11.0, page=suivi[1], rang=1)

    (avertissement,) = lire_series(cahier).carte(NOM).avertissements
    assert "Le centre ou σ ont changé" in avertissement


def test_une_reference_incomplete_peut_encore_changer(cahier, suivi, controler):
    decider(cahier, lambda r, _p: replace(r, affichee=True))
    controler(30, 10.0)

    avertissements = lire_series(cahier).carte(NOM).avertissements

    assert not any("ont changé" in a for a in avertissements)
    assert any("provisoires" in a for a in avertissements)


def test_les_reglages_suivent_un_changement_d_unite(cahier, suivi, controler):
    decider(
        cahier,
        lambda r, p: replace(
            r.exclure(p[2], "bulle"), nombre_reference=4, tolerance=1.0, cible=10.0
        ),
    )
    avant = lire_series(cahier).carte(NOM)
    controler(30, 0.01, "GBq", version="2.0")

    apres = lire_series(cahier).carte(NOM)

    assert apres.carte.unite == "GBq"
    assert apres.avertissements == ()
    assert apres.positions_exclues == {2: "bulle"}
    assert apres.carte.tolerance == pytest.approx(1e-3)
    assert apres.carte.sigma == pytest.approx(avant.carte.sigma / 1000)


def test_deux_mesures_le_meme_jour(cahier, controler):
    for rang, valeur in enumerate((5.0, 10.0, 10.1, 9.9)):
        controler(rang / 24, valeur)
    decider(cahier, lambda r, p: replace(r.commencer_a(p[1]), nombre_reference=3))
    carte = lire_series(cahier).carte(NOM).carte
    assert carte.tableau["reference"].tolist() == [0, 1, 1, 1]


@pytest.mark.parametrize("contenu", ["{", "[]", '{"format": 99}'])
def test_des_reglages_illisibles_sont_signales(cahier, suivi, contenu):
    decider(cahier, reference_courte)
    (chemin,) = cahier.racine.rglob("suivi.json")
    chemin.write_text(contenu, "utf-8")

    machine = lire_series(cahier)

    (probleme,) = machine.problemes
    assert "réglages" in probleme
    assert machine.carte(NOM).par_defaut


def test_des_reglages_modifies_a_la_main_sont_signales(cahier, suivi):
    decider(cahier, reference_courte)
    (chemin,) = cahier.racine.rglob("suivi.json")
    chemin.write_text(
        chemin.read_text("utf-8").replace('"tolerance": null', '"tolerance": 9'),
        "utf-8",
    )
    (probleme,) = lire_series(cahier).problemes
    assert "hors du logiciel" in probleme


def test_plusieurs_choix_s_ecrivent_tous_ou_pas_du_tout(cahier, suivi, controler):
    controler(0, 5.0, script="autre")
    machine = lire_series(cahier)
    choix = [
        Choix(serie, replace(machine.reglages_de(nom), affichee=True))
        for nom, serie in machine.series.items()
    ]
    decider(cahier, reference_courte, "Alice")  # entre-temps, sur la seconde série
    commit = cahier.dernier_commit()

    with pytest.raises(ReglagesModifiesAilleurs):
        enregistrer_choix(cahier, choix, "Bob")
    assert cahier.dernier_commit() == commit

    (decision,) = enregistrer_choix(
        cahier, [c for c in choix if c.serie.nom != NOM], "Bob"
    )
    assert decision.serie == "autre.a"


def test_une_reference_recalculee_laisse_une_trace(cahier, suivi, controler):
    """Toute décision enregistre le nouveau centre : l'historique doit le dire."""
    decider(cahier, reference_courte)
    controler(1, 11.0, page=suivi[1], rang=1)
    decision = decider(cahier, lambda r, _p: replace(r, tolerance=5.0))
    assert "tolérance" in decision.motif
    assert "centre et σ recalculés" in decision.motif
    assert lire_series(cahier).carte(NOM).avertissements == ()


# --- Tolérance relative et bornes ---------------------------------------------------------


@pytest.mark.parametrize(
    ("champs", "bornes", "motif"),
    [
        (
            {"tolerance": 5.0, "relative": True, "cible": 10.0, "source": "norme"},
            (9.5, 10.5),
            "tolérance relative de 5 % de la valeur cible 10 MBq (norme)",
        ),
        (
            {"minimum": 9.0, "maximum": 12.0},
            (9.0, 12.0),
            "tolérance : minimum 9 MBq, maximum 12 MBq",
        ),
        ({"maximum": 12.0}, (None, 12.0), "tolérance : maximum 12 MBq"),
    ],
)
@pytest.mark.parametrize("avec_cache", [False, True])
def test_tolerance_relative_et_bornes_se_relisent(  # noqa: PLR0913
    cahier, suivi, tmp_path, champs, bornes, motif, avec_cache
):
    cache = CacheExtraits(tmp_path / "cache") if avec_cache else None
    decision = decider(cahier, lambda r, _p: replace(r, **champs), cache=cache)
    assert motif in decision.motif
    for _ in range(2):
        machine = lire_series(cahier, cache, rapide=True)
        assert machine.en_vigueur(NOM) == decision
        assert machine.carte(NOM).carte.bornes == pytest.approx(bornes)


def test_le_format_ne_change_que_si_c_est_necessaire(cahier, suivi):
    """Une version antérieure relit les décisions qui n'utilisent pas les nouveautés."""
    simple = decider(cahier, lambda r, _p: replace(r, tolerance=1.0))
    assert vers_json(simple)["format"] == 1
    assert "minimum" not in vers_json(simple)
    bornee = decider(cahier, lambda r, _p: replace(r, tolerance=None, minimum=0.0))
    assert vers_json(bornee)["format"] == 2


def test_tolerance_relative_et_bornes_suivent_l_unite():
    relative = Reglages("MBq", tolerance=5.0, relative=True, cible=10.0)
    convertie = dans_l_unite(relative, "GBq")
    assert (convertie.tolerance, convertie.cible) == (5.0, pytest.approx(0.01))
    bornes = dans_l_unite(Reglages("degC", minimum=20.0, maximum=25.0), "K")
    assert (bornes.minimum, bornes.maximum) == pytest.approx((293.15, 298.15))
    with pytest.raises(ValueError, match="ne se convertit pas"):
        dans_l_unite(Reglages("degC", tolerance=5.0, relative=True), "K")
