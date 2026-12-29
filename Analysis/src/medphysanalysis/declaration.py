"""Lecture d'un script : son identité, ses entrées et ses paramètres, tirés de sa signature.

Le script est chargé à neuf à chaque lecture, ses modules perso aussi : une modification
du fichier est prise en compte sans relancer l'application.
"""

from __future__ import annotations

import ast
import contextlib
import functools
import importlib.util
import inspect
import sys
import types
import typing
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Any, Literal

import pandas as pd
from medphystools.lecture import MesureLue

from medphysanalysis.environnements import DOSSIER_ENVIRONNEMENTS
from medphysanalysis.script import (
    Cahier,
    Coupe,
    Exclusion,
    Parametre,
    ParPage,
    Precedents,
    SerieDICOM,
)

NatureEntree = Literal["mesure", "texte", "tableau", "fichier", "serie_dicom"]
NatureParametre = Literal[
    "reel", "entier", "booleen", "texte", "choix", "exclusion", "coupe"
]

_NATURES_ENTREES: dict[Any, NatureEntree] = {
    MesureLue: "mesure",
    str: "texte",
    pd.DataFrame: "tableau",
    Path: "fichier",
    SerieDICOM: "serie_dicom",
}
LIBELLES_NATURES = {
    "mesure": "mesure",
    "texte": "identifiant",
    "tableau": "tableau",
    "fichier": "fichier",
    "serie_dicom": "série DICOM",
}


class ScriptInvalide(ValueError):
    """Le script ne respecte pas le contrat : le message nomme ce qui ne va pas."""


@dataclass(frozen=True)
class EntreeCahier:
    """Une entrée lue dans le cahier."""

    argument: str
    nature: NatureEntree
    cahier: Cahier
    facultative: bool = False
    par_page: bool = False

    @property
    def libelle(self) -> str:
        return self.cahier.libelle or self.argument

    @property
    def attendu(self) -> str:
        """Ce qui est attendu, en clair : nature, unité ou colonnes."""
        texte = LIBELLES_NATURES[self.nature]
        if self.cahier.unite:
            texte += f" en {self.cahier.unite}"
        if self.cahier.colonnes:
            colonnes = ", ".join(
                f"{c} {u}".strip() for c, u in self.cahier.colonnes.items()
            )
            texte += f" ({colonnes})"
        if self.cahier.modalite:
            texte += f" {self.cahier.modalite}"
        if self.par_page:
            texte += ", une par page"
        if self.facultative:
            texte += ", facultative"
        return texte


@dataclass(frozen=True)
class EntreePrecedents:
    """Une entrée qui relit les analyses déjà enregistrées d'un script."""

    argument: str
    precedents: Precedents

    @property
    def libelle(self) -> str:
        return self.precedents.libelle or self.argument


@dataclass(frozen=True)
class ParametreDeclare:
    """Un paramètre du post-traitement, avec sa valeur par défaut."""

    argument: str
    nature: NatureParametre
    defaut: Any
    parametre: Parametre
    choix: tuple[Any, ...] = ()

    @property
    def libelle(self) -> str:
        return self.parametre.libelle or self.argument.replace("_", " ")


@dataclass(frozen=True)
class DescriptionScript:
    """Ce qu'un script déclare, sans l'avoir exécuté."""

    chemin: Path
    racine: Path
    titre: str
    version: str
    auteur: str
    description: str
    entrees: tuple[EntreeCahier, ...]
    precedents: tuple[EntreePrecedents, ...]
    parametres: tuple[ParametreDeclare, ...]
    categorie: tuple[str, ...] = ()

    @property
    def nom(self) -> str:
        """Le nom du script : son fichier sans `.py`."""
        return self.chemin.stem

    @property
    def rapport(self) -> Path | None:
        """La trame `.tex` de même nom, si elle existe."""
        trame = self.chemin.with_suffix(".tex")
        return trame if trame.is_file() else None

    def entree(self, argument: str) -> EntreeCahier:
        return next(e for e in self.entrees if e.argument == argument)

    def parametre(self, argument: str) -> ParametreDeclare:
        return next(p for p in self.parametres if p.argument == argument)


# --- Chargement ---------------------------------------------------------------------------

# Les dossiers de scripts dont des modules perso peuvent être chargés.
_RACINES: set[Path] = set()


