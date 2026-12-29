"""Séries d'une machine : chaque grandeur de son cahier, au fil des contrôles.

Rien n'est calculé ici : les valeurs sont celles des analyses enregistrées par
MedPhysAnalysis et des données historiques. Elles passent par `ResultatsPrecedents.serie()`,
comme dans un script de constance, qui donne donc les mêmes chiffres.
"""

from collections import defaultdict
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path

from medphysanalysis.archivage import (
    AnalyseArchivee,
    analyses_de_la_page,
    mesures_de_la_page,
)
from medphysanalysis.resultats import lire_grandeurs
from medphysanalysis.script import (
    AnalyseRelue,
    InfoPage,
    MesureAncienne,
    ResultatsPrecedents,
)
from medphystools import Archive
from medphystools.donnees_historiques import TAG_HISTORIQUE
from medphystools.fichiers import FichierManquant, empreinte_fichier
from medphystools.page import Page


@dataclass(frozen=True)
class Point:
    """Une mesure d'une série : sa valeur et ce qui permet de remonter au contrôle.

    `u` est l'incertitude-type (k = 1). `dossier` est celui de l'analyse, None pour une
    mesure historique. `statut` est celui de la page : « brouillon », « validée »…
    """

    date: datetime
    valeur: float
    u: float
    page: str
    titre_page: str
    statut: str
    version: str = ""
    commentaire: str = ""
    dossier: Path | None = None

    @property
    def historique(self) -> bool:
        return self.dossier is None

    @property
    def brouillon(self) -> bool:
        return self.statut == "brouillon"


@dataclass(frozen=True)
class SerieSuivie:
    """Une grandeur au fil des contrôles, de la plus ancienne mesure à la plus récente.

    `script` est vide pour une grandeur historique qui ne correspond à aucune analyse.
    """

    script: str
    grandeur: str
    unite: str
    points: tuple[Point, ...]
    libelle: str = ""
    titre_script: str = ""

    @property
    def nom(self) -> str:
        """La désignation de la série : `script.grandeur`."""
        return _nom(self.script, self.grandeur)

    @property
    def changements_de_version(self) -> list[int]:
        """Les positions des points calculés par une autre version du script que le précédent.

        Un saut à cet endroit peut venir du calcul, et non de la machine. Les mesures
        historiques, sans version, ne comptent pas.
        """
        changements = []
        precedente = None
        for position, point in enumerate(self.points):
            if point.historique:
                continue
            if precedente is not None and point.version != precedente:
                changements.append(position)
            precedente = point.version
        return changements


@dataclass(frozen=True)
class SeriesMachine:
    """Tout ce qui se suit dans un cahier.

    `retirees` donne, pour chaque série impossible à tracer, la raison. `problemes` liste ce
    qui n'a pas pu être lu : les autres mesures restent.
    """

    series: dict[str, SerieSuivie]
    retirees: dict[str, str]
    problemes: tuple[str, ...]


def _nom(script: str, grandeur: str) -> str:
    return f"{script}.{grandeur}" if script else grandeur


def lire_series(archive: Archive) -> SeriesMachine:
    """Relit toutes les séries d'un cahier, sans rien y écrire ni charger d'image."""
    problemes: list[str] = []
    pages: dict[str, Page] = {}
    analyses: dict[str, list[AnalyseRelue]] = defaultdict(list)
    historiques: dict[str, list[MesureAncienne]] = defaultdict(list)
    titres: dict[str, str] = {}

    for id_page in archive.identifiants():
        try:
            page = archive.lire_page(id_page)
        except Exception as erreur:  # noqa: BLE001 - une page abîmée ne cache pas les autres
            problemes.append(f"Page « {id_page} » illisible : {_en_une_ligne(erreur)}")
            continue
        pages[id_page] = page
        # Une seule analyse par script et par page : la dernière enregistrée.
        dernieres = {a.script: a for a in analyses_de_la_page(archive, page, problemes)}
        # L'identifiant d'une page commence par sa date : le titre le plus récent reste.
        titres |= {script: a.titre for script, a in dernieres.items()}
        for script, analyse in dernieres.items():
            relue = _relire(page, analyse, problemes)
            if relue is not None:
                analyses[script].append(relue)
        if TAG_HISTORIQUE in page.tags:
            try:
                mesures = mesures_de_la_page(archive, page)
            except (OSError, ValueError, KeyError) as erreur:
                problemes.append(
                    f"Page « {id_page} » : données historiques illisibles, "
                    f"{_en_une_ligne(erreur)}"
                )
                continue
            for script, mesure in mesures:
                historiques[script].append(mesure)

    series: dict[str, SerieSuivie] = {}
    retirees: dict[str, str] = {}
    for script, grandeur in _grandeurs_a_suivre(analyses, historiques):
        # Une mesure historique sans nom de script vaut pour tous ceux qui ont ce résultat.
        anciennes = historiques.get(script, []) + (historiques[""] if script else [])
        try:
            serie = _construire(
                script, grandeur, analyses.get(script, []), anciennes, pages
            )
        except ValueError as erreur:
            retirees[_nom(script, grandeur)] = _en_une_ligne(erreur)
            continue
        series[serie.nom] = replace(serie, titre_script=titres.get(script, ""))
    return SeriesMachine(series, retirees, tuple(problemes))


