"""Correspondance des entrées d'un script avec les variables des pages du cahier.

Chaque entrée est cherchée par son nom normalisé. Une entrée introuvable s'assigne à la
main parmi les variables compatibles : même nature, unité compatible. Seule une entrée
facultative peut rester vide.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Literal

from medphystools.page import (
    ColonneCalculee,
    ColonneIncertitude,
    Fichier,
    GrandeurDerivee,
    Identifiant,
    Indicateur,
    Page,
    Scalaire,
    Tableau,
)
from medphystools.unites import sont_compatibles

from medphysanalysis.declaration import DescriptionScript, EntreeCahier

Etat = Literal["trouvee", "assignee", "absente", "vide", "incompatible"]
SYMBOLES = {
    "trouvee": "✓",
    "assignee": "✓",
    "absente": "✗",
    "vide": "–",
    "incompatible": "✗",
}


@dataclass(frozen=True)
class Assignation:
    """Où lire une entrée : la variable choisie dans chaque page, et ses colonnes.

    Pour une entrée simple, une seule page. Pour une entrée `ParPage`, une page par valeur.
    Aucune page : l'entrée est laissée vide. `colonnes` associe une colonne attendue à la
    colonne réelle du tableau.
    """

    noms: Mapping[str, str] = field(default_factory=dict)
    colonnes: Mapping[str, str] = field(default_factory=dict)

    def vers_json(self) -> dict:
        return {"noms": dict(self.noms), "colonnes": dict(self.colonnes)}

    @classmethod
    def depuis_json(cls, donnees: Mapping) -> Assignation:
        return cls(dict(donnees.get("noms", {})), dict(donnees.get("colonnes", {})))


@dataclass(frozen=True)
class EtatEntree:
    """Ce qu'on sait d'une entrée : où elle est lue, et ce qui ne va pas."""

    entree: EntreeCahier
    assignation: Assignation
    etat: Etat
    message: str = ""

    @property
    def symbole(self) -> str:
        return SYMBOLES[self.etat]

    @property
    def bloquante(self) -> bool:
        return self.etat in ("absente", "incompatible")

    @property
    def texte_trouve(self) -> str:
        if not self.assignation.noms:
            return "—"
        noms = sorted(set(self.assignation.noms.values()))
        texte = ", ".join(noms)
        if self.entree.par_page:
            texte += f" ({len(self.assignation.noms)} page(s))"
        return texte


# --- Variables d'une page -----------------------------------------------------------------


def _grandeur(page: Page, nom: str) -> object | None:
    try:
        return page.grandeur(nom)
    except (KeyError, ValueError):
        return None


def _unite_de(grandeur: object) -> str | None:
    if isinstance(grandeur, Scalaire):
        return grandeur.unite
    if isinstance(grandeur, (GrandeurDerivee, Indicateur)):
        return grandeur.unite
    return None


def _est_de_nature(page: Page, grandeur: object, entree: EntreeCahier) -> bool:
    if entree.nature == "mesure":
        return isinstance(grandeur, (Scalaire, GrandeurDerivee, Indicateur))
    if entree.nature == "texte":
        return isinstance(grandeur, Identifiant)
    if entree.nature == "tableau":
        return isinstance(grandeur, Tableau)
    if entree.nature == "serie_dicom":
        return isinstance(grandeur, Fichier) and grandeur.dicom is not None
    if entree.nature == "fichier":
        return isinstance(grandeur, Fichier) and grandeur.dicom is None
    return False


def colonnes_du_tableau(page: Page, nom: str) -> dict[str, str]:
    """Les colonnes d'un tableau, calculées comprises, avec leur unité."""
    tableau = _grandeur(page, nom)
    if not isinstance(tableau, Tableau):
        return {}
    colonnes = {
        c.nom: getattr(c, "unite", "")
        for c in tableau.colonnes
        if not isinstance(c, ColonneIncertitude)
    }
    for grandeur in page.mesures:
        if isinstance(grandeur, ColonneCalculee) and nom in grandeur.tableaux:
            colonnes[grandeur.nom] = grandeur.unite
    return colonnes


