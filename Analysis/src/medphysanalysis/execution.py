"""Exécution d'un script : préparation des entrées, appel de `analyser()`, cache des résultats.

Usage sans interface :

    from medphystools import Archive
    from medphysanalysis import executer

    arc = Archive("D:/ArchiveStage1")
    ex = executer("analysis_scripts/activimetre_linearite.py", arc, ["2026-11-14_..."],
                  parametres={"k": 2.0})
    ex.resultats.grandeurs["ecart_max"]

Les résultats sont écrits dans un cache de travail, avec une empreinte qui combine le
script et ses modules perso, les données des pages, la correspondance, les paramètres et
les versions des logiciels. Tant qu'elle ne change pas, ils sont relus sans recalcul.
"""

from __future__ import annotations

import hashlib
import importlib.metadata
import json
import os
import platform
import shutil
import time
import traceback
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd
from medphystools.archive import Archive
from medphystools.disque import chemin_affichable
from medphystools.donnees_historiques import pages_historiques
from medphystools.lecture import PageLue
from medphystools.page import Fichier, Identifiant, Page, Tableau, vers_json
from medphystools.unites import convertir, convertir_ecart

from medphysanalysis.archivage import analyses_enregistrees, mesures_historiques
from medphysanalysis.correspondance import (
    Assignation,
    bilan,
    correspondance_automatique,
    pret,
)
from medphysanalysis.declaration import (
    DescriptionScript,
    EntreeCahier,
    ParametreDeclare,
    charger_module,
    decrire_module,
    modules_perso,
)
from medphysanalysis.environnements import (
    environnements_inchanges,
    journal_des_appels,
)
from medphysanalysis.resultats import (
    ResultatsNormalises,
    ecrire_resultats,
    lire_resultats,
    normaliser,
)
from medphysanalysis.script import (
    Coupe,
    Exclusion,
    InfoPage,
    ParPage,
    ResultatsPrecedents,
    SerieDICOM,
    ValeurDePage,
)

FORMAT_ANALYSE = 1
_BIBLIOTHEQUES = (
    "numpy",
    "pandas",
    "scipy",
    "matplotlib",
    "pydicom",
    "GTC",
    "lmfit",
    # Bibliothèques de physique médicale installées d'office avec MedPhysAnalysis.
    "pylinac",
    "scikit-image",
    "SimpleITK",
    "pymedphys",
    "spekpy",
    "mri_distortion_toolkit",
    "radioactivedecay",
)


class EntreesIncompletes(ValueError):
    """Une entrée obligatoire n'est pas trouvée, ou un paramètre est invalide."""


DOSSIER_TRAVAIL = "analyses_en_cours"


def dossier_cache_par_defaut(archive: Archive | None = None) -> Path:
    """Le dossier de travail : `MEDPHYSANALYSIS_CACHE` s'il est donné, sinon le dossier
    `analyses_en_cours/` à la racine de l'archive, pour que tout reste au même endroit.

    Ce dossier n'est pas suivi par Git et MedPhysNotebook ne le lit pas : il garde les
    résultats, figures et rapports des analyses pas encore enregistrées dans le cahier. On
    peut le vider à tout moment, ce qui ne coûte qu'un recalcul.
    """
    choisi = os.environ.get("MEDPHYSANALYSIS_CACHE")
    if choisi:
        return Path(choisi)
    if archive is not None:
        # Sans le préfixe Windows des chemins longs (\\?\) : LaTeX et les chemins relatifs
        # des figures ne le comprennent pas.
        return Path(chemin_affichable(archive.racine)) / DOSSIER_TRAVAIL
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("XDG_CACHE_HOME")
    return Path(base or Path.home() / ".cache") / "medphysanalysis" / "cache"


def empreinte_fichier(chemin: Path) -> str:
    return hashlib.sha256(chemin.read_bytes()).hexdigest()


