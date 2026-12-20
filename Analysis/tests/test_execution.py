"""Correspondance, exécution, cache, archivage et rejeu, sur la démonstration."""

import json

import pytest
from conftest import ids_par_tag

from medphysanalysis.archivage import enregistrer_analyse, lister_analyses, rejouer
from medphysanalysis.correspondance import (
    Assignation,
    bilan,
    correspondance_automatique,
    pret,
    variables_compatibles,
)
from medphysanalysis.declaration import lire_script
from medphysanalysis.execution import EntreesIncompletes, executer
from medphysanalysis.script import Exclusion


@pytest.fixture
def lineaire(demo):
    archive, scripts, cache = demo
    page = ids_par_tag(archive, "linearite")[-1]
    return archive, scripts / "activimetre_linearite.py", page, cache


def test_toutes_les_entrees_sont_trouvees_sauf_la_facultative(lineaire):
    archive, script, page, _ = lineaire
    description = lire_script(script)
    pages = [archive.lire_page(page)]
    assignations = correspondance_automatique(description, pages)
    etats = {e.entree.argument: e.etat for e in bilan(description, pages, assignations)}
    assert etats == {
        "decroissance": "trouvee",
        "periode_ref": "trouvee",
        "lot": "trouvee",
        "fond": "vide",
    }
    assert pret(bilan(description, pages, assignations))


def test_une_entree_absente_bloque_puis_s_assigne(lineaire):
    archive, script, page, _ = lineaire
    description = lire_script(script)
    pages = [archive.lire_page(page)]
    assignations = correspondance_automatique(description, pages)
    assignations["periode_ref"] = Assignation()
    assert not pret(bilan(description, pages, assignations))
    entree = description.entree("periode_ref")
    assert variables_compatibles(pages[0], entree) == ["T12_Tc99m"]
    # Une mesure en MBq ne convient pas à une période.
    assignations["periode_ref"] = Assignation({page: "activite_ref"})
    etat = bilan(description, pages, assignations)[1]
    assert etat.etat == "incompatible" and "incompatible" in etat.message
    with pytest.raises(EntreesIncompletes):
        executer(script, archive, [page], assignations=assignations)


def test_execution_puis_relecture_sans_recalcul(lineaire):
    archive, script, page, cache = lineaire
    premiere = executer(script, archive, [page], cache=cache)
    assert premiere.erreur is None, premiere.erreur
    assert not premiere.depuis_cache
    resultats = premiere.resultats
    assert resultats.grandeurs["periode"].unite == "h"
    assert set(resultats.graphes) == {"decroissance", "ecarts"}
    assert "outils.decroissance" in premiere.modules
    # Le point 5 de la dernière page est aberrant : la linéarité n'est pas conforme.
    assert resultats.grandeurs["ecart_max"].valeur > 5

    seconde = executer(script, archive, [page], cache=cache)
    assert seconde.depuis_cache
    assert seconde.resultats.grandeurs["periode"] == resultats.grandeurs["periode"]


def test_une_exclusion_change_le_resultat_sans_toucher_la_page(lineaire):
    archive, script, page, cache = lineaire
    avant = archive.lire_page(page)
    sans = executer(script, archive, [page], cache=cache)
    avec = executer(
        script,
        archive,
        [page],
        parametres={"exclus": Exclusion({4: "bulle d'air dans le flacon"})},
        cache=cache,
    )
    assert not avec.depuis_cache
    assert avec.resultats.grandeurs["ecart_max"].valeur < 5
    assert (
        avec.resultats.grandeurs["points"].valeur
        == sans.resultats.grandeurs["points"].valeur - 1
    )
    assert archive.lire_page(page) == avant
    with pytest.raises(EntreesIncompletes, match="motif"):
        executer(script, archive, [page], parametres={"exclus": Exclusion({4: " "})})


def test_une_erreur_du_script_est_rendue_sans_casser(lineaire, tmp_path):
    archive, script, page, cache = lineaire
    texte = script.read_text(encoding="utf-8").replace(
        "gardes = exclus.garder(decroissance)", "gardes = 1 / 0"
    )
    script.write_text(texte, encoding="utf-8")
    execution = executer(script, archive, [page], cache=cache)
    assert execution.resultats is None
    assert "ZeroDivisionError" in execution.erreur


def test_modifier_un_module_perso_invalide_le_cache(lineaire):
    archive, script, page, cache = lineaire
    executer(script, archive, [page], cache=cache)
    module = script.parent / "outils" / "decroissance.py"
    module.write_text(
        module.read_text(encoding="utf-8") + "\n# modifié\n", encoding="utf-8"
    )
    assert not executer(script, archive, [page], cache=cache).depuis_cache


def test_enregistrer_puis_rejouer_une_analyse(lineaire):
    archive, script, page, cache = lineaire
    execution = executer(
        script,
        archive,
        [page],
        parametres={"exclus": Exclusion({4: "bulle d'air"})},
        cache=cache,
    )
    with pytest.raises(ValueError, match="cocher"):
        enregistrer_analyse(archive, execution, "G.")
    avant = archive.lire_page(page)
    archivee = enregistrer_analyse(
        archive, execution, "G.", controles_coches=execution.resultats.controles
    )
    apres = archive.lire_page(page)
    assert apres.mesures == avant.mesures and apres.statut == avant.statut
    assert len(apres.pieces_jointes) > len(avant.pieces_jointes)
    assert (archivee.dossier / "scripts" / "outils" / "decroissance.py").is_file()
    contenu = json.loads(
        (archivee.dossier / "analyse.json").read_text(encoding="utf-8")
    )
    assert contenu["parametres"]["exclus"]["exclusion"] == {"4": "bulle d'air"}
    assert contenu["motif"].startswith("Ajout de l'analyse activimetre_linearite")
    assert [a.script for a in lister_analyses(archive, page)] == [
        "activimetre_linearite"
    ]

    rejeu = rejouer(archive, archivee)
    assert rejeu.execution.erreur is None, rejeu.execution.erreur
    assert rejeu.identique