@functools.lru_cache(maxsize=None)
def _resolu(fichier: str) -> Path:
    """Le chemin réel du fichier d'un module, demandé une seule fois au disque.

    Des milliers de modules sont chargés (numpy, scipy, Qt…) : les résoudre tous à chaque
    chargement de script prendrait près d'une seconde par dossier de scripts utilisé.
    """
    return Path(fichier).resolve()


def modules_perso(racine: Path) -> dict[str, Path]:
    """Les modules chargés depuis le dossier des scripts, par nom : les modules perso."""
    racine = racine.resolve()
    trouves: dict[str, Path] = {}
    for nom, module in list(sys.modules.items()):
        fichier = getattr(module, "__file__", None)
        if not fichier or nom.startswith("_medphysanalysis_script_"):
            continue
        chemin = _resolu(fichier)
        if chemin.is_relative_to(racine):
            trouves[nom] = chemin
    return trouves


def _oublier_module(nom: str) -> None:
    """Retire un module perso de la mémoire, et sa version compilée du disque.

    Python juge le `.pyc` à jour d'après la date du fichier, à la seconde près, et sa
    taille : une valeur corrigée dans la même seconde passerait inaperçue.
    """
    module = sys.modules.pop(nom)
    compile_ = getattr(module, "__cached__", None)
    if compile_:
        with contextlib.suppress(OSError):
            Path(compile_).unlink(missing_ok=True)


def charger_module(chemin: Path, racine: Path | None = None) -> ModuleType:
    """Charge un script à neuf, ses modules perso aussi, et renvoie son module.

    `racine` est le dossier des scripts, d'où s'importent les modules perso : par défaut,
    le dossier du script.
    """
    chemin = Path(chemin).resolve()
    racine = (racine or chemin.parent).resolve()
    if not chemin.is_file():
        raise ScriptInvalide(f"Le script « {chemin} » est introuvable.")
    # Deux dossiers de scripts peuvent avoir des modules de même nom (la copie d'une analyse
    # archivée, par exemple) : on oublie ceux du dossier précédent. Un dossier nettoyé, qui
    # n'est plus dans sys.path, ne peut plus rien charger : on ne le parcourt plus ensuite.
    _RACINES.add(racine)
    for ancienne in tuple(_RACINES):
        for nom in modules_perso(ancienne):
            _oublier_module(nom)
        if str(ancienne) in sys.path:
            sys.path.remove(str(ancienne))
        if ancienne != racine:
            _RACINES.discard(ancienne)
    importlib.invalidate_caches()
    sys.path.insert(0, str(racine))
    nom_module = f"_medphysanalysis_script_{chemin.stem}"
    spec = importlib.util.spec_from_file_location(nom_module, chemin)
    if spec is None or spec.loader is None:
        raise ScriptInvalide(
            f"Le fichier « {chemin.name} » n'est pas un script Python."
        )
    module = importlib.util.module_from_spec(spec)
    sys.modules[nom_module] = module
    try:
        spec.loader.exec_module(module)
    except Exception:
        del sys.modules[nom_module]
        raise
    return module


# --- Lecture de la signature --------------------------------------------------------------


def _sans_none(type_: object) -> tuple[Any, bool]:
    """Retire `None` d'une union : renvoie le type restant et s'il était facultatif."""
    origine = typing.get_origin(type_)
    if origine in (typing.Union, types.UnionType):
        arguments = [a for a in typing.get_args(type_) if a is not type(None)]
        facultatif = len(arguments) < len(typing.get_args(type_))
        if len(arguments) != 1:
            raise ScriptInvalide(f"Type ambigu : {type_}.")
        return arguments[0], facultatif
    return type_, False


def _decomposer(annotation: object) -> tuple[Any, list[Any]]:
    """Sépare le type de ses marques `Annotated`."""
    if typing.get_origin(annotation) is typing.Annotated:
        base, *marques = typing.get_args(annotation)
        return base, marques
    return annotation, []


def _entree_cahier(argument: str, type_: object, cahier: Cahier) -> EntreeCahier:
    base, facultative = _sans_none(type_)
    par_page = False
    if typing.get_origin(base) is ParPage or base is ParPage:
        arguments = typing.get_args(base)
        if not arguments:
            raise ScriptInvalide(
                f"« {argument} » : préciser le type des valeurs, par exemple ParPage[Mesure]."
            )
        base, par_page = arguments[0], True
    nature = _NATURES_ENTREES.get(base)
    if nature is None:
        raise ScriptInvalide(
            f"« {argument} » : type d'entrée du cahier inconnu ({base}). Types possibles : "
            "Mesure, str, Tableau, Fichier, SerieDICOM, ou ParPage[...] de l'un d'eux."
        )
    return EntreeCahier(argument, nature, cahier, facultative, par_page)