def info_page(page: Page) -> InfoPage:
    return InfoPage(page.id, page.titre, page.date_mesure)


# --- Paramètres -----------------------------------------------------------------------------


def parametre_vers_json(valeur: Any) -> Any:  # noqa: ANN401 - valeur de paramètre quelconque
    """Écrit une valeur de paramètre en JSON."""
    if isinstance(valeur, Exclusion):
        return {
            "exclusion": {
                str(ligne): motif for ligne, motif in sorted(valeur.motifs.items())
            },
            "taille": valeur.taille,
        }
    if isinstance(valeur, Coupe):
        return {"coupe": valeur.indice, "plan": valeur.plan}
    return valeur


def parametre_depuis_json(declare: ParametreDeclare, valeur: Any) -> Any:  # noqa: ANN401
    """Relit une valeur de paramètre écrite par `parametre_vers_json`."""
    if declare.nature == "exclusion" and isinstance(valeur, Mapping):
        motifs = {
            int(ligne): motif for ligne, motif in valeur.get("exclusion", {}).items()
        }
        return Exclusion(motifs, int(valeur.get("taille", 0)))
    if declare.nature == "coupe" and isinstance(valeur, Mapping):
        return Coupe(valeur.get("coupe"), valeur.get("plan", "axial"))
    return valeur


def verifier_parametre(declare: ParametreDeclare, valeur: Any) -> Any:  # noqa: ANN401
    """Contrôle et convertit une valeur de paramètre ; lève `EntreesIncompletes` sinon."""
    nom, regle = declare.libelle, declare.parametre
    if declare.nature == "reel":
        valeur = float(valeur)
    elif declare.nature == "entier":
        valeur = int(valeur)
    elif declare.nature == "booleen":
        valeur = bool(valeur)
    elif declare.nature == "texte":
        valeur = str(valeur)
    elif declare.nature == "choix" and valeur not in declare.choix:
        raise EntreesIncompletes(f"« {nom} » : {valeur!r} n'est pas un choix possible.")
    elif declare.nature == "exclusion":
        if not isinstance(valeur, Exclusion):
            raise EntreesIncompletes(f"« {nom} » : exclusion attendue.")
        vides = [
            ligne + 1 for ligne, motif in valeur.motifs.items() if not motif.strip()
        ]
        if vides:
            lignes = ", ".join(str(v) for v in sorted(vides))
            raise EntreesIncompletes(
                f"« {nom} » : chaque exclusion exige un motif (ligne(s) {lignes})."
            )
    elif declare.nature == "coupe" and not isinstance(valeur, Coupe):
        raise EntreesIncompletes(f"« {nom} » : coupe attendue.")
    if declare.nature in ("reel", "entier"):
        if regle.min is not None and valeur < regle.min:
            raise EntreesIncompletes(f"« {nom} » doit valoir au moins {regle.min:g}.")
        if regle.max is not None and valeur > regle.max:
            raise EntreesIncompletes(f"« {nom} » doit valoir au plus {regle.max:g}.")
    return valeur


def parametres_complets(
    description: DescriptionScript, valeurs: Mapping[str, Any] | None
) -> dict[str, Any]:
    """Les valeurs de tous les paramètres : celles données, sinon les valeurs par défaut."""
    valeurs = dict(valeurs or {})
    inconnus = set(valeurs) - {p.argument for p in description.parametres}
    if inconnus:
        raise EntreesIncompletes(
            f"Paramètre(s) inconnu(s) : {', '.join(sorted(inconnus))}."
        )
    return {
        p.argument: verifier_parametre(
            p, parametre_depuis_json(p, valeurs.get(p.argument, p.defaut))
        )
        for p in description.parametres
    }


# --- Préparation des entrées --------------------------------------------------------------


