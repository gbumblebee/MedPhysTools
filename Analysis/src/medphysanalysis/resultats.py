"""Résultats d'une exécution : mise en forme commune, écriture sur disque et relecture.

Les résultats d'un script sont normalisés une fois pour toutes : grandeurs avec incertitude,
séries de graphe en nombres, figures en image. Ils s'écrivent dans un dossier
(`resultats.json`, `resultats.npz`, `figures/`) et s'y relisent sans relancer le calcul.
"""

from __future__ import annotations

import io
import json
import math
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np
import pandas as pd
from matplotlib.colors import is_color_like
from medphystools.lecture import MesureLue

from medphysanalysis.script import (
    Courbe,
    Grandeur,
    Graphe,
    Image,
    Repere,
    Resultats,
    RoiDicom,
    Serie,
    SerieDICOM,
    VueDicom,
)

if TYPE_CHECKING:
    from matplotlib.figure import Figure

FORMAT_RESULTATS = 1


@dataclass
class FigureResultat:
    """Une figure matplotlib : vivante juste après le calcul, en image une fois relue."""

    png: Path | None = None
    pdf: Path | None = None
    figure: Figure | None = None
    titre: str = ""


@dataclass(frozen=True)
class DicomResultat:
    """Une vue DICOM : la série est désignée par sa page et son nom, relue à l'affichage."""

    page: str
    nom: str
    coupe: int | None = None
    plan: str = "axial"
    rois: tuple[RoiDicom, ...] = ()
    titre: str = ""
    serie: SerieDICOM | None = field(default=None, compare=False)


@dataclass
class ResultatsNormalises:
    """Les résultats d'une exécution, sous une forme unique pour l'affichage et le rapport."""

    grandeurs: dict[str, Grandeur] = field(default_factory=dict)
    tableaux: dict[str, pd.DataFrame] = field(default_factory=dict)
    graphes: dict[str, Graphe] = field(default_factory=dict)
    figures: dict[str, FigureResultat] = field(default_factory=dict)
    images: dict[str, Image] = field(default_factory=dict)
    dicom: dict[str, DicomResultat] = field(default_factory=dict)
    controles: list[str] = field(default_factory=list)
    avertissements: list[str] = field(default_factory=list)
    textes: dict[str, str] = field(default_factory=dict)

    def cles(self) -> list[str]:
        """Toutes les clés, qui sont aussi celles du rapport."""
        return [
            *self.grandeurs,
            *self.tableaux,
            *self.graphes,
            *self.figures,
            *self.images,
            *self.dicom,
            *self.textes,
        ]


class ResultatsInvalides(ValueError):
    """Le script a renvoyé quelque chose qui ne se range pas dans les résultats."""


# --- Normalisation ------------------------------------------------------------------------


def _est_gtc(objet: object) -> bool:
    return hasattr(objet, "x") and hasattr(objet, "u") and hasattr(objet, "df")


def normaliser_grandeur(cle: str, valeur: Any) -> Grandeur:  # noqa: ANN401 - plusieurs formes acceptées
    """Ramène une valeur résultat à une `Grandeur` (valeur, u à k = 1, unité)."""
    unite = "1"
    if isinstance(valeur, tuple) and len(valeur) == 2 and isinstance(valeur[1], str):
        valeur, unite = valeur
    if isinstance(valeur, Grandeur):
        return valeur
    if isinstance(valeur, MesureLue):
        return Grandeur(valeur.valeur, valeur.elargie(1.0), valeur.unite)
    if _est_gtc(valeur):
        return Grandeur(float(valeur.x), float(valeur.u), unite)
    if isinstance(valeur, (int, float, np.integer, np.floating)) and not isinstance(
        valeur, bool
    ):
        return Grandeur(float(valeur), 0.0, unite)
    raise ResultatsInvalides(
        f"La grandeur « {cle} » n'est pas un nombre : {type(valeur).__name__}."
    )


def _nombres(valeurs: Sequence[float] | None) -> tuple[float, ...] | None:
    if valeurs is None:
        return None
    return tuple(float(v) for v in np.asarray(valeurs, dtype=float).ravel())


def _serie(serie: Serie) -> Serie:
    return Serie(
        serie.nom, _nombres(serie.valeurs) or (), serie.unite, _nombres(serie.u)
    )


