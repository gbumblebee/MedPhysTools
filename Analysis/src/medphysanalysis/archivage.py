"""Archivage d'une analyse dans le cahier, relecture des analyses enregistrées et rejeu.

Une analyse enregistrée est un dossier de pièces jointes de la page la plus récente :

    pieces_jointes/analyses/2026-12-20T10-02-11_activimetre_linearite/
      analyse.json      script, pages, correspondance, paramètres, contrôles, versions…
      scripts/          copie du script et des modules perso qu'il a importés
      resultats.json, resultats.npz, figures/
      captures/         captures annotées
      rapport/          trame .tex, valeurs.tex, figures, PDF

Le cahier n'est jamais modifié autrement : l'ajout passe par `Archive.joindre_dossier`.
"""

from __future__ import annotations

import json
import math
import shutil
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Any

from medphystools.archive import Archive
from medphystools.donnees_historiques import (
    SEPARATEUR_SCRIPT,
    pages_historiques,
    tableaux_historiques,
)
from medphystools.lecture import PageLue
from medphystools.page import Page

from medphysanalysis.environnements import copier_environnements
from medphysanalysis.resultats import lire_resultats
from medphysanalysis.script import AnalyseRelue, InfoPage, MesureAncienne

if TYPE_CHECKING:
    from medphysanalysis.execution import Execution

DOSSIER_ANALYSES = "analyses"


@dataclass(frozen=True)
class AnalyseArchivee:
    """Une analyse enregistrée dans une page, sans avoir relu ses résultats."""

    id_page: str
    dossier: Path
    destination: str
    analyse: Mapping[str, Any]

    @property
    def script(self) -> str:
        return self.analyse["script"]["nom"]

    @property
    def titre(self) -> str:
        return self.analyse["script"].get("titre", self.script)

    @property
    def version(self) -> str:
        return self.analyse["script"].get("version", "")

    @property
    def date(self) -> datetime:
        return datetime.fromisoformat(
            self.analyse.get("date_enregistrement") or self.analyse["date_execution"]
        )


def lister_analyses(archive: Archive, id_page: str) -> list[AnalyseArchivee]:
    """Les analyses enregistrées dans une page, de la plus ancienne à la plus récente."""
    return analyses_de_la_page(archive, archive.lire_page(id_page))


def analyses_de_la_page(
    archive: Archive, page: Page, problemes: list[str] | None = None
) -> list[AnalyseArchivee]:
    """Comme `lister_analyses`, pour une page déjà lue.

    Une analyse illisible est sautée ; `problemes`, s'il est donné, reçoit l'explication.
    """
    trouvees = []
    for piece in page.pieces_jointes:
        parties = PurePosixPath(piece.chemin).parts
        if (
            len(parties) == 4
            and parties[1] == DOSSIER_ANALYSES
            and parties[3] == "analyse.json"
        ):
            chemin = archive.emplacement_piece_jointe(page.id, piece.chemin)
            destination = f"{DOSSIER_ANALYSES}/{parties[2]}"
            try:
                contenu = json.loads(chemin.read_text(encoding="utf-8"))
                analyse = AnalyseArchivee(page.id, chemin.parent, destination, contenu)
                # Lus dès maintenant : sans eux, l'analyse ne peut être ni triée ni classée.
                _ = analyse.script, analyse.date
            except (OSError, ValueError, KeyError, TypeError):
                if problemes is not None:
                    problemes.append(
                        f"Page « {page.id} » : l'analyse « {parties[2]} » est illisible."
                    )
                continue
            trouvees.append(analyse)
    return sorted(trouvees, key=lambda a: a.date)


def analyses_enregistrees(
    archive: Archive, script: str | None = None, depuis: date | None = None
) -> list[AnalyseRelue]:
    """Les résultats enregistrés d'un script dans toute l'archive : la dernière par page."""
    relues = []
    for id_page in archive.identifiants():
        try:
            page = archive.lire_page(id_page)
        except Exception:  # noqa: BLE001 - une page illisible est signalée par le Notebook
            continue
        if depuis is not None and page.date_mesure.date() < depuis:
            continue
        candidates = [
            a
            for a in lister_analyses(archive, id_page)
            if script is None or a.script == script
        ]
        if not candidates:
            continue
        derniere = candidates[-1]
        try:
            resultats = lire_resultats(derniere.dossier)
        except (OSError, ValueError, KeyError):
            continue
        relues.append(
            AnalyseRelue(
                InfoPage(page.id, page.titre, page.date_mesure),
                derniere.script,
                derniere.version,
                derniere.date,
                resultats.grandeurs,
                resultats.tableaux,
                derniere.dossier,
            )
        )
    return relues


