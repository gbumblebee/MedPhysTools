"""Vérifie l'export des ROI en RTSTRUCT, et la relecture des mesures gardées dans une page."""

import numpy as np
import pydicom
import pytest
from fabrique_dicom import ETUDE, ID_PATIENT, NOM, REPERE, serie_ct
from matplotlib.path import Path as Trace
from pydantic import ValidationError

from medphystools.outils_image import (
    ROI,
    AnnotationImage,
    DefinitionProfil,
    lire_mesures_dicom,
    mesures_dicom,
    profil,
)
from medphystools.page import MesuresDicom, OngletDicom, depuis_json
from medphystools.rtstruct import contours_du_masque, ecrire_rtstruct
from medphystools.volumes import construire_volume, lire_structures


@pytest.fixture
def images():
    return serie_ct(coupes=6, melanger=True, lignes=20, colonnes=24)


@pytest.fixture
def scanner(images):
    return construire_volume(images)


def voxels_relus(volume, contours_mm):
    """Les voxels dont le centre est dans un contour, comme les compte un TPS."""
    masque = np.zeros(volume.donnees.shape[1:], dtype=bool)
    inverse = np.linalg.inv(volume.affine)
    lignes, colonnes = np.mgrid[0 : masque.shape[1], 0 : masque.shape[2]]
    centres = np.c_[colonnes.ravel(), lignes.ravel()]
    for points in contours_mm:
        indices = (inverse @ np.c_[points, np.ones(len(points))].T).T
        z = np.round(indices[:, 2])
        assert np.allclose(indices[:, 2], z[0], atol=1e-3), "contour hors d'une coupe"
        dedans = (
            Trace(indices[:, :2]).contains_points(centres).reshape(masque.shape[1:])
        )
        # Règle du ou exclusif : un contour dans un autre est un trou.
        masque[int(z[0])] ^= dedans
    return masque


def test_les_contours_retrouvent_exactement_les_voxels_de_la_roi(scanner):
    centre = scanner.vers_patient(11, 9, 2.6)
    sphere = ROI("sphere", "sphere", centre_mm=centre, rayon_mm=9.0)
    masque = sphere.masque(scanner)
    assert masque.sum() > 20 and masque.any(axis=(1, 2)).sum() >= 2
    contours = [points for _z, points in contours_du_masque(scanner, masque)]
    assert np.array_equal(voxels_relus(scanner, contours), masque)


def test_un_trou_dans_une_roi_par_seuil_reste_un_trou(scanner):
    masque = np.zeros(scanner.donnees.shape[1:], dtype=bool)
    masque[2, 4:14, 4:16] = True
    masque[2, 7:10, 8:11] = False
    contours = contours_du_masque(scanner, masque)
    assert len(contours) == 2
    assert np.array_equal(voxels_relus(scanner, [p for _z, p in contours]), masque)


def test_le_rtstruct_se_relit_avec_le_patient_et_les_images(tmp_path, images, scanner):
    coin = scanner.vers_patient(3, 3, 1)
    autre = scanner.vers_patient(12, 10, 1)
    rectangle = ROI(
        "fond", "rectangle", "axial", 1, np.vstack((coin, autre)), couleur=(255, 0, 0)
    )
    sphere = ROI(
        "lesion", "sphere", centre_mm=scanner.vers_patient(15, 12, 3), rayon_mm=7.0
    )
    vide = ROI("loin", "sphere", centre_mm=np.array([900.0, 0, 0]), rayon_mm=1.0)
    chemin = ecrire_rtstruct(
        tmp_path / "rs.dcm", [rectangle, sphere, vide], scanner, entetes=images
    )

    relu = pydicom.dcmread(chemin)
    assert relu.Modality == "RTSTRUCT"
    assert relu.file_meta.MediaStorageSOPClassUID == relu.SOPClassUID
    assert (relu.PatientName, relu.PatientID) == (NOM, ID_PATIENT)
    assert relu.StudyInstanceUID == ETUDE
    assert relu.FrameOfReferenceUID == REPERE
    assert [r.ROIName for r in relu.StructureSetROISequence] == [
        "fond",
        "lesion",
        "loin",
    ]
    references = relu.ReferencedFrameOfReferenceSequence[0]
    serie = references.RTReferencedStudySequence[0].RTReferencedSeriesSequence[0]
    assert serie.SeriesInstanceUID == images[0].SeriesInstanceUID
    assert len(serie.ContourImageSequence) == len(images)

    # Chaque contour désigne l'image de sa coupe.
    par_uid = {str(j.SOPInstanceUID): float(j.ImagePositionPatient[2]) for j in images}
    for contour in relu.ROIContourSequence[0].ContourSequence:
        uid = contour.ContourImageSequence[0].ReferencedSOPInstanceUID
        assert float(contour.ContourData[2]) == pytest.approx(par_uid[uid])
    assert "ContourSequence" not in relu.ROIContourSequence[2]

    structures = lire_structures(relu)
    assert structures[0].couleur == (255, 0, 0)
    for roi, structure in zip((rectangle, sphere), structures[:2], strict=False):
        assert np.array_equal(
            voxels_relus(scanner, structure.contours), roi.masque(scanner)
        )


