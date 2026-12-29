"""Ce qu'un script de post-traitement importe : déclarations d'entrées, paramètres, résultats.

Un script est un fichier `.py` qui contient une fonction `analyser()`. Sa signature déclare :

- les **entrées lues dans le cahier**, annotées par `Cahier("nom_normalisé")` ;
- les **entrées tirées d'analyses déjà enregistrées**, annotées par `Precedents("script")` ;
- les **paramètres du post-traitement**, avec une valeur par défaut.

Elle renvoie un objet `Resultats`, qui dit ce qu'il faut afficher et écrire dans le rapport.
Ce module ne dépend ni de Qt ni de l'archive : un script s'exécute aussi sans interface.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

import numpy as np
import pandas as pd
from medphystools.lecture import MesureLue
from medphystools.unites import convertir, convertir_ecart

from medphysanalysis.environnements import ErreurEnvironnement, executer_dans

if TYPE_CHECKING:
    from matplotlib.figure import Figure
    from medphystools.volumes import Volume
    from pydicom.dataset import Dataset

__all__ = [
    "Cahier",
    "Coupe",
    "Courbe",
    "ErreurEnvironnement",
    "Exclusion",
    "Fichier",
    "Graphe",
    "Grandeur",
    "Image",
    "Mesure",
    "ParPage",
    "Parametre",
    "Precedents",
    "Repere",
    "Resultats",
    "ResultatsPrecedents",
    "RoiDicom",
    "Serie",
    "SerieDICOM",
    "Tableau",
    "ValeurDePage",
    "VueDicom",
    "executer_dans",
]

# --- Types des entrées --------------------------------------------------------------------

Mesure = MesureLue
"""Une valeur du cahier, avec son unité et son incertitude (`.valeur`, `.unite`, `.incertitude`)."""

Tableau = pd.DataFrame
"""Un tableau du cahier : chaque colonne numérique `X` est suivie de `u_X`, son incertitude-type.

