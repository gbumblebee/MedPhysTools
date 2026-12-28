"""Pont vers un environnement complémentaire : encodage des valeurs et lanceur.

Ce fichier est exécuté tel quel par le Python d'un environnement complémentaire
(`python _pont.py <dossier d'échange>`), où ni medphysanalysis ni medphystools ne sont
installés : il n'importe que la bibliothèque standard, et numpy ou pandas seulement s'ils
sont présents. MedPhysAnalysis l'importe aussi, pour encoder et décoder de son côté.

Échange, dans le dossier donné :
    entree.json     {"module", "fonction", "arguments"} ; tableaux.npz pour les tableaux
    sortie.json     {"resultat", "python", "versions"} ou {"erreur": trace}
                    ; resultat.npz pour les tableaux
"""

from __future__ import annotations

import datetime as _dt
import importlib
import json
import os
import platform
import sys
import traceback
from pathlib import Path, PurePath
from typing import Any

ENTREE = "entree.json"
SORTIE = "sortie.json"
TABLEAUX_ENTREE = "tableaux.npz"
TABLEAUX_SORTIE = "resultat.npz"


class ValeurNonTransmissible(TypeError):
    """Une valeur ne peut pas passer d'un processus à l'autre."""


def _module_de(valeur: object) -> str:
    return type(valeur).__module__.split(".")[0]


def encoder(valeur: Any, tableaux: dict[str, Any], chemin: str = "valeur") -> Any:  # noqa: ANN401
    """Rend une valeur écrivable en JSON ; les tableaux numpy vont dans `tableaux`."""
    if valeur is None or isinstance(valeur, (bool, int, float, str)):
        return valeur
    if isinstance(valeur, PurePath):
        return {"__chemin__": str(valeur)}
    if isinstance(valeur, _dt.datetime):
        return {"__datetime__": valeur.isoformat()}
    if isinstance(valeur, _dt.date):
        return {"__date__": valeur.isoformat()}
    if isinstance(valeur, dict):
        encode = {}
        for cle, contenu in valeur.items():
            if not isinstance(cle, str):
                raise ValeurNonTransmissible(
                    f"{chemin} : les clés d'un dictionnaire doivent être des textes "
                    f"({cle!r} n'en est pas un)."
                )
            encode[cle] = encoder(contenu, tableaux, f"{chemin}[{cle!r}]")
        if any(cle.startswith("__") and cle.endswith("__") for cle in encode):
            return {"__dict__": encode}
        return encode
    if isinstance(valeur, (list, tuple)):
        return [encoder(v, tableaux, f"{chemin}[{i}]") for i, v in enumerate(valeur)]
    module = _module_de(valeur)
    if module == "numpy":
        numpy = sys.modules["numpy"]
        if isinstance(valeur, numpy.ndarray):
            if valeur.dtype == object:
                raise ValeurNonTransmissible(
                    f"{chemin} : tableau numpy d'objets, convertir en nombres ou en liste."
                )
            cle = f"t{len(tableaux)}"
            tableaux[cle] = valeur
            return {"__tableau__": cle}
        if isinstance(valeur, numpy.generic):
            return encoder(valeur.item(), tableaux, chemin)
    if module == "pandas":
        pandas = sys.modules["pandas"]
        if isinstance(valeur, pandas.DataFrame):
            return {
                "__dataframe__": {
                    "colonnes": [str(c) for c in valeur.columns],
                    "valeurs": [
                        _colonne(valeur[c], tableaux, f"{chemin}[{c!r}]")
                        for c in valeur.columns
                    ],
                    "index": _colonne(valeur.index, tableaux, f"{chemin}.index"),
                    "attrs": encoder(dict(valeur.attrs), tableaux, f"{chemin}.attrs"),
                }
            }
        if isinstance(valeur, (pandas.Series, pandas.Index)):
            return _colonne(valeur, tableaux, chemin)
    # Une série DICOM du cahier passe par le chemin de son zip (magasin objets/).
    if type(valeur).__name__ == "SerieDICOM" and isinstance(
        getattr(valeur, "chemin", None), PurePath
    ):
        return {"__chemin__": str(valeur.chemin)}
    raise ValeurNonTransmissible(
        f"{chemin} : le type {type(valeur).__qualname__} ne passe pas d'un environnement "
        "à l'autre. Types possibles : nombres, textes, listes, dictionnaires, chemins, "
        "dates, tableaux numpy, DataFrame."
    )


