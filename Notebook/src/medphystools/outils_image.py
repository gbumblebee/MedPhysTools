"""Outils de lecture rapide sur un volume : profils, ROI, superposition et capture SVG.

Ce module ne dépend pas de Qt : le visualiseur du cahier de labo et celui de l'API Python
(`medphystools.visualiser`) l'utilisent tous les deux, et un script peut l'appeler seul.

Toutes les positions sont données en mm, dans le repère patient DICOM (LPS), comme les
coordonnées affichées par le visualiseur : une ROI ou un profil se refait donc à
l'identique depuis un script, quelle que soit la taille de l'écran. Une ROI 2D appartient à
une coupe (`plan`, `indice`) ; une ROI 3D (sphère, seuil 3D) au volume entier.

Ce sont des outils de visualisation rapide : un pixel compte dans une ROI si son centre y
est, sans correction d'effet de volume partiel. Les analyses poussées relèvent d'un module
ou d'un autre logiciel.
"""

import base64
import io
import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from html import escape
from pathlib import Path
from typing import Any, Literal

import numpy as np
import pandas as pd
from matplotlib import colormaps
from matplotlib.path import Path as Trace
from scipy.ndimage import label, map_coordinates

from medphystools.page import (
    AnnotationEnregistree,
    MesuresDicom,
    ProfilEnregistre,
    RoiEnregistree,
)
from medphystools.volumes import (
    Structure,
    Volume,
    coupe,
    nombre_de_coupes,
    pixel_du_voxel,
    reechantillonner_sur_coupe,
    repere_du_plan,
    segments_sur_coupe,
    taille_pixel,
    voxel_du_pixel,
)

FormeROI = Literal["rectangle", "ellipse", "polygone", "sphere", "seuil"]
FormeAnnotation = Literal["fleche", "ligne", "texte", "rectangle", "ellipse"]

# --- Palettes -----------------------------------------------------------------------------

# Une seule teinte chaude qui s'éclaircit avec la dose : plus de dose, plus clair.
_POINTS_DOSE = np.array(
    [
        (0.00, 40, 11, 84),
        (0.25, 120, 28, 109),
        (0.50, 187, 55, 84),
        (0.75, 249, 142, 9),
        (1.00, 252, 255, 164),
    ]
)


def _palette_dose() -> np.ndarray:
    niveaux = np.linspace(0.0, 1.0, 256)
    return np.stack(
        [np.interp(niveaux, _POINTS_DOSE[:, 0], _POINTS_DOSE[:, k]) for k in (1, 2, 3)],
        axis=1,
    ).astype(np.uint8)


def _palette_matplotlib(nom: str) -> np.ndarray:
    return (colormaps[nom](np.linspace(0.0, 1.0, 256))[:, :3] * 255 + 0.5).astype(
        np.uint8
    )


PALETTES: dict[str, np.ndarray] = {
    "dose": _palette_dose(),
    "chaud": _palette_matplotlib("hot"),
    "arc_en_ciel": _palette_matplotlib("jet"),
    "viridis": _palette_matplotlib("viridis"),
    "gris": np.repeat(np.arange(256, dtype=np.uint8)[:, None], 3, axis=1),
}
LIBELLES_PALETTES = {
    "dose": "Dose (sombre → clair)",
    "chaud": "Chaud (TEP, TEMP)",
    "arc_en_ciel": "Arc-en-ciel",
    "viridis": "Viridis",
    "gris": "Gris",
}
_PALETTE_PAR_MODALITE = {"RTDOSE": "dose", "PT": "chaud", "NM": "chaud"}


def palette_conseillee(volume: Volume) -> str:
    """La palette habituelle pour superposer ce volume : dose, ou chaud pour TEP et TEMP."""
    return _PALETTE_PAR_MODALITE.get(volume.modalite, "arc_en_ciel")


# --- Superposition ------------------------------------------------------------------------

AVERTISSEMENT_FORCE = (
    "Superposition forcée par les coordonnées DICOM, sans recalage : les deux séries n'ont "
    "pas le même repère, leur alignement n'est pas garanti."
)


def meme_repere(image: Volume, autre: Volume) -> bool:
    """Deux séries se superposent sans recalage si elles partagent leur Frame of Reference."""
    return image.cadre_reference is not None and (
        image.cadre_reference == autre.cadre_reference
    )


@dataclass
class Superposition:
    """Un second volume affiché en couleur sur l'image : dose, TEP, TEMP…

    En dessous de `bas`, rien ne se superpose ; au-dessus de `haut`, la couleur sature.
    `forcee` indique que les repères diffèrent : l'alignement n'est alors pas garanti.
    """

    volume: Volume
    palette: str = "dose"
    bas: float = 0.0
    haut: float = 1.0
    opacite: float = 0.4
    forcee: bool = False
    nom: str = ""

    @classmethod
    def automatique(
        cls, image: Volume, volume: Volume, forcer: bool = False, nom: str = ""
    ) -> "Superposition":
        """Prépare une superposition avec ses réglages habituels : seuil à 10 % du maximum.

        Lève `ValueError` si les repères diffèrent et que `forcer` n'est pas demandé.
        """
        identique = meme_repere(image, volume)
        if not identique and not forcer:
            raise ValueError(
                "Les deux séries n'ont pas le même repère (Frame of Reference UID) : "
                "elles ne se superposent pas sans recalage. Utiliser forcer=True pour les "
                "superposer quand même par leurs coordonnées DICOM."
            )
        maximum = float(np.nanmax(volume.donnees))
        return cls(
            volume,
            palette_conseillee(volume),
            bas=0.1 * maximum,
            haut=maximum if maximum > 0 else 1.0,
            forcee=not identique,
            nom=nom or volume.modalite,
        )

    def sur_coupe(
        self, image: Volume, plan: str, indice: int, t: int = 0
    ) -> np.ndarray:
        """Les valeurs de ce volume sur la grille d'une coupe de l'image ; `nan` au-dehors."""
        return reechantillonner_sur_coupe(self.volume, image, plan, indice, t)