def normaliser_graphe(graphe: Graphe) -> Graphe:
    """Un graphe dont toutes les séries sont des tuples de nombres, prêt à écrire en JSON."""
    return Graphe(
        x=_serie(graphe.x),
        y=tuple(_serie(s) for s in graphe.series),
        z=_serie(graphe.z) if graphe.z is not None else None,
        titre=graphe.titre,
        courbes=tuple(
            Courbe(c.nom, _nombres(c.x) or (), _nombres(c.y) or (), _nombres(c.u))
            for c in graphe.courbes
        ),
        reperes=tuple(
            Repere(r.nom, float(r.y), None if r.x is None else float(r.x), r.couleur)
            for r in graphe.reperes
        ),
        echelle_x=graphe.echelle_x,
        echelle_y=graphe.echelle_y,
        echelle_z=graphe.echelle_z,
        barres=graphe.barres,
        relier=graphe.relier,
        surface=graphe.surface,
        exclus=graphe.lignes_exclues,
        exclusion=graphe.exclusion,
        lignes=None if graphe.lignes is None else tuple(int(i) for i in graphe.lignes),
    )


def _verifier_graphe(cle: str, graphe: Graphe) -> None:
    longueur = len(graphe.x.valeurs)
    for serie in (*graphe.series, *([graphe.z] if graphe.z else [])):
        if len(serie.valeurs) != longueur:
            raise ResultatsInvalides(
                f"Graphe « {cle} » : « {serie.nom} » n'a pas autant de valeurs que x."
            )
    for repere in graphe.reperes:
        if repere.couleur and not is_color_like(repere.couleur):
            raise ResultatsInvalides(
                f"Graphe « {cle} » : couleur « {repere.couleur} » inconnue."
            )
    if graphe.z is None and graphe.surface:
        raise ResultatsInvalides(f"Graphe « {cle} » : une surface demande z.")
    if graphe.lignes is not None and len(graphe.lignes) != longueur:
        raise ResultatsInvalides(
            f"Graphe « {cle} » : `lignes` doit donner une ligne par point de x."
        )


def normaliser_image(cle: str, image: Image) -> Image:
    donnees = np.asarray(image.donnees, dtype=float)
    if donnees.ndim not in (2, 3):
        raise ResultatsInvalides(f"L'image « {cle} » doit être 2D ou 3D.")
    superposition = None
    if image.superposition is not None:
        superposition = np.asarray(image.superposition, dtype=float)
        if superposition.shape != donnees.shape:
            raise ResultatsInvalides(
                f"L'image « {cle} » et sa superposition n'ont pas la même forme."
            )
    espacement = tuple(float(e) for e in image.espacement)
    if len(espacement) < donnees.ndim:
        espacement = (*espacement, *([1.0] * (donnees.ndim - len(espacement))))
    return Image(
        donnees,
        espacement,
        image.unite,
        image.titre,
        superposition,
        image.nom_superposition,
    )


def normaliser(resultats: Resultats) -> ResultatsNormalises:
    """Vérifie et met en forme ce qu'a renvoyé `analyser()`."""
    if not isinstance(resultats, Resultats):
        raise ResultatsInvalides(
            f"analyser() doit renvoyer Resultats(...), pas {type(resultats).__name__}."
        )
    normalises = ResultatsNormalises(
        grandeurs={
            c: normaliser_grandeur(c, v) for c, v in resultats.grandeurs.items()
        },
        controles=[str(c) for c in resultats.controles],
        avertissements=[str(a) for a in resultats.avertissements],
        textes={c: str(t) for c, t in resultats.textes.items()},
    )
    for cle, tableau in resultats.tableaux.items():
        if not isinstance(tableau, pd.DataFrame):
            raise ResultatsInvalides(f"Le tableau « {cle} » doit être un DataFrame.")
        copie = tableau.reset_index(drop=True)
        copie.attrs = {"unites": dict(tableau.attrs.get("unites", {}))}
        normalises.tableaux[cle] = copie
    for cle, graphe in resultats.graphes.items():
        if not isinstance(graphe, Graphe):
            raise ResultatsInvalides(f"« {cle} » doit être un Graphe.")
        graphe = normaliser_graphe(graphe)
        _verifier_graphe(cle, graphe)
        normalises.graphes[cle] = graphe
    for cle, figure in resultats.figures.items():
        if not hasattr(figure, "savefig"):
            raise ResultatsInvalides(
                f"La figure « {cle} » doit être une figure matplotlib."
            )
        normalises.figures[cle] = FigureResultat(figure=figure)
    for cle, image in resultats.images.items():
        if not isinstance(image, Image):
            raise ResultatsInvalides(f"« {cle} » doit être une Image.")
        normalises.images[cle] = normaliser_image(cle, image)
    for cle, vue in resultats.dicom.items():
        if not isinstance(vue, VueDicom):
            raise ResultatsInvalides(f"« {cle} » doit être une VueDicom.")
        normalises.dicom[cle] = DicomResultat(
            vue.serie.page.id,
            vue.serie.nom,
            vue.coupe,
            vue.plan,
            tuple(vue.rois),
            vue.titre,
            vue.serie,
        )
    cles = normalises.cles()
    doublons = sorted({c for c in cles if cles.count(c) > 1})
    if doublons:
        raise ResultatsInvalides(
            f"Une clé ne sert qu'une fois dans les résultats : {', '.join(doublons)}."
        )
    return normalises


