"""Visualiser des DICOM depuis Python ou Jupyter, avec le visualiseur du cahier de labo.

Usage :

    from medphystools import visualiser

    v = visualiser("D:/CQ/jaszczak")              # un dossier : CT, TEP, dose, RTSTRUCT…
    v = visualiser(p.fichiers["dicom_CT"])          # une série de l'archive
    v = visualiser(ct, superposition=tep, forcer=True)

    v.position_mm, v.voxel, v.coupes, v.valeur     # là où se trouve la croix
    v.rois, v.statistiques()                        # ROI tracées, et leurs statistiques
    v.profils, v.tableau_profils()                  # profils tracés, en DataFrame
    v.volume.donnees                                # le volume (t, z, y, x), en numpy

La fenêtre reste ouverte pendant qu'on continue à travailler dans Jupyter, à condition que
la boucle Qt y soit branchée : `visualiser` essaie `%gui qt` tout seul. Dans un script, ou si
cela échoue, l'appel attend que la fenêtre soit fermée, puis rend la main avec tout ce qui a
été tracé, comme `plt.show()`.

Ce module ne charge Qt qu'à l'appel de `visualiser` : `import medphystools` reste léger.
"""

import os
import zipfile
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np
from pydicom.dataset import Dataset

from medphystools.dicom import (
    ErreurDicom,
    examiner,
    lire_entete_de_serie,
    lire_fichier,
    lire_serie,
)
from medphystools.disque import chemin_long
from medphystools.volumes import (
    Structure,
    Volume,
    balises_principales,
    construire_volume,
    lire_structures,
    volume_pour_structures,
)

if TYPE_CHECKING:
    from medphystools.interface.fenetre_visualiseur import Visualisation

Source = str | Path | Volume | np.ndarray | Sequence[str | Path]
_SANS_IMAGE = ("RTSTRUCT", "RTPLAN", "RTRECORD", "SR", "PR", "REG", "KO", "RTDOSE")
# L'ordre de préférence de l'image de fond, quand une source contient plusieurs séries.
_PREFERENCE_IMAGE = ("CT", "MR", "PT", "NM", "CR", "DX", "MG", "US", "OT")


@dataclass
class SerieLue:
    """Une série trouvée dans une source, lue seulement quand on en a besoin."""

    modalite: str
    series_instance_uid: str
    cadre_reference: str | None
    description: str
    nombre_fichiers: int
    entete: Dataset | None = field(default=None, repr=False)
    _chemins: tuple[Path, ...] = field(default=(), repr=False)
    _zip: Path | None = field(default=None, repr=False)
    _volume: Volume | None = field(default=None, repr=False)

    @property
    def nom(self) -> str:
        texte = f"{self.modalite}, {self.nombre_fichiers} fichier(s)"
        return f"{texte} : {self.description}" if self.description else texte

    def jeux(self) -> list[Dataset]:
        """Relit les fichiers de la série, pixels compris."""
        if self._zip is not None:
            return list(lire_serie(self._zip))
        return [lire_fichier(chemin) for chemin in self._chemins]

    def volume(self) -> Volume:
        """Le volume aux valeurs physiques, lu une seule fois."""
        if self._volume is None:
            self._volume = construire_volume(self.jeux())
        return self._volume

    def structures(self) -> tuple[Structure, ...]:
        """Les structures d'un RTSTRUCT."""
        resultat: list[Structure] = []
        for jeu in self.jeux():
            resultat.extend(lire_structures(jeu))
        return tuple(resultat)

    def balises(self) -> list[tuple[str, str]]:
        return balises_principales(self.entete) if self.entete is not None else []


def _cadre(jeu: Dataset) -> str | None:
    uid = jeu.get("FrameOfReferenceUID")
    if uid:
        return str(uid)
    references = jeu.get("ReferencedFrameOfReferenceSequence")
    if references and references[0].get("FrameOfReferenceUID"):
        return str(references[0].FrameOfReferenceUID)
    return None


def _decrire(jeu: Dataset) -> str:
    return str(
        jeu.get("SeriesDescription", "") or jeu.get("StudyDescription", "") or ""
    )


def _serie_de_zip(chemin: Path) -> SerieLue:
    entete = lire_entete_de_serie(chemin)
    if entete is None:
        raise ErreurDicom("Cette série est vide.")
    with zipfile.ZipFile(chemin_long(chemin)) as archive_zip:
        nombre = len(archive_zip.namelist())
    return SerieLue(
        str(entete.get("Modality", "OT")),
        str(entete.get("SeriesInstanceUID", "")),
        _cadre(entete),
        _decrire(entete),
        nombre,
        entete,
        _zip=chemin,
    )