def niveaux_gris(
    valeurs: np.ndarray, bas: float, haut: float, inverser: bool = False
) -> np.ndarray:
    """Convertit des valeurs physiques en octets, selon la fenêtre : `bas` noir, `haut` blanc."""
    niveaux = np.clip((valeurs - bas) / max(haut - bas, 1e-12), 0.0, 1.0)
    niveaux = np.nan_to_num(niveaux, nan=0.0)
    if inverser:
        niveaux = 1.0 - niveaux
    return (niveaux * 255.0 + 0.5).astype(np.uint8)


def couleurs_superposees(
    valeurs: np.ndarray, palette: str, bas: float, haut: float, opacite: float
) -> np.ndarray:
    """Colore des valeurs en RGBA : sous `bas` et hors de la grille, tout est transparent."""
    lignes, colonnes = valeurs.shape
    niveaux = np.nan_to_num((valeurs - bas) / max(haut - bas, 1e-12), nan=-1.0)
    rangs = (np.clip(niveaux, 0.0, 1.0) * 255.0).astype(np.uint8)
    couleurs = np.empty((lignes, colonnes, 4), dtype=np.uint8)
    couleurs[..., :3] = PALETTES[palette][rangs]
    couleurs[..., 3] = np.where(niveaux >= 0.0, round(opacite * 255), 0)
    return couleurs


def composer(gris: np.ndarray, couleurs: np.ndarray | None = None) -> np.ndarray:
    """Pose une superposition RGBA sur une image en niveaux de gris : une image RGB."""
    resultat = np.repeat(gris[..., None], 3, axis=2).astype(np.float32)
    if couleurs is not None:
        alpha = couleurs[..., 3:4].astype(np.float32) / 255.0
        resultat = resultat * (1.0 - alpha) + couleurs[..., :3] * alpha
    return (resultat + 0.5).astype(np.uint8)


# --- Positions ----------------------------------------------------------------------------


def point_du_pixel(
    volume: Volume, plan: str, indice: int, ligne: float, colonne: float
) -> np.ndarray:
    """La position en mm du centre d'un pixel de coupe (ligne, colonne)."""
    z, y, x = voxel_du_pixel(volume, plan, indice, ligne, colonne)
    return volume.vers_patient(x, y, z)


def voxel_du_point(volume: Volume, point_mm: Sequence[float]) -> np.ndarray:
    """L'indice (z, y, x), non arrondi, d'une position en mm."""
    x, y, z, _ = np.linalg.inv(volume.affine) @ np.array([*point_mm, 1.0])
    return np.array([z, y, x])


def pixel_du_point(
    volume: Volume, plan: str, point_mm: Sequence[float]
) -> tuple[float, float, float]:
    """Une position en mm vue sur une coupe : indice de la coupe, ligne et colonne."""
    return pixel_du_voxel(volume, plan, voxel_du_point(volume, point_mm))


def _pixels_de_points(volume: Volume, plan: str, points_mm: np.ndarray) -> np.ndarray:
    return np.array([pixel_du_point(volume, plan, p)[1:] for p in points_mm])


# --- Profils ------------------------------------------------------------------------------


@dataclass
class Profil:
    """Les valeurs lues le long d'un segment, de `depart_mm` à `arrivee_mm`."""

    nom: str
    distance_mm: np.ndarray
    points_mm: np.ndarray
    valeurs: np.ndarray
    unite: str
    depart_mm: np.ndarray
    arrivee_mm: np.ndarray
    source: str = ""

    @property
    def longueur_mm(self) -> float:
        return float(np.linalg.norm(self.arrivee_mm - self.depart_mm))

    def vers_dataframe(self) -> pd.DataFrame:
        """Le profil en tableau : distance, position et valeur, avec les unités dans attrs."""
        tableau = pd.DataFrame(
            {
                "distance": self.distance_mm,
                "x": self.points_mm[:, 0],
                "y": self.points_mm[:, 1],
                "z": self.points_mm[:, 2],
                "valeur": self.valeurs,
            }
        )
        tableau.attrs["unites"] = {
            "distance": "mm",
            "x": "mm",
            "y": "mm",
            "z": "mm",
            "valeur": self.unite,
        }
        tableau.attrs["nom"] = self.nom
        return tableau

    def vers_dict(self) -> dict[str, Any]:
        """Ce qui refait ce profil sur une image : son nom et son segment, en mm."""
        return {
            "nom": self.nom,
            "depart_mm": np.asarray(self.depart_mm).round(4).tolist(),
            "arrivee_mm": np.asarray(self.arrivee_mm).round(4).tolist(),
        }

    def __repr__(self) -> str:
        return (
            f"<Profil {self.nom} : {len(self.valeurs)} points sur "
            f"{self.longueur_mm:.1f} mm, {self.source or 'image'}>"
        )


