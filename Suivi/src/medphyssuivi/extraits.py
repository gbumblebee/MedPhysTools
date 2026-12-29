"""Extraits d'un cahier : de chaque page, les seules valeurs utiles au suivi, et leur cache.

Lire un cahier sur un partage réseau est lent : chaque contrôle demande d'ouvrir plusieurs
fichiers. Les valeurs déjà lues sont donc gardées sur ce PC, dans un fichier par cahier. Ce
cache s'efface sans rien perdre. Une page n'est reprise du cache que si son contenu et les
fichiers lus avec elle n'ont pas changé.
"""

import hashlib
import json
import os
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import Any

from medphysanalysis.archivage import (
    DOSSIER_ANALYSES,
    AnalyseArchivee,
    analyses_de_la_page,
    mesures_de_la_page,
)
from medphysanalysis.resultats import decoder_grandeurs
from medphysanalysis.script import AnalyseRelue, Grandeur, InfoPage, MesureAncienne
from medphystools import Archive
from medphystools.disque import chemin_affichable, ecrire_atomique, insister
from medphystools.donnees_historiques import TAG_HISTORIQUE, tableaux_historiques
from medphystools.page import Page, PieceJointe

from medphyssuivi.reglages import (
    DOSSIER_SUIVIS,
    FICHIER_REGLAGES,
    ReglagesEnregistres,
)
from medphyssuivi.reglages import depuis_json as reglages_depuis_json
from medphyssuivi.reglages import vers_json as reglages_vers_json

FORMAT_CACHE = 2
_FICHIERS_LUS = ("analyse.json", "resultats.json")
# Sur un partage réseau, ouvrir un fichier est surtout de l'attente : on en ouvre plusieurs
# à la fois.
_LECTURES_SIMULTANEES = 8
# Les conversions d'unités des données historiques se font une page à la fois.
_ACCES_HISTORIQUE = threading.Lock()


@dataclass(frozen=True)
class ExtraitPage:
    """Ce que le suivi retient d'une page.

    `analyses` a une analyse par script, la dernière enregistrée, et `titres` leur titre.
    `mesures` donne les mesures historiques, chacune avec le script qu'elle vise, et
    `reglages` les décisions de suivi jointes à la page. `empreinte` et `fichiers` (taille et date de chaque fichier lu) disent si l'extrait est à jour.
    """

    id: str
    titre: str
    statut: str
    date_mesure: datetime
    analyses: tuple[AnalyseRelue, ...] = ()
    titres: dict[str, str] = field(default_factory=dict)
    mesures: tuple[tuple[str, MesureAncienne], ...] = ()
    reglages: tuple[ReglagesEnregistres, ...] = ()
    empreinte: str = ""
    fichiers: dict[str, tuple[int, int]] = field(default_factory=dict)


# --- Lecture d'une page ---------------------------------------------------------------------


def en_une_ligne(erreur: Exception) -> str:
    return " ".join(str(erreur).split())


def _fichiers_utiles(page: Page) -> list[str]:
    """Les fichiers d'une page que lit le suivi, relatifs à son dossier."""
    fichiers = []
    for piece in page.pieces_jointes:
        parties = PurePosixPath(piece.chemin).parts
        if len(parties) == 4 and parties[1] == DOSSIER_ANALYSES:
            if parties[3] in _FICHIERS_LUS:
                fichiers.append(piece.chemin)
    fichiers += [piece.chemin for piece in _pieces_reglages(page)]
    if TAG_HISTORIQUE in page.tags:
        fichiers += [tableau.fichier for tableau in tableaux_historiques(page)]
    return fichiers


def _pieces_reglages(page: Page) -> list[PieceJointe]:
    return [
        piece
        for piece in page.pieces_jointes
        if len(parties := PurePosixPath(piece.chemin).parts) == 4
        and (parties[1], parties[3]) == (DOSSIER_SUIVIS, FICHIER_REGLAGES)
    ]


def _relire_reglages(
    archive: Archive, page: Page, problemes: list[str]
) -> tuple[ReglagesEnregistres, ...]:
    """Relit les décisions de suivi d'une page ; une décision illisible est expliquée."""
    lus = []
    for piece in _pieces_reglages(page):
        ou = f"Page « {page.id} » : les réglages « {PurePosixPath(piece.chemin).parts[2]} »"
        try:
            chemin = archive.emplacement_piece_jointe(page.id, piece.chemin)
            contenu = chemin.read_bytes()
            lus.append(reglages_depuis_json(json.loads(contenu)))
        except (OSError, ValueError, KeyError, TypeError) as erreur:
            problemes.append(f"{ou} sont illisibles ({en_une_ligne(erreur)}).")
            continue
        if hashlib.sha256(contenu).hexdigest() != piece.empreinte:
            problemes.append(f"{ou} ont été modifiés hors du logiciel : à vérifier.")
    return tuple(lus)


