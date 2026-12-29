"""Import de mesures antérieures au cahier, depuis un CSV ou un classeur Excel.

Le fichier a une ligne par mesure : `date;grandeur;valeur;u;unite;commentaire`. Il devient
une page « données historiques », avec un tableau par grandeur et le fichier d'origine en
pièce jointe. MedPhysAnalysis place ensuite ces mesures avant celles du cahier dans un suivi.

L'import est tout ou rien : une seule ligne fausse le refuse, avec la liste des erreurs.
"""

import re
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

from medphystools.archive import Archive
from medphystools.dates import DateInvalide, ecrire_date_iso, lire_date, maintenant
from medphystools.edition import (
    lire_nombre,
    modifier_champs,
    nouvelle_page,
    suggerer_nom,
)
from medphystools.importation import ImportImpossible, lire_fichier
from medphystools.page import (
    ColonneDate,
    ColonneIdentifiant,
    ColonneIncertitude,
    ColonneNumerique,
    OngletDonnees,
    Page,
    Tableau,
)
from medphystools.unites import verifier_unite

TAG_HISTORIQUE = "donnees-historiques"
TITRE_PAR_DEFAUT = "Données historiques"
COLONNES = ("date", "grandeur", "valeur", "u", "unite", "commentaire")
_OBLIGATOIRES = ("date", "grandeur", "valeur", "unite")
# Sépare le script de la grandeur dans un nom de tableau, où le point est interdit.
SEPARATEUR_SCRIPT = "__"
_JOUR_FRANCAIS = re.compile(r"^(\d{1,2})/(\d{1,2})/(\d{4})$")


class HistoriqueInvalide(ValueError):
    """Le fichier ne peut pas être importé : `erreurs` donne toutes les raisons."""

    def __init__(self, erreurs: list[str]) -> None:
        self.erreurs = erreurs
        super().__init__("\n".join(erreurs))


@dataclass(frozen=True)
class MesureHistorique:
    """Une ligne du fichier. `u` est l'incertitude-type (k = 1), None si elle est inconnue."""

    date: datetime
    valeur: float
    u: float | None = None
    commentaire: str = ""


@dataclass
class SerieHistorique:
    """Les mesures d'une grandeur, de la plus ancienne à la plus récente, dans une unité.

    `nom` est la clé de la grandeur dans les résultats d'un script (`ecart_max`), ou, pour
    lever une ambiguïté, `script.grandeur` (`activimetre_linearite.ecart_max`).
    """

    nom: str
    unite: str
    mesures: list[MesureHistorique] = field(default_factory=list)

    @property
    def nom_tableau(self) -> str:
        return self.nom.replace(".", SEPARATEUR_SCRIPT)

    @property
    def sans_incertitude(self) -> int:
        return sum(m.u is None for m in self.mesures)


@dataclass
class DonneesHistoriques:
    """Un fichier relu et vérifié, prêt à devenir une page."""

    source: Path
    series: list[SerieHistorique]
    avertissements: list[str] = field(default_factory=list)

    @property
    def nombre(self) -> int:
        return sum(len(s.mesures) for s in self.series)


def _sans_accent(texte: str) -> str:
    decompose = unicodedata.normalize("NFD", texte)
    return "".join(c for c in decompose if not unicodedata.combining(c))


def _colonnes(entetes: list[str]) -> dict[str, int]:
    """La place de chaque colonne connue. Lève `HistoriqueInvalide` si l'une manque."""
    erreurs = []
    places: dict[str, int] = {}
    for place, entete in enumerate(entetes):
        texte = entete.strip()
        if not texte:
            continue
        if texte == "U":
            erreurs.append(
                "Colonne « U » : donner l'incertitude-type dans une colonne « u » "
                "(k = 1), soit U divisée par son facteur k."
            )
            continue
        nom = _sans_accent(texte).lower()
        if nom not in COLONNES:
            erreurs.append(f"Colonne « {texte} » inconnue.")
        elif nom in places:
            erreurs.append(f"Colonne « {texte} » présente deux fois.")
        else:
            places[nom] = place
    manquantes = [c for c in _OBLIGATOIRES if c not in places]
    if manquantes:
        erreurs.append(f"Colonne(s) absente(s) : {', '.join(manquantes)}.")
    if erreurs:
        erreurs.append(f"Première ligne attendue : {';'.join(COLONNES)}")
        raise HistoriqueInvalide(erreurs)
    return places