def profil(
    volume: Volume,
    depart_mm: Sequence[float],
    arrivee_mm: Sequence[float],
    t: int = 0,
    pas_mm: float | None = None,
    nom: str = "profil",
    interpolation: Literal["lineaire", "plus_proche"] = "lineaire",
) -> Profil:
    """Lit un volume le long d'un segment, entre deux positions en mm.

    Les points sont espacés d'un pas exact depuis le départ : la moitié du plus petit
    espacement entre voxels par défaut. Le dernier point est donc à moins d'un pas de
    l'arrivée, et deux profils de même pas partagent les mêmes distances. Hors du volume, la
    valeur est `nan`. `interpolation="plus_proche"` lit la valeur brute du voxel le plus
    proche, sans la mélanger à ses voisins.
    """
    depart = np.asarray(depart_mm, dtype=float)
    arrivee = np.asarray(arrivee_mm, dtype=float)
    longueur = float(np.linalg.norm(arrivee - depart))
    if longueur == 0.0:
        raise ValueError("Un profil va d'un point à un autre : ils sont confondus.")
    pas = pas_mm or min(volume.espacement) / 2.0
    nombre = max(2, int(math.floor(longueur / pas + 1e-9)) + 1)
    distances = np.arange(nombre) * min(pas, longueur)
    points = depart + (distances / longueur)[:, None] * (arrivee - depart)
    inverse = np.linalg.inv(volume.affine)
    voxels = (inverse @ np.c_[points, np.ones(nombre)].T)[:3]
    valeurs = map_coordinates(
        volume.donnees[min(t, volume.phases - 1)].astype(np.float64),
        (voxels[2], voxels[1], voxels[0]),
        order=1 if interpolation == "lineaire" else 0,
        cval=np.nan,
        prefilter=False,
    )
    return Profil(
        nom,
        distances,
        points,
        valeurs,
        volume.unite,
        depart,
        arrivee,
        volume.modalite,
    )


def profils_sur_distance_commune(profils: Sequence[Profil]) -> pd.DataFrame:
    """Rassemble des profils de même pas : une colonne `distance`, puis une par profil.

    Un profil plus court laisse des cellules vides (`nan`). Lève `ValueError` si les pas
    diffèrent : leurs points ne se correspondraient pas, et rien n'est réinterpolé.
    """
    if not profils:
        raise ValueError("Aucun profil à rassembler.")
    pas = {round(float(np.diff(un.distance_mm[:2])[0]), 9) for un in profils}
    if len(pas) > 1:
        raise ValueError(
            "Ces profils n'ont pas le même pas : les écrire dans des tableaux séparés."
        )
    plus_long = max(profils, key=lambda un: len(un.distance_mm))
    colonnes = {"distance": pd.Series(plus_long.distance_mm)}
    for un in profils:
        colonnes[un.nom] = pd.Series(un.valeurs)
    tableau = pd.DataFrame(colonnes)
    tableau.attrs["unites"] = {"distance": "mm", **{un.nom: un.unite for un in profils}}
    return tableau


def profils_vers_tableau(profils: Sequence[Profil]) -> pd.DataFrame:
    """Rassemble plusieurs profils dans un seul tableau : `<nom>_distance` et `<nom>_valeur`.

    Des profils de longueurs différentes laissent des cellules vides (`nan`).
    """
    colonnes: dict[str, pd.Series] = {}
    unites: dict[str, str] = {}
    for un in profils:
        colonnes[f"{un.nom}_distance"] = pd.Series(un.distance_mm)
        colonnes[f"{un.nom}_valeur"] = pd.Series(un.valeurs)
        unites[f"{un.nom}_distance"] = "mm"
        unites[f"{un.nom}_valeur"] = un.unite
    tableau = pd.DataFrame(colonnes)
    tableau.attrs["unites"] = unites
    return tableau


# --- ROI ----------------------------------------------------------------------------------


def masque_de_coupe(
    volume: Volume, plan: str, indice: int, masque_coupe: np.ndarray
) -> np.ndarray:
    """Replace un masque dessiné sur une coupe dans le volume (z, y, x) : l'inverse de `coupe`."""
    repere = repere_du_plan(volume, plan)
    masque = masque_coupe
    if repere.inverser_colonnes:
        masque = masque[:, ::-1]
    if repere.inverser_lignes:
        masque = masque[::-1, :]
    if repere.axe_lignes > repere.axe_colonnes:
        masque = masque.T
    resultat = np.zeros(volume.donnees.shape[1:], dtype=bool)
    tranche: list[Any] = [slice(None)] * 3
    tranche[repere.axe_fixe] = indice
    resultat[tuple(tranche)] = masque
    return resultat


def coupe_de_masque(
    volume: Volume, plan: str, indice: int, masque: np.ndarray
) -> np.ndarray:
    """Lit un masque 3D (z, y, x) sur une coupe, orientée comme l'image affichée."""
    repere = repere_du_plan(volume, plan)
    image = np.take(masque, indice, axis=repere.axe_fixe)
    if repere.axe_lignes > repere.axe_colonnes:
        image = image.T
    if repere.inverser_lignes:
        image = image[::-1, :]
    if repere.inverser_colonnes:
        image = image[:, ::-1]
    return image


def _grille_de_coupe(volume: Volume, plan: str) -> tuple[np.ndarray, np.ndarray]:
    forme = coupe(volume, plan, 0).shape
    return np.mgrid[0 : forme[0], 0 : forme[1]].astype(np.float64)


_TOLERANCE_PIXEL = 1e-6


def _masque_forme_2d(
    volume: Volume, plan: str, forme: str, sommets: np.ndarray
) -> np.ndarray:
    """Le masque d'une forme sur une coupe, en pixels : un pixel compte si son centre y est."""
    lignes, colonnes = _grille_de_coupe(volume, plan)
    if forme in ("rectangle", "ellipse"):
        (l0, c0), (l1, c1) = sommets[0], sommets[-1]
        haut, bas = sorted((l0, l1))
        gauche, droite = sorted((c0, c1))
        # Un coin posé sur le centre d'un pixel le garde, aux arrondis du calcul près.
        if forme == "rectangle":
            return (
                (lignes >= haut - _TOLERANCE_PIXEL)
                & (lignes <= bas + _TOLERANCE_PIXEL)
                & (colonnes >= gauche - _TOLERANCE_PIXEL)
                & (colonnes <= droite + _TOLERANCE_PIXEL)
            )
        demi_l = max((bas - haut) / 2, 0.5)
        demi_c = max((droite - gauche) / 2, 0.5)
        return ((lignes - (haut + bas) / 2) / demi_l) ** 2 + (
            (colonnes - (gauche + droite) / 2) / demi_c
        ) ** 2 <= 1.0 + _TOLERANCE_PIXEL
    if forme == "polygone":
        trace = Trace(sommets[:, ::-1])  # (x = colonne, y = ligne)
        dedans = trace.contains_points(np.c_[colonnes.ravel(), lignes.ravel()])
        return dedans.reshape(lignes.shape)
    raise ValueError(f"Forme 2D « {forme} » inconnue.")


