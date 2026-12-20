"""Rangement des scripts en catégories, et copie exacte des scripts utilisés."""

import shutil

from conftest import ids_par_tag

from medphysanalysis.archivage import enregistrer_analyse, rejouer
from medphysanalysis.declaration import inventorier_scripts, lire_script, lister_scripts
from medphysanalysis.execution import executer

SCRIPT = """
TITRE = "{titre}"
{categorie}
from medphysanalysis.script import Resultats

def analyser() -> Resultats:
    return Resultats()
"""


def ecrire(chemin, titre, categorie=None):
    chemin.parent.mkdir(parents=True, exist_ok=True)
    ligne = f'CATEGORIE = "{categorie}"' if categorie else ""
    chemin.write_text(SCRIPT.format(titre=titre, categorie=ligne), encoding="utf-8")
    return chemin


def test_les_scripts_sont_ranges_par_categorie_puis_par_dossier(tmp_path):
    ecrire(tmp_path / "racine.py", "À la racine")
    ecrire(
        tmp_path / "tep" / "uniformite.py",
        "Uniformité TEP",
        "Médecine nucléaire/CQ TEP",
    )
    ecrire(tmp_path / "Radiothérapie" / "Accélérateur" / "pdd.py", "PDD")
    ecrire(tmp_path / ".git" / "cache.py", "Caché")
    ecrire(tmp_path / "_brouillons" / "essai.py", "Brouillon")
    (tmp_path / "outils").mkdir()
    (tmp_path / "outils" / "calculs.py").write_text("def f(): ...\n", encoding="utf-8")

    assert {c.stem for c in lister_scripts(tmp_path)} == {"racine", "uniformite", "pdd"}
    reperes = inventorier_scripts(tmp_path)
    assert [(r.titre, r.categorie) for r in reperes] == [
        ("À la racine", ()),
        ("Uniformité TEP", ("Médecine nucléaire", "CQ TEP")),
        ("PDD", ("Radiothérapie", "Accélérateur")),
    ]
    # La description complète donne la même catégorie que l'inventaire rapide.
    description = lire_script(tmp_path / "tep" / "uniformite.py", tmp_path)
    assert description.categorie == ("Médecine nucléaire", "CQ TEP")


def test_un_script_casse_reste_dans_la_liste(tmp_path):
    (tmp_path / "casse.py").write_text("def analyser(:\n", encoding="utf-8")
    assert [r.titre for r in inventorier_scripts(tmp_path)] == ["casse"]


def test_la_copie_jointe_garde_la_version_utilisee(demo):
    """Un script rangé en sous-dossier est copié avec sa trame ; le rejeu utilise la copie."""
    archive, scripts, cache = demo
    dossier = scripts / "Médecine nucléaire" / "CQ activimètre"
    dossier.mkdir(parents=True)
    script = dossier / "linearite.py"
    shutil.copyfile(scripts / "activimetre_linearite.py", script)
    shutil.copyfile(scripts / "activimetre_linearite.tex", script.with_suffix(".tex"))
    page = ids_par_tag(archive, "linearite")[0]

    ex = executer(script, archive, [page], racine=scripts, cache=cache)
    assert ex.erreur is None, ex.erreur
    archivee = enregistrer_analyse(archive, ex, "G.", ex.resultats.controles)
    copie = archivee.dossier / "scripts" / "Médecine nucléaire" / "CQ activimètre"
    assert (copie / "linearite.py").read_bytes() == script.read_bytes()
    assert (copie / "linearite.tex").is_file()
    assert (archivee.dossier / "scripts" / "outils" / "decroissance.py").is_file()

    # Le script évolue ensuite (ici, il est cassé) : le rejeu relance la copie jointe.
    script.write_text("def analyser(:\n", encoding="utf-8")
    rejeu = rejouer(archive, archivee, cache=cache)
    assert rejeu.identique, (rejeu.execution.erreur, rejeu.ecarts)
