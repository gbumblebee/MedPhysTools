"""Fabrique un cahier de démonstration : une seule page qui montre tout ce que sait faire MedPhysNotebook.

Toutes les valeurs, toutes les images et tous les fichiers sont fictifs : un fantôme cylindrique
de synthèse remplace le patient. Le cahier sert à découvrir le logiciel en quelques minutes,
onglet par onglet ; il ne sert à aucun contrôle réel.

Usage, depuis le dossier Notebook :

    uv run python docs/tutoriel/cahier_vitrine.py                 # crée ~/Visite_guidee
    uv run python docs/tutoriel/cahier_vitrine.py /chemin/Visite  # ou là où l'on veut

Puis ouvrir ce dossier dans MedPhysNotebook : `uv run medphysnotebook ~/Visite_guidee`,
ou Fichier > Ouvrir une archive…. Le parcours est décrit dans visite_guidee.md.
"""

import sys
import tempfile
from collections.abc import Callable, Mapping
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd
from matplotlib.figure import Figure
from matplotlib.patches import Polygon, Rectangle
from pydicom.dataset import FileDataset, FileMetaDataset
from pydicom.uid import (
    CTImageStorage,
    ExplicitVRLittleEndian,
    RTDoseStorage,
    generate_uid,
)

from medphystools import Archive
from medphystools.ajustements import (
    MODELES,
    creer_ajustement,
    creer_courbe,
    creer_indicateur,
    lire_points,
)
from medphystools.calculs import creer_resultat
from medphystools.dicom import importer_series
from medphystools.gabarit import creer_gabarit
from medphystools.incertitudes import Composante, repetitions
from medphystools.outils_image import ROI
from medphystools.page import (
    Annotation,
    AnnotationEnregistree,
    ColonneDate,
    ColonneIncertitude,
    ColonneNumerique,
    Grandeur,
    Identifiant,
    MesuresDicom,
    OngletAjustements,
    OngletDicom,
    OngletDonnees,
    OngletGraphes,
    OngletNotes,
    Page,
    PhotoAnnotee,
    ProfilEnregistre,
    ReglagesGraphe,
    RoiEnregistree,
    Scalaire,
    Tableau,
)
from medphystools.rtstruct import ecrire_rtstruct
from medphystools.tableaux import DonneesTableau
from medphystools.volumes import construire_volume

PARIS = timezone(timedelta(hours=1))
DATE_MESURE = datetime(2026, 11, 20, 8, 0, tzinfo=PARIS)
AUTEUR = "Physicien fictif"
MACHINE = "chu-fictif.radiotherapie.accelerateur.fabricant-modele.0001"

# Le fantôme de synthèse : un cylindre d'eau avec un insert « os » et un insert « poumon ».
ETUDE = "1.2.826.0.1.3680043.8.498.900"
REPERE = "1.2.826.0.1.3680043.8.498.901"
PIXEL_MM = 1.25
COTE = 96  # pixels par ligne et par colonne
COUPES = 25
PAS_COUPE = 2.0  # mm
ORIGINE = (-59.375, -59.375, -24.0)  # centre du premier pixel, en mm
COUPE_CENTRALE = 12  # z = 0 mm
RAYON_FANTOME = 50.0
INSERT_OS = (25.0, 0.0)
INSERT_POUMON = (-25.0, 0.0)
RAYON_INSERT = 8.0

EXACTE = Composante(
    type="B", valeur=0.0, unite="1", source="valeur de référence, exacte"
)
CERTIFICAT_CHAMBRE = Composante(
    type="B",
    valeur=1.1,
    relative=True,
    k=2.0,
    source="certificat d'étalonnage de la chambre",
    erreur_commune="CERT-2026-042",
)


# --- Fichiers DICOM de synthèse ------------------------------------------------------------