@dataclass
class ROI:
    """Une région d'intérêt, définie en mm : elle se recalcule sur tout volume du même repère.

    - `rectangle`, `ellipse` : deux coins opposés dans `points_mm`, sur la coupe `plan`,
      `indice` ; l'ellipse est inscrite dans ce rectangle.
    - `polygone` : ses sommets, sur une coupe (tracé à main levée compris).
    - `sphere` : `centre_mm` et `rayon_mm`, en 3D.
    - `seuil` : les voxels entre `seuil_bas` et `seuil_haut`, sur une coupe si `plan` est
      donné, sinon en 3D. Avec `graine_mm`, seule la région d'un seul tenant qui contient ce
      point est gardée. `dans` limite le seuil à une autre ROI, par exemple une sphère autour
      d'une lésion ; avec `pourcentage_du_max`, le seuil bas vaut ce pourcentage du maximum
      dans cette ROI, comme pour une segmentation à 40 % en médecine nucléaire.
    """

    nom: str
    forme: FormeROI
    plan: str | None = None
    indice: int | None = None
    points_mm: np.ndarray = field(default_factory=lambda: np.zeros((0, 3)))
    centre_mm: np.ndarray | None = None
    rayon_mm: float | None = None
    seuil_bas: float | None = None
    seuil_haut: float | None = None
    pourcentage_du_max: float | None = None
    graine_mm: np.ndarray | None = None
    dans: "ROI | None" = None
    couleur: tuple[int, int, int] = (0, 200, 255)

    @property
    def est_2d(self) -> bool:
        return self.plan is not None

    def masque(self, volume: Volume, t: int = 0) -> np.ndarray:
        """Les voxels (z, y, x) de cette ROI dans un volume, en booléens."""
        if self.forme in ("rectangle", "ellipse", "polygone"):
            if self.plan is None or self.indice is None:
                raise ValueError(f"La ROI « {self.nom} » doit être sur une coupe.")
            sommets = _pixels_de_points(volume, self.plan, np.asarray(self.points_mm))
            sur_coupe = _masque_forme_2d(volume, self.plan, self.forme, sommets)
            return masque_de_coupe(volume, self.plan, self.indice, sur_coupe)
        if self.forme == "sphere":
            return _masque_sphere(volume, self.centre_mm, self.rayon_mm)
        if self.forme == "seuil":
            return self._masque_seuil(volume, t)
        raise ValueError(f"Forme de ROI « {self.forme} » inconnue.")

    def _masque_seuil(self, volume: Volume, t: int) -> np.ndarray:
        donnees = volume.donnees[min(t, volume.phases - 1)]
        zone = np.ones(donnees.shape, dtype=bool)
        if self.plan is not None:
            if self.indice is None:
                raise ValueError(f"La ROI « {self.nom} » doit donner sa coupe.")
            zone = masque_de_coupe(
                volume,
                self.plan,
                self.indice,
                np.ones(coupe(volume, self.plan, self.indice).shape, dtype=bool),
            )
        if self.dans is not None:
            zone &= self.dans.masque(volume, t)
        bas = self.seuil_bas
        if self.pourcentage_du_max is not None:
            if not zone.any():
                return zone
            bas = float(np.nanmax(donnees[zone])) * self.pourcentage_du_max / 100.0
        dedans = zone.copy()
        if bas is not None:
            dedans &= donnees >= bas
        if self.seuil_haut is not None:
            dedans &= donnees <= self.seuil_haut
        if self.graine_mm is not None:
            graine = np.round(voxel_du_point(volume, self.graine_mm)).astype(int)
            if np.any(graine < 0) or np.any(graine >= np.array(donnees.shape)):
                return np.zeros_like(dedans)
            regions, _nombre = label(dedans)
            numero = regions[tuple(graine)]
            dedans = regions == numero if numero else np.zeros_like(dedans)
        return dedans

    def contours_sur_coupe(
        self, volume: Volume, plan: str, indice: int
    ) -> list[np.ndarray]:
        """De quoi dessiner la ROI sur une coupe : des lignes brisées en (ligne, colonne)."""
        if self.forme in ("rectangle", "ellipse", "polygone"):
            if self.plan != plan or self.indice != indice:
                return []
            sommets = _pixels_de_points(volume, plan, np.asarray(self.points_mm))
            return [_contour_de_forme(self.forme, sommets)]
        if self.forme == "sphere":
            return _cercle_de_sphere(
                volume, plan, indice, self.centre_mm, self.rayon_mm
            )
        return []

    def vers_dict(self) -> dict[str, Any]:
        """La définition de la ROI en types simples : à écrire en JSON, ou à relire."""
        resultat: dict[str, Any] = {"nom": self.nom, "forme": self.forme}
        if self.plan is not None:
            resultat["plan"] = self.plan
            resultat["indice"] = self.indice
        if len(self.points_mm):
            resultat["points_mm"] = np.asarray(self.points_mm).round(4).tolist()
        for cle in ("centre_mm", "graine_mm"):
            valeur = getattr(self, cle)
            if valeur is not None:
                resultat[cle] = np.asarray(valeur).round(4).tolist()
        for cle in ("rayon_mm", "seuil_bas", "seuil_haut", "pourcentage_du_max"):
            valeur = getattr(self, cle)
            if valeur is not None:
                resultat[cle] = float(valeur)
        if self.dans is not None:
            resultat["dans"] = self.dans.vers_dict()
        resultat["couleur"] = list(self.couleur)
        return resultat

    @classmethod
    def depuis_dict(cls, donnees: dict[str, Any]) -> "ROI":
        """Relit une ROI écrite par `vers_dict`."""

        def tableau(cle: str) -> np.ndarray | None:
            valeur = donnees.get(cle)
            return None if valeur is None else np.asarray(valeur, dtype=float)

        points = tableau("points_mm")
        return cls(
            nom=donnees["nom"],
            forme=donnees["forme"],
            plan=donnees.get("plan"),
            indice=donnees.get("indice"),
            points_mm=points if points is not None else np.zeros((0, 3)),
            centre_mm=tableau("centre_mm"),
            rayon_mm=donnees.get("rayon_mm"),
            seuil_bas=donnees.get("seuil_bas"),
            seuil_haut=donnees.get("seuil_haut"),
            pourcentage_du_max=donnees.get("pourcentage_du_max"),
            graine_mm=tableau("graine_mm"),
            dans=cls.depuis_dict(donnees["dans"]) if donnees.get("dans") else None,
            couleur=tuple(donnees.get("couleur", (0, 200, 255))),
        )

    def __repr__(self) -> str:
        ou = f", {self.plan} {self.indice + 1}" if self.plan is not None else ", 3D"
        return f"<ROI {self.nom} : {self.forme}{ou}>"