def _parametre(
    argument: str, type_: object, parametre: Parametre, defaut: object
) -> ParametreDeclare:
    if defaut is inspect.Parameter.empty:
        raise ScriptInvalide(
            f"Le paramètre « {argument} » doit avoir une valeur par défaut."
        )
    if typing.get_origin(type_) is Literal:
        choix = typing.get_args(type_)
        if defaut not in choix:
            raise ScriptInvalide(
                f"« {argument} » : la valeur par défaut doit être l'un des choix."
            )
        return ParametreDeclare(argument, "choix", defaut, parametre, choix)
    natures: dict[Any, NatureParametre] = {
        bool: "booleen",
        int: "entier",
        float: "reel",
        str: "texte",
        Exclusion: "exclusion",
        Coupe: "coupe",
    }
    nature = natures.get(type_)
    if nature is None:
        raise ScriptInvalide(
            f"« {argument} » : type de paramètre inconnu ({type_}). Types possibles : "
            "float, int, bool, str, Literal[...], Exclusion, Coupe."
        )
    if nature in ("exclusion", "coupe") and not parametre.sur:
        raise ScriptInvalide(
            f'« {argument} » : préciser l\'entrée concernée, Parametre(sur="…").'
        )
    return ParametreDeclare(argument, nature, defaut, parametre)


def decrire_module(module: ModuleType, chemin: Path, racine: Path) -> DescriptionScript:
    """Lit la signature de `analyser()` dans un module déjà chargé."""
    fonction = getattr(module, "analyser", None)
    if not callable(fonction):
        raise ScriptInvalide(
            f"« {chemin.name} » ne contient pas de fonction analyser()."
        )
    try:
        annotations = typing.get_type_hints(fonction, include_extras=True)
    except Exception as erreur:  # noqa: BLE001 - toute erreur d'annotation est expliquée
        raise ScriptInvalide(f"Annotations illisibles : {erreur}") from erreur

    entrees: list[EntreeCahier] = []
    precedents: list[EntreePrecedents] = []
    parametres: list[ParametreDeclare] = []
    for argument, signature in inspect.signature(fonction).parameters.items():
        if argument not in annotations:
            raise ScriptInvalide(
                f"L'argument « {argument} » n'a pas d'annotation de type."
            )
        type_, marques = _decomposer(annotations[argument])
        cahier = next((m for m in marques if isinstance(m, Cahier)), None)
        precedent = next((m for m in marques if isinstance(m, Precedents)), None)
        parametre = next((m for m in marques if isinstance(m, Parametre)), Parametre())
        if cahier is not None:
            entrees.append(_entree_cahier(argument, type_, cahier))
        elif precedent is not None:
            precedents.append(EntreePrecedents(argument, precedent))
        else:
            parametres.append(_parametre(argument, type_, parametre, signature.default))

    noms_entrees = {e.argument: e for e in entrees}
    for parametre in parametres:
        if parametre.nature == "exclusion":
            cible = noms_entrees.get(parametre.parametre.sur or "")
            # Un Tableau (exclure des lignes), ou une entrée ParPage (exclure des pages,
            # par exemple un contrôle d'un suivi de constance).
            if cible is None or (cible.nature != "tableau" and not cible.par_page):
                raise ScriptInvalide(
                    f"« {parametre.argument} » : sur= doit désigner une entrée Tableau "
                    "ou ParPage[...]."
                )
            if cible.nature == "tableau" and cible.par_page:
                raise ScriptInvalide(
                    f"« {parametre.argument} » : une exclusion ne porte pas sur un "
                    "ParPage[Tableau]."
                )
        if parametre.nature == "coupe":
            cible = noms_entrees.get(parametre.parametre.sur or "")
            if cible is None or cible.nature != "serie_dicom" or cible.par_page:
                raise ScriptInvalide(
                    f"« {parametre.argument} » : sur= doit désigner une entrée SerieDICOM."
                )

    return DescriptionScript(
        chemin=chemin,
        racine=racine,
        titre=str(getattr(module, "TITRE", chemin.stem)),
        version=str(getattr(module, "VERSION", "0")),
        auteur=str(getattr(module, "AUTEUR", "")),
        categorie=categorie_du_script(
            chemin, racine, getattr(module, "CATEGORIE", None)
        ),
        description=inspect.cleandoc(module.__doc__ or fonction.__doc__ or ""),
        entrees=tuple(entrees),
        precedents=tuple(precedents),
        parametres=tuple(parametres),
    )