def test_sans_entetes_le_rtstruct_garde_le_repere(tmp_path, scanner):
    sphere = ROI("s", "sphere", centre_mm=scanner.vers_patient(10, 10, 2), rayon_mm=5)
    relu = pydicom.dcmread(ecrire_rtstruct(tmp_path / "rs.dcm", [sphere], scanner))
    assert relu.FrameOfReferenceUID == scanner.cadre_reference
    assert relu.PatientID == ""
    assert "RTReferencedStudySequence" not in relu.ReferencedFrameOfReferenceSequence[0]


def test_le_rtstruct_refuse_une_image_sans_position(tmp_path, scanner):
    scanner.geometrie_connue = False
    with pytest.raises(ValueError, match="position"):
        ecrire_rtstruct(tmp_path / "rs.dcm", [ROI("s", "seuil")], scanner)
    with pytest.raises(ValueError, match="Aucune ROI"):
        ecrire_rtstruct(tmp_path / "rs.dcm", [], scanner)


# --- Mesures gardées dans la page ---------------------------------------------------------


def test_les_mesures_se_relisent_a_l_identique(scanner):
    rois = [
        ROI(
            "r",
            "polygone",
            "coronal",
            4,
            np.array([[0, 4, 100.0], [5, 4, 110], [9, 4, 102]]),
        ),
        ROI(
            "s",
            "seuil",
            seuil_bas=-900.0,
            graine_mm=np.array([1.0, 2, 105]),
            dans=ROI("b", "sphere", centre_mm=np.zeros(3), rayon_mm=30.0),
            couleur=(1, 2, 3),
        ),
    ]
    profils = [profil(scanner, (0, 0, 100), (10, 20, 110), nom="diagonale")]
    annotations = [
        AnnotationImage("fleche", "axial", 2, np.array([[0, 0, 110.0], [5, 5, 110]])),
        AnnotationImage("texte", "sagittal", 1, np.array([[0, 1, 2.0]]), "à voir"),
    ]
    gardees = mesures_dicom(rois, profils, annotations, cadre_reference=REPERE)
    texte = gardees.model_dump_json()
    rois_relues, profils_relus, annotations_relues = lire_mesures_dicom(
        MesuresDicom.model_validate_json(texte)
    )
    assert [r.vers_dict() for r in rois_relues] == [r.vers_dict() for r in rois]
    assert [p.nom for p in profils_relus] == ["diagonale"]
    assert np.allclose(profils_relus[0].arrivee_mm, (10, 20, 110))
    assert [a.vers_dict() for a in annotations_relues] == [
        a.vers_dict() for a in annotations
    ]
    assert isinstance(profils_relus[0], DefinitionProfil)


def test_des_mesures_appartiennent_a_un_repere_ou_a_une_serie():
    with pytest.raises(ValidationError, match="soit à un repère"):
        MesuresDicom()
    with pytest.raises(ValidationError, match="soit à un repère"):
        MesuresDicom(cadre_reference="1.2", serie="ct")
    with pytest.raises(ValidationError, match="absente de l'onglet"):
        OngletDicom(id="d", type="dicom", mesures=[MesuresDicom(serie="ct")])
    with pytest.raises(ValidationError, match="plusieurs fois"):
        OngletDicom(
            id="d",
            type="dicom",
            mesures=[MesuresDicom(cadre_reference="1.2")] * 2,
        )


def test_une_page_au_format_6_garde_son_onglet_dicom_sans_mesures():
    texte = """{
      "version_schema": 6, "id": "2026-11-01_cq_0001", "titre": "CQ",
      "date_mesure": "2026-11-01T10:00:00+01:00", "date_saisie": "2026-11-01T10:00:00+01:00",
      "auteur": "G.", "onglets": [{"id": "d", "type": "dicom", "titre": "DICOM"}]
    }"""
    onglet = depuis_json(texte).onglets[0]
    assert isinstance(onglet, OngletDicom)
    assert onglet.mesures == ()