Les unités sont dans `attrs["unites"]`.
"""

Fichier = Path
"""Un fichier brut ou une pièce jointe du cahier, vérifié par son empreinte."""


@dataclass(frozen=True)
class Cahier:
    """Marque une entrée lue dans le cahier, par le nom normalisé de la variable.

    - `unite` : unité attendue d'une mesure ; une unité compatible est convertie.
    - `colonnes` : colonnes attendues d'un tableau, avec leur unité (`""` : sans contrôle).
    - `modalite` : modalité attendue d'une série DICOM (`"CT"`, `"NM"`…).
    """

    nom: str
    unite: str | None = None
    colonnes: Mapping[str, str] | None = None
    modalite: str | None = None
    libelle: str = ""
    aide: str = ""


@dataclass(frozen=True)
class Precedents:
    """Marque une entrée qui relit les résultats déjà enregistrés d'un script, sans recalcul.

    `script` est le nom du fichier sans `.py`. `depuis` limite aux mesures de cette date ou
    plus récentes. `historique` ajoute les mesures antérieures au cahier, importées par
    MedPhysNotebook dans une page de données historiques : `serie()` les place avec les autres.
    """

    script: str
    depuis: date | None = None
    historique: bool = False
    libelle: str = ""
    aide: str = ""


@dataclass(frozen=True)
class Parametre:
    """Décrit un paramètre du post-traitement : libellé, bornes, unité, aide.

    `sur` désigne l'entrée concernée par une `Exclusion` (un tableau) ou une `Coupe` (une
    série DICOM).
    """

    libelle: str = ""
    aide: str = ""
    min: float | None = None
    max: float | None = None
    pas: float | None = None
    decimales: int | None = None
    unite: str = ""
    sur: str | None = None


@dataclass(frozen=True)
class InfoPage:
    """Ce qu'un script sait d'une page source : de quoi dater et citer une valeur."""

    id: str
    titre: str
    date_mesure: datetime


@dataclass(frozen=True)
class ValeurDePage[T]:
    """Une valeur lue dans une page, avec cette page."""

    page: InfoPage
    valeur: T


class ParPage[T]:
    """Une valeur par page choisie, de la plus ancienne à la plus récente.

    Sert au suivi de constance : `ParPage[Mesure]` donne la même mesure dans chaque page.
    """

    def __init__(self, elements: Sequence[ValeurDePage[T]] = ()) -> None:
        self.elements = sorted(elements, key=lambda e: e.page.date_mesure)

    def __iter__(self) -> Iterator[ValeurDePage[T]]:
        return iter(self.elements)

    def __len__(self) -> int:
        return len(self.elements)

    def __getitem__(self, rang: int) -> ValeurDePage[T]:
        return self.elements[rang]

    @property
    def valeurs(self) -> list[T]:
        return [e.valeur for e in self.elements]

    @property
    def dates(self) -> list[datetime]:
        return [e.page.date_mesure for e in self.elements]

    @property
    def pages(self) -> list[InfoPage]:
        return [e.page for e in self.elements]

    def garder(self, exclusion: Exclusion) -> ParPage[T]:
        """Les pages qui ne sont pas exclues (`Parametre(sur=...)` sur cette entrée)."""
        exclues = set(exclusion.lignes)
        return ParPage(
            [e for rang, e in enumerate(self.elements) if rang not in exclues]
        )

    def tableau(self) -> pd.DataFrame:
        """Une ligne par page, pour choisir celles à exclure : date, titre, valeur."""
        return pd.DataFrame(
            {
                "date": [
                    e.page.date_mesure.strftime("%d/%m/%Y") for e in self.elements
                ],
                "page": [e.page.titre or e.page.id for e in self.elements],
                "valeur": [str(e.valeur) for e in self.elements],
            }
        )


class SerieDICOM:
    """Une série DICOM du cahier. Rien n'est lu avant d'en avoir besoin."""

    def __init__(
        self,
        nom: str,
        modalite: str,
        chemin: Path,
        page: InfoPage,
        fichiers: int = 0,
    ) -> None:
        self.nom = nom
        self.modalite = modalite
        self.chemin = chemin
        self.page = page
        self.fichiers = fichiers
        self._volume: Volume | None = None

    def volume(self) -> Volume:
        """Le volume en valeurs physiques, de forme (t, z, y, x), lu une seule fois."""
        if self._volume is None:
            from medphystools.dicom import lire_serie  # noqa: PLC0415
            from medphystools.volumes import construire_volume  # noqa: PLC0415

            self._volume = construire_volume(lire_serie(self.chemin))
        return self._volume

    def jeux(self) -> list[Dataset]:
        """Tous les fichiers DICOM de la série, avec leurs pixels."""
        from medphystools.dicom import lire_jeux  # noqa: PLC0415

        return lire_jeux(self.chemin)

    def nombre_de_coupes(self, plan: str = "axial") -> int:
        from medphystools.volumes import nombre_de_coupes  # noqa: PLC0415

        return nombre_de_coupes(self.volume(), plan)

    def coupe(self, indice: int, plan: str = "axial", t: int = 0) -> np.ndarray:
        """Une coupe du volume, en valeurs physiques."""
        from medphystools.volumes import coupe  # noqa: PLC0415

        return coupe(self.volume(), plan, indice, t)

    def __repr__(self) -> str:
        return f"<SerieDICOM {self.nom} ({self.modalite}), page {self.page.id}>"


@dataclass(frozen=True)
class AnalyseRelue:
    """Les résultats d'une analyse déjà enregistrée dans une page."""

    page: InfoPage
    script: str
    version: str
    date_analyse: datetime
    grandeurs: Mapping[str, Grandeur]
    tableaux: Mapping[str, pd.DataFrame]
    dossier: Path


@dataclass(frozen=True)
class MesureAncienne:
    """Une mesure antérieure au cahier, lue dans une page de données historiques."""

    page: str
    grandeur: str
    date: datetime
    valeur: float
    u: float
    unite: str
    commentaire: str = ""