def mesures_de_la_page(
    archive: Archive, page: Page
) -> list[tuple[str, MesureAncienne]]:
    """Les mesures d'une page de données historiques, chacune avec le script qu'elle vise.

    Le script est vide pour un tableau nommé `grandeur`, sans préfixe.
    """
    mesures = []
    lue = PageLue(archive, page)
    for tableau in tableaux_historiques(page):
        script, separateur, grandeur = tableau.nom.partition(SEPARATEUR_SCRIPT)
        if not separateur:
            script, grandeur = "", tableau.nom
        donnees = lue.tableau_avec_incertitudes(tableau.nom)
        unite = donnees.attrs["unites"]["valeur"]
        commentaires = (
            donnees["commentaire"] if "commentaire" in donnees else [""] * len(donnees)
        )
        for instant, valeur, u, commentaire in zip(
            donnees["date"],
            donnees["valeur"],
            donnees["u_valeur"],
            commentaires,
            strict=True,
        ):
            if instant is None or math.isnan(valeur):
                continue
            quand = datetime.fromisoformat(instant)
            texte = commentaire if isinstance(commentaire, str) else ""
            mesures.append(
                (
                    script,
                    MesureAncienne(page.id, grandeur, quand, valeur, u, unite, texte),
                )
            )
    return mesures


def mesures_historiques(
    archive: Archive, script: str, depuis: date | None = None
) -> list[MesureAncienne]:
    """Les mesures antérieures au cahier qui concernent un script, de toute l'archive.

    Un tableau nommé `script__grandeur` ne vaut que pour ce script ; un tableau nommé
    `grandeur` vaut pour tous les scripts qui ont un résultat de ce nom.
    """
    return [
        mesure
        for page in pages_historiques(archive)
        for vise, mesure in mesures_de_la_page(archive, page)
        if vise in ("", script) and (depuis is None or mesure.date.date() >= depuis)
    ]


# --- Enregistrement -------------------------------------------------------------------------


def motif_automatique(execution: Execution, complement: str = "") -> str:
    description = execution.description
    motif = f"Ajout de l'analyse {description.nom} v{description.version}"
    return f"{motif} : {complement.strip()}" if complement.strip() else motif


def page_cible(archive: Archive, execution: Execution) -> str:
    """La page qui reçoit l'analyse : la plus récente des pages sources."""
    pages = [archive.lire_page(i) for i in execution.pages]
    return max(pages, key=lambda p: p.date_mesure).id


def copier_scripts(execution: Execution, destination: Path) -> None:
    """Copie le script, ses modules perso et sa trame `.tex`, tels qu'utilisés.

    Les chemins restent relatifs au dossier des scripts (sous-dossiers compris). Les scripts
    évoluent : la copie garde la version exacte qui a produit les résultats, et c'est elle
    que « Rejouer » relance, jamais celle du dossier des scripts.
    """
    racine = execution.description.racine
    fichiers = [execution.description.chemin, *execution.modules.values()]
    if execution.description.rapport is not None:
        fichiers.append(execution.description.rapport)
    for fichier in fichiers:
        relatif = fichier.resolve().relative_to(racine.resolve())
        cible = destination / relatif
        cible.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(fichier, cible)
    # Les environnements complémentaires appelés : projet, verrou et modules, pour le rejeu.
    copier_environnements(
        execution.analyse.get("environnements", {}), racine, destination
    )


@dataclass
class Capture:
    """Une capture annotée d'un résultat, à enregistrer avec l'analyse."""

    cle: str
    image: Path
    annotations: list[dict] = field(default_factory=list)
    legende: str = ""
    # L'empreinte de l'exécution capturée : une capture d'autres résultats est périmée.
    empreinte: str = ""