def _jeu_dicom(classe: str, modalite: str, serie: str) -> FileDataset:
    meta = FileMetaDataset()
    meta.MediaStorageSOPClassUID = classe
    meta.MediaStorageSOPInstanceUID = generate_uid()
    meta.TransferSyntaxUID = ExplicitVRLittleEndian
    jeu = FileDataset("", {}, file_meta=meta, preamble=b"\0" * 128)
    jeu.SOPClassUID = classe
    jeu.SOPInstanceUID = meta.MediaStorageSOPInstanceUID
    jeu.StudyInstanceUID = ETUDE
    jeu.SeriesInstanceUID = serie
    jeu.FrameOfReferenceUID = REPERE
    jeu.Modality = modalite
    jeu.PatientName = "FANTOME^VISITE"
    jeu.PatientID = "FANTOME-001"
    jeu.StudyDate = DATE_MESURE.strftime("%Y%m%d")
    jeu.SeriesDate = jeu.StudyDate
    jeu.StudyDescription = "Fantôme de démonstration"
    jeu.Manufacturer = "Fabricant fictif"
    return jeu


def _pixels(jeu: FileDataset, valeurs: np.ndarray, signe: bool) -> None:
    jeu.Rows, jeu.Columns = valeurs.shape[-2:]
    jeu.SamplesPerPixel = 1
    jeu.PhotometricInterpretation = "MONOCHROME2"
    bits = valeurs.dtype.itemsize * 8
    jeu.BitsAllocated = bits
    jeu.BitsStored = bits
    jeu.HighBit = bits - 1
    jeu.PixelRepresentation = 1 if signe else 0
    jeu.PixelData = valeurs.tobytes()


def _unites_hounsfield(z_mm: float) -> np.ndarray:
    """Une coupe du fantôme en HU : air, eau, os et poumon, avec un léger bruit."""
    axe = ORIGINE[0] + PIXEL_MM * np.arange(COTE)
    x, y = np.meshgrid(axe, axe)
    hu = np.full((COTE, COTE), -1000.0)
    hu[np.hypot(x, y) <= RAYON_FANTOME] = 0.0
    hu[np.hypot(x - INSERT_OS[0], y - INSERT_OS[1]) <= RAYON_INSERT] = 900.0
    hu[np.hypot(x - INSERT_POUMON[0], y - INSERT_POUMON[1]) <= RAYON_INSERT] = -700.0
    bruit = np.random.default_rng(int(10 * z_mm) + 500).normal(0.0, 8.0, hu.shape)
    return hu + bruit


def _scanner() -> list[FileDataset]:
    serie = generate_uid()
    jeux = []
    for rang in range(COUPES):
        z = ORIGINE[2] + PAS_COUPE * rang
        jeu = _jeu_dicom(CTImageStorage, "CT", serie)
        jeu.SeriesDescription = "Scanner du fantôme"
        _pixels(jeu, np.round(_unites_hounsfield(z) + 1024).astype(np.int16), True)
        jeu.ImagePositionPatient = [ORIGINE[0], ORIGINE[1], z]
        jeu.ImageOrientationPatient = [1.0, 0.0, 0.0, 0.0, 1.0, 0.0]
        jeu.PixelSpacing = [PIXEL_MM, PIXEL_MM]
        jeu.SliceThickness = PAS_COUPE
        jeu.InstanceNumber = rang + 1
        jeu.RescaleSlope = 1.0
        jeu.RescaleIntercept = -1024.0
        jeu.RescaleType = "HU"
        jeu.KVP = 120
        jeux.append(jeu)
    return jeux


def _dose() -> FileDataset:
    """Une dose de 2 Gy en plateau autour du centre, sur une grille plus grossière que l'image."""
    pas = 4.0
    origine = (-56.0, -56.0, -18.0)
    x = origine[0] + pas * np.arange(29)
    z = origine[2] + pas * np.arange(10)
    zz, yy, xx = np.meshgrid(z, x, x, indexing="ij")
    rayon = np.sqrt(xx**2 + yy**2 + (1.5 * zz) ** 2)
    dose_gy = 2.0 * np.exp(-((rayon / 24.0) ** 4)) + 0.05
    echelle = 1e-5
    jeu = _jeu_dicom(RTDoseStorage, "RTDOSE", generate_uid())
    jeu.SeriesDescription = "Dose du plan fictif"
    _pixels(jeu, np.round(dose_gy / echelle).astype(np.uint32), False)
    jeu.NumberOfFrames = len(z)
    jeu.ImagePositionPatient = list(origine)
    jeu.ImageOrientationPatient = [1.0, 0.0, 0.0, 0.0, 1.0, 0.0]
    jeu.PixelSpacing = [pas, pas]
    jeu.GridFrameOffsetVector = [float(pas * k) for k in range(len(z))]
    jeu.FrameIncrementPointer = 0x3004000C
    jeu.DoseGridScaling = echelle
    jeu.DoseUnits = "GY"
    jeu.DoseType = "PHYSICAL"
    jeu.DoseSummationType = "PLAN"
    return jeu