# --- Écriture et relecture ----------------------------------------------------------------


def _json_nombre(valeur: float) -> float | None:
    return None if valeur is None or math.isnan(valeur) else valeur


def _graphe_vers_json(graphe: Graphe) -> dict:
    donnees = asdict(graphe)

    def nettoyer(objet: Any) -> Any:  # noqa: ANN401
        if isinstance(objet, dict):
            return {c: nettoyer(v) for c, v in objet.items()}
        if isinstance(objet, (list, tuple)):
            return [nettoyer(v) for v in objet]
        if isinstance(objet, float):
            return _json_nombre(objet)
        return objet

    return nettoyer(donnees)


def _flottants(valeurs: Sequence[Any] | None) -> tuple[float, ...] | None:
    if valeurs is None:
        return None
    return tuple(float("nan") if v is None else float(v) for v in valeurs)


def _serie_json(donnees: Mapping) -> Serie:
    return Serie(
        donnees["nom"],
        _flottants(donnees["valeurs"]) or (),
        donnees.get("unite", "1"),
        _flottants(donnees.get("u")),
    )


def _graphe_depuis_json(donnees: Mapping) -> Graphe:
    return Graphe(
        x=_serie_json(donnees["x"]),
        y=tuple(_serie_json(s) for s in donnees["y"]),
        z=_serie_json(donnees["z"]) if donnees.get("z") else None,
        titre=donnees.get("titre", ""),
        courbes=tuple(
            Courbe(
                c["nom"],
                _flottants(c["x"]) or (),
                _flottants(c["y"]) or (),
                _flottants(c.get("u")),
            )
            for c in donnees.get("courbes", [])
        ),
        reperes=tuple(
            Repere(r["nom"], float(r["y"]), r.get("x"), r.get("couleur", ""))
            for r in donnees.get("reperes", [])
        ),
        echelle_x=donnees.get("echelle_x", "lineaire"),
        echelle_y=donnees.get("echelle_y", "lineaire"),
        echelle_z=donnees.get("echelle_z", "lineaire"),
        barres=donnees.get("barres", True),
        relier=donnees.get("relier", True),
        surface=donnees.get("surface", False),
        exclus=tuple(donnees.get("exclus", ())),
        exclusion=donnees.get("exclusion", ""),
        lignes=None if donnees.get("lignes") is None else tuple(donnees["lignes"]),
    )


