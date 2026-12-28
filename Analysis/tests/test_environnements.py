"""Environnements complémentaires : échange des valeurs, appel, cache, archivage et rejeu."""

import datetime as dt
import json
import shutil
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from conftest import ids_par_tag

from medphysanalysis import _pont
from medphysanalysis.archivage import enregistrer_analyse, rejouer
from medphysanalysis.declaration import lister_scripts
from medphysanalysis.environnements import (
    ErreurEnvironnement,
    dossier_des_installations,
    dossier_environnement,
    installation,
    lister_environnements,
    preparer,
)
from medphysanalysis.execution import executer

# --- Échange des valeurs, sans autre processus ---------------------------------------------


def aller_retour(valeur):
    tableaux = {}
    encode = _pont.encoder(valeur, tableaux)
    texte = json.dumps(encode)  # tout doit pouvoir s'écrire en JSON
    return _pont.decoder(json.loads(texte), tableaux)


def test_les_valeurs_courantes_passent_d_un_processus_a_l_autre():
    cadre = pd.DataFrame({"x": [1.0, 2.0], "nom": ["a", "b"]})
    cadre.attrs = {"unites": {"x": "mm"}}
    valeur = {
        "nombre": 3,
        "reel": np.float64(2.5),
        "texte": "é",
        "rien": None,
        "liste": (1, 2),
        "chemin": Path("C:/donnees/serie"),
        "date": dt.date(2026, 12, 28),
        "instant": dt.datetime(2026, 12, 28, 10, 30),
        "tableau": np.arange(6.0).reshape(2, 3),
        "cadre": cadre,
        "piege": {"__chemin__": "pas un chemin"},
    }
    relu = aller_retour(valeur)
    assert relu["nombre"] == 3 and relu["reel"] == 2.5 and relu["texte"] == "é"
    assert relu["rien"] is None and relu["liste"] == [1, 2]
    assert relu["chemin"] == Path("C:/donnees/serie")
    assert relu["date"] == dt.date(2026, 12, 28)
    assert relu["instant"] == dt.datetime(2026, 12, 28, 10, 30)
    np.testing.assert_array_equal(relu["tableau"], valeur["tableau"])
    pd.testing.assert_frame_equal(relu["cadre"], cadre)
    assert relu["cadre"].attrs == {"unites": {"x": "mm"}}
    assert relu["piege"] == {"__chemin__": "pas un chemin"}


def test_un_type_inconnu_est_refuse_avec_un_message_clair():
    with pytest.raises(_pont.ValeurNonTransmissible, match=r"arguments\['objet'\]"):
        _pont.encoder({"objet": object()}, {}, "arguments")
    with pytest.raises(_pont.ValeurNonTransmissible, match="clés"):
        _pont.encoder({1: "un"}, {})


def test_les_modules_d_environnement_ne_sont_pas_des_scripts(tmp_path):
    (tmp_path / "environnements" / "hazen").mkdir(parents=True)
    (tmp_path / "environnements" / "hazen" / "irm.py").write_text("def analyser(): ...")
    (tmp_path / "vrai.py").write_text("def analyser(): ...")
    assert lister_scripts(tmp_path) == [tmp_path / "vrai.py"]


def test_un_environnement_absent_ou_mal_nomme_est_explique(tmp_path):
    with pytest.raises(ErreurEnvironnement, match="introuvable"):
        dossier_environnement(tmp_path, "hazen")
    with pytest.raises(ErreurEnvironnement, match="invalide"):
        dossier_environnement(tmp_path, "../ailleurs")


# --- Appel réel, dans un environnement avec son propre numpy --------------------------------

PROJET = """\
[project]
name = "essai-calcul"
version = "0"
requires-python = ">=3.12"
dependencies = ["numpy>=2.0,<2.4"]

[tool.uv]
package = false
"""

MODULE = """\
import importlib.util

import numpy as np


def doubler(tableau, cadre, facteur=2.0):
    # Comme hazen : un journal écrit dans le dossier courant.
    with open("journal_bibliotheque.log", "w") as journal:
        journal.write("trace")
    cadre = cadre.copy() if hasattr(cadre, "copy") else cadre
    return {
        "double": np.asarray(tableau) * facteur,
        "numpy": np.__version__,
        "medphystools_present": importlib.util.find_spec("medphystools") is not None,
        "chemin_recu": str(cadre["chemin"]),
    }


def echouer():
    raise ValueError("échec volontaire")
"""

SCRIPT = """\
import numpy as np
from pathlib import Path

from medphysanalysis.script import Grandeur, Resultats, executer_dans

TITRE = "Essai d'environnement complémentaire"
VERSION = "1.0.0"
AUTEUR = "Tests"


def analyser(facteur: float = 3.0, echec: bool = False) -> Resultats:
    if echec:
        executer_dans("calcul", "calcul:echouer")
    r = executer_dans(
        "calcul",
        "calcul:doubler",
        tableau=np.arange(4.0),
        cadre={"chemin": Path("C:/serie")},
        facteur=facteur,
    )
    return Resultats(
        grandeurs={"somme": Grandeur(float(r["double"].sum()), 0.0, "1")},
        textes={"numpy": r["numpy"], "isole": str(not r["medphystools_present"])},
    )
"""