def _colonne(colonne: Any, tableaux: dict[str, Any], chemin: str) -> Any:  # noqa: ANN401
    """Une colonne pandas : tableau numpy si elle est numérique ou datée, liste sinon (textes)."""
    donnees = colonne.to_numpy()
    if donnees.dtype.kind in "biufcmM":
        return encoder(donnees, tableaux, chemin)
    return encoder(colonne.tolist(), tableaux, chemin)


def decoder(valeur: Any, tableaux: Any) -> Any:  # noqa: ANN401
    """L'inverse d'`encoder` : `tableaux` est le contenu du fichier npz, ou None."""
    if isinstance(valeur, list):
        return [decoder(v, tableaux) for v in valeur]
    if not isinstance(valeur, dict):
        return valeur
    if len(valeur) == 1:
        ((cle, contenu),) = valeur.items()
        if cle == "__chemin__":
            return Path(contenu)
        if cle == "__datetime__":
            return _dt.datetime.fromisoformat(contenu)
        if cle == "__date__":
            return _dt.date.fromisoformat(contenu)
        if cle == "__tableau__":
            return tableaux[contenu]
        if cle == "__dict__":
            return {k: decoder(v, tableaux) for k, v in contenu.items()}
        if cle == "__dataframe__":
            import pandas  # noqa: PLC0415 - seulement si un DataFrame est transmis

            colonnes = {
                nom: decoder(v, tableaux)
                for nom, v in zip(contenu["colonnes"], contenu["valeurs"])
            }
            cadre = pandas.DataFrame(
                colonnes, index=decoder(contenu["index"], tableaux)
            )
            cadre.attrs = decoder(contenu["attrs"], tableaux)
            return cadre
    return {k: decoder(v, tableaux) for k, v in valeur.items()}


def ecrire(dossier: Path, nom_json: str, nom_npz: str, contenu: dict[str, Any]) -> None:
    """Écrit `contenu` (déjà encodé) et ses tableaux dans le dossier d'échange."""
    tableaux = contenu.pop("_tableaux", {})
    if tableaux:
        import numpy  # noqa: PLC0415 - des tableaux numpy existent, numpy est là

        numpy.savez(dossier / nom_npz, **tableaux)
    (dossier / nom_json).write_text(
        json.dumps(contenu, ensure_ascii=False), encoding="utf-8"
    )


def lire(dossier: Path, nom_json: str, nom_npz: str) -> tuple[dict[str, Any], Any]:
    """Relit un fichier d'échange et ses tableaux (None s'il n'y en a pas)."""
    contenu = json.loads((dossier / nom_json).read_text(encoding="utf-8"))
    tableaux = None
    if (dossier / nom_npz).is_file():
        import numpy  # noqa: PLC0415

        with numpy.load(dossier / nom_npz, allow_pickle=False) as npz:
            tableaux = {cle: npz[cle] for cle in npz.files}
    return contenu, tableaux


def versions_installees() -> dict[str, str]:
    """Les bibliothèques de l'environnement et leurs versions."""
    import importlib.metadata  # noqa: PLC0415

    versions = {}
    for distribution in importlib.metadata.distributions():
        nom = distribution.metadata["Name"]
        if nom:
            versions[nom] = distribution.version
    return dict(sorted(versions.items(), key=lambda e: e[0].lower()))


def lancer(dossier: Path, environnement: Path) -> None:
    """Appelle la fonction demandée et écrit son résultat, ou l'erreur, dans `dossier`."""
    try:
        demande, tableaux = lire(dossier, ENTREE, TABLEAUX_ENTREE)
        sys.path.insert(0, str(environnement))
        module = importlib.import_module(demande["module"])
        fonction = getattr(module, demande["fonction"])
        arguments = decoder(demande["arguments"], tableaux)
        resultat = fonction(**arguments)
        sortie_tableaux: dict[str, Any] = {}
        sortie = {
            "resultat": encoder(resultat, sortie_tableaux, "résultat"),
            "python": platform.python_version(),
            "versions": versions_installees(),
            "_tableaux": sortie_tableaux,
        }
    except BaseException:  # noqa: BLE001 - toute erreur est rendue à MedPhysAnalysis
        sortie = {"erreur": traceback.format_exc()}
    ecrire(dossier, SORTIE, TABLEAUX_SORTIE, sortie)


if __name__ == "__main__":
    # Le module ne doit pas masquer les modules de l'environnement : on retire son dossier.
    ici = str(Path(__file__).resolve().parent)
    sys.path = [p for p in sys.path if os.path.abspath(p or ".") != ici]
    lancer(Path(sys.argv[1]), Path(sys.argv[2]))