def ecrire_resultats(resultats: ResultatsNormalises, dossier: Path) -> None:
    """Écrit les résultats dans un dossier : `resultats.json`, `resultats.npz`, `figures/`."""
    dossier.mkdir(parents=True, exist_ok=True)
    tableaux_npz: dict[str, np.ndarray] = {}
    description: dict[str, Any] = {
        "format": FORMAT_RESULTATS,
        "grandeurs": {
            c: {
                "valeur": _json_nombre(g.valeur),
                "u": _json_nombre(g.u),
                "unite": g.unite,
                "libelle": g.libelle,
            }
            for c, g in resultats.grandeurs.items()
        },
        "tableaux": {
            c: {
                "donnees": json.loads(t.to_json(orient="split", date_format="iso")),
                "unites": t.attrs.get("unites", {}),
            }
            for c, t in resultats.tableaux.items()
        },
        "graphes": {c: _graphe_vers_json(g) for c, g in resultats.graphes.items()},
        "figures": {},
        "images": {},
        "dicom": {
            c: {
                "page": d.page,
                "nom": d.nom,
                "coupe": d.coupe,
                "plan": d.plan,
                "titre": d.titre,
                "rois": [asdict(r) for r in d.rois],
            }
            for c, d in resultats.dicom.items()
        },
        "controles": resultats.controles,
        "avertissements": resultats.avertissements,
        "textes": resultats.textes,
    }
    for cle, image in resultats.images.items():
        tableaux_npz[f"image__{cle}"] = image.donnees
        if image.superposition is not None:
            tableaux_npz[f"superposition__{cle}"] = image.superposition
        description["images"][cle] = {
            "espacement": list(image.espacement),
            "unite": image.unite,
            "titre": image.titre,
            "nom_superposition": image.nom_superposition,
        }
    dossier_figures = dossier / "figures"
    for cle, figure in resultats.figures.items():
        dossier_figures.mkdir(exist_ok=True)
        png, pdf = dossier_figures / f"{cle}.png", dossier_figures / f"{cle}.pdf"
        if figure.figure is not None:
            figure.figure.savefig(png, dpi=150)
            figure.figure.savefig(pdf)
        else:
            for source, cible in ((figure.png, png), (figure.pdf, pdf)):
                if source is not None and source.resolve() != cible.resolve():
                    cible.write_bytes(source.read_bytes())
        figure.png, figure.pdf = png, pdf
        description["figures"][cle] = {
            "png": f"figures/{cle}.png",
            "pdf": f"figures/{cle}.pdf",
            "titre": figure.titre,
        }
    (dossier / "resultats.json").write_text(
        json.dumps(description, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    if tableaux_npz:
        np.savez_compressed(dossier / "resultats.npz", **tableaux_npz)


def _grandeurs_depuis_json(description: dict[str, Any]) -> dict[str, Grandeur]:
    return {
        c: Grandeur(
            float("nan") if g["valeur"] is None else g["valeur"],
            float("nan") if g["u"] is None else g["u"],
            g["unite"],
            g.get("libelle", ""),
        )
        for c, g in description["grandeurs"].items()
    }


def lire_grandeurs(dossier: Path) -> dict[str, Grandeur]:
    """Relit les seules grandeurs d'une analyse, sans ses images ni ses tableaux."""
    return _grandeurs_depuis_json(
        json.loads((dossier / "resultats.json").read_text(encoding="utf-8"))
    )


def lire_resultats(dossier: Path) -> ResultatsNormalises:
    """Relit des résultats écrits par `ecrire_resultats`. Les séries DICOM ne sont pas lues."""
    description = json.loads((dossier / "resultats.json").read_text(encoding="utf-8"))
    tableaux_npz: dict[str, np.ndarray] = {}
    if (dossier / "resultats.npz").is_file():
        with np.load(dossier / "resultats.npz") as contenu:
            tableaux_npz = {cle: contenu[cle] for cle in contenu.files}
    resultats = ResultatsNormalises(
        grandeurs=_grandeurs_depuis_json(description),
        controles=list(description.get("controles", [])),
        avertissements=list(description.get("avertissements", [])),
        textes=dict(description.get("textes", {})),
    )
    for cle, tableau in description["tableaux"].items():
        donnees = pd.read_json(
            io.StringIO(json.dumps(tableau["donnees"])), orient="split"
        )
        donnees.attrs = {"unites": tableau.get("unites", {})}
        resultats.tableaux[cle] = donnees
    for cle, graphe in description["graphes"].items():
        resultats.graphes[cle] = _graphe_depuis_json(graphe)
    for cle, figure in description["figures"].items():
        resultats.figures[cle] = FigureResultat(
            png=dossier / figure["png"],
            pdf=dossier / figure["pdf"],
            titre=figure.get("titre", ""),
        )
    for cle, image in description["images"].items():
        resultats.images[cle] = Image(
            tableaux_npz[f"image__{cle}"],
            tuple(image["espacement"]),
            image.get("unite", ""),
            image.get("titre", ""),
            tableaux_npz.get(f"superposition__{cle}"),
            image.get("nom_superposition", ""),
        )
    for cle, vue in description["dicom"].items():
        resultats.dicom[cle] = DicomResultat(
            vue["page"],
            vue["nom"],
            vue.get("coupe"),
            vue.get("plan", "axial"),
            tuple(
                RoiDicom(
                    r["nom"],
                    tuple(r["coin1"]),
                    tuple(r["coin2"]),
                    r.get("forme", "ellipse"),
                    r.get("indice"),
                    r.get("plan", "axial"),
                )
                for r in vue.get("rois", [])
            ),
            vue.get("titre", ""),
        )
    return resultats
