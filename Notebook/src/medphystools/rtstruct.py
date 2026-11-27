"""Écrire des ROI du visualiseur dans un RTSTRUCT DICOM, pour un TPS ou un autre logiciel.

Chaque ROI est d'abord calculée en voxels sur l'image (`ROI.masque`), comme pour ses
statistiques. Ses contours suivent ensuite, coupe par coupe de l'image, la frontière entre
les voxels dedans et dehors : un logiciel qui relit le RTSTRUCT en comptant les voxels dont
le centre est dans le contour retrouve exactement les voxels des statistiques. Une ROI
tracée sur une coupe sagittale ou coronale donne donc des contours sur les coupes de
l'image, une ligne de voxels chacun.

Avec les en-têtes des images (`entetes`), le RTSTRUCT reprend leur patient et leur étude,
et désigne pour chaque contour l'image où il est tracé, comme l'attendent la plupart des
TPS. Sans eux, il ne garde que le repère de l'image.
"""

from collections.abc import Sequence
from datetime import datetime
from pathlib import Path

import numpy as np
import pydicom
from contourpy import LineType, contour_generator
from pydicom.dataset import Dataset, FileMetaDataset
from pydicom.sequence import Sequence as SequenceDicom
from pydicom.uid import ExplicitVRLittleEndian, RTStructureSetStorage, generate_uid

from medphystools.outils_image import ROI
from medphystools.volumes import Volume

# La classe d'étude qu'un RTSTRUCT désigne par convention (Study Component Management).
_CLASSE_ETUDE = "1.2.840.10008.3.1.2.3.1"
_BALISES_PATIENT_ETUDE = (
    "PatientName",
    "PatientID",
    "PatientBirthDate",
    "PatientSex",
    "StudyInstanceUID",
    "StudyDate",
    "StudyTime",
    "StudyID",
    "AccessionNumber",
    "ReferringPhysicianName",
    "StudyDescription",
)


def contours_du_masque(
    volume: Volume, masque: np.ndarray
) -> list[tuple[int, np.ndarray]]:
    """Les contours d'un masque (z, y, x), coupe par coupe : (indice z, points en mm).

    Le contour passe à mi-chemin entre un voxel dedans et un voxel dehors : le centre de
    chaque voxel dedans est à l'intérieur, celui de chaque voxel dehors à l'extérieur.
    """
    resultat = []
    for z in np.flatnonzero(masque.any(axis=(1, 2))):
        tranche = np.pad(masque[z].astype(float), 1)
        generateur = contour_generator(z=tranche, line_type=LineType.Separate)
        for ligne in generateur.lines(0.5):
            # Une ligne fermée répète son premier point : un RTSTRUCT ne le répète pas.
            if len(ligne) > 1 and np.allclose(ligne[0], ligne[-1]):
                ligne = ligne[:-1]
            if len(ligne) < 3:
                continue
            colonnes = ligne[:, 0] - 1.0
            lignes = ligne[:, 1] - 1.0
            indices = np.c_[
                colonnes, lignes, np.full(len(ligne), z), np.ones(len(ligne))
            ]
            resultat.append((int(z), (volume.affine @ indices.T).T[:, :3]))
    return resultat


def _images_par_coupe(
    volume: Volume, entetes: Sequence[Dataset]
) -> dict[int, tuple[str, str]]:
    """Pour chaque coupe du volume, l'image qui la porte : (SOP Class UID, SOP Instance UID)."""
    normale = volume.affine[:3, 2]
    pas = float(np.linalg.norm(normale))
    if pas == 0.0:
        return {}
    normale = normale / pas
    origine = float(normale @ volume.affine[:3, 3])
    resultat: dict[int, tuple[str, str]] = {}
    for entete in entetes:
        position = entete.get("ImagePositionPatient")
        if position is None or "SOPInstanceUID" not in entete:
            continue
        rang = (float(normale @ np.array([float(v) for v in position])) - origine) / pas
        indice = round(rang)
        if abs(rang - indice) < 0.5 and 0 <= indice < volume.donnees.shape[1]:
            resultat.setdefault(
                indice, (str(entete.SOPClassUID), str(entete.SOPInstanceUID))
            )
    return resultat


def _image_designee(classe: str, instance: str) -> Dataset:
    image = Dataset()
    image.ReferencedSOPClassUID = classe
    image.ReferencedSOPInstanceUID = instance
    return image


def _texte_ds(valeurs: np.ndarray) -> list[str]:
    """Des nombres DICOM (DS) de 16 caractères au plus : au micromètre près, cela suffit."""
    return [f"{v:.3f}" for v in np.asarray(valeurs, float).ravel()]