def probleme(
    page: Page, entree: EntreeCahier, nom: str, colonnes: Mapping[str, str]
) -> str:
    """Ce qui empêche de lire `nom` pour cette entrée ; vide si tout va bien."""
    grandeur = _grandeur(page, nom)
    if grandeur is None and entree.nature == "fichier":
        if any(p.identifiant == nom for p in page.pieces_jointes):
            return ""
    if grandeur is None:
        return f"« {nom} » n'existe pas dans la page {page.id}."
    if not _est_de_nature(page, grandeur, entree):
        return f"« {nom} » n'est pas un(e) {entree.attendu.split(' ')[0]}."
    if entree.nature == "mesure" and entree.cahier.unite:
        unite = _unite_de(grandeur) or "1"
        if not sont_compatibles(unite, entree.cahier.unite):
            return f"« {nom} » est en {unite}, incompatible avec {entree.cahier.unite}."
    if entree.nature == "serie_dicom" and entree.cahier.modalite:
        modalite = grandeur.dicom.modalite  # type: ignore[union-attr]
        if modalite != entree.cahier.modalite:
            return f"« {nom} » est une série {modalite}, pas {entree.cahier.modalite}."
    if entree.nature == "tableau" and entree.cahier.colonnes:
        reelles = colonnes_du_tableau(page, nom)
        for attendue, unite in entree.cahier.colonnes.items():
            colonne = colonnes.get(attendue, attendue)
            if colonne not in reelles:
                return f"Colonne « {attendue} » à choisir dans le tableau « {nom} »."
            if unite and not sont_compatibles(reelles[colonne] or "1", unite):
                return (
                    f"La colonne « {colonne} » est en {reelles[colonne]}, "
                    f"incompatible avec {unite}."
                )
    return ""


def variables_compatibles(page: Page, entree: EntreeCahier) -> list[str]:
    """Les variables de la page qui peuvent remplir cette entrée, colonnes mises à part."""
    noms = [
        g.nom
        for g in page.mesures
        if _est_de_nature(page, g, entree)
        and not (
            entree.nature == "mesure"
            and entree.cahier.unite
            and not sont_compatibles(_unite_de(g) or "1", entree.cahier.unite)
        )
        and not (
            entree.nature == "serie_dicom"
            and entree.cahier.modalite
            and g.dicom.modalite != entree.cahier.modalite  # type: ignore[union-attr]
        )
    ]
    if entree.nature == "fichier":
        noms += [p.identifiant for p in page.pieces_jointes if p.identifiant]
    return noms


# --- Correspondance automatique et bilan --------------------------------------------------


def _colonnes_par_defaut(page: Page, entree: EntreeCahier, nom: str) -> dict[str, str]:
    """Les colonnes attendues présentes sous le même nom."""
    if entree.nature != "tableau" or not entree.cahier.colonnes:
        return {}
    reelles = colonnes_du_tableau(page, nom)
    return {c: c for c in entree.cahier.colonnes if c in reelles}


def correspondance_automatique(
    description: DescriptionScript, pages: Sequence[Page]
) -> dict[str, Assignation]:
    """Cherche chaque entrée par son nom normalisé dans les pages choisies.

    Une entrée simple est lue dans la page la plus récente qui la contient. Une entrée
    `ParPage` est lue dans chaque page qui la contient.
    """
    recentes = sorted(pages, key=lambda p: p.date_mesure, reverse=True)
    resultat: dict[str, Assignation] = {}
    for entree in description.entrees:
        nom = entree.cahier.nom
        noms: dict[str, str] = {}
        colonnes: dict[str, str] = {}
        for page in recentes:
            if nom not in variables_compatibles(page, entree):
                continue
            noms[page.id] = nom
            colonnes = colonnes or _colonnes_par_defaut(page, entree, nom)
            if not entree.par_page:
                break
        resultat[entree.argument] = Assignation(noms, colonnes)
    return resultat


def bilan(
    description: DescriptionScript,
    pages: Sequence[Page],
    assignations: Mapping[str, Assignation],
) -> list[EtatEntree]:
    """L'état de chaque entrée, avec l'assignation donnée."""
    par_id = {p.id: p for p in pages}
    etats = []
    for entree in description.entrees:
        assignation = assignations.get(entree.argument, Assignation())
        if not assignation.noms:
            etat: Etat = "vide" if entree.facultative else "absente"
            message = "" if entree.facultative else "Variable introuvable : à choisir."
            etats.append(EtatEntree(entree, assignation, etat, message))
            continue
        messages = []
        for id_page, nom in assignation.noms.items():
            page = par_id.get(id_page)
            if page is None:
                messages.append(f"La page {id_page} n'est pas choisie.")
                continue
            texte = probleme(page, entree, nom, assignation.colonnes)
            if texte:
                messages.append(texte)
        if messages:
            etats.append(
                EtatEntree(entree, assignation, "incompatible", " ".join(messages))
            )
            continue
        exacte = all(n == entree.cahier.nom for n in assignation.noms.values()) and all(
            a == r for a, r in assignation.colonnes.items()
        )
        etats.append(
            EtatEntree(entree, assignation, "trouvee" if exacte else "assignee")
        )
    return etats


def pret(etats: Sequence[EtatEntree]) -> bool:
    """Vrai si toutes les entrées obligatoires sont lisibles."""
    return not any(e.bloquante for e in etats)
