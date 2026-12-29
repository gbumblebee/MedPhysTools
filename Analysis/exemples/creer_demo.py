"""Fabrique l'exemple complet de MedPhysAnalysis : un cahier de démonstration et ses scripts.

Toutes les valeurs, images et séries DICOM sont fictives. L'exemple montre tout ce que sait
faire MedPhysAnalysis : entrées du cahier (mesures, identifiants, tableaux, séries DICOM,
une valeur par page), paramètres (choix, nombres, exclusion de points, choix de coupe),
résultats (grandeurs, tableaux, graphes 2D et 3D, figures libres, images 2D et 3D, vues
DICOM avec ROI, contrôles), suivi de constance et rapport LaTeX.

Usage, depuis le dossier Analysis :

    uv run python exemples/creer_demo.py                  # crée ~/Demo_MedPhysAnalysis
    uv run python exemples/creer_demo.py /chemin/Demo     # ou là où l'on veut

Le dossier contient `archive/` (à ouvrir dans MedPhysAnalysis et dans MedPhysNotebook) et
`analysis_scripts/` (le dossier des scripts). Puis :

    uv run medphysanalysis ~/Demo_MedPhysAnalysis/archive ~/Demo_MedPhysAnalysis/analysis_scripts
"""

from __future__ import annotations

import shutil
import sys
import tempfile
from collections.abc import Callable
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import numpy as np
from medphystools import Archive
from medphystools.dicom import importer_series
from medphystools.gabarit import creer_gabarit
from medphystools.incertitudes import Composante
from medphystools.page import (
    ColonneIdentifiant,
    ColonneIncertitude,
    ColonneNumerique,
    Identifiant,
    OngletNotes,
    Page,
    Scalaire,
    Tableau,
)
from pydicom.dataset import FileDataset, FileMetaDataset
from pydicom.uid import CTImageStorage, ExplicitVRLittleEndian, generate_uid

PARIS = timezone(timedelta(hours=1))
SCRIPTS = Path(__file__).parent / "analysis_scripts"
HISTORIQUE = Path(__file__).parent / "historique_activimetre.csv"
MACHINE_ACTIVIMETRE = "chu-demo.medecine-nucleaire.activimetre.fictif-a1.0001"
MACHINE_SCANNER = "chu-demo.radiologie.scanner.fictif-ct.0002"
MACHINE_LINAC = "chu-demo.radiotherapie.accelerateur.fictif-l1.0003"
PERIODE_TC99M_H = 6.0067

CERTIFICAT = Composante(
    type="B",
    valeur=1.5,
    relative=True,
    k=2.0,
    source="certificat de la source",
    erreur_commune="CERT-DEMO",
)
AFFICHEUR = Composante(
    type="B", valeur=0.05, unite="MBq", source="résolution afficheur"
)
HORLOGE = Composante(type="B", valeur=0.01, unite="h", source="horloge")


# --- Activimètre : trois contrôles de linéarité ----------------------------------------------


def _decroissance(graine: int, a0: float, aberrant: int | None) -> dict[str, list]:
    heures = [0.0, 1.0, 2.0, 3.0, 4.0, 6.0, 8.0, 10.0, 24.0]
    tirage = np.random.default_rng(graine)
    activites = []
    for rang, t in enumerate(heures):
        a = a0 * 2 ** (-t / PERIODE_TC99M_H) * (1 + tirage.normal(0, 0.003))
        if rang == aberrant:
            a *= 1.08
        activites.append(round(a, 2))
    return {
        "heure": heures,
        "activite": activites,
        "u_lecture": [round(max(0.05, 0.002 * a), 3) for a in activites],
    }