def _rois_du_plan() -> list[ROI]:
    """Les structures du plan fictif, tracées avec les outils du visualiseur."""
    return [
        ROI(
            "Contour_externe",
            "seuil",
            seuil_bas=-500.0,
            graine_mm=np.array([0.0, 0.0, 0.0]),
            couleur=(0, 200, 0),
        ),
        ROI(
            "PTV",
            "sphere",
            centre_mm=np.array([0.0, 0.0, 0.0]),
            rayon_mm=18.0,
            couleur=(255, 0, 0),
        ),
        ROI(
            "Insert_os",
            "seuil",
            seuil_bas=500.0,
            couleur=(255, 220, 120),
        ),
    ]


def ecrire_series_dicom(dossier: Path) -> list[Path]:
    """Écrit le scanner, la dose et les structures (RTSTRUCT) du fantôme."""
    dossier.mkdir(parents=True, exist_ok=True)
    scanner = _scanner()
    chemins = []
    for rang, jeu in enumerate(scanner):
        chemin = dossier / f"CT_{rang:02d}.dcm"
        jeu.save_as(chemin, enforce_file_format=True)
        chemins.append(chemin)
    chemin_dose = dossier / "RTDOSE.dcm"
    _dose().save_as(chemin_dose, enforce_file_format=True)
    chemins.append(chemin_dose)
    volume = construire_volume(scanner)
    chemins.append(
        ecrire_rtstruct(
            dossier / "RTSTRUCT.dcm",
            _rois_du_plan(),
            volume,
            entetes=scanner,
            libelle="Plan fictif",
        )
    )
    return chemins


# --- Photo, pièce jointe et fichier brut ---------------------------------------------------


def _photo_du_montage(chemin: Path) -> Path:
    """Un schéma du montage, qui tient lieu de photo prise sur place."""
    figure = Figure(figsize=(6.4, 4.0), dpi=100)
    axes = figure.subplots()
    axes.set_xlim(0, 64)
    axes.set_ylim(0, 40)
    axes.set_axis_off()
    axes.add_patch(Rectangle((2, 2), 60, 36, color="#2d2d2d"))
    axes.add_patch(Polygon([[24, 38], [40, 38], [36, 30], [28, 30]], color="#9a9a9a"))
    axes.add_patch(Rectangle((12, 4), 40, 18, color="#3f7fbf", alpha=0.85))
    axes.add_patch(Rectangle((31, 12), 2, 9, color="#f2c14e"))
    axes.plot([32, 32], [30, 4], ls="--", color="#ffd75e", lw=1)
    axes.text(
        32, 1, "Cuve à eau (schéma fictif)", color="white", ha="center", fontsize=9
    )
    figure.savefig(chemin, facecolor="#2d2d2d")
    return chemin


def _certificat(chemin: Path) -> Path:
    """Un faux certificat d'étalonnage, en PDF, pour la pièce jointe."""
    figure = Figure(figsize=(8.27, 11.69))
    lignes = [
        "CERTIFICAT D'ÉTALONNAGE — DOCUMENT FICTIF",
        "",
        "Chambre d'ionisation : modèle fictif, n° 1234",
        "Facteur d'étalonnage N_D,w = 5,402 × 10⁻² Gy/nC",
        "Incertitude élargie (k = 2) : 1,1 %",
        "Certificat n° CERT-2026-042",
        "",
        "Ce document sert seulement à la démonstration de MedPhysNotebook.",
    ]
    for rang, ligne in enumerate(lignes):
        figure.text(0.1, 0.9 - 0.04 * rang, ligne, fontsize=12)
    figure.savefig(chemin)
    return chemin


def _export_electrometre(chemin: Path) -> Path:
    chemin.write_text(
        "horodatage,lecture_nC\n"
        "2026-11-20T08:12:03,20.112\n2026-11-20T08:12:41,20.105\n"
        "2026-11-20T08:13:20,20.118\n2026-11-20T08:13:58,20.109\n"
        "2026-11-20T08:14:37,20.115\n",
        encoding="utf-8",
    )
    return chemin