def _contour_de_forme(forme: str, sommets: np.ndarray) -> np.ndarray:
    if forme == "polygone":
        return np.vstack((sommets, sommets[:1]))
    (l0, c0), (l1, c1) = sommets[0], sommets[-1]
    if forme == "rectangle":
        return np.array([(l0, c0), (l0, c1), (l1, c1), (l1, c0), (l0, c0)])
    angles = np.linspace(0.0, 2 * math.pi, 73)
    return np.c_[
        (l0 + l1) / 2 + abs(l1 - l0) / 2 * np.sin(angles),
        (c0 + c1) / 2 + abs(c1 - c0) / 2 * np.cos(angles),
    ]


def _masque_sphere(
    volume: Volume, centre_mm: np.ndarray | None, rayon_mm: float | None
) -> np.ndarray:
    if centre_mm is None or not rayon_mm or rayon_mm <= 0:
        raise ValueError("Une sphère demande un centre et un rayon positif, en mm.")
    forme = volume.donnees.shape[1:]
    centre = voxel_du_point(volume, centre_mm)
    pas = np.array(volume.espacement[::-1])  # (z, y, x)
    # Seule la boîte qui contient la sphère est parcourue.
    marge = np.ceil(rayon_mm / pas).astype(int) + 1
    debut = np.maximum(np.floor(centre).astype(int) - marge, 0)
    fin = np.minimum(np.ceil(centre).astype(int) + marge + 1, forme)
    resultat = np.zeros(forme, dtype=bool)
    if np.any(fin <= debut):
        return resultat
    z, y, x = np.mgrid[debut[0] : fin[0], debut[1] : fin[1], debut[2] : fin[2]]
    points = volume.affine @ np.stack(
        (x.ravel(), y.ravel(), z.ravel(), np.ones(x.size))
    )
    distance = np.linalg.norm(points[:3].T - np.asarray(centre_mm), axis=1)
    resultat[debut[0] : fin[0], debut[1] : fin[1], debut[2] : fin[2]] = (
        distance <= rayon_mm
    ).reshape(x.shape)
    return resultat


def _cercle_de_sphere(
    volume: Volume,
    plan: str,
    indice: int,
    centre_mm: np.ndarray | None,
    rayon_mm: float | None,
) -> list[np.ndarray]:
    """Le cercle où la sphère coupe le plan de cette coupe, s'il existe."""
    if centre_mm is None or not rayon_mm:
        return []
    indice_centre, ligne, colonne = pixel_du_point(volume, plan, centre_mm)
    repere = repere_du_plan(volume, plan)
    pas_coupe = volume.espacement[::-1][repere.axe_fixe]
    ecart = (indice - indice_centre) * pas_coupe
    if abs(ecart) > rayon_mm:
        return []
    rayon = math.sqrt(rayon_mm**2 - ecart**2)
    pas_ligne, pas_colonne = taille_pixel(volume, plan)
    angles = np.linspace(0.0, 2 * math.pi, 73)
    return [
        np.c_[
            ligne + rayon / pas_ligne * np.sin(angles),
            colonne + rayon / pas_colonne * np.cos(angles),
        ]
    ]


# --- Statistiques -------------------------------------------------------------------------


@dataclass(frozen=True)
class StatistiquesROI:
    """Ce qu'on lit dans une ROI : nombre de voxels, volume et valeurs."""

    nom: str
    nombre_voxels: int
    volume_mm3: float
    surface_mm2: float | None
    moyenne: float
    ecart_type: float
    minimum: float
    maximum: float
    mediane: float
    somme: float
    unite: str
    source: str = ""

    @property
    def volume_ml(self) -> float:
        return self.volume_mm3 / 1000.0

    def vers_dict(self) -> dict[str, float | int | str | None]:
        return {
            "roi": self.nom,
            "source": self.source,
            "voxels": self.nombre_voxels,
            "volume_mL": self.volume_ml,
            "surface_mm2": self.surface_mm2,
            "moyenne": self.moyenne,
            "ecart_type": self.ecart_type,
            "minimum": self.minimum,
            "maximum": self.maximum,
            "mediane": self.mediane,
            "somme": self.somme,
            "unite": self.unite,
        }

    def __repr__(self) -> str:
        unite = f" {self.unite}" if self.unite else ""
        return (
            f"<{self.nom} : {self.nombre_voxels} voxels, {self.volume_ml:.4g} mL, "
            f"moyenne {self.moyenne:.5g}{unite}, écart type {self.ecart_type:.4g}{unite}>"
        )


