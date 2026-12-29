"""Séries d'une machine : chaque grandeur de son cahier, au fil des contrôles.

Rien n'est calculé ici : les valeurs sont celles des analyses enregistrées par
MedPhysAnalysis et des données historiques. Elles passent par `ResultatsPrecedents.serie()`,
comme dans un script de constance, qui donne donc les mêmes chiffres.
"""

from collections import defaultdict
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path

from medphysanalysis.script import (
    AnalyseRelue,
    MesureAncienne,
    ResultatsPrecedents,
)
from medphystools import Archive

from medphyssuivi.extraits import (
    CacheExtraits,
    ExtraitPage,
    en_une_ligne,
    lire_extraits,
)
from medphyssuivi.reglages import (
    CarteSuivie,
    Reglages,
    ReglagesEnregistres,
    dans_l_unite,
    tracer,
)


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
    qui n'a pas pu être lu : les autres mesures restent. `reglages` donne les décisions
    enregistrées pour chaque série, de la plus ancienne à celle en vigueur.
    """

    series: dict[str, SerieSuivie]
    retirees: dict[str, str]
    problemes: tuple[str, ...]
    reglages: dict[str, tuple[ReglagesEnregistres, ...]] = field(default_factory=dict)

    @property
    def nouvelles(self) -> list[str]:
        """Les séries pour lesquelles rien n'a encore été décidé : à signaler."""
        return [nom for nom in self.series if nom not in self.reglages]

    def en_vigueur(self, nom: str) -> ReglagesEnregistres | None:
        """La dernière décision enregistrée pour une série, None si elle n'en a pas."""
        decisions = self.reglages.get(nom)
        return decisions[-1] if decisions else None

    def reglages_de(self, nom: str) -> Reglages:
        """Les réglages à appliquer à une série : les derniers enregistrés, ou par défaut.

        Ils sont donnés dans l'unité de la série. Lève `ValueError` si c'est impossible.
        """
        decision = self.en_vigueur(nom)
        unite = self.series[nom].unite
        if decision is None:
            return Reglages(unite)
        return dans_l_unite(decision.reglages, unite)

    def carte(self, nom: str) -> CarteSuivie:
        """La carte de contrôle d'une série, avec ses réglages en vigueur."""
        return tracer(self.series[nom], self.reglages_de(nom), self.en_vigueur(nom))


def _nom(script: str, grandeur: str) -> str:
    return f"{script}.{grandeur}" if script else grandeur


def lire_series(
    archive: Archive, cache: CacheExtraits | None = None, rapide: bool = False
) -> SeriesMachine:
    """Relit toutes les séries d'un cahier, sans rien y écrire ni charger d'image.

    `cache` évite de relire ce qui n'a pas changé ; `rapide` : voir `lire_extraits`.
    """
    extraits, problemes = lire_extraits(archive, cache, rapide)
    pages = {extrait.id: extrait for extrait in extraits}
    analyses: dict[str, list[AnalyseRelue]] = defaultdict(list)
    historiques: dict[str, list[MesureAncienne]] = defaultdict(list)
    titres: dict[str, str] = {}
    for extrait in extraits:
        for analyse in extrait.analyses:
            analyses[analyse.script].append(analyse)
        for script, mesure in extrait.mesures:
            historiques[script].append(mesure)
        # L'identifiant d'une page commence par sa date : le titre le plus récent reste.
        titres |= extrait.titres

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
            retirees[_nom(script, grandeur)] = en_une_ligne(erreur)
            continue
        series[serie.nom] = replace(serie, titre_script=titres.get(script, ""))
    decisions: dict[str, list[ReglagesEnregistres]] = defaultdict(list)
    for extrait in extraits:
        for decision in extrait.reglages:
            decisions[decision.serie].append(decision)
    return SeriesMachine(
        series,
        retirees,
        tuple(problemes),
        {
            nom: tuple(sorted(prises, key=lambda d: (d.rang, d.date)))
            for nom, prises in decisions.items()
        },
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
    pages: dict[str, ExtraitPage],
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