def _dater(dossier: Path, fichiers: list[str]) -> dict[str, tuple[int, int]]:
    """Taille et date de chaque fichier ; un fichier absent vaut (-1, -1)."""
    dates = {}
    for fichier in fichiers:
        try:
            infos = (dossier / fichier).stat()
            dates[fichier] = (infos.st_size, infos.st_mtime_ns)
        except OSError:
            dates[fichier] = (-1, -1)
    return dates


def _empreinte_page(dossier: Path) -> str:
    contenu = insister((dossier / "page.json").read_bytes)()
    return hashlib.sha256(contenu).hexdigest()


def _relire(
    page: Page, analyse: AnalyseArchivee, problemes: list[str]
) -> AnalyseRelue | None:
    """Relit les grandeurs d'une analyse ; None, avec l'explication, si c'est impossible."""
    ou = f"Page « {page.id} » : l'analyse « {analyse.dossier.name} »"
    attendue = {p.chemin: p.empreinte for p in page.pieces_jointes}.get(
        f"pieces_jointes/{analyse.destination}/resultats.json"
    )
    try:
        contenu = (analyse.dossier / "resultats.json").read_bytes()
        grandeurs = decoder_grandeurs(contenu)
    except (OSError, ValueError, KeyError, TypeError):
        problemes.append(f"{ou} n'a pas de résultats lisibles.")
        return None
    if attendue is not None and hashlib.sha256(contenu).hexdigest() != attendue:
        problemes.append(
            f"{ou} a été modifiée hors du logiciel : ses valeurs sont à vérifier."
        )
    return AnalyseRelue(
        InfoPage(page.id, page.titre, page.date_mesure),
        analyse.script,
        analyse.version,
        analyse.date,
        grandeurs,
        {},
        analyse.dossier,
    )


def _extraire(
    archive: Archive, id_page: str, empreinte: str, problemes: list[str]
) -> ExtraitPage:
    """Lit une page et ses analyses. Ce qui est illisible est sauté et expliqué."""
    page = archive.lire_page(id_page)
    # Datés avant d'être lus : un fichier changé pendant la lecture sera relu ensuite.
    fichiers = _dater(archive.emplacement_page(id_page), _fichiers_utiles(page))
    dernieres = {a.script: a for a in analyses_de_la_page(archive, page, problemes)}
    relues = [_relire(page, analyse, problemes) for analyse in dernieres.values()]
    mesures: list[tuple[str, MesureAncienne]] = []
    if TAG_HISTORIQUE in page.tags:
        try:
            with _ACCES_HISTORIQUE:
                mesures = mesures_de_la_page(archive, page)
        except (OSError, ValueError, KeyError) as erreur:
            problemes.append(
                f"Page « {id_page} » : données historiques illisibles, "
                f"{en_une_ligne(erreur)}"
            )
    return ExtraitPage(
        id=page.id,
        titre=page.titre,
        statut=page.statut,
        date_mesure=page.date_mesure,
        analyses=tuple(relue for relue in relues if relue is not None),
        titres={script: analyse.titre for script, analyse in dernieres.items()},
        mesures=tuple(mesures),
        reglages=_relire_reglages(archive, page, problemes),
        empreinte=empreinte,
        fichiers=fichiers,
    )


# --- Cache ----------------------------------------------------------------------------------


def dossier_cache_par_defaut() -> Path:
    """Le dossier du cache, sur ce PC : `MEDPHYSSUIVI_CACHE` permet de le déplacer."""
    choisi = os.environ.get("MEDPHYSSUIVI_CACHE")
    if choisi:
        return Path(choisi)
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("XDG_CACHE_HOME")
    return Path(base or Path.home() / ".cache") / "medphyssuivi" / "cache"


def _vers_json(extrait: ExtraitPage) -> dict[str, Any]:
    return {
        "titre": extrait.titre,
        "statut": extrait.statut,
        "date_mesure": extrait.date_mesure.isoformat(),
        "analyses": [
            {
                "script": a.script,
                "version": a.version,
                "date": a.date_analyse.isoformat(),
                "dossier": a.dossier.name,
                "grandeurs": {cle: asdict(g) for cle, g in a.grandeurs.items()},
            }
            for a in extrait.analyses
        ],
        "titres": extrait.titres,
        "mesures": [
            [script, asdict(mesure) | {"date": mesure.date.isoformat()}]
            for script, mesure in extrait.mesures
        ],
        "reglages": [reglages_vers_json(r) for r in extrait.reglages],
        "empreinte": extrait.empreinte,
        "fichiers": extrait.fichiers,
    }


def _depuis_json(
    archive: Archive, id_page: str, contenu: dict[str, Any]
) -> ExtraitPage:
    date_mesure = datetime.fromisoformat(contenu["date_mesure"])
    analyses = archive.emplacement_page(id_page) / "pieces_jointes" / DOSSIER_ANALYSES
    return ExtraitPage(
        id=id_page,
        titre=contenu["titre"],
        statut=contenu["statut"],
        date_mesure=date_mesure,
        analyses=tuple(
            AnalyseRelue(
                InfoPage(id_page, contenu["titre"], date_mesure),
                a["script"],
                a["version"],
                datetime.fromisoformat(a["date"]),
                {cle: Grandeur(**g) for cle, g in a["grandeurs"].items()},
                {},
                analyses / a["dossier"],
            )
            for a in contenu["analyses"]
        ),
        titres=contenu["titres"],
        mesures=tuple(
            (
                script,
                MesureAncienne(**m | {"date": datetime.fromisoformat(m["date"])}),
            )
            for script, m in contenu["mesures"]
        ),
        reglages=tuple(reglages_depuis_json(r) for r in contenu["reglages"]),
        empreinte=contenu["empreinte"],
        fichiers={nom: (t, d) for nom, (t, d) in contenu["fichiers"].items()},
    )