def enregistrer_analyse(
    archive: Archive,
    execution: Execution,
    auteur: str,
    controles_coches: Sequence[str] = (),
    complement_motif: str = "",
    captures: Sequence[Capture] = (),
    dossier_rapport: Path | None = None,
) -> AnalyseArchivee:
    """Ajoute l'analyse aux pièces jointes de la page la plus récente.

    Tous les contrôles demandés par le script doivent être cochés.
    """
    if (
        not execution.reussie
        or execution.dossier is None
        or execution.resultats is None
    ):
        raise ValueError("Seule une exécution réussie s'enregistre.")
    manquants = [c for c in execution.resultats.controles if c not in controles_coches]
    if manquants:
        raise ValueError(
            "Contrôle(s) à cocher avant l'enregistrement : " + " ; ".join(manquants)
        )
    id_page = page_cible(archive, execution)
    maintenant = datetime.now().astimezone()
    nom = f"{maintenant.strftime('%Y-%m-%dT%H-%M-%S')}_{execution.description.nom}"
    motif = motif_automatique(execution, complement_motif)

    with tempfile.TemporaryDirectory(prefix="medphysanalysis_") as temporaire:
        dossier = Path(temporaire) / nom
        # Le rapport préparé dans le dossier de travail n'est joint que s'il est demandé,
        # plus bas : sinon un rapport périmé partirait avec l'analyse.
        racine_travail = str(execution.dossier)
        shutil.copytree(
            execution.dossier,
            dossier,
            ignore=lambda chemin, _noms: (
                ["rapport"] if chemin == racine_travail else []
            ),
        )
        copier_scripts(execution, dossier / "scripts")
        if captures:
            (dossier / "captures").mkdir()
        descriptions_captures = []
        for rang, capture in enumerate(captures, start=1):
            fichier = f"captures/{rang:02d}_{capture.cle}{capture.image.suffix}"
            shutil.copyfile(capture.image, dossier / fichier)
            descriptions_captures.append(
                {
                    "cle": capture.cle,
                    "fichier": fichier,
                    "legende": capture.legende,
                    "annotations": capture.annotations,
                }
            )
        if dossier_rapport is not None and dossier_rapport.is_dir():
            shutil.copytree(
                dossier_rapport,
                dossier / "rapport",
                ignore=shutil.ignore_patterns(
                    "*.aux", "*.log", "*.out", "*.bcf", "*.run.xml"
                ),
            )
        analyse = dict(execution.analyse)
        analyse |= {
            "date_enregistrement": maintenant.isoformat(timespec="seconds"),
            "enregistree_par": auteur,
            "page_cible": id_page,
            "motif": motif,
            "controles_coches": list(controles_coches),
            "captures": descriptions_captures,
        }
        (dossier / "analyse.json").write_text(
            json.dumps(analyse, ensure_ascii=False, indent=1), encoding="utf-8"
        )
        destination = f"{DOSSIER_ANALYSES}/{nom}"
        archive.joindre_dossier(
            id_page, dossier, destination, motif=motif, auteur=auteur
        )
    emplacement = archive.emplacement_piece_jointe(
        id_page, f"pieces_jointes/{destination}"
    )
    return AnalyseArchivee(id_page, emplacement, destination, analyse)


# --- Rejeu ----------------------------------------------------------------------------------


@dataclass
class Rejeu:
    """Le résultat d'un rejeu : la nouvelle exécution et ses écarts avec l'enregistrée."""

    execution: Execution
    ecarts: dict[str, tuple[float, float]]
    pages_modifiees: list[str]

    @property
    def identique(self) -> bool:
        return self.execution.reussie and not self.ecarts and not self.pages_modifiees


def _proches(a: float, b: float) -> bool:
    if math.isnan(a) and math.isnan(b):
        return True
    return math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-12)


def rejouer(
    archive: Archive, analyse: AnalyseArchivee, cache: Path | None = None
) -> Rejeu:
    """Relance une analyse enregistrée à partir de sa copie des scripts.

    Les scripts sont copiés dans un dossier temporaire : rien n'est écrit dans l'archive.
    """
    from medphysanalysis.correspondance import Assignation  # noqa: PLC0415
    from medphysanalysis.execution import (  # noqa: PLC0415
        empreinte_page,
        executer,
    )

    contenu = analyse.analyse
    with tempfile.TemporaryDirectory(prefix="medphysanalysis_rejeu_") as temporaire:
        racine = Path(temporaire) / "scripts"
        shutil.copytree(analyse.dossier / "scripts", racine)
        ids = [p["id"] for p in contenu["pages"]]
        pages_modifiees = [
            p["id"]
            for p in contenu["pages"]
            if empreinte_page(archive, archive.lire_page(p["id"])) != p["empreinte"]
        ]
        execution = executer(
            racine / contenu["script"]["fichier"],
            archive,
            ids,
            parametres=contenu["parametres"],
            assignations={
                a: Assignation.depuis_json(v)
                for a, v in contenu["assignations"].items()
            },
            racine=racine,
            cache=cache or Path(temporaire) / "cache",
            forcer=True,
        )
        ecarts: dict[str, tuple[float, float]] = {}
        if execution.reussie and execution.resultats is not None:
            anciennes = lire_resultats(analyse.dossier).grandeurs
            nouvelles = execution.resultats.grandeurs
            for cle in sorted(set(anciennes) | set(nouvelles)):
                ancienne = anciennes.get(cle)
                nouvelle = nouvelles.get(cle)
                if ancienne is None or nouvelle is None:
                    ecarts[cle] = (
                        float("nan") if ancienne is None else ancienne.valeur,
                        float("nan") if nouvelle is None else nouvelle.valeur,
                    )
                elif not (
                    _proches(ancienne.valeur, nouvelle.valeur)
                    and _proches(ancienne.u, nouvelle.u)
                ):
                    ecarts[cle] = (ancienne.valeur, nouvelle.valeur)
        # Les figures vivantes pointent dans le dossier temporaire : on les détache.
        execution.dossier = None
    return Rejeu(execution, ecarts, pages_modifiees)