def _page_linearite(
    archive: Archive,
    quand: datetime,
    graine: int,
    a0: float,
    aberrant: int | None,
    fond: bool,
) -> str:
    mesures: list = [
        Scalaire(
            nom="T12_Tc99m",
            valeur=PERIODE_TC99M_H,
            unite="h",
            composantes=(
                Composante(type="B", valeur=0.0010, unite="h", source="DDEP"),
            ),
        ),
        Scalaire(
            nom="activite_ref",
            valeur=a0,
            unite="MBq",
            composantes=(CERTIFICAT, AFFICHEUR),
        ),
        Identifiant(nom="lot", valeur=f"LOT-{graine:03d}"),
        Tableau(
            nom="decroissance",
            fichier="brut/decroissance.csv",
            commentaire="Relevés de l'activimètre au cours de la décroissance",
            colonnes=(
                ColonneNumerique(nom="heure", unite="h", composantes=(HORLOGE,)),
                ColonneNumerique(
                    nom="activite", unite="MBq", composantes=(CERTIFICAT,)
                ),
                ColonneIncertitude(
                    nom="u_lecture",
                    composante_de="activite",
                    type="B",
                    unite="MBq",
                    source="lecture, cellule par cellule",
                ),
            ),
        ),
    ]
    if fond:
        mesures.append(
            Scalaire(
                nom="bruit_de_fond", valeur=0.02, unite="MBq", composantes=(AFFICHEUR,)
            )
        )
    identifiant = archive.nouvel_identifiant(quand, "activimetre linearite")
    page = Page(
        id=identifiant,
        titre=f"Linéarité de l'activimètre — {quand:%d/%m/%Y}",
        description="Décroissance d'une source de Tc-99m sur 24 h (valeurs fictives).",
        date_mesure=quand,
        date_saisie=quand,
        auteur="G. Démo",
        machine=MACHINE_ACTIVIMETRE,
        tags=("activimetre", "linearite", "Tc99m", "demo"),
        mesures=tuple(mesures),
        onglets=(
            OngletNotes(
                id="onglet_notes",
                type="notes",
                titre="Notes",
                texte="Source de Tc-99m dans un flacon de 10 mL, mesurée en géométrie fixe.",
            ),
        ),
    )
    archive.declarer_machine(MACHINE_ACTIVIMETRE)
    archive.creer_page(
        page, tableaux={"decroissance": _decroissance(graine, a0, aberrant)}
    )
    return identifiant


# --- Scanner : série DICOM d'un fantôme d'eau -----------------------------------------------

COTE, PIXEL_MM, COUPES, PAS_MM = 96, 2.5, 16, 5.0


def _fantome_eau(x: np.ndarray, y: np.ndarray, rang: int) -> np.ndarray:
    """Fantôme d'eau de 20 cm : un léger « cupping » et un bruit de 6 HU."""
    tirage = np.random.default_rng(100 + rang)
    rayon = np.hypot(x, y)
    hu = np.full(x.shape, -1000.0)
    dans = rayon <= 100.0
    hu[dans] = 4.0 - 6.0 * (rayon[dans] / 100.0) ** 2
    return hu + tirage.normal(0.0, 6.0, hu.shape)


# Module de linéarité : matériau, angle (°), nombre CT nominal, densité électronique.
INSERTS = (
    ("Air", 0.0, -1000.0, 0.001),
    ("PMP", 45.0, -200.0, 0.853),
    ("LDPE", 90.0, -100.0, 0.945),
    ("Polystyrène", 135.0, -35.0, 0.998),
    ("Eau", 180.0, 0.0, 1.000),
    ("Acrylique", 225.0, 120.0, 1.147),
    ("Delrin", 270.0, 340.0, 1.363),
    ("Téflon", 315.0, 990.0, 1.868),
)
# Écart simulé de chaque insert à son nominal : le Téflon sort de ±20 HU.
DERIVES_HU = (4.0, -6.0, 3.0, -2.0, 1.5, 7.0, -9.0, -27.0)


def _fantome_inserts(x: np.ndarray, y: np.ndarray, rang: int) -> np.ndarray:
    """Fantôme de 20 cm avec 8 inserts de 16 mm à 58 mm du centre, bruit de 8 HU."""
    tirage = np.random.default_rng(300 + rang)
    hu = np.full(x.shape, -1000.0)
    hu[np.hypot(x, y) <= 100.0] = 0.0
    for (_, angle, nominal, _), derive in zip(INSERTS, DERIVES_HU, strict=True):
        cx, cy = 58.0 * np.cos(np.radians(angle)), -58.0 * np.sin(np.radians(angle))
        hu[np.hypot(x - cx, y - cy) <= 8.0] = nominal + derive
    return hu + tirage.normal(0.0, 8.0, hu.shape)