def lire_series(source: str | Path | Sequence[str | Path]) -> list[SerieLue]:
    """Trouve les séries d'un dossier, de fichiers DICOM, ou d'une série zippée de l'archive.

    Rien n'est écrit, et seuls les en-têtes sont lus : les pixels attendent l'affichage.
    """
    chemins = [source] if isinstance(source, (str, Path)) else list(source)
    series: list[SerieLue] = []
    fichiers: list[Path] = []
    for chemin in map(Path, chemins):
        if chemin.is_file() and zipfile.is_zipfile(chemin_long(chemin)):
            series.append(_serie_de_zip(chemin))
        else:
            fichiers.append(chemin)
    if fichiers:
        examen = examiner(fichiers)
        for trouvee in examen.series:
            series.append(
                SerieLue(
                    trouvee.modalite,
                    trouvee.series_instance_uid,
                    _cadre(trouvee.entete),
                    _decrire(trouvee.entete),
                    len(trouvee.chemins),
                    trouvee.entete,
                    _chemins=trouvee.chemins,
                )
            )
    if not series:
        raise ErreurDicom("Aucune série DICOM utilisable dans cette source.")
    return series


def _image_principale(series: Sequence[SerieLue]) -> SerieLue | None:
    images = [s for s in series if s.modalite not in _SANS_IMAGE]
    if not images:
        return None

    def rang(serie: SerieLue) -> tuple[int, int]:
        preference = (
            _PREFERENCE_IMAGE.index(serie.modalite)
            if serie.modalite in _PREFERENCE_IMAGE
            else len(_PREFERENCE_IMAGE)
        )
        return preference, -serie.nombre_fichiers

    return min(images, key=rang)


def volume_depuis_tableau(
    tableau: np.ndarray,
    pas_mm: Sequence[float] = (1.0, 1.0, 1.0),
    origine_mm: Sequence[float] = (0.0, 0.0, 0.0),
    unite: str = "",
    modalite: str = "OT",
    cadre_reference: str | None = None,
) -> Volume:
    """Fait un volume d'un tableau numpy (z, y, x) ou (t, z, y, x), pour l'afficher.

    `pas_mm` donne l'écart entre voxels selon x, y et z. Pratique pour regarder le résultat
    d'un calcul, comme un masque ou une différence de deux séries.
    """
    donnees = np.asarray(tableau, dtype=np.float32)
    if donnees.ndim == 2:
        donnees = donnees[None]
    if donnees.ndim == 3:
        donnees = donnees[None]
    if donnees.ndim != 4:
        raise ValueError(
            "Un volume a 2, 3 ou 4 dimensions : (z, y, x) ou (t, z, y, x)."
        )
    affine = np.diag([*map(float, pas_mm), 1.0])
    affine[:3, 3] = origine_mm
    return Volume(donnees, affine, unite, modalite, cadre_reference)


@dataclass
class ContenuAffiche:
    """Ce que le visualiseur va montrer : image, superposition, structures, balises."""

    volume: Volume
    superposition: Volume | None = None
    nom_superposition: str = ""
    structures: tuple[Structure, ...] = ()
    balises: list[tuple[str, str]] = field(default_factory=list)
    remarques: list[str] = field(default_factory=list)
    series: list[SerieLue] = field(default_factory=list)