def valeurs_dans(
    source: Volume, reference: Volume, masque: np.ndarray, t: int = 0
) -> np.ndarray:
    """Les valeurs d'un volume aux voxels d'un masque défini sur un autre (même repère).

    Sert à lire la dose ou la TEP dans une ROI dessinée sur le scanner. Hors de la source,
    la valeur est `nan`.
    """
    z, y, x = np.nonzero(masque)
    if source is reference:
        return source.donnees[min(t, source.phases - 1)][z, y, x].astype(np.float64)
    points = reference.affine @ np.stack((x, y, z, np.ones(x.size)))
    voxels = np.linalg.inv(source.affine) @ points
    return map_coordinates(
        source.donnees[min(t, source.phases - 1)].astype(np.float64),
        (voxels[2], voxels[1], voxels[0]),
        order=1,
        cval=np.nan,
        prefilter=False,
    )


def statistiques(
    roi: ROI,
    volume: Volume,
    t: int = 0,
    source: Volume | None = None,
    masque: np.ndarray | None = None,
) -> StatistiquesROI:
    """Calcule le volume, la moyenne et l'écart type d'une ROI.

    La ROI est placée sur `volume` ; `source`, par exemple une dose de même repère, donne les
    valeurs lues, à défaut celles de `volume`. L'écart type est celui des voxels (n − 1). Les
    voxels hors de la source (`nan`) ne comptent pas dans les valeurs.
    """
    masque = roi.masque(volume, t) if masque is None else masque
    lues = source or volume
    valeurs = valeurs_dans(lues, volume, masque, t)
    valides = valeurs[~np.isnan(valeurs)]
    nombre = int(masque.sum())
    voxel_mm3 = float(np.prod(volume.espacement))
    surface = None
    if roi.est_2d:
        pas_ligne, pas_colonne = taille_pixel(volume, roi.plan)
        surface = nombre * pas_ligne * pas_colonne

    def ou_nan(calcul: Any, *arguments: Any) -> float:  # noqa: ANN401
        return float(calcul(valides, *arguments)) if valides.size else float("nan")

    return StatistiquesROI(
        roi.nom,
        nombre,
        nombre * voxel_mm3,
        surface,
        ou_nan(np.mean),
        float(np.std(valides, ddof=1)) if valides.size > 1 else float("nan"),
        ou_nan(np.min),
        ou_nan(np.max),
        ou_nan(np.median),
        ou_nan(np.sum),
        lues.unite,
        lues.modalite,
    )


def statistiques_vers_tableau(resultats: Sequence[StatistiquesROI]) -> pd.DataFrame:
    """Une ligne par ROI, une colonne par statistique."""
    tableau = pd.DataFrame([r.vers_dict() for r in resultats])
    return tableau


# --- Annotations et capture ---------------------------------------------------------------


@dataclass
class AnnotationImage:
    """Une annotation posée sur une coupe : flèche, ligne, texte, rectangle ou ellipse.

    Ses points sont en mm : elle reste à sa place quelle que soit la taille de l'écran, et
    ne s'affiche que sur sa coupe.
    """

    forme: FormeAnnotation
    plan: str
    indice: int
    points_mm: np.ndarray
    texte: str = ""
    couleur: tuple[int, int, int] = (255, 214, 0)

    def vers_dict(self) -> dict[str, Any]:
        return {
            "forme": self.forme,
            "plan": self.plan,
            "indice": self.indice,
            "points_mm": np.asarray(self.points_mm).round(4).tolist(),
            "texte": self.texte,
            "couleur": list(self.couleur),
        }

    @classmethod
    def depuis_dict(cls, donnees: dict[str, Any]) -> "AnnotationImage":
        return cls(
            donnees["forme"],
            donnees["plan"],
            int(donnees["indice"]),
            np.asarray(donnees["points_mm"], dtype=float),
            donnees.get("texte", ""),
            tuple(donnees.get("couleur", (255, 214, 0))),
        )


@dataclass
class Trait:
    """Un élément vectoriel d'une capture, en pixels de la coupe (ligne, colonne)."""

    points: np.ndarray
    couleur: tuple[int, int, int]
    epaisseur: float = 1.5
    ferme: bool = False
    fleche: bool = False
    texte: str = ""
    groupe: str = "annotations"


@dataclass
class VueCapturee:
    """Ce que montre une coupe, prêt à écrire : image composée et éléments vectoriels."""

    rgb: np.ndarray
    taille_pixel_mm: tuple[float, float]
    traits: list[Trait] = field(default_factory=list)
    titre: str = ""
    legende: str = ""