def _relire(
    page: Page, analyse: AnalyseArchivee, problemes: list[str]
) -> AnalyseRelue | None:
    """Relit les grandeurs d'une analyse ; None, avec l'explication, si c'est impossible."""
    ou = f"Page « {page.id} » : l'analyse « {analyse.dossier.name} »"
    chemin = analyse.dossier / "resultats.json"
    attendue = {p.chemin: p.empreinte for p in page.pieces_jointes}.get(
        f"pieces_jointes/{analyse.destination}/resultats.json"
    )
    try:
        grandeurs = lire_grandeurs(analyse.dossier)
        if attendue is not None and empreinte_fichier(chemin) != attendue:
            problemes.append(
                f"{ou} a été modifiée hors du logiciel : ses valeurs sont à vérifier."
            )
    except (OSError, ValueError, KeyError, TypeError, FichierManquant):
        problemes.append(f"{ou} n'a pas de résultats lisibles.")
        return None
    return AnalyseRelue(
        InfoPage(page.id, page.titre, page.date_mesure),
        analyse.script,
        analyse.version,
        analyse.date,
        grandeurs,
        {},
        analyse.dossier,
    )


def _grandeurs_a_suivre(
    analyses: dict[str, list[AnalyseRelue]],
    historiques: dict[str, list[MesureAncienne]],
) -> list[tuple[str, str]]:
    """Les couples (script, grandeur) du cahier, dans l'ordre alphabétique."""
    trouvees = {
        (script, grandeur)
        for script, relues in analyses.items()
        for relue in relues
        for grandeur in relue.grandeurs
    }
    trouvees |= {
        (script, mesure.grandeur)
        for script, mesures in historiques.items()
        if script
        for mesure in mesures
    }
    # Sans nom de script, une mesure historique ne fait une série que si aucun ne la prend.
    prises = {grandeur for _, grandeur in trouvees}
    seules = {m.grandeur for m in historiques.get("", [])} - prises
    return sorted(trouvees | {("", grandeur) for grandeur in seules})


def _construire(
    script: str,
    grandeur: str,
    analyses: list[AnalyseRelue],
    historiques: list[MesureAncienne],
    pages: dict[str, Page],
) -> SerieSuivie:
    """Assemble une série. Lève `ValueError` si ses unités sont incompatibles."""
    precedents = ResultatsPrecedents(analyses, historiques)
    lignes = precedents.serie(grandeur)
    # Ce que `serie()` ne donne pas, dans le même ordre qu'elle : analyses puis mesures
    # historiques, triées par date.
    retenues = [a for a in precedents.analyses if grandeur in a.grandeurs]
    complements: list[tuple[datetime, Path | None, str]] = [
        (a.page.date_mesure, a.dossier, "") for a in retenues
    ]
    complements += [
        (m.date, None, m.commentaire)
        for m in precedents.historiques
        if m.grandeur == grandeur
    ]
    complements.sort(key=lambda complement: complement[0])
    points = tuple(
        Point(
            date=quand,
            valeur=float(ligne.valeur),
            u=float(ligne.u),
            page=ligne.page,
            titre_page=pages[ligne.page].titre,
            statut=pages[ligne.page].statut,
            version=ligne.version,
            commentaire=commentaire,
            dossier=dossier,
        )
        for ligne, (quand, dossier, commentaire) in zip(
            lignes.itertuples(), complements, strict=True
        )
    )
    return SerieSuivie(
        script=script,
        grandeur=grandeur,
        unite=lignes["unite"].iloc[-1],
        points=points,
        libelle=retenues[-1].grandeurs[grandeur].libelle if retenues else "",
    )


def _en_une_ligne(erreur: Exception) -> str:
    return " ".join(str(erreur).split())