def preparer(
    image: Source,
    superposition: Source | None = None,
    structures: str | Path | Sequence[str | Path] | None = None,
    pas_mm: Sequence[float] = (1.0, 1.0, 1.0),
) -> ContenuAffiche:
    """Lit ce qu'il faut afficher, sans Qt : utile aussi pour tester ou préparer un calcul.

    Si `image` contient plusieurs séries, le scanner est choisi en premier, puis l'IRM, la
    TEP et la TEMP. Une dose, une TEP ou une TEMP de même repère se superposent seules, et
    un RTSTRUCT de même repère donne ses structures.
    """
    remarques: list[str] = []
    series: list[SerieLue] = []
    autres: list[SerieLue] = []
    if isinstance(image, Volume):
        volume, balises = image, []
    elif isinstance(image, np.ndarray):
        volume, balises = volume_depuis_tableau(image, pas_mm), []
    else:
        series = lire_series(image)
        principale = _image_principale(series)
        if principale is None:
            rtstruct = [s for s in series if s.modalite == "RTSTRUCT"]
            doses = [s for s in series if s.modalite == "RTDOSE"]
            if doses:
                principale = doses[0]
            elif rtstruct:
                volume = volume_pour_structures(rtstruct[0].structures())
                return ContenuAffiche(
                    volume,
                    structures=rtstruct[0].structures(),
                    balises=rtstruct[0].balises(),
                    remarques=list(volume.avertissements),
                    series=series,
                )
            else:
                raise ErreurDicom("Cette source ne contient aucune image à afficher.")
        volume, balises = principale.volume(), principale.balises()
        autres = [s for s in series if s is not principale]
        if len(series) > 1:
            remarques.append(f"Image affichée : {principale.nom}.")
    contenu = ContenuAffiche(
        volume, balises=balises, remarques=remarques, series=series
    )

    cadre = volume.cadre_reference
    if superposition is not None:
        contenu.superposition = preparer(superposition, pas_mm=pas_mm).volume
    elif series:
        candidates = [
            s
            for s in autres
            if s.modalite in ("RTDOSE", "PT", "NM")
            and cadre is not None
            and s.cadre_reference == cadre
            and s.modalite != volume.modalite
        ]
        if candidates:
            choisie = min(
                candidates, key=lambda s: ("RTDOSE", "PT", "NM").index(s.modalite)
            )
            contenu.superposition = choisie.volume()
            contenu.nom_superposition = (
                "dose" if choisie.modalite == "RTDOSE" else choisie.modalite
            )
            remarques.append(f"Superposée : {choisie.nom}, de même repère.")

    sources_structures = (
        lire_series(structures)
        if structures is not None
        else [
            s
            for s in series
            if s.modalite == "RTSTRUCT"
            and cadre is not None
            and s.cadre_reference == cadre
        ]
    )
    contenu.structures = tuple(
        structure
        for serie in sources_structures
        if serie.modalite == "RTSTRUCT"
        for structure in serie.structures()
    )
    return contenu


def _boucle_qt_branchee() -> bool:
    """Dit si Jupyter ou IPython fait déjà tourner Qt : la fenêtre ne bloque alors pas.

    Sinon, essaie de brancher la boucle avec `%gui qt`, comme `%matplotlib qt`.
    """
    try:
        from IPython import get_ipython  # noqa: PLC0415
    except ImportError:
        return False
    ipython = get_ipython()
    if ipython is None:
        return False
    noyau = getattr(ipython, "kernel", None)
    if noyau is not None and getattr(noyau, "eventloop", None) is not None:
        return True
    if getattr(ipython, "active_eventloop", None):
        return True
    os.environ.setdefault("QT_API", "pyside6")
    try:
        ipython.run_line_magic("gui", "qt")
    except Exception:  # noqa: BLE001 - toute erreur ramène au mode qui attend la fermeture
        return False
    if noyau is not None:
        return getattr(noyau, "eventloop", None) is not None
    return bool(getattr(ipython, "active_eventloop", None))


def visualiser(
    image: Source,
    superposition: Source | None = None,
    structures: str | Path | Sequence[str | Path] | None = None,
    forcer: bool = False,
    titre: str | None = None,
    bloquer: bool | None = None,
    pas_mm: Sequence[float] = (1.0, 1.0, 1.0),
) -> "Visualisation":
    """Ouvre le visualiseur sur des DICOM, une série de l'archive, un `Volume` ou un tableau.

    `superposition` désigne une dose, une TEP ou une TEMP à poser sur l'image ; sans elle,
    une série de même repère trouvée dans `image` est superposée. Deux repères différents ne
    se superposent qu'avec `forcer=True`, par les coordonnées DICOM et sans recalage.
    `bloquer=None` attend la fermeture de la fenêtre seulement hors de Jupyter.

    Renvoie une `Visualisation`, qui lit à tout moment la position de la croix, les ROI, les
    profils et les annotations tracés dans la fenêtre.
    """
    contenu = preparer(image, superposition, structures, pas_mm)
    from medphystools.interface.fenetre_visualiseur import (  # noqa: PLC0415
        ouvrir_visualisation,
    )

    if bloquer is None:
        bloquer = not _boucle_qt_branchee()
    return ouvrir_visualisation(contenu, forcer, titre, bloquer)