def _coupes_scanner(
    dossier: Path,
    fantome: Callable[[np.ndarray, np.ndarray, int], np.ndarray] = _fantome_eau,
    cote: int = COTE,
    pixel_mm: float = PIXEL_MM,
    coupes: int = COUPES,
    description: str = "Fantôme d'eau 20 cm, 120 kV",
) -> list[Path]:
    serie, etude, repere = generate_uid(), generate_uid(), generate_uid()
    axe = (np.arange(cote) - (cote - 1) / 2) * pixel_mm
    x, y = np.meshgrid(axe, axe)
    chemins = []
    for rang in range(coupes):
        hu = fantome(x, y, rang)
        meta = FileMetaDataset()
        meta.MediaStorageSOPClassUID = CTImageStorage
        meta.MediaStorageSOPInstanceUID = generate_uid()
        meta.TransferSyntaxUID = ExplicitVRLittleEndian
        jeu = FileDataset("", {}, file_meta=meta, preamble=b"\0" * 128)
        jeu.SOPClassUID = CTImageStorage
        jeu.SOPInstanceUID = meta.MediaStorageSOPInstanceUID
        jeu.StudyInstanceUID, jeu.SeriesInstanceUID = etude, serie
        jeu.FrameOfReferenceUID = repere
        jeu.Modality = "CT"
        jeu.PatientName = "FANTOME^EAU"
        jeu.PatientID = "FANTOME-EAU"
        jeu.StudyDate = "20261210"
        jeu.SeriesDescription = description
        jeu.ImagePositionPatient = [float(axe[0]), float(axe[0]), PAS_MM * rang]
        jeu.ImageOrientationPatient = [1.0, 0.0, 0.0, 0.0, 1.0, 0.0]
        jeu.PixelSpacing = [pixel_mm, pixel_mm]
        jeu.SliceThickness = PAS_MM
        jeu.InstanceNumber = rang + 1
        jeu.RescaleSlope, jeu.RescaleIntercept, jeu.RescaleType = 1.0, -1024.0, "HU"
        jeu.KVP = 120
        valeurs = np.round(hu + 1024).astype(np.int16)
        jeu.Rows, jeu.Columns = valeurs.shape
        jeu.SamplesPerPixel = 1
        jeu.PhotometricInterpretation = "MONOCHROME2"
        jeu.BitsAllocated = jeu.BitsStored = 16
        jeu.HighBit = 15
        jeu.PixelRepresentation = 1
        jeu.PixelData = valeurs.tobytes()
        dossier.mkdir(parents=True, exist_ok=True)
        chemin = dossier / f"CT_{rang:02d}.dcm"
        jeu.save_as(chemin, enforce_file_format=True)
        chemins.append(chemin)
    return chemins


def _page_scanner(archive: Archive, dossier: Path) -> str:
    quand = datetime(2026, 12, 10, 14, 0, tzinfo=PARIS)
    identifiant = archive.nouvel_identifiant(quand, "scanner uniformite bruit")
    page = Page(
        id=identifiant,
        titre="Scanner — uniformité et bruit sur fantôme d'eau",
        description="Fantôme d'eau de 20 cm, 120 kV, coupes de 5 mm (images fictives).",
        date_mesure=quand,
        date_saisie=quand,
        auteur="G. Démo",
        machine=MACHINE_SCANNER,
        tags=("scanner", "uniformite", "bruit", "demo"),
        mesures=(
            Scalaire(
                nom="diametre_fantome",
                valeur=200.0,
                unite="mm",
                composantes=(
                    Composante(type="B", valeur=0.5, unite="mm", source="plan"),
                ),
            ),
        ),
    )
    archive.declarer_machine(MACHINE_SCANNER)
    archive.creer_page(page)
    dossier.mkdir(parents=True, exist_ok=True)
    importe = importer_series(archive, _coupes_scanner(dossier), mode="fantome")
    fichiers = [f.model_copy(update={"nom": "serie_ct"}) for f in importe.fichiers[:1]]
    page = archive.lire_page(identifiant)
    archive.modifier_page(
        page.model_copy(update={"mesures": (*page.mesures, *fichiers)})
    )
    return identifiant