def _tableau(
    page: PageLue, entree: EntreeCahier, nom: str, colonnes: Mapping[str, str]
) -> pd.DataFrame:
    """Un tableau avec ses incertitudes, colonnes renommées et converties comme attendu."""
    donnees = page.tableau_avec_incertitudes(nom)
    unites = dict(donnees.attrs["unites"])
    renommage = {}
    for attendue, reelle in colonnes.items():
        if attendue != reelle:
            renommage[reelle] = attendue
            if f"u_{reelle}" in donnees.columns:
                renommage[f"u_{reelle}"] = f"u_{attendue}"
    donnees = donnees.rename(columns=renommage)
    unites = {renommage.get(c, c): u for c, u in unites.items()}
    for colonne, unite in (entree.cahier.colonnes or {}).items():
        actuelle = unites.get(colonne)
        if not unite or not actuelle or actuelle == unite or colonne not in donnees:
            continue
        donnees[colonne] = [
            convertir(float(v), actuelle, unite) for v in donnees[colonne]
        ]
        if f"u_{colonne}" in donnees:
            donnees[f"u_{colonne}"] = [
                convertir_ecart(float(v), actuelle, unite)
                for v in donnees[f"u_{colonne}"]
            ]
            unites[f"u_{colonne}"] = unite
        unites[colonne] = unite
    donnees.attrs = {"unites": unites, "page": page.id, "tableau": nom}
    return donnees


def _valeur(
    page: PageLue,
    archive: Archive,
    entree: EntreeCahier,
    nom: str,
    colonnes: Mapping[str, str],
) -> Any:  # noqa: ANN401
    """La valeur d'une entrée lue dans une page."""
    if entree.nature == "mesure":
        mesure = page.mesures[nom]
        if entree.cahier.unite and mesure.unite != entree.cahier.unite:
            mesure = mesure.en(entree.cahier.unite)
        return mesure
    if entree.nature == "texte":
        identifiant = page.mesures[nom]
        return (
            identifiant.valeur
            if isinstance(identifiant, Identifiant)
            else str(identifiant)
        )
    if entree.nature == "tableau":
        return _tableau(page, entree, nom, colonnes)
    if entree.nature == "fichier":
        return page.fichiers[nom]
    fichier = page.contenu.grandeur(nom)
    assert isinstance(fichier, Fichier) and fichier.dicom is not None
    return SerieDICOM(
        nom,
        fichier.dicom.modalite,
        archive.chemin_fichier(page.id, nom),
        info_page(page.contenu),
        fichier.dicom.fichiers,
    )


def preparer_entrees(
    archive: Archive,
    description: DescriptionScript,
    pages: Sequence[Page],
    assignations: Mapping[str, Assignation],
) -> dict[str, Any]:
    """Les valeurs des entrées du cahier et des analyses précédentes, prêtes à passer."""
    etats = bilan(description, pages, assignations)
    if not pret(etats):
        manquantes = "; ".join(
            f"{e.entree.libelle} : {e.message}" for e in etats if e.bloquante
        )
        raise EntreesIncompletes(f"Entrées incomplètes. {manquantes}")
    lues = {p.id: PageLue(archive, p) for p in pages}
    valeurs: dict[str, Any] = {}
    for entree in description.entrees:
        assignation = assignations.get(entree.argument, Assignation())
        if not assignation.noms:
            valeurs[entree.argument] = ParPage() if entree.par_page else None
            continue
        lus = [
            ValeurDePage(
                info_page(lues[id_page].contenu),
                _valeur(lues[id_page], archive, entree, nom, assignation.colonnes),
            )
            for id_page, nom in assignation.noms.items()
        ]
        valeurs[entree.argument] = ParPage(lus) if entree.par_page else lus[0].valeur
    for precedent in description.precedents:
        valeurs[precedent.argument] = ResultatsPrecedents(
            analyses_enregistrees(
                archive, precedent.precedents.script, precedent.precedents.depuis
            ),
            mesures_historiques(
                archive, precedent.precedents.script, precedent.precedents.depuis
            )
            if precedent.precedents.historique
            else (),
        )
    return valeurs