@pytest.fixture(scope="session")
def modele_environnement(tmp_path_factory):
    """Un environnement prêt, verrouillé et installé une fois pour toute la session."""
    if shutil.which("uv") is None:
        pytest.skip(
            "uv absent : les environnements complémentaires ne peuvent pas s'installer"
        )
    dossier = tmp_path_factory.mktemp("modele_env") / "calcul"
    dossier.mkdir()
    (dossier / "pyproject.toml").write_text(PROJET, encoding="utf-8")
    (dossier / "calcul.py").write_text(MODULE, encoding="utf-8")
    try:
        preparer(dossier)
    except ErreurEnvironnement as erreur:
        pytest.skip(f"numpy < 2.4 indisponible (ni cache ni internet) : {erreur}")
    return dossier


@pytest.fixture
def essai(demo, modele_environnement):
    archive, scripts, cache = demo
    shutil.copytree(modele_environnement, scripts / "environnements" / "calcul")
    script = scripts / "essai_environnement.py"
    script.write_text(SCRIPT, encoding="utf-8")
    page = ids_par_tag(archive, "linearite")[-1]
    return archive, scripts, script, page, cache


def test_la_preparation_accepte_un_chemin_relatif(
    modele_environnement, tmp_path, monkeypatch
):
    from medphysanalysis.preparer_environnements import main

    scripts = tmp_path / "analysis_scripts"
    shutil.copytree(modele_environnement, scripts / "environnements" / "calcul")
    (tmp_path / "Analysis").mkdir()
    monkeypatch.chdir(tmp_path / "Analysis")
    # Comme depuis MedPhysTools\Analysis : ..\analysis_scripts
    assert main([str(Path("..") / "analysis_scripts")]) == 0


def test_l_appel_reprend_l_installation_preparee(modele_environnement):
    assert installation(modele_environnement).is_dir()
    assert (modele_environnement / "uv.lock").is_file()


def test_un_script_appelle_un_environnement_avec_son_propre_numpy(essai):
    archive, scripts, script, page, cache = essai
    installations = dossier_des_installations()
    avant = sorted(installations.iterdir())
    execution = executer(script, archive, [page], cache=cache)
    # Même contenu que l'environnement préparé : pas de nouvelle installation.
    assert sorted(installations.iterdir()) == avant
    assert execution.erreur is None, execution.erreur
    resultats = execution.resultats
    assert resultats.grandeurs["somme"].valeur == pytest.approx(18.0)
    # numpy de l'environnement, pas celui de MedPhysAnalysis (>= 2.5) ; medphystools absent.
    assert (
        resultats.textes["numpy"].startswith("2.") and resultats.textes["numpy"] < "2.4"
    )
    assert resultats.textes["isole"] == "True"
    appel = execution.analyse["environnements"]["calcul"]
    assert appel["dossier"] == "environnements/calcul"
    assert set(appel["fichiers"]) == {
        "environnements/calcul/pyproject.toml",
        "environnements/calcul/uv.lock",
        "environnements/calcul/calcul.py",
    }
    assert appel["versions"]["numpy"] == resultats.textes["numpy"]
    # Installé hors du dossier des scripts, qui ne reçoit ni journal ni __pycache__.
    env = scripts / "environnements" / "calcul"
    assert sorted(p.name for p in env.iterdir()) == [
        "calcul.py",
        "pyproject.toml",
        "uv.lock",
    ]
    assert installation(scripts / "environnements" / "calcul").is_dir()
    assert lister_environnements(scripts) == [scripts / "environnements" / "calcul"]


def test_modifier_un_module_d_environnement_invalide_le_cache(essai):
    archive, scripts, script, page, cache = essai
    executer(script, archive, [page], cache=cache)
    assert executer(script, archive, [page], cache=cache).depuis_cache
    module = scripts / "environnements" / "calcul" / "calcul.py"
    module.write_text(module.read_text(encoding="utf-8") + "\n# modifié\n", "utf-8")
    assert not executer(script, archive, [page], cache=cache).depuis_cache


def test_une_erreur_de_l_environnement_remonte_avec_sa_trace(essai):
    archive, _, script, page, cache = essai
    execution = executer(
        script, archive, [page], parametres={"echec": True}, cache=cache
    )
    assert execution.resultats is None
    assert "ErreurEnvironnement" in execution.erreur
    assert "ValueError: échec volontaire" in execution.erreur
    assert "calcul.py" in execution.erreur


def test_l_analyse_enregistree_garde_l_environnement_et_se_rejoue(essai):
    archive, _, script, page, cache = essai
    execution = executer(script, archive, [page], cache=cache)
    archivee = enregistrer_analyse(archive, execution, "Tests")
    copie = archivee.dossier / "scripts" / "environnements" / "calcul"
    assert (copie / "calcul.py").is_file() and (copie / "uv.lock").is_file()
    assert not (copie / ".venv").exists()
    rejeu = rejouer(archive, archivee)
    assert rejeu.execution.erreur is None, rejeu.execution.erreur
    assert rejeu.identique
