"""Lecture de la signature d'un script."""

import textwrap

import pytest

from medphysanalysis import declaration
from medphysanalysis.declaration import ScriptInvalide, lire_script

ENTETE = """
from typing import Annotated, Literal
from medphysanalysis.script import *
"""


def ecrire(dossier, corps, nom="essai.py"):
    chemin = dossier / nom
    chemin.write_text(ENTETE + textwrap.dedent(corps), encoding="utf-8")
    return chemin


def test_entrees_et_parametres_sont_decrits(tmp_path):
    chemin = ecrire(
        tmp_path,
        """
        TITRE = "Essai"
        VERSION = "2.1"
        def analyser(
            t: Annotated[Tableau, Cahier("decroissance", colonnes={"heure": "h"})],
            a: Annotated[Mesure | None, Cahier("activite", unite="MBq")] = None,
            serie: Annotated[ParPage[Mesure], Cahier("activite_ref")] = None,
            methode: Literal["a", "b"] = "b",
            k: Annotated[float, Parametre("Facteur", min=1, max=3)] = 2.0,
            exclus: Annotated[Exclusion, Parametre(sur="t")] = Exclusion(),
        ) -> Resultats:
            return Resultats()
        """,
    )
    d = lire_script(chemin)
    assert (d.titre, d.version, d.nom) == ("Essai", "2.1", "essai")
    assert [(e.argument, e.nature, e.facultative, e.par_page) for e in d.entrees] == [
        ("t", "tableau", False, False),
        ("a", "mesure", True, False),
        ("serie", "mesure", False, True),
    ]
    assert [(p.argument, p.nature) for p in d.parametres] == [
        ("methode", "choix"),
        ("k", "reel"),
        ("exclus", "exclusion"),
    ]
    assert d.parametre("methode").choix == ("a", "b")
    assert d.parametre("k").libelle == "Facteur"


@pytest.mark.parametrize(
    "corps, message",
    [
        ("x = 1\n", "analyser"),
        ("def analyser(k) -> Resultats: ...\n", "annotation"),
        ("def analyser(k: float) -> Resultats: ...\n", "valeur par défaut"),
        ("def analyser(k: list = []) -> Resultats: ...\n", "type de paramètre inconnu"),
        (
            "def analyser(e: Annotated[Exclusion, Parametre()] = Exclusion()) -> Resultats: ...\n",
            "sur=",
        ),
        (
            'def analyser(e: Annotated[dict, Cahier("x")]) -> Resultats: ...\n',
            "inconnu",
        ),
    ],
)
def test_un_script_mal_forme_est_refuse_clairement(tmp_path, corps, message):
    with pytest.raises(ScriptInvalide, match=message):
        lire_script(ecrire(tmp_path, corps))


def test_un_module_perso_modifie_est_relu(tmp_path):
    (tmp_path / "aide.py").write_text("VALEUR = 1\n", encoding="utf-8")
    chemin = ecrire(
        tmp_path,
        """
        import aide
        TITRE = f"v{aide.VALEUR}"
        def analyser() -> Resultats:
            return Resultats()
        """,
    )
    assert lire_script(chemin).titre == "v1"
    (tmp_path / "aide.py").write_text("VALEUR = 2\n", encoding="utf-8")
    assert lire_script(chemin).titre == "v2"


def test_recharger_un_script_ne_resout_pas_encore_tous_les_modules(tmp_path):
    script = ecrire(tmp_path, "def analyser(k: float = 1.0) -> Resultats: ...\n")
    lire_script(script)
    avant = declaration._resolu.cache_info().misses
    lire_script(script)
    assert declaration._resolu.cache_info().misses == avant


def test_deux_dossiers_gardent_chacun_leur_module_de_meme_nom(tmp_path):
    scripts = []
    for titre in ("un", "deux"):
        dossier = tmp_path / titre
        dossier.mkdir()
        (dossier / "aide.py").write_text(f"TITRE = {titre!r}\n", encoding="utf-8")
        scripts.append(
            ecrire(
                dossier,
                "from aide import TITRE\ndef analyser(k: float = 1.0) -> Resultats: ...\n",
            )
        )
    # Aller et retour : le dossier oublié est de nouveau suivi quand on y revient.
    titres = [lire_script(s).titre for s in (*scripts, *scripts)]
    assert titres == ["un", "deux", "un", "deux"]
    assert declaration._RACINES == {scripts[-1].parent.resolve()}