# --- Contenu de la page --------------------------------------------------------------------


def _scalaires() -> tuple:
    lectures = (20.112, 20.105, 20.118, 20.109, 20.115)
    moyenne, type_a = repetitions(lectures, "nC")
    return (
        Scalaire(
            nom="M",
            valeur=moyenne,
            unite="nC",
            composantes=(
                type_a,
                Composante(type="B", valeur=0.2, relative=True, source="électromètre"),
            ),
            repetitions=lectures,
            commentaire="Lecture de l'électromètre, répétée cinq fois",
        ),
        Scalaire(
            nom="T",
            valeur=294.65,
            unite="K",
            composantes=(
                Composante(
                    type="B",
                    valeur=0.3,
                    unite="K",
                    loi="rectangulaire",
                    source="thermomètre",
                ),
            ),
            commentaire="Température de l'eau (21,5 °C)",
        ),
        Scalaire(
            nom="P",
            valeur=1008.2,
            unite="hPa",
            composantes=(
                Composante(type="B", valeur=0.5, unite="hPa", source="baromètre"),
            ),
        ),
        Scalaire(
            nom="T0",
            valeur=293.15,
            unite="K",
            composantes=(EXACTE.model_copy(update={"unite": "K"}),),
        ),
        Scalaire(
            nom="P0",
            valeur=1013.25,
            unite="hPa",
            composantes=(EXACTE.model_copy(update={"unite": "hPa"}),),
        ),
        Scalaire(
            nom="N_Dw",
            valeur=5.402e-2,
            unite="Gy/nC",
            composantes=(CERTIFICAT_CHAMBRE,),
            commentaire="Facteur d'étalonnage de la chambre",
        ),
        Scalaire(
            nom="T12_Tc",
            valeur=6.0067,
            unite="h",
            composantes=(
                Composante(type="B", valeur=0.001, unite="h", source="table nucléaire"),
            ),
            commentaire="Période du Tc-99m, valeur tabulée",
        ),
        Identifiant(nom="chambre", valeur="1243", commentaire="Numéro de série"),
        Identifiant(nom="lot_source", valeur="007"),
    )


def _rendement() -> tuple[Tableau, dict]:
    profondeur = [0.5, 1.0, 1.5, 2.0, 3.0, 4.0, 5.0, 7.5, 10.0, 15.0, 20.0, 25.0]
    dose = [72.1, 94.0, 99.6, 100.0, 97.1, 93.3, 89.4, 79.6, 67.2, 51.5, 39.1, 29.8]
    tableau = Tableau(
        nom="rendement",
        fichier="brut/rendement.csv",
        commentaire="Rendement en profondeur, champ 10 × 10 cm², 6 MV (fictif)",
        colonnes=(
            ColonneNumerique(
                nom="profondeur",
                unite="cm",
                composantes=(
                    Composante(
                        type="B", valeur=0.05, unite="cm", source="positionnement"
                    ),
                ),
            ),
            ColonneNumerique(
                nom="dose", unite="%", commentaire="Normalisée au maximum"
            ),
            ColonneIncertitude(
                nom="u_dose",
                composante_de="dose",
                type="A",
                unite="%",
                ddl=2,
                source="répétabilité sur trois mesures, point par point",
            ),
        ),
    )
    incertitudes = [0.4, 0.3, 0.2, 0.2, 0.2, 0.2, 0.2, 0.2, 0.2, 0.2, 0.3, 0.3]
    return tableau, {"profondeur": profondeur, "dose": dose, "u_dose": incertitudes}


def _profil() -> tuple[Tableau, dict]:
    position = np.arange(-20.0, 20.01, 1.25)
    rng = np.random.default_rng(42)
    dose = 100.0 * np.exp(-((position - 0.4) ** 2) / (2 * 4.6**2)) + rng.normal(
        0.0, 0.6, position.size
    )
    tableau = Tableau(
        nom="profil",
        fichier="brut/profil.csv",
        commentaire="Profil d'un petit champ de 1 cm, au film (fictif)",
        colonnes=(
            ColonneNumerique(
                nom="position",
                unite="mm",
                composantes=(
                    Composante(
                        type="B", valeur=0.2, unite="mm", source="numérisation du film"
                    ),
                ),
            ),
            ColonneNumerique(
                nom="dose",
                unite="%",
                composantes=(
                    Composante(type="B", valeur=0.6, unite="%", source="bruit du film"),
                ),
            ),
        ),
    )
    return tableau, {
        "position": position.round(2).tolist(),
        "dose": dose.round(2).tolist(),
    }