def lire_date_de_mesure(texte: str) -> datetime:
    """Une date `14/11/2026` ou `2026-11-14`, avec ou sans heure.

    Sans heure (Excel écrit alors minuit), la mesure est datée de midi : le jour reste le
    même quel que soit le fuseau de l'ordinateur qui relit la page.
    """
    propre = texte.strip()
    francais = _JOUR_FRANCAIS.match(propre)
    if francais:
        jour, mois, annee = (int(n) for n in francais.groups())
        propre = f"{annee:04d}-{mois:02d}-{jour:02d}"
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", propre):
            return lire_date(f"{propre}T12:00:00")
        instant = lire_date(propre)
    except DateInvalide as erreur:
        raise ValueError(
            f"date « {texte} » illisible : écrire 14/11/2026 ou 14/11/2026 09:30."
        ) from erreur
    if (instant.hour, instant.minute, instant.second) == (0, 0, 0):
        return instant.replace(tzinfo=None, hour=12).astimezone()
    return instant


def _verifier_nom(texte: str) -> str:
    morceaux = texte.split(".")
    if len(morceaux) <= 2 and all(m.isidentifier() for m in morceaux):
        return texte
    suggestion = suggerer_nom(texte)
    raise ValueError(
        f"grandeur « {texte} » invalide : lettres, chiffres et _ seulement"
        + (f", par exemple « {suggestion} »." if suggestion else ".")
    )


def _lire_ligne(cellules: dict[str, str]) -> tuple[str, str, MesureHistorique]:
    """Le nom, l'unité et la mesure d'une ligne. Lève `ValueError` avec toutes ses erreurs."""
    erreurs = []

    def lire(fonction, colonne):  # noqa: ANN001, ANN202 - petit utilitaire local
        try:
            return fonction(cellules[colonne])
        except ValueError as erreur:
            erreurs.append(str(erreur))
            return None

    vides = [c for c in _OBLIGATOIRES if not cellules[c]]
    if vides:
        raise ValueError(f"case(s) vide(s) : {', '.join(vides)}.")
    instant = lire(lire_date_de_mesure, "date")
    if instant is not None and instant > maintenant() + timedelta(days=1):
        erreurs.append(f"date « {cellules['date']} » dans le futur.")
    nom = lire(_verifier_nom, "grandeur")
    valeur = lire(lire_nombre, "valeur")
    u = lire(lire_nombre, "u") if cellules["u"] else None
    if u is not None and u < 0:
        erreurs.append("incertitude u négative.")
    verification = verifier_unite(cellules["unite"])
    if not verification.valide:
        erreurs.append(verification.message)
    if erreurs:
        raise ValueError(" ".join(erreurs))
    mesure = MesureHistorique(instant, valeur, u, cellules["commentaire"])
    return nom, cellules["unite"], mesure


def lire_historique(chemin: str | Path) -> DonneesHistoriques:
    """Relit et vérifie un fichier de mesures anciennes, sans rien écrire.

    Lève `HistoriqueInvalide`, avec toutes les erreurs du fichier et leur ligne.
    """
    chemin = Path(chemin)
    try:
        lignes = lire_fichier(chemin)
    except ImportImpossible as erreur:
        raise HistoriqueInvalide([str(erreur)]) from erreur
    if not lignes:
        raise HistoriqueInvalide(["Le fichier est vide."])
    places = _colonnes(lignes[0])
    series: dict[str, SerieHistorique] = {}
    erreurs: list[str] = []
    for numero, ligne in enumerate(lignes[1:], start=2):
        if not any(ligne):
            continue
        cellules = {c: ligne[places[c]] if c in places else "" for c in COLONNES}
        try:
            nom, unite, mesure = _lire_ligne(cellules)
        except ValueError as erreur:
            erreurs.append(f"Ligne {numero} : {erreur}")
            continue
        serie = series.setdefault(nom, SerieHistorique(nom, unite))
        if serie.unite != unite:
            erreurs.append(
                f"Ligne {numero} : « {nom} » est en {unite}, mais en {serie.unite} plus "
                "haut. Une seule unité par grandeur."
            )
            continue
        serie.mesures.append(mesure)
    # Deux tableaux ne peuvent pas partager un fichier, et Windows ignore la casse.
    vus: dict[str, str] = {}
    for serie in series.values():
        autre = vus.setdefault(serie.nom_tableau.casefold(), serie.nom)
        if autre != serie.nom:
            erreurs.append(
                f"Grandeurs « {autre} » et « {serie.nom} » trop proches : à renommer."
            )
    if not series and not erreurs:
        erreurs.append("Le fichier ne contient aucune mesure.")
    if erreurs:
        raise HistoriqueInvalide(erreurs)
    donnees = DonneesHistoriques(chemin, list(series.values()))
    for serie in donnees.series:
        serie.mesures.sort(key=lambda m: m.date)
        doubles = len(serie.mesures) - len({(m.date, m.valeur) for m in serie.mesures})
        if doubles:
            donnees.avertissements.append(
                f"« {serie.nom} » : {doubles} mesure(s) répétée(s), à la même date et de "
                "même valeur."
            )
        if serie.sans_incertitude:
            donnees.avertissements.append(
                f"« {serie.nom} » : {serie.sans_incertitude} mesure(s) sans incertitude, "
                "comptée nulle."
            )
    return donnees