def lire_entree(
    archive: Archive,
    description: DescriptionScript,
    pages: Sequence[Page],
    assignation: Assignation,
    argument: str,
) -> Any:  # noqa: ANN401 - la valeur dépend de la nature de l'entrée
    """La valeur d'une seule entrée simple, sans préparer les autres : None si elle manque.

    Sert à l'interface : montrer un tableau pour en exclure des lignes, une série pour en
    choisir une coupe.
    """
    entree = description.entree(argument)
    if not assignation.noms:
        return None
    if entree.par_page:  # une valeur par page : pour exclure des pages
        par_id = {p.id: p for p in pages}
        return ParPage(
            [
                ValeurDePage(
                    info_page(par_id[i]),
                    _valeur(PageLue(archive, par_id[i]), archive, entree, nom, {}),
                )
                for i, nom in assignation.noms.items()
                if i in par_id
            ]
        )
    id_page, nom = next(iter(assignation.noms.items()))
    page = next((p for p in pages if p.id == id_page), None)
    if page is None:
        return None
    return _valeur(PageLue(archive, page), archive, entree, nom, assignation.colonnes)


def _completer_parametres(
    description: DescriptionScript,
    parametres: Mapping[str, Any],
    entrees: Mapping[str, Any],
) -> dict[str, Any]:
    """Donne leur taille aux exclusions et leur indice aux coupes laissées au milieu."""
    complets = dict(parametres)
    for declare in description.parametres:
        valeur = complets[declare.argument]
        cible = entrees.get(declare.parametre.sur or "")
        if isinstance(valeur, Exclusion) and isinstance(cible, (pd.DataFrame, ParPage)):
            complets[declare.argument] = Exclusion(dict(valeur.motifs), len(cible))
        if isinstance(valeur, Coupe) and isinstance(cible, SerieDICOM):
            indice = valeur.indice
            if indice is None:
                indice = cible.nombre_de_coupes(valeur.plan) // 2
            complets[declare.argument] = Coupe(indice, valeur.plan)
    return complets


# --- Empreintes -----------------------------------------------------------------------------


def empreinte_page(archive: Archive, page: Page) -> str:
    """L'empreinte des données d'une page : mesures et tableaux, sans ses pièces jointes.

    Ajouter une analyse à une page ou la valider ne change donc pas cette empreinte.
    """
    calcul = hashlib.sha256()
    mesures = json.loads(vers_json(page))["mesures"]
    calcul.update(json.dumps(mesures, sort_keys=True).encode())
    dossier = archive.emplacement_page(page.id)
    for grandeur in page.mesures:
        if isinstance(grandeur, Tableau) and (dossier / grandeur.fichier).is_file():
            calcul.update((dossier / grandeur.fichier).read_bytes())
    return calcul.hexdigest()


def versions_logiciels() -> dict[str, str]:
    versions = {"python": platform.python_version()}
    for nom in ("medphystools", "medphysanalysis", *_BIBLIOTHEQUES):
        try:
            versions[nom] = importlib.metadata.version(nom)
        except importlib.metadata.PackageNotFoundError:
            continue
    return versions


def empreinte_execution(
    archive: Archive,
    description: DescriptionScript,
    pages: Sequence[Page],
    assignations: Mapping[str, Assignation],
    parametres: Mapping[str, Any],
) -> str:
    """L'empreinte de tout ce qui fixe le résultat, modules perso mis à part."""
    contenu = {
        "script": empreinte_fichier(description.chemin),
        "pages": {p.id: empreinte_page(archive, p) for p in pages},
        "assignations": {a: v.vers_json() for a, v in sorted(assignations.items())},
        "parametres": {
            a: parametre_vers_json(v) for a, v in sorted(parametres.items())
        },
        "precedents": [
            [str(d) for d in sorted(_dossiers_precedents(archive, description))]
        ],
        "versions": versions_logiciels(),
    }
    return hashlib.sha256(json.dumps(contenu, sort_keys=True).encode()).hexdigest()