def lire_script(
    chemin: str | Path, racine: str | Path | None = None
) -> DescriptionScript:
    """Charge un script à neuf et décrit ce qu'il déclare."""
    chemin = Path(chemin).resolve()
    racine_resolue = Path(racine).resolve() if racine else chemin.parent
    module = charger_module(chemin, racine_resolue)
    return decrire_module(module, chemin, racine_resolue)


# Dossiers jamais parcourus à la recherche de scripts.
_DOSSIERS_IGNORES = {"__pycache__", "node_modules"}


def lister_scripts(dossier: str | Path) -> list[Path]:
    """Les scripts d'un dossier et de ses sous-dossiers : les `.py` qui contiennent analyser().

    Les modules perso (sans `def analyser`) sont ignorés, ainsi que les dossiers cachés
    (`.git`…) et ceux qui commencent par `_`.
    """
    resultat = []
    racine = Path(dossier)
    for chemin in sorted(racine.rglob("*.py")):
        relatif = chemin.relative_to(racine).parts[:-1]
        if any(p.startswith((".", "_")) or p in _DOSSIERS_IGNORES for p in relatif):
            continue
        if relatif[:1] == (DOSSIER_ENVIRONNEMENTS,):
            continue  # modules des environnements complémentaires, pas des scripts
        try:
            texte = chemin.read_text(encoding="utf-8")
        except OSError:
            continue
        if "def analyser(" in texte:
            resultat.append(chemin)
    return resultat


def categorie_du_script(
    chemin: Path, racine: Path, declaree: object = None
) -> tuple[str, ...]:
    """Le rangement d'un script dans la liste, du plus général au plus précis.

    La constante `CATEGORIE` du script l'emporte, par exemple
    `CATEGORIE = "Médecine nucléaire/CQ TEP"`. Sans elle, ce sont les sous-dossiers où le
    fichier est rangé. Un script à la racine, sans `CATEGORIE`, n'a pas de catégorie.
    """
    if isinstance(declaree, str) and declaree.strip():
        return tuple(
            p.strip() for p in declaree.replace("\\", "/").split("/") if p.strip()
        )
    try:
        return chemin.resolve().relative_to(Path(racine).resolve()).parts[:-1]
    except ValueError:
        return ()


@dataclass(frozen=True)
class ScriptRepere:
    """Un script de la liste, repéré sans l'exécuter : chemin, titre et catégorie."""

    chemin: Path
    titre: str
    categorie: tuple[str, ...]

    @property
    def nom(self) -> str:
        return self.chemin.stem


def _constantes(texte: str) -> dict[str, str]:
    """Les constantes texte du script (TITRE, CATEGORIE…), lues sans l'exécuter."""
    try:
        arbre = ast.parse(texte)
    except SyntaxError:
        return {}
    constantes = {}
    for noeud in arbre.body:
        if (
            isinstance(noeud, ast.Assign)
            and len(noeud.targets) == 1
            and isinstance(noeud.targets[0], ast.Name)
            and isinstance(noeud.value, ast.Constant)
            and isinstance(noeud.value.value, str)
        ):
            constantes[noeud.targets[0].id] = noeud.value.value
    return constantes


def inventorier_scripts(dossier: str | Path) -> list[ScriptRepere]:
    """Les scripts du dossier avec leur titre et leur catégorie, triés pour l'affichage.

    Rien n'est exécuté : la liste reste rapide avec des centaines de scripts, et un script
    cassé y figure quand même (son erreur s'affiche quand on le choisit).
    """
    racine = Path(dossier)
    reperes = []
    for chemin in lister_scripts(racine):
        constantes = _constantes(chemin.read_text(encoding="utf-8"))
        reperes.append(
            ScriptRepere(
                chemin=chemin,
                titre=constantes.get("TITRE", chemin.stem),
                categorie=categorie_du_script(
                    chemin, racine, constantes.get("CATEGORIE")
                ),
            )
        )
    return sorted(
        reperes, key=lambda r: ([c.lower() for c in r.categorie], r.titre.lower())
    )