def _decroissance() -> tuple[Tableau, dict]:
    heures = [0.0, 1.0, 2.0, 3.0, 5.0, 7.0, 10.0, 24.0]
    comptages = [round(25000 * 2 ** (-h / 6.02)) for h in heures]
    rng = np.random.default_rng(3)
    comptages = [int(n + rng.normal(0, np.sqrt(n))) for n in comptages]
    dates = [(DATE_MESURE + timedelta(hours=h)).isoformat() for h in heures]
    tableau = Tableau(
        nom="source",
        fichier="brut/source.csv",
        commentaire="Comptages d'une source de Tc-99m au cours de la journée",
        colonnes=(
            ColonneDate(nom="heure", commentaire="Date et heure de chaque comptage"),
            ColonneNumerique(
                nom="t",
                unite="h",
                commentaire="Temps écoulé",
                composantes=(
                    Composante(type="B", valeur=0.005, unite="h", source="horloge"),
                ),
            ),
            ColonneNumerique(nom="N", unite="1"),
            ColonneIncertitude(
                nom="u_N",
                composante_de="N",
                type="B",
                unite="1",
                source="statistique de Poisson",
                formule="sqrt(N)",
            ),
        ),
    )
    return tableau, {"heure": dates, "t": heures, "N": comptages}


def _carte_de_dose() -> tuple[Tableau, dict]:
    axe = np.arange(-6.0, 6.01, 1.0)
    x, y = np.meshgrid(axe, axe)
    dose = 2.0 * np.exp(-((np.hypot(x, y) / 5.0) ** 4))
    tableau = Tableau(
        nom="carte",
        fichier="brut/carte.csv",
        commentaire="Dose mesurée sur une matrice de détecteurs (fictif)",
        colonnes=(
            ColonneNumerique(
                nom="x",
                unite="cm",
                composantes=(
                    Composante(
                        type="B",
                        valeur=0.01,
                        unite="cm",
                        source="position du détecteur",
                    ),
                ),
            ),
            ColonneNumerique(
                nom="y",
                unite="cm",
                composantes=(
                    Composante(
                        type="B",
                        valeur=0.01,
                        unite="cm",
                        source="position du détecteur",
                    ),
                ),
            ),
            ColonneNumerique(
                nom="dose",
                unite="Gy",
                composantes=(
                    Composante(
                        type="B",
                        valeur=1.5,
                        relative=True,
                        source="étalonnage de la matrice",
                    ),
                ),
            ),
        ),
    )
    return tableau, {
        "x": x.ravel().tolist(),
        "y": y.ravel().tolist(),
        "dose": dose.ravel().round(4).tolist(),
    }


TEXTE_BIENVENUE = """# Bienvenue dans la visite guidée
Cette page est un contrôle qualité fictif : elle rassemble, sur une seule page, tout ce qu'une page de MedPhysNotebook peut contenir. Parcourez les onglets de gauche à droite.

## Ce que montre chaque onglet
- Mesures : des grandeurs avec leur unité et leur budget d'incertitude ; M est la moyenne de cinq lectures.
- Tableaux : des colonnes numériques, des dates, des identifiants et une incertitude calculée par formule, sqrt(N).
- Calculs : des formules sur les grandeurs, avec propagation des incertitudes.
- Rendement : un graphe avec des indicateurs (maximum, intégrale).
- Profil : un ajustement gaussien et sa largeur à mi-hauteur.
- Décroissance : un ajustement de période radioactive.
- Carte 3D : une surface tracée à partir de trois colonnes.
- Images DICOM : scanner du fantôme, dose superposée, structures RTSTRUCT, ROI, profil et annotations.
- Fichiers : un fichier brut et une pièce jointe (certificat PDF).

## Une équation et des tags
La dose dans l'eau vaut $D_w = M \\, k_{TP} \\, N_{D,w}$, avec $k_{TP} = \\frac{T}{T_0} \\frac{P_0}{P}$.

Ici : M = {{M}}, k_TP = {{kTP}}, donc D_w = {{D_w}}.
La période ajustée vaut {{fit_source.T12}}, pour {{T12_Tc}} dans les tables (écart : {{ecart_T12}}).

Le texte ne garde que les tags : les valeurs se recalculent à l'affichage et suivent les corrections.

## Et aussi
- Onglet Historique : création, ajouts, validation, puis une correction avec son motif.
- Menu de la page : export PDF du cahier, export LaTeX des valeurs, création d'un gabarit.
"""