def _dossiers_precedents(archive: Archive, description: DescriptionScript) -> list[str]:
    dossiers = []
    for precedent in description.precedents:
        for analyse in analyses_enregistrees(
            archive, precedent.precedents.script, precedent.precedents.depuis
        ):
            dossiers.append(f"{analyse.page.id}/{analyse.dossier.name}")
    # Une page historique corrigée change l'empreinte : le suivi est alors recalculé.
    if any(p.precedents.historique for p in description.precedents):
        dossiers += [
            f"{page.id}/historique:{empreinte_page(archive, page)}"
            for page in pages_historiques(archive)
        ]
    return dossiers


# --- Exécution ----------------------------------------------------------------------------


@dataclass
class Execution:
    """Une exécution d'un script, réussie ou non, avec tout ce qu'il faut pour l'archiver."""

    description: DescriptionScript
    pages: tuple[str, ...]
    assignations: dict[str, Assignation]
    parametres: dict[str, Any]
    resultats: ResultatsNormalises | None = None
    erreur: str | None = None
    dossier: Path | None = None
    analyse: dict[str, Any] = field(default_factory=dict)
    depuis_cache: bool = False
    modules: dict[str, Path] = field(default_factory=dict)

    @property
    def reussie(self) -> bool:
        return self.resultats is not None and self.erreur is None


def _modules_inchanges(analyse: Mapping[str, Any], racine: Path) -> bool:
    for module in analyse.get("modules_perso", {}).values():
        chemin = racine / module["fichier"]
        if not chemin.is_file() or empreinte_fichier(chemin) != module["empreinte"]:
            return False
    return True


def relire_cache(
    dossier: Path, racine: Path
) -> tuple[ResultatsNormalises, dict] | None:
    """Relit une exécution du cache si ses modules perso et ses environnements complémentaires
    n'ont pas changé."""
    fichier = dossier / "analyse.json"
    if not fichier.is_file() or not (dossier / "resultats.json").is_file():
        return None
    try:
        analyse = json.loads(fichier.read_text(encoding="utf-8"))
        if not _modules_inchanges(analyse, racine):
            return None
        if not environnements_inchanges(analyse.get("environnements", {}), racine):
            return None
        return lire_resultats(dossier), analyse
    except (OSError, ValueError, KeyError):
        return None


def _decrire_analyse(
    description: DescriptionScript,
    pages: Sequence[Page],
    archive: Archive,
    assignations: Mapping[str, Assignation],
    parametres: Mapping[str, Any],
    modules: Mapping[str, Path],
    environnements: Mapping[str, Any],
    empreinte: str,
    debut: datetime,
    duree: float,
) -> dict[str, Any]:
    racine = description.racine
    return {
        "format": FORMAT_ANALYSE,
        "script": {
            "nom": description.nom,
            "titre": description.titre,
            "version": description.version,
            "auteur": description.auteur,
            "fichier": description.chemin.relative_to(racine).as_posix(),
            "empreinte": empreinte_fichier(description.chemin),
        },
        "modules_perso": {
            nom: {
                "fichier": chemin.relative_to(racine).as_posix(),
                "empreinte": empreinte_fichier(chemin),
            }
            for nom, chemin in sorted(modules.items())
        },
        "date_execution": debut.isoformat(timespec="seconds"),
        "duree_s": round(duree, 3),
        "archive": str(archive.racine),
        "pages": [
            {
                "id": p.id,
                "titre": p.titre,
                "date_mesure": p.date_mesure.isoformat(),
                "statut": p.statut,
                "empreinte": empreinte_page(archive, p),
            }
            for p in pages
        ],
        "assignations": {a: v.vers_json() for a, v in assignations.items()},
        "parametres": {a: parametre_vers_json(v) for a, v in parametres.items()},
        "precedents": _dossiers_precedents(archive, description),
        "versions": versions_logiciels(),
        # Environnements complémentaires appelés : fichiers, Python, bibliothèques.
        "environnements": dict(environnements),
        "empreinte_execution": empreinte,
    }


