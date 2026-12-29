"""Passage des résultats aux objets d'affichage du cahier : graphes, volumes, ROI."""

from collections.abc import Sequence

import numpy as np
from medphystools.graphes import Axe, CourbeAjustee, DonneesGraphe, RepereIndicateur
from medphystools.outils_image import ROI
from medphystools.page import ReglagesGraphe
from medphystools.volumes import Volume

from medphysanalysis.script import Graphe, Image, RoiDicom, Serie

CADRE_IMAGE = "medphysanalysis.image"


def _axe(serie: Serie, k: float) -> Axe:
    valeurs = tuple(float(v) for v in serie.valeurs)
    if serie.u is None:
        elargies = tuple(float("nan") for _ in valeurs)
    else:
        elargies = tuple(k * float(u) for u in serie.u)
    return Axe(serie.nom, serie.unite, valeurs, elargies)


def donnees_graphe(graphe: Graphe, k: float) -> DonneesGraphe:
    """Un `Graphe` de script, prêt pour le composant graphe du cahier."""
    series = graphe.series
    noms_y = tuple(dict.fromkeys(s.nom for s in series))
    reglages = ReglagesGraphe(
        tableau="resultats",
        mode="3d" if graphe.z is not None else "2d",
        x=graphe.x.nom or "x",
        y=noms_y or ("y",),
        z=graphe.z.nom if graphe.z is not None else None,
        echelle_x=graphe.echelle_x,
        echelle_y=graphe.echelle_y,
        echelle_z=graphe.echelle_z,
        barres=graphe.barres,
        relier=graphe.relier,
        surface=graphe.surface,
    )
    courbes = tuple(
        CourbeAjustee(
            c.nom,
            tuple(float(v) for v in c.x),
            tuple(float(v) for v in c.y),
            tuple(k * float(u) for u in c.u) if c.u is not None else (0.0,) * len(c.x),
        )
        for c in graphe.courbes
    )
    return DonneesGraphe(
        reglages=reglages,
        k=k,
        x=_axe(graphe.x, k),
        y=tuple(_axe(s, k) for s in series),
        z=_axe(graphe.z, k) if graphe.z is not None else None,
        avertissements=(),
        courbes=courbes,
        reperes=tuple(
            RepereIndicateur(r.nom, r.x, r.y, r.couleur) for r in graphe.reperes
        ),
    )


def _vers_volume(
    donnees: np.ndarray, espacement: Sequence[float], unite: str
) -> Volume:
    donnees = np.asarray(donnees, dtype=np.float32)
    if donnees.ndim == 2:
        donnees = donnees[None]
        dz, (dy, dx) = 1.0, espacement[-2:]
    else:
        dz, dy, dx = espacement[-3:]
    affine = np.diag([float(dx), float(dy), float(dz), 1.0])
    return Volume(
        donnees=donnees[None],
        affine=affine,
        unite=unite,
        modalite="OT",
        cadre_reference=CADRE_IMAGE,
    )


def volume_image(image: Image) -> tuple[Volume, Volume | None]:
    """Le volume d'une image de résultat, et celui de sa superposition."""
    volume = _vers_volume(image.donnees, image.espacement, image.unite)
    superposition = None
    if image.superposition is not None:
        superposition = _vers_volume(image.superposition, image.espacement, "")
    return volume, superposition


def rois_dicom(volume: Volume, rois: Sequence[RoiDicom], coupe: int) -> list[ROI]:
    """Les ROI d'un script (en pixels de la coupe axiale) en ROI du visualiseur (en mm)."""
    converties = []
    couleurs = (
        (0, 200, 255),
        (255, 90, 90),
        (90, 220, 90),
        (255, 200, 0),
        (200, 120, 255),
    )
    for rang, roi in enumerate(rois):
        indice = coupe if roi.indice is None else roi.indice
        coins = np.array(
            [
                volume.vers_patient(roi.coin1[0], roi.coin1[1], indice),
                volume.vers_patient(roi.coin2[0], roi.coin2[1], indice),
            ]
        )
        converties.append(
            ROI(
                roi.nom,
                roi.forme,
                plan="axial",
                indice=indice,
                points_mm=coins,
                couleur=couleurs[rang % len(couleurs)],
            )
        )
    return converties