def _lire(archive: Archive, identifiant: str) -> Callable[[str], pd.DataFrame]:
    return lambda nom: archive.lire_tableau(identifiant, nom)


def _ajouter(
    archive: Archive,
    page: Page,
    *grandeurs: Grandeur,
    tableaux: Mapping[str, DonneesTableau] | None = None,
    **champs: object,
) -> Page:
    """Ajoute des grandeurs, change d'autres champs (onglets…) puis enregistre la page."""
    page = page.model_copy(update={"mesures": (*page.mesures, *grandeurs), **champs})
    archive.modifier_page(page, tableaux=tableaux)
    return archive.lire_page(page.id)


def creer_cahier_vitrine(destination: str | Path) -> tuple[Path, str]:
    """Crée l'archive de la visite guidée ; renvoie son dossier et l'identifiant de la page."""
    destination = Path(destination).expanduser()
    archive = Archive.creer(destination, "CHU fictif", AUTEUR, date(2026, 11, 1))
    archive.declarer_machine(MACHINE)
    travail = Path(tempfile.mkdtemp(prefix="visite_guidee_"))

    # 1. La page : mesures, tableaux et notes.
    rendement, donnees_rendement = _rendement()
    profil, donnees_profil = _profil()
    source, donnees_source = _decroissance()
    carte, donnees_carte = _carte_de_dose()
    scalaires = _scalaires()
    identifiant = archive.nouvel_identifiant(DATE_MESURE, "visite guidee")
    archive.creer_page(
        Page(
            id=identifiant,
            titre="Visite guidée de MedPhysNotebook",
            description="Page de démonstration : toutes les valeurs sont fictives.",
            date_mesure=DATE_MESURE,
            date_saisie=DATE_MESURE + timedelta(hours=3),
            auteur=AUTEUR,
            machine=MACHINE,
            equipements=("chambre 1243", "électromètre fictif"),
            tags=("demonstration", "dosimetrie", "CQ"),
            mesures=(*scalaires, rendement, profil, source, carte),
            onglets=(
                OngletNotes(id="bienvenue", type="notes", titre="Bienvenue", texte=""),
                OngletDonnees(
                    id="mesures",
                    type="scalaires",
                    titre="Mesures",
                    grandeurs=tuple(g.nom for g in scalaires),
                ),
                OngletDonnees(
                    id="tableaux",
                    type="tableau",
                    titre="Tableaux",
                    grandeurs=("rendement", "profil", "source", "carte"),
                ),
            ),
        ),
        tableaux={
            "rendement": donnees_rendement,
            "profil": donnees_profil,
            "source": donnees_source,
            "carte": donnees_carte,
        },
    )
    page = archive.lire_page(identifiant)
    lire = _lire(archive, identifiant)

    # 2. Ajustements, courbes et indicateurs.
    points = lire_points(page, "profil", "position", "dose", lire)
    fit_profil, _ = creer_ajustement(
        points,
        "fit_profil",
        MODELES["gaussienne"].formule,
        "gaussienne",
        depart={"A": 100.0, "m": 0.0, "s": 5.0},
    )
    courbe_profil, donnees_courbe_profil = creer_courbe(fit_profil)
    points = lire_points(page, "source", "t", "N", lire)
    fit_source, _ = creer_ajustement(
        points,
        "fit_source",
        MODELES["decroissance"].formule,
        "decroissance",
        depart={"A": 25000.0, "T12": 6.0},
    )
    courbe_source, donnees_courbe_source = creer_courbe(fit_source)
    page = _ajouter(
        archive,
        page,
        fit_profil,
        courbe_profil,
        fit_source,
        courbe_source,
        tableaux={
            courbe_profil.nom: donnees_courbe_profil,
            courbe_source.nom: donnees_courbe_source,
        },
    )
    fwhm = creer_indicateur(
        page,
        "largeur_profil",
        "largeur_mi_hauteur",
        "ajustement",
        "profil",
        "position",
        "dose",
        lire,
        ajustement=fit_profil,
        commentaire="Largeur à mi-hauteur du champ",
    ).model_copy(update={"afficher": True})
    maximum = creer_indicateur(
        page,
        "R100",
        "maximum",
        "points",
        "rendement",
        "profondeur",
        "dose",
        lire,
        commentaire="Profondeur du maximum de dose",
    ).model_copy(update={"afficher": True})
    integrale = creer_indicateur(
        page,
        "aire_rendement",
        "integrale",
        "points",
        "rendement",
        "profondeur",
        "dose",
        lire,
        de=0.5,
        a=10.0,
    )
    page = _ajouter(
        archive,
        page,
        fwhm,
        maximum,
        integrale,
        onglets=(
            *page.onglets,
            OngletGraphes(
                id="graphe_rendement",
                type="graphes",
                titre="Rendement",
                reglages=ReglagesGraphe(
                    tableau="rendement", x="profondeur", y=("dose",)
                ),
                indicateurs=("R100", "aire_rendement"),
            ),
            OngletAjustements(
                id="ajustement_profil",
                type="ajustements",
                titre="Profil",
                grandeurs=("fit_profil", "fit_profil_courbe", "largeur_profil"),
            ),
            OngletAjustements(
                id="ajustement_source",
                type="ajustements",
                titre="Décroissance",
                grandeurs=("fit_source", "fit_source_courbe"),
            ),
            OngletGraphes(
                id="graphe_carte",
                type="graphes",
                titre="Carte 3D",
                reglages=ReglagesGraphe(
                    tableau="carte",
                    mode="3d",
                    x="x",
                    y=("y",),
                    z="dose",
                    surface=True,
                    barres=False,
                ),
            ),
        ),
    )

    # 3. Calculs : résultats figés, avec leur budget d'incertitude.
    calculs = []
    for nom, formule, unite, commentaire in (
        ("kTP", "T / T0 * P0 / P", "", "Correction de température et de pression"),
        ("D_w", "M * kTP * N_Dw", "", "Dose absorbée dans l'eau"),
        (
            "ecart_T12",
            "fit_source.T12 / T12_Tc - 1",
            "%",
            "Écart de la période ajustée à la période tabulée",
        ),
        (
            "N_8h",
            "decroissance(source.N, T12_Tc, '2026-11-20T08:00:00+01:00', source.heure)",
            "",
            "Comptages ramenés à 8 h",
        ),
        (
            "pente",
            "derivee(rendement.dose, rendement.profondeur)",
            "",
            "Pente du rendement",
        ),
    ):
        resultat = creer_resultat(page, nom, formule, lire, unite, commentaire)
        page = page.model_copy(update={"mesures": (*page.mesures, resultat)})
        calculs.append(nom)
    page = page.model_copy(
        update={
            "onglets": (
                *page.onglets,
                OngletDonnees(
                    id="calculs",
                    type="calculs",
                    titre="Calculs",
                    grandeurs=tuple(calculs),
                ),
            )
        }
    )
    archive.modifier_page(page)
    page = archive.lire_page(identifiant)

    # 4. Le DICOM : scanner, dose et structures du même repère, avec des mesures tracées.
    series = importer_series(
        archive,
        ecrire_series_dicom(travail / "dicom"),
        mode="fantome",
        noms_pris=[g.nom for g in page.mesures],
    )
    noms = {"CT": "scanner", "RTDOSE": "dose", "RTSTRUCT": "structures"}
    fichiers_dicom = [
        f.model_copy(update={"nom": noms[f.dicom.modalite]}) for f in series.fichiers
    ]
    z0 = ORIGINE[2] + PAS_COUPE * COUPE_CENTRALE
    mesures_dicom = MesuresDicom(
        cadre_reference=REPERE,
        rois=(
            RoiEnregistree(
                nom="ROI_os",
                forme="ellipse",
                plan="axial",
                indice=COUPE_CENTRALE,
                points_mm=(
                    (INSERT_OS[0] - 6, INSERT_OS[1] - 6, z0),
                    (INSERT_OS[0] + 6, INSERT_OS[1] + 6, z0),
                ),
                couleur=(255, 160, 0),
            ),
            RoiEnregistree(
                nom="ROI_eau",
                forme="rectangle",
                plan="axial",
                indice=COUPE_CENTRALE,
                points_mm=((-8.0, 18.0, z0), (8.0, 32.0, z0)),
            ),
            RoiEnregistree(
                nom="Sphere_centre",
                forme="sphere",
                centre_mm=(0.0, 0.0, 0.0),
                rayon_mm=10.0,
                couleur=(200, 0, 255),
            ),
        ),
        profils=(
            ProfilEnregistre(
                nom="profil_gauche_droite",
                depart_mm=(-55.0, 0.0, z0),
                arrivee_mm=(55.0, 0.0, z0),
            ),
        ),
        annotations=(
            AnnotationEnregistree(
                forme="fleche",
                plan="axial",
                indice=COUPE_CENTRALE,
                points_mm=((-45.0, -35.0, z0), (-28.0, -5.0, z0)),
                texte="Insert poumon",
            ),
            AnnotationEnregistree(
                forme="texte",
                plan="axial",
                indice=COUPE_CENTRALE,
                points_mm=((-50.0, 45.0, z0),),
                texte="Coupe centrale, z = 0 mm",
            ),
        ),
    )

    # 5. Fichier brut, pièce jointe et photo annotée.
    export = archive.importer_copie(
        _export_electrometre(travail / "export_electrometre.csv"),
        "export_electrometre",
        "csv",
    )
    certificat = archive.importer_piece_jointe(
        identifiant, _certificat(travail / "certificat.pdf"), "certificat.pdf"
    ).model_copy(
        update={"identifiant": "certificat", "commentaire": "Certificat d'étalonnage"}
    )
    photo = archive.importer_piece_jointe(
        identifiant, _photo_du_montage(travail / "montage.png"), "montage.png"
    ).model_copy(update={"commentaire": "Montage en cuve à eau"})
    onglets = tuple(
        o.model_copy(
            update={
                "texte": TEXTE_BIENVENUE,
                "photos": (
                    PhotoAnnotee(
                        chemin=photo.chemin,
                        legende="Le montage (schéma fictif)",
                        annotations=(
                            Annotation(
                                forme="fleche",
                                points=((0.75, 0.25), (0.52, 0.55)),
                                texte="Chambre d'ionisation",
                            ),
                            Annotation(
                                forme="rectangle",
                                points=((0.17, 0.42), (0.83, 0.92)),
                                texte="Cuve à eau",
                            ),
                        ),
                    ),
                ),
            }
        )
        if o.id == "bienvenue"
        else o
        for o in page.onglets
    )
    page = _ajouter(
        archive,
        page,
        *fichiers_dicom,
        export,
        pieces_jointes=(photo, certificat),
        onglets=(
            *onglets,
            OngletDicom(
                id="images",
                type="dicom",
                titre="Images DICOM",
                grandeurs=tuple(f.nom for f in fichiers_dicom),
                mesures=(mesures_dicom,),
            ),
            OngletDonnees(
                id="fichiers",
                type="fichiers",
                titre="Fichiers",
                grandeurs=("export_electrometre",),
            ),
        ),
    )

    # 6. Validation, puis une correction motivée : tout se relit dans l'Historique.
    archive.valider_page(identifiant)
    page = archive.lire_page(identifiant)
    corrigee = tuple(
        g.model_copy(update={"valeur": "1234"}) if g.nom == "chambre" else g
        for g in page.mesures
    )
    archive.modifier_page(
        page.model_copy(update={"mesures": corrigee}),
        motif="Numéro de série de la chambre mal recopié (1243 au lieu de 1234)",
    )

    # 7. Un gabarit tiré de la page, pour en créer d'autres sur le même modèle.
    archive.enregistrer_gabarit(
        creer_gabarit(
            archive.lire_page(identifiant),
            "visite",
            ["M", "T", "P", "N_Dw", "rendement"],
            description="Gabarit de démonstration",
        )
    )
    return destination, identifiant


if __name__ == "__main__":
    cible = Path(sys.argv[1]) if len(sys.argv) > 1 else Path.home() / "Visite_guidee"
    dossier, page_creee = creer_cahier_vitrine(cible)
    print(f"Cahier créé : {dossier}")
    print(f"Page : {page_creee}")
    print("Ouvrir ce dossier dans MedPhysNotebook pour commencer la visite.")