class ResultatsPrecedents:
    """Les analyses enregistrées d'un script, de la plus ancienne mesure à la plus récente.

    Pour une même page, seule la dernière analyse enregistrée est gardée. `historiques`
    contient les mesures antérieures au cahier (`Precedents(..., historique=True)`) : elles
    n'ont pas d'analyse, et n'apparaissent donc que dans `serie()`.
    """

    def __init__(
        self,
        analyses: Sequence[AnalyseRelue] = (),
        historiques: Sequence[MesureAncienne] = (),
    ) -> None:
        self.analyses = sorted(analyses, key=lambda a: a.page.date_mesure)
        self.historiques = sorted(historiques, key=lambda m: m.date)

    def __iter__(self) -> Iterator[AnalyseRelue]:
        return iter(self.analyses)

    def __len__(self) -> int:
        return len(self.analyses)

    def serie(self, grandeur: str) -> pd.DataFrame:
        """Une grandeur au fil des mesures : date, page, valeur, u, unité, origine, version.

        `origine` vaut « analyse » ou « historique » ; `version` est celle du script, vide
        pour une mesure historique. Tout est converti dans l'unité de l'analyse la plus
        récente : un script a pu en changer. Une unité incompatible lève une erreur.
        """
        lignes = [
            {
                "date": a.page.date_mesure,
                "page": a.page.id,
                "valeur": a.grandeurs[grandeur].valeur,
                "u": a.grandeurs[grandeur].u,
                "unite": a.grandeurs[grandeur].unite,
                "origine": "analyse",
                "version": a.version,
            }
            for a in self.analyses
            if grandeur in a.grandeurs
        ]
        analyses = len(lignes)
        lignes += [
            {
                "date": m.date,
                "page": m.page,
                "valeur": m.valeur,
                "u": m.u,
                "unite": m.unite,
                "origine": "historique",
                "version": "",
            }
            for m in self.historiques
            if m.grandeur == grandeur
        ]
        if lignes:
            unite = lignes[analyses - 1 if analyses else 0]["unite"]
            for ligne in lignes:
                if ligne["unite"] != unite:
                    ligne["valeur"] = convertir(ligne["valeur"], ligne["unite"], unite)
                    ligne["u"] = convertir_ecart(ligne["u"], ligne["unite"], unite)
                    ligne["unite"] = unite
            lignes.sort(key=lambda ligne: ligne["date"])
        return pd.DataFrame(
            lignes,
            columns=["date", "page", "valeur", "u", "unite", "origine", "version"],
        )


# --- Types des paramètres interactifs -----------------------------------------------------


@dataclass(frozen=True)
class Exclusion:
    """Les lignes d'un tableau écartées du calcul, chacune avec son motif.

    Le cahier n'est jamais modifié : l'exclusion est un paramètre de l'analyse, enregistré
    avec elle et imprimé dans le rapport. `masque` vaut True pour une ligne exclue.
    """

    motifs: Mapping[int, str] = field(default_factory=dict)
    taille: int = 0

    @property
    def lignes(self) -> list[int]:
        return sorted(self.motifs)

    @property
    def nombre(self) -> int:
        return len(self.motifs)

    @property
    def masque(self) -> np.ndarray:
        """Un booléen par ligne du tableau : True pour une ligne exclue."""
        masque = np.zeros(self.taille, dtype=bool)
        for ligne in self.motifs:
            if 0 <= ligne < self.taille:
                masque[ligne] = True
        return masque

    def garder(self, tableau: pd.DataFrame) -> pd.DataFrame:
        """Le tableau sans ses lignes exclues, avec ses unités."""
        gardees = tableau.drop(
            index=[tableau.index[i] for i in self.lignes if i < len(tableau)]
        )
        gardees.attrs = dict(tableau.attrs)
        return gardees


@dataclass(frozen=True)
class Coupe:
    """Une coupe choisie dans une série DICOM. `indice` None : la coupe du milieu."""

    indice: int | None = None
    plan: Literal["axial", "coronal", "sagittal"] = "axial"


# --- Résultats ----------------------------------------------------------------------------


@dataclass(frozen=True)
class Grandeur:
    """Une valeur résultat, avec son incertitude-type `u` (k = 1) et son unité."""

    valeur: float
    u: float = 0.0
    unite: str = "1"
    libelle: str = ""

    def elargie(self, k: float = 2.0) -> float:
        return k * self.u


@dataclass(frozen=True)
class Serie:
    """Des valeurs à tracer, avec leur incertitude-type (k = 1) facultative."""

    nom: str
    valeurs: Sequence[float]
    unite: str = "1"
    u: Sequence[float] | None = None


@dataclass(frozen=True)
class Courbe:
    """Une courbe continue superposée aux points (un ajustement), avec sa bande ± k·u."""

    nom: str
    x: Sequence[float]
    y: Sequence[float]
    u: Sequence[float] | None = None


@dataclass(frozen=True)
class Repere:
    """Un repère sur un graphe 2D : un point si `x` est donné, sinon une ligne horizontale.

    `couleur` : une couleur matplotlib (`"#e08e00"`, `"red"`) ; vide, celle du thème.
    """

    nom: str
    y: float
    x: float | None = None
    couleur: str = ""