def executer_description(
    archive: Archive,
    description: DescriptionScript,
    pages: Sequence[Page],
    assignations: Mapping[str, Assignation] | None = None,
    parametres: Mapping[str, Any] | None = None,
    cache: Path | None = None,
    forcer: bool = False,
) -> Execution:
    """Exécute un script déjà décrit, ou relit son résultat du cache.

    Une entrée incomplète ou un paramètre invalide lève `EntreesIncompletes`. Une erreur du
    script ne lève rien : elle est rendue dans `Execution.erreur`, avec sa trace.
    """
    pages = list(pages)
    if assignations is None:
        assignations = correspondance_automatique(description, pages)
    assignations = dict(assignations)
    valeurs_parametres = parametres_complets(description, parametres)
    execution = Execution(
        description,
        tuple(p.id for p in pages),
        assignations,
        valeurs_parametres,
    )
    cache = cache or dossier_cache_par_defaut(archive)
    empreinte = empreinte_execution(
        archive, description, pages, assignations, valeurs_parametres
    )
    dossier = cache / description.nom / empreinte[:24]
    if not forcer:
        relue = relire_cache(dossier, description.racine)
        if relue is not None:
            execution.resultats, execution.analyse = relue
            execution.dossier, execution.depuis_cache = dossier, True
            return execution

    entrees = preparer_entrees(archive, description, pages, assignations)
    valeurs_parametres = _completer_parametres(description, valeurs_parametres, entrees)
    execution.parametres = valeurs_parametres
    debut = datetime.now(timezone.utc).astimezone()
    chrono = time.perf_counter()
    try:
        # Les environnements complémentaires appelés par le script sont notés au passage.
        with journal_des_appels(description.racine) as journal:
            module = charger_module(description.chemin, description.racine)
            retour = module.analyser(**entrees, **valeurs_parametres)
            resultats = normaliser(retour)
    except Exception:  # noqa: BLE001 - l'erreur du script est montrée, jamais propagée
        execution.erreur = traceback.format_exc()
        execution.modules = modules_perso(description.racine)
        return execution
    duree = time.perf_counter() - chrono
    execution.modules = modules_perso(description.racine)
    execution.analyse = _decrire_analyse(
        description,
        pages,
        archive,
        assignations,
        valeurs_parametres,
        execution.modules,
        journal.appels,
        empreinte,
        debut,
        duree,
    )
    shutil.rmtree(dossier, ignore_errors=True)
    ecrire_resultats(resultats, dossier)
    (dossier / "analyse.json").write_text(
        json.dumps(execution.analyse, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    execution.resultats, execution.dossier = resultats, dossier
    return execution


def executer(
    script: str | Path,
    archive: Archive | str | Path,
    pages: Sequence[str],
    parametres: Mapping[str, Any] | None = None,
    assignations: Mapping[str, Assignation] | None = None,
    racine: str | Path | None = None,
    cache: str | Path | None = None,
    forcer: bool = False,
) -> Execution:
    """Exécute un script sur des pages d'une archive, sans interface.

    `pages` donne les identifiants des pages. Sans `assignations`, les entrées sont
    cherchées par leur nom normalisé. `forcer` relance même si le cache est à jour.
    """
    if not isinstance(archive, Archive):
        archive = Archive(archive)
    chemin = Path(script).resolve()
    racine_resolue = Path(racine).resolve() if racine else chemin.parent
    module = charger_module(chemin, racine_resolue)
    description = decrire_module(module, chemin, racine_resolue)
    contenus = [archive.lire_page(i) for i in pages]
    return executer_description(
        archive,
        description,
        contenus,
        assignations,
        parametres,
        Path(cache) if cache else None,
        forcer,
    )