def capturer_coupe(
    volume: Volume,
    plan: str,
    indice: int,
    fenetre: tuple[float, float],
    t: int = 0,
    superposition: Superposition | None = None,
    structures: Sequence[Structure] = (),
    rois: Sequence[ROI] = (),
    profils: Sequence[Profil] = (),
    annotations: Sequence[AnnotationImage] = (),
) -> VueCapturee:
    """Compose une coupe telle que le visualiseur la montre, avec ses éléments vectoriels.

    L'image (niveaux de gris et superposition) reste une image ; structures, ROI, profils et
    annotations restent des traits, modifiables ensuite dans un logiciel de dessin.
    """
    valeurs = coupe(volume, plan, indice, t)
    gris = niveaux_gris(valeurs, *fenetre, volume.inverse_monochrome)
    couleurs = None
    legende = []
    if superposition is not None:
        couleurs = couleurs_superposees(
            superposition.sur_coupe(volume, plan, indice, t),
            superposition.palette,
            superposition.bas,
            superposition.haut,
            superposition.opacite,
        )
        legende.append(
            f"{superposition.nom} : {superposition.bas:.4g} à {superposition.haut:.4g} "
            f"{superposition.volume.unite}".rstrip()
        )
        if superposition.forcee:
            legende.append(AVERTISSEMENT_FORCE)
    traits: list[Trait] = []
    for structure in structures:
        for trace in segments_sur_coupe(structure, volume, plan, indice):
            traits.append(Trait(trace, structure.couleur, groupe="structures"))
    for roi in rois:
        for trace in roi.contours_sur_coupe(volume, plan, indice):
            traits.append(
                Trait(trace, roi.couleur, ferme=True, texte=roi.nom, groupe="roi")
            )
    for un in profils:
        extremites = _pixels_de_points(
            volume, plan, np.vstack((un.depart_mm, un.arrivee_mm))
        )
        traits.append(Trait(extremites, (0, 230, 118), texte=un.nom, groupe="profils"))
    for annotation in annotations:
        if annotation.plan != plan or annotation.indice != indice:
            continue
        sommets = _pixels_de_points(volume, plan, np.asarray(annotation.points_mm))
        if annotation.forme in ("rectangle", "ellipse"):
            sommets = _contour_de_forme(annotation.forme, sommets)
        traits.append(
            Trait(
                sommets,
                annotation.couleur,
                epaisseur=2.0,
                ferme=annotation.forme in ("rectangle", "ellipse"),
                fleche=annotation.forme == "fleche",
                texte=annotation.texte,
            )
        )
    nombre = nombre_de_coupes(volume, plan)
    return VueCapturee(
        composer(gris, couleurs),
        taille_pixel(volume, plan),
        traits,
        f"{volume.modalite} — {plan} {indice + 1}/{nombre}",
        "\n".join(legende),
    )


def _png_base64(rgb: np.ndarray) -> str:
    from matplotlib.image import imsave  # noqa: PLC0415 - seulement pour une capture

    tampon = io.BytesIO()
    imsave(tampon, rgb, format="png")
    return base64.b64encode(tampon.getvalue()).decode("ascii")


def _couleur_svg(couleur: tuple[int, int, int]) -> str:
    return "#{:02x}{:02x}{:02x}".format(*couleur)


def _pointe_de_fleche(
    avant: tuple[float, float], pointe: tuple[float, float], couleur: str
) -> str:
    """Un triangle plein au bout d'une flèche : lisible partout, Qt compris, sans `marker`."""
    angle = math.atan2(pointe[1] - avant[1], pointe[0] - avant[0])
    sommets = [pointe]
    for ecart in (math.radians(155), math.radians(-155)):
        sommets.append(
            (
                pointe[0] + 12 * math.cos(angle + ecart),
                pointe[1] + 12 * math.sin(angle + ecart),
            )
        )
    coordonnees = " ".join(f"{x:.2f},{y:.2f}" for x, y in sommets)
    return f'<polygon class="pointe" points="{coordonnees}" fill="{couleur}" stroke="none"/>'


def capturer_rendu_3d(
    image: np.ndarray,
    inverser: bool = False,
    contours: Sequence[tuple[tuple[int, int, int], np.ndarray]] = (),
    titre: str = "Vue 3D",
) -> VueCapturee:
    """La vue 3D telle qu'affichée : son rendu (valeurs de 0 à 1) et ses contours projetés.

    Chaque contour est une couleur et des points (ligne, colonne) dans le rendu.
    """
    traits = [
        Trait(points, couleur, epaisseur=1.0, groupe="structures")
        for couleur, points in contours
    ]
    return VueCapturee(
        composer(niveaux_gris(image, 0.0, 1.0, inverser)), (1.0, 1.0), traits, titre
    )


def _svg_d_une_vue(
    vue: VueCapturee, largeur_px: float, prefixe: str = ""
) -> tuple[list[str], float, float]:
    """Les éléments SVG d'une vue posée en (0, 0), avec sa largeur et sa hauteur totales.

    `prefixe` distingue les calques de plusieurs vues réunies dans un même fichier.
    """
    lignes, colonnes = vue.rgb.shape[:2]
    pas_ligne, pas_colonne = vue.taille_pixel_mm
    echelle = largeur_px / (colonnes * pas_colonne)
    sx, sy = pas_colonne * echelle, pas_ligne * echelle
    largeur, hauteur = colonnes * sx, lignes * sy
    lignes_texte = (
        [vue.titre, *(t for t in vue.legende.split("\n") if t)] if vue.titre else []
    )
    bandeau = 18 * len(lignes_texte) + 4 if lignes_texte else 0

    def calque(nom: str) -> str:
        return (
            f'<g id="{prefixe}{nom}" inkscape:groupmode="layer" '
            f'inkscape:label="{prefixe}{nom}">'
        )

    morceaux = [
        calque("image"),
        f'<image x="0" y="0" width="{largeur:.1f}" height="{hauteur:.1f}" '
        'preserveAspectRatio="none" style="image-rendering:pixelated" '
        f'xlink:href="data:image/png;base64,{_png_base64(vue.rgb)}"/>',
        "</g>",
    ]

    def ecran(point: np.ndarray) -> tuple[float, float]:
        return (point[1] + 0.5) * sx, (point[0] + 0.5) * sy

    groupes: dict[str, list[str]] = {}
    for trait in vue.traits:
        couleur = _couleur_svg(trait.couleur)
        elements = groupes.setdefault(trait.groupe, [])
        points = [ecran(p) for p in trait.points]
        if len(points) >= 2:
            coordonnees = " ".join(f"{x:.2f},{y:.2f}" for x, y in points)
            balise = "polygon" if trait.ferme else "polyline"
            elements.append(
                f'<{balise} points="{coordonnees}" fill="none" stroke="{couleur}" '
                f'stroke-width="{trait.epaisseur}" stroke-linejoin="round"/>'
            )
            if trait.fleche:
                elements.append(_pointe_de_fleche(points[-2], points[-1], couleur))
        if trait.texte and points:
            x, y = points[0]  # Le début : la queue d'une flèche, le coin d'une ROI.
            elements.append(
                f'<text x="{x + 4:.2f}" y="{y - 4:.2f}" fill="{couleur}" '
                'font-family="sans-serif" font-size="14" font-weight="bold">'
                f"{escape(trait.texte)}</text>"
            )
    for nom, elements in groupes.items():
        morceaux.append(calque(nom))
        morceaux.extend(elements)
        morceaux.append("</g>")
    if lignes_texte:
        morceaux.append(calque("legende"))
        for rang, texte in enumerate(lignes_texte):
            morceaux.append(
                f'<text x="6" y="{hauteur + 14 + 18 * rang:.1f}" fill="#e8eaed" '
                f'font-family="sans-serif" font-size="12">{escape(texte)}</text>'
            )
        morceaux.append("</g>")
    return morceaux, largeur, hauteur + bandeau