@dataclass(frozen=True)
class Graphe:
    """Un graphe décrit par ses données, tracé comme ceux du cahier.

    En 2D : `y` donne une ou plusieurs séries, toutes dans la même unité. En 3D : `z` est
    obligatoire et seule la première série de `y` est tracée.

    Points exclus (en 2D) : le graphe montre **tous** les points, y compris ceux écartés de
    l'ajustement, et `exclus` dit lesquels le sont (l'`Exclusion` du script, ou des numéros
    de ligne). Ils restent visibles, marqués « exclu ». `exclusion` nomme le paramètre
    `Exclusion` du script : un clic sur un point l'exclut alors, avec un motif, ou le
    réintègre. `lignes` donne la ligne du tableau de chaque point, s'ils ne suivent pas le
    tableau ligne à ligne (un graphe qui ne montre qu'une partie des lignes).
    """

    x: Serie
    y: Serie | Sequence[Serie]
    z: Serie | None = None
    titre: str = ""
    courbes: Sequence[Courbe] = ()
    reperes: Sequence[Repere] = ()
    echelle_x: Literal["lineaire", "log"] = "lineaire"
    echelle_y: Literal["lineaire", "log"] = "lineaire"
    echelle_z: Literal["lineaire", "log"] = "lineaire"
    barres: bool = True
    relier: bool = True
    surface: bool = False
    exclus: Exclusion | Sequence[int] = ()
    exclusion: str = ""
    lignes: Sequence[int] | None = None

    @property
    def series(self) -> tuple[Serie, ...]:
        return (self.y,) if isinstance(self.y, Serie) else tuple(self.y)

    @property
    def lignes_exclues(self) -> tuple[int, ...]:
        """Les lignes du tableau exclues."""
        if isinstance(self.exclus, Exclusion):
            return tuple(self.exclus.lignes)
        return tuple(sorted(int(i) for i in self.exclus))

    def ligne(self, point: int) -> int:
        """La ligne du tableau du point numéro `point`."""
        return point if self.lignes is None else int(self.lignes[point])

    @property
    def points_exclus(self) -> np.ndarray:
        """Un booléen par point du graphe : True pour un point exclu."""
        exclues = set(self.lignes_exclues)
        return np.array(
            [self.ligne(i) in exclues for i in range(len(self.x.valeurs))], dtype=bool
        )


@dataclass(frozen=True)
class Image:
    """Une image 2D ou un volume 3D (z, y, x) en valeurs physiques, montré dans le visualiseur.

    `superposition`, de même forme, se pose en couleur sur l'image : une carte, un masque.
    """

    donnees: np.ndarray
    espacement: tuple[float, ...] = (1.0, 1.0, 1.0)
    unite: str = ""
    titre: str = ""
    superposition: np.ndarray | None = None
    nom_superposition: str = ""


@dataclass(frozen=True)
class RoiDicom:
    """Une ROI dessinée sur une coupe : rectangle ou ellipse, coins en pixels (colonne, ligne)."""

    nom: str
    coin1: tuple[float, float]
    coin2: tuple[float, float]
    forme: Literal["rectangle", "ellipse"] = "ellipse"
    indice: int | None = None
    plan: Literal["axial", "coronal", "sagittal"] = "axial"


@dataclass(frozen=True)
class VueDicom:
    """Une série du cahier à montrer dans le visualiseur, sur une coupe, avec des ROI."""

    serie: SerieDICOM
    coupe: int | None = None
    plan: Literal["axial", "coronal", "sagittal"] = "axial"
    rois: Sequence[RoiDicom] = ()
    titre: str = ""


@dataclass
class Resultats:
    """Ce que renvoie `analyser()`. Chaque clé est aussi la clé du rapport LaTeX.

    - `grandeurs` : `Grandeur`, `Mesure`, nombre incertain GTC, ou simple nombre.
    - `tableaux` : DataFrame ; la colonne `u_X` est l'incertitude-type de `X`, unités dans
      `attrs["unites"]`.
    - `graphes` : `Graphe`, tracé comme dans le cahier ; `figures` : figure matplotlib libre.
    - `images` : `Image` 2D ou 3D ; `dicom` : `VueDicom`.
    - `controles` : phrases que l'utilisateur coche avant d'enregistrer l'analyse.
    """

    grandeurs: Mapping[str, Any] = field(default_factory=dict)
    tableaux: Mapping[str, pd.DataFrame] = field(default_factory=dict)
    graphes: Mapping[str, Graphe] = field(default_factory=dict)
    figures: Mapping[str, Figure] = field(default_factory=dict)
    images: Mapping[str, Image] = field(default_factory=dict)
    dicom: Mapping[str, VueDicom] = field(default_factory=dict)
    controles: Sequence[str] = ()
    avertissements: Sequence[str] = ()
    textes: Mapping[str, str] = field(default_factory=dict)