def _tableau(serie: SerieHistorique) -> Tableau:
    return Tableau(
        nom=serie.nom_tableau,
        fichier=f"brut/{serie.nom_tableau}.csv",
        commentaire=f"Mesures antérieures au cahier : {serie.nom}",
        colonnes=(
            ColonneDate(nom="date", commentaire="midi si l'heure est inconnue"),
            ColonneNumerique(nom="valeur", unite=serie.unite),
            ColonneIncertitude(
                nom="u",
                composante_de="valeur",
                type="B",
                unite=serie.unite,
                source="incertitude-type du fichier importé (k = 1)",
            ),
            ColonneIdentifiant(nom="commentaire"),
        ),
    )


def pages_historiques(archive: Archive) -> list[Page]:
    """Les pages de données historiques de l'archive, reconnues à leur tag."""
    pages = []
    for id_page in archive.identifiants():
        try:
            page = archive.lire_page(id_page)
        except (ValueError, OSError, KeyError):
            continue  # une page illisible est signalée ailleurs
        if TAG_HISTORIQUE in page.tags:
            pages.append(page)
    return pages


def tableaux_historiques(page: Page) -> list[Tableau]:
    """Les tableaux d'une page qui ont bien la forme d'une série historique."""
    return [
        g
        for g in page.mesures
        if isinstance(g, Tableau)
        and {"date", "valeur", "u"} <= {c.nom for c in g.colonnes}
    ]


def _deja_importees(archive: Archive, donnees: DonneesHistoriques) -> list[str]:
    """Dit quelles mesures sont déjà dans une page : les importer deux fois fausserait σ."""
    messages = []
    series = {s.nom_tableau: s for s in donnees.series}
    for page in pages_historiques(archive):
        for tableau in tableaux_historiques(page):
            serie = series.get(tableau.nom)
            if serie is None:
                continue
            relu = archive.lire_tableau(page.id, tableau.nom)
            connues = {
                (datetime.fromisoformat(d), v)
                for d, v in zip(relu["date"], relu["valeur"])
                if d is not None
            }
            communes = sum((m.date, m.valeur) in connues for m in serie.mesures)
            if communes:
                messages.append(
                    f"« {serie.nom} » : {communes} mesure(s) déjà importée(s) dans la "
                    f"page « {page.id} ». Les retirer du fichier, ou supprimer cette page."
                )
    return messages


def creer_page_historique(
    archive: Archive,
    donnees: DonneesHistoriques,
    auteur: str,
    machine: str | None = None,
    titre: str = TITRE_PAR_DEFAUT,
) -> Page:
    """Enregistre les mesures dans une nouvelle page, en brouillon, et la renvoie.

    Lève `HistoriqueInvalide` si une mesure est déjà dans une autre page historique.
    """
    deja = _deja_importees(archive, donnees)
    if deja:
        raise HistoriqueInvalide(deja)
    if machine:
        archive.declarer_machine(machine)
    tableaux = [_tableau(serie) for serie in donnees.series]
    page = nouvelle_page(
        archive,
        titre,
        maintenant(),
        auteur,
        machine or None,
        (TAG_HISTORIQUE,),
        f"Mesures antérieures au cahier, importées de {donnees.source.name}.",
    )
    onglets = [
        OngletDonnees(
            id=f"onglet_{rang}",
            type="tableau",
            titre=serie.nom,
            grandeurs=(serie.nom_tableau,),
        )
        for rang, serie in enumerate(donnees.series, start=1)
    ]
    page = modifier_champs(page, mesures=tableaux, onglets=onglets)
    archive.creer_page(
        page,
        tableaux={
            serie.nom_tableau: {
                "date": [ecrire_date_iso(m.date) for m in serie.mesures],
                "valeur": [m.valeur for m in serie.mesures],
                "u": [m.u for m in serie.mesures],
                "commentaire": [m.commentaire or None for m in serie.mesures],
            }
            for serie in donnees.series
        },
    )
    piece = archive.joindre_fichier(page.id, donnees.source)
    archive.modifier_page(page.model_copy(update={"pieces_jointes": (piece,)}))
    return archive.lire_page(page.id)