def ecrire_rtstruct(
    chemin: str | Path,
    rois: Sequence[ROI],
    volume: Volume,
    t: int = 0,
    entetes: Sequence[Dataset] = (),
    libelle: str = "MedPhysTools",
) -> Path:
    """Écrit des ROI dans un fichier RTSTRUCT, sur la géométrie de `volume`.

    `entetes` : les en-têtes des images de la série (sans leurs pixels suffit). Une ROI
    vide est écrite sans contour. Lève `ValueError` sans ROI ou sans géométrie.
    """
    if not rois:
        raise ValueError("Aucune ROI à écrire dans le RTSTRUCT.")
    if not volume.geometrie_connue:
        raise ValueError(
            "Cette image n'a pas de position dans le repère du patient : un RTSTRUCT "
            "ne saurait pas où placer ses contours."
        )
    reference = entetes[0] if entetes else None
    images = _images_par_coupe(volume, entetes)
    maintenant = datetime.now()
    cadre = (
        volume.cadre_reference
        or (str(reference.get("FrameOfReferenceUID", "")) if reference else "")
        or generate_uid()
    )

    jeu = Dataset()
    jeu.SpecificCharacterSet = "ISO_IR 192"
    jeu.SOPClassUID = RTStructureSetStorage
    jeu.SOPInstanceUID = generate_uid()
    for balise in _BALISES_PATIENT_ETUDE:
        valeur = reference.get(balise) if reference is not None else None
        setattr(jeu, balise, valeur if valeur is not None else "")
    if not jeu.StudyInstanceUID:
        jeu.StudyInstanceUID = generate_uid()
    jeu.Modality = "RTSTRUCT"
    jeu.SeriesInstanceUID = generate_uid()
    jeu.SeriesNumber = 1
    jeu.SeriesDescription = libelle
    jeu.OperatorsName = ""
    jeu.Manufacturer = "MedPhysTools"
    jeu.FrameOfReferenceUID = cadre
    jeu.InstanceCreationDate = maintenant.strftime("%Y%m%d")
    jeu.InstanceCreationTime = maintenant.strftime("%H%M%S")
    jeu.StructureSetLabel = libelle[:16]
    jeu.StructureSetDate = jeu.InstanceCreationDate
    jeu.StructureSetTime = jeu.InstanceCreationTime

    repere = Dataset()
    repere.FrameOfReferenceUID = cadre
    if reference is not None and images:
        serie = Dataset()
        serie.SeriesInstanceUID = str(reference.get("SeriesInstanceUID", ""))
        serie.ContourImageSequence = SequenceDicom(
            [_image_designee(*images[k]) for k in sorted(images)]
        )
        etude = Dataset()
        etude.ReferencedSOPClassUID = _CLASSE_ETUDE
        etude.ReferencedSOPInstanceUID = jeu.StudyInstanceUID
        etude.RTReferencedSeriesSequence = SequenceDicom([serie])
        repere.RTReferencedStudySequence = SequenceDicom([etude])
    jeu.ReferencedFrameOfReferenceSequence = SequenceDicom([repere])

    definitions, contours, observations = [], [], []
    for numero, roi in enumerate(rois, start=1):
        definition = Dataset()
        definition.ROINumber = numero
        definition.ReferencedFrameOfReferenceUID = cadre
        definition.ROIName = roi.nom[:64]
        definition.ROIGenerationAlgorithm = (
            "SEMIAUTOMATIC" if roi.forme == "seuil" else "MANUAL"
        )
        definitions.append(definition)

        traces = []
        for indice, points in contours_du_masque(volume, roi.masque(volume, t)):
            trace = Dataset()
            trace.ContourGeometricType = "CLOSED_PLANAR"
            trace.NumberOfContourPoints = len(points)
            trace.ContourData = _texte_ds(points)
            if indice in images:
                trace.ContourImageSequence = SequenceDicom(
                    [_image_designee(*images[indice])]
                )
            traces.append(trace)
        contour = Dataset()
        contour.ReferencedROINumber = numero
        contour.ROIDisplayColor = [int(c) for c in roi.couleur]
        if traces:
            contour.ContourSequence = SequenceDicom(traces)
        contours.append(contour)

        observation = Dataset()
        observation.ObservationNumber = numero
        observation.ReferencedROINumber = numero
        observation.RTROIInterpretedType = ""
        observation.ROIInterpreter = ""
        observations.append(observation)
    jeu.StructureSetROISequence = SequenceDicom(definitions)
    jeu.ROIContourSequence = SequenceDicom(contours)
    jeu.RTROIObservationsSequence = SequenceDicom(observations)

    meta = FileMetaDataset()
    meta.MediaStorageSOPClassUID = jeu.SOPClassUID
    meta.MediaStorageSOPInstanceUID = jeu.SOPInstanceUID
    meta.TransferSyntaxUID = ExplicitVRLittleEndian
    jeu.file_meta = meta
    destination = Path(chemin)
    pydicom.dcmwrite(destination, jeu, enforce_file_format=True)
    return destination