class CacheExtraits:
    """Les extraits déjà lus, sur ce PC. Un cache absent, abîmé ou ancien est ignoré."""

    def __init__(self, dossier: Path | None = None) -> None:
        self.dossier = dossier or dossier_cache_par_defaut()

    def chemin(self, archive: Archive) -> Path:
        """Le fichier d'un cahier, nommé d'après son emplacement."""
        emplacement = os.path.normcase(
            os.path.abspath(chemin_affichable(archive.racine))
        )
        nom = hashlib.sha256(emplacement.encode("utf-8")).hexdigest()[:24]
        return self.dossier / f"{nom}.json"

    def lire(self, archive: Archive) -> tuple[str, dict[str, ExtraitPage]]:
        """Renvoie le commit du cahier à la dernière lecture complète, et ses extraits."""
        try:
            contenu = json.loads(self.chemin(archive).read_text(encoding="utf-8"))
            if contenu["format"] != FORMAT_CACHE:
                return "", {}
            return contenu["commit"], {
                id_page: _depuis_json(archive, id_page, extrait)
                for id_page, extrait in contenu["pages"].items()
            }
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return "", {}

    def ecrire(
        self, archive: Archive, commit: str, extraits: dict[str, ExtraitPage]
    ) -> None:
        """Garde les extraits. Un échec est sans conséquence : ils seront relus."""
        contenu = {
            "format": FORMAT_CACHE,
            "cahier": chemin_affichable(archive.racine),
            "commit": commit,
            "pages": {i: _vers_json(extrait) for i, extrait in extraits.items()},
        }
        try:
            self.dossier.mkdir(parents=True, exist_ok=True)
            ecrire_atomique(
                self.chemin(archive), json.dumps(contenu, ensure_ascii=False)
            )
        except OSError:
            return


# --- Lecture d'un cahier ----------------------------------------------------------------------


def lire_extraits(
    archive: Archive, cache: CacheExtraits | None = None, rapide: bool = False
) -> tuple[list[ExtraitPage], list[str]]:
    """Lit toutes les pages d'un cahier ; renvoie leurs extraits et les problèmes rencontrés.

    Avec un cache, seules les pages changées sont relues. `rapide` fait confiance au dernier
    commit du cahier : s'il n'a pas bougé, aucune page n'est ouverte. Cela suffit pour la
    liste des machines, mais ignore un fichier modifié à la main depuis.
    """
    if cache is None:
        return _parcourir(archive, {})
    commit_connu, connus = cache.lire(archive)
    # Lu avant les pages : une écriture faite pendant la lecture sera vue la fois suivante.
    commit = archive.dernier_commit()
    if rapide and commit == commit_connu:
        return list(connus.values()), []
    extraits, problemes = _parcourir(archive, connus)
    # Une page qui pose problème est relue à chaque fois, pour que le problème reste signalé.
    fautives = {
        p for p in connus.keys() | {e.id for e in extraits} if _cite(problemes, p)
    }
    gardes = {e.id: e for e in extraits if e.id not in fautives}
    if gardes != connus or commit != commit_connu:
        cache.ecrire(archive, "" if problemes else commit, gardes)
    return extraits, problemes


def _cite(problemes: list[str], id_page: str) -> bool:
    return any(f"« {id_page} »" in probleme for probleme in problemes)


def _parcourir(
    archive: Archive, connus: dict[str, ExtraitPage]
) -> tuple[list[ExtraitPage], list[str]]:
    def lire(id_page: str) -> tuple[ExtraitPage | None, list[str]]:
        problemes: list[str] = []
        try:
            dossier = archive.emplacement_page(id_page)
            empreinte = _empreinte_page(dossier)
            connu = connus.get(id_page)
            if (
                connu is not None
                and connu.empreinte == empreinte
                and _dater(dossier, list(connu.fichiers)) == connu.fichiers
            ):
                return connu, []
            return _extraire(archive, id_page, empreinte, problemes), problemes
        except Exception as erreur:  # noqa: BLE001 - une page abîmée ne cache pas les autres
            return None, [f"Page « {id_page} » illisible : {en_une_ligne(erreur)}"]

    with ThreadPoolExecutor(_LECTURES_SIMULTANEES) as lecteurs:
        # `map` rend les pages dans l'ordre du cahier, quel que soit l'ordre de lecture.
        lues = list(lecteurs.map(lire, archive.identifiants()))
    return (
        [extrait for extrait, _ in lues if extrait is not None],
        [probleme for _, problemes in lues for probleme in problemes],
    )