def _page_linearite_hu(archive: Archive, dossier: Path) -> str:
    quand = datetime(2026, 12, 10, 15, 0, tzinfo=PARIS)
    identifiant = archive.nouvel_identifiant(quand, "scanner linearite HU")
    page = Page(
        id=identifiant,
        titre="Scanner — linéarité des nombres CT (module à inserts)",
        description="Fantôme de 20 cm à 8 inserts, 120 kV, coupes de 5 mm (images fictives).",
        date_mesure=quand,
        date_saisie=quand,
        auteur="G. Démo",
        machine=MACHINE_SCANNER,
        tags=("scanner", "nombres-CT", "HU", "demo"),
        mesures=(
            Tableau(
                nom="inserts",
                fichier="brut/inserts.csv",
                commentaire="Recopié du certificat du fantôme",
                colonnes=(
                    ColonneIdentifiant(nom="insert"),
                    ColonneNumerique(
                        nom="angle",
                        unite="deg",
                        composantes=(
                            Composante(
                                type="B",
                                valeur=0.5,
                                unite="deg",
                                source="plan du fantôme",
                            ),
                        ),
                    ),
                    ColonneNumerique(
                        nom="hu_nominal",
                        unite="HU",
                        composantes=(
                            Composante(
                                type="B", valeur=5.0, unite="HU", source="certificat"
                            ),
                        ),
                    ),
                    ColonneNumerique(
                        nom="densite_electronique",
                        unite="1",
                        composantes=(
                            Composante(
                                type="B", valeur=0.005, unite="1", source="certificat"
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )
    archive.creer_page(
        page,
        tableaux={
            "inserts": {
                "insert": [i[0] for i in INSERTS],
                "angle": [i[1] for i in INSERTS],
                "hu_nominal": [i[2] for i in INSERTS],
                "densite_electronique": [i[3] for i in INSERTS],
            }
        },
    )
    chemins = _coupes_scanner(
        dossier,
        _fantome_inserts,
        cote=200,
        pixel_mm=1.0,
        coupes=6,
        description="Module de linéarité, 120 kV",
    )
    importe = importer_series(archive, chemins, mode="fantome")
    fichiers = [
        f.model_copy(update={"nom": "serie_linearite"}) for f in importe.fichiers[:1]
    ]
    page = archive.lire_page(identifiant)
    archive.modifier_page(
        page.model_copy(update={"mesures": (*page.mesures, *fichiers)})
    )
    return identifiant


# --- Accélérateur : rendement en profondeur -------------------------------------------------


def _rendement() -> dict[str, list[float]]:
    """PDD fictif d'un 6 MV, DSP 100 cm, champ 10 × 10 : build-up, atténuation, loi en 1/r²."""
    profondeurs = np.concatenate(
        [np.arange(0.0, 40.0, 2.0), np.arange(40.0, 301.0, 5.0)]
    )
    # Paramètres choisis pour PDD10 ≈ 65,6 %, TPR20,10 ≈ 0,68, d_max ≈ 17 mm, surface 45 %.
    k, a, mu, diffuse, dsp = 0.1709, 0.5994, 0.00405, 0.000475, 1000.0
    dose = (1 - a * np.exp(-k * profondeurs)) * np.exp(-mu * profondeurs)
    dose *= (dsp / (dsp + profondeurs)) ** 2 * (1 + diffuse * profondeurs)
    tirage = np.random.default_rng(11)
    dose = 100 * dose / dose.max() * (1 + tirage.normal(0, 0.002, dose.shape))
    # Un point aberrant (bulle sous la chambre) à 120 mm : à exclure.
    dose[profondeurs == 120.0] *= 1.025
    return {
        "profondeur": [float(v) for v in profondeurs],
        "dose": [round(float(v), 3) for v in dose],
    }


def _page_rendement(archive: Archive) -> str:
    quand = datetime(2026, 12, 9, 8, 0, tzinfo=PARIS)
    identifiant = archive.nouvel_identifiant(quand, "rendement profondeur 6MV")
    page = Page(
        id=identifiant,
        titre="Rendement en profondeur 6 MV, champ 10 × 10 cm",
        description="Mesure en cuve à eau, chambre d'ionisation, DSP 100 cm (valeurs fictives).",
        date_mesure=quand,
        date_saisie=quand,
        auteur="G. Démo",
        machine=MACHINE_LINAC,
        tags=("accelerateur", "rendement", "6MV", "demo"),
        mesures=(
            Identifiant(nom="energie", valeur="6 MV"),
            Scalaire(
                nom="pdd10_reference",
                valeur=65.8,
                unite="%",
                composantes=(
                    Composante(type="B", valeur=0.2, unite="%", source="recette"),
                ),
            ),
            Scalaire(
                nom="tpr2010_reference",
                valeur=0.680,
                unite="1",
                composantes=(
                    Composante(type="B", valeur=0.002, unite="1", source="recette"),
                ),
            ),
            Tableau(
                nom="rendement",
                fichier="brut/rendement.csv",
                commentaire="Balayage de la cuve, axe du faisceau",
                colonnes=(
                    ColonneNumerique(
                        nom="profondeur",
                        unite="mm",
                        composantes=(
                            Composante(
                                type="B",
                                valeur=0.2,
                                unite="mm",
                                source="positionnement cuve",
                            ),
                        ),
                    ),
                    ColonneNumerique(
                        nom="dose",
                        unite="%",
                        composantes=(
                            Composante(
                                type="A",
                                valeur=0.3,
                                relative=True,
                                ddl=4,
                                source="répétabilité (5 balayages)",
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )
    archive.declarer_machine(MACHINE_LINAC)
    archive.creer_page(page, tableaux={"rendement": _rendement()})
    return identifiant


# --- Carte de dose mesurée sur film ---------------------------------------------------------


def _page_carte(archive: Archive) -> str:
    quand = datetime(2026, 12, 11, 10, 0, tzinfo=PARIS)
    pas = np.arange(-50.0, 51.0, 10.0)
    x, y = np.meshgrid(pas, pas)
    tirage = np.random.default_rng(7)
    dose = (
        2.0
        * np.exp(-((np.hypot(x, y) / 60.0) ** 6))
        * (1 + tirage.normal(0, 0.005, x.shape))
    )
    identifiant = archive.nouvel_identifiant(quand, "carte de dose film")
    page = Page(
        id=identifiant,
        titre="Carte de dose d'un champ 10 × 10 cm (film)",
        description="Dose relevée sur une grille de 11 × 11 points (valeurs fictives).",
        date_mesure=quand,
        date_saisie=quand,
        auteur="G. Démo",
        tags=("radiotherapie", "film", "demo"),
        mesures=(
            Tableau(
                nom="carte",
                fichier="brut/carte.csv",
                colonnes=(
                    ColonneNumerique(
                        nom="x",
                        unite="mm",
                        composantes=(
                            Composante(
                                type="B",
                                valeur=0.2,
                                unite="mm",
                                source="positionnement",
                            ),
                        ),
                    ),
                    ColonneNumerique(
                        nom="y",
                        unite="mm",
                        composantes=(
                            Composante(
                                type="B",
                                valeur=0.2,
                                unite="mm",
                                source="positionnement",
                            ),
                        ),
                    ),
                    ColonneNumerique(
                        nom="dose",
                        unite="Gy",
                        composantes=(
                            Composante(
                                type="B",
                                valeur=1.0,
                                relative=True,
                                k=1.0,
                                source="étalonnage du film",
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )
    archive.creer_page(
        page,
        tableaux={
            "carte": {
                "x": [float(v) for v in x.ravel()],
                "y": [float(v) for v in y.ravel()],
                "dose": [round(float(v), 4) for v in dose.ravel()],
            }
        },
    )
    return identifiant


def _enregistrer_linearites(
    archive: Archive, scripts: Path, ids: list[str], rapports: bool
) -> None:
    """Enregistre l'analyse de linéarité de chaque page, comme le ferait l'utilisateur.

    Le suivi de constance relit ensuite ces analyses sans les recalculer, et la liste
    « Analyses enregistrées » de l'interface n'est pas vide.
    """
    from medphysanalysis import executer  # noqa: PLC0415
    from medphysanalysis.archivage import enregistrer_analyse  # noqa: PLC0415
    from medphysanalysis.rapport import compiler, preparer_rapport  # noqa: PLC0415
    from medphysanalysis.script import Exclusion  # noqa: PLC0415

    for rang, identifiant in enumerate(ids):
        parametres = {}
        if rang == len(ids) - 1:  # le dernier contrôle a un point aberrant
            parametres["exclus"] = Exclusion({4: "bulle d'air vue dans le flacon"}, 9)
        execution = executer(
            scripts / "activimetre_linearite.py",
            archive,
            [identifiant],
            parametres,
            racine=scripts,
        )
        dossier_rapport = None
        if rapports:
            dossier = execution.dossier / "rapport"
            preparer_rapport(archive, execution, dossier, "G. Démo", [])
            if compiler(dossier, "activimetre_linearite.tex", scripts).reussie:
                dossier_rapport = dossier
        enregistrer_analyse(
            archive,
            execution,
            "G. Démo",
            execution.resultats.controles,
            "analyse de démonstration",
            [],
            dossier_rapport,
        )


def creer_demo(
    destination: str | Path, analyses: bool = True, rapports: bool = True
) -> tuple[Path, Path]:
    """Crée l'archive et copie les scripts ; renvoie leurs deux chemins.

    `analyses` enregistre aussi l'analyse de linéarité de chaque contrôle d'activimètre, avec
    son rapport PDF si `rapports` et si LaTeX compile.
    """
    destination = Path(destination).expanduser()
    if destination.exists() and any(destination.iterdir()):
        raise FileExistsError(f"« {destination} » existe déjà et n'est pas vide.")
    destination.mkdir(parents=True, exist_ok=True)
    archive = Archive.creer(
        destination / "archive", "CHU de démonstration", "G. Démo", date(2026, 10, 1)
    )
    premiere = _page_linearite(
        archive, datetime(2026, 10, 15, 9, 0, tzinfo=PARIS), 1, 98.4, None, fond=True
    )
    deuxieme = _page_linearite(
        archive, datetime(2026, 11, 14, 9, 0, tzinfo=PARIS), 2, 102.1, None, fond=False
    )
    troisieme = _page_linearite(
        archive, datetime(2026, 12, 12, 9, 0, tzinfo=PARIS), 3, 100.7, 4, fond=False
    )
    archive.enregistrer_gabarit(
        creer_gabarit(
            archive.lire_page(premiere),
            "activimetre.linearite",
            ["T12_Tc99m", "activite_ref", "lot", "decroissance"],
        )
    )
    archive.valider_page(premiere)
    with tempfile.TemporaryDirectory() as temporaire:
        _page_scanner(archive, Path(temporaire) / "dicom")
        _page_linearite_hu(archive, Path(temporaire) / "dicom_linearite")
    _page_carte(archive)
    _page_rendement(archive)

    scripts = destination / "analysis_scripts"
    shutil.copytree(SCRIPTS, scripts, ignore=shutil.ignore_patterns("__pycache__"))
    # À importer à la main : MedPhysNotebook, Fichier > Importer des données historiques.
    shutil.copyfile(HISTORIQUE, destination / HISTORIQUE.name)
    if analyses:
        _enregistrer_linearites(
            archive, scripts, [premiere, deuxieme, troisieme], rapports
        )
    return destination / "archive", scripts


if __name__ == "__main__":
    cible = (
        Path(sys.argv[1]) if len(sys.argv) > 1 else Path.home() / "Demo_MedPhysAnalysis"
    )
    chemin_archive, chemin_scripts = creer_demo(cible)
    print(f"Archive : {chemin_archive}\nScripts : {chemin_scripts}")  # noqa: T201
    print(  # noqa: T201
        f'Lancer : uv run medphysanalysis "{chemin_archive}" "{chemin_scripts}"'
    )