def _ecrire_document(
    morceaux: list[str], largeur: float, hauteur: float, titre: str, chemin: str | Path
) -> Path:
    """Enveloppe des éléments dans un document SVG sur fond noir, et l'écrit."""
    document = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        f'<svg xmlns="http://www.w3.org/2000/svg" '
        f'xmlns:xlink="http://www.w3.org/1999/xlink" '
        f'xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape" '
        f'width="{largeur:.1f}" height="{hauteur:.1f}" '
        f'viewBox="0 0 {largeur:.1f} {hauteur:.1f}">',
        f"<title>{escape(titre)}</title>",
        f'<rect width="{largeur:.1f}" height="{hauteur:.1f}" fill="#000000"/>',
        *morceaux,
        "</svg>",
    ]
    destination = Path(chemin)
    destination.write_text("\n".join(document) + "\n", encoding="utf-8")
    return destination


def ecrire_svg(vue: VueCapturee, chemin: str | Path, largeur_px: int = 800) -> Path:
    """Écrit une capture en SVG : l'image en fond, et chaque trait en élément modifiable.

    Les traits sont rangés par groupes (`structures`, `roi`, `profils`, `annotations`), que
    l'on retrouve comme calques dans Inkscape. L'image garde ses proportions en mm.
    """
    morceaux, largeur, hauteur = _svg_d_une_vue(vue, largeur_px)
    return _ecrire_document(morceaux, largeur, hauteur, vue.titre, chemin)


def ecrire_svg_vues(
    vues: Sequence[VueCapturee],
    chemin: str | Path,
    colonnes: int = 2,
    largeur_vue_px: int = 500,
    titre: str = "",
) -> Path:
    """Écrit plusieurs vues côte à côte dans un seul SVG, rangées en grille.

    Chaque vue est un groupe `vue1`, `vue2`… qui contient ses propres calques (`vue1_roi`…),
    modifiables comme pour une vue seule. Les vues gardent leurs proportions en mm.
    """
    if not vues:
        raise ValueError("Aucune vue à capturer.")
    ecart = 8.0
    morceaux: list[str] = []
    y = 0.0
    for debut in range(0, len(vues), colonnes):
        hauteur_rang = 0.0
        for place, vue in enumerate(vues[debut : debut + colonnes]):
            rang = debut + place + 1
            elements, _largeur, hauteur = _svg_d_une_vue(
                vue, largeur_vue_px, f"vue{rang}_"
            )
            x = place * (largeur_vue_px + ecart)
            morceaux.append(
                f'<g id="vue{rang}" transform="translate({x:.1f},{y:.1f})" '
                f'inkscape:label="{escape(vue.titre)}">'
            )
            morceaux.extend(elements)
            morceaux.append("</g>")
            hauteur_rang = max(hauteur_rang, hauteur)
        y += hauteur_rang + ecart
    largeur = min(colonnes, len(vues)) * (largeur_vue_px + ecart) - ecart
    titre = titre or " · ".join(v.titre for v in vues if v.titre)
    return _ecrire_document(morceaux, largeur, y - ecart, titre, chemin)


# --- Mesures gardées dans une page --------------------------------------------------------


@dataclass
class DefinitionProfil:
    """Un profil à relire : son nom et son segment, sans valeurs."""

    nom: str
    depart_mm: np.ndarray
    arrivee_mm: np.ndarray


def mesures_dicom(
    rois: Sequence[ROI],
    profils: Sequence[Profil | DefinitionProfil],
    annotations: Sequence[AnnotationImage],
    cadre_reference: str | None = None,
    serie: str | None = None,
) -> MesuresDicom:
    """Les mesures du visualiseur, sous la forme où une page les garde."""
    return MesuresDicom(
        cadre_reference=cadre_reference,
        serie=None if cadre_reference else serie,
        rois=tuple(RoiEnregistree.model_validate(r.vers_dict()) for r in rois),
        profils=tuple(
            ProfilEnregistre(
                nom=p.nom,
                depart_mm=tuple(np.asarray(p.depart_mm, float).round(4).tolist()),
                arrivee_mm=tuple(np.asarray(p.arrivee_mm, float).round(4).tolist()),
            )
            for p in profils
        ),
        annotations=tuple(
            AnnotationEnregistree.model_validate(a.vers_dict()) for a in annotations
        ),
    )


def lire_mesures_dicom(
    mesures: MesuresDicom,
) -> tuple[list[ROI], list[DefinitionProfil], list[AnnotationImage]]:
    """Refait les ROI, les segments des profils et les annotations gardés dans une page."""
    rois = [ROI.depuis_dict(r.model_dump(exclude_defaults=True)) for r in mesures.rois]
    profils = [
        DefinitionProfil(
            p.nom, np.asarray(p.depart_mm, float), np.asarray(p.arrivee_mm, float)
        )
        for p in mesures.profils
    ]
    annotations = [
        AnnotationImage.depuis_dict(a.model_dump()) for a in mesures.annotations
    ]
    return rois, profils, annotations
