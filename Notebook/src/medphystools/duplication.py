"""Duplication d'une page : fonctions pures, sans lecture ni écriture sur le disque.

Une copie complète reprend tout. Une copie sans les valeurs garde l'organisation : notes,
noms, unités, colonnes, formules, réglages des graphes et des ajustements.
"""

from datetime import datetime

from medphystools.gabarit import ajustement_de, dicom_attendus, prereglage_de
from medphystools.page import (
    Ajustement,
    CalculPrevu,
    ColonneCalculee,
    GrandeurDerivee,
    Identifiant,
    Onglet,
    OngletAjustements,
    OngletCalculs,
    OngletDicom,
    OngletDonnees,
    OngletGraphes,
    OngletNotes,
    OngletScalaires,
    Page,
    Scalaire,
    ScalairePrevu,
    Tableau,
)


def _scalaires_prevus(
    page: Page, onglet: OngletScalaires, deja_prevus: set[str]
) -> tuple[ScalairePrevu, ...]:
    """Les lignes à remplir. Un nom montré par deux onglets n'est préparé qu'une fois."""
    resultat: list[ScalairePrevu] = []
    for nom in onglet.grandeurs:
        grandeur = next((g for g in page.mesures if g.nom == nom), None)
        if isinstance(grandeur, (Scalaire, Identifiant)):
            resultat.append(
                ScalairePrevu(
                    nature=grandeur.nature,
                    nom=nom,
                    unite=getattr(grandeur, "unite", None),
                )
            )
    resultat += onglet.prevus
    uniques = {p.nom: p for p in resultat if p.nom not in deja_prevus}
    deja_prevus.update(uniques)
    return tuple(uniques.values())


def _calculs_prevus(
    page: Page, onglet: OngletCalculs, deja_prevus: set[str]
) -> tuple[CalculPrevu, ...]:
    resultat: list[CalculPrevu] = []
    for nom in onglet.grandeurs:
        grandeur = next((g for g in page.mesures if g.nom == nom), None)
        if isinstance(grandeur, (GrandeurDerivee, ColonneCalculee)):
            resultat.append(
                CalculPrevu(
                    nom=nom,
                    formule=grandeur.formule,
                    unite=grandeur.unite,
                    commentaire=grandeur.commentaire,
                )
            )
    resultat += onglet.prevus
    uniques = {p.nom: p for p in resultat if p.nom not in deja_prevus}
    deja_prevus.update(uniques)
    return tuple(uniques.values())


def _sans_valeurs(page: Page) -> Page:
    """Retire les mesures, les résultats et les fichiers, en gardant de quoi les refaire."""
    courbes = {g.courbe for g in page.mesures if isinstance(g, Ajustement)}
    # Un tableau peut ne rien contenir : sa description suffit à le remplir à nouveau.
    tableaux = tuple(
        g for g in page.mesures if isinstance(g, Tableau) and g.nom not in courbes
    )
    references = {t.nom for t in tableaux} | {
        f"{t.nom}.{c.nom}" for t in tableaux for c in t.colonnes
    }
    deja_prevus: set[str] = set()
    onglets: list[Onglet] = []
    for onglet in page.onglets:
        changements: dict[str, object] = {}
        if isinstance(onglet, OngletDonnees):
            changements["grandeurs"] = tuple(
                g for g in onglet.grandeurs if g in references
            )
        if isinstance(onglet, OngletNotes):
            changements["photos"] = ()
        elif isinstance(onglet, OngletScalaires):
            changements["prevus"] = _scalaires_prevus(page, onglet, deja_prevus)
        elif isinstance(onglet, OngletCalculs):
            changements["prevus"] = _calculs_prevus(page, onglet, deja_prevus)
        elif isinstance(onglet, OngletGraphes):
            changements["indicateurs"] = ()
        elif isinstance(onglet, OngletDicom):
            changements["mesures"] = ()
            changements["attendus"] = dicom_attendus(page, onglet)
        elif isinstance(onglet, OngletAjustements):
            ajustement = ajustement_de(page, onglet)
            if ajustement is not None:
                changements["prereglage"] = prereglage_de(ajustement)
        elif not isinstance(onglet, OngletDonnees):
            # Type inconnu : il pourrait contenir des valeurs.
            continue
        onglets.append(onglet.model_copy(update=changements))
    return page.model_copy(
        update={"mesures": tableaux, "onglets": tuple(onglets), "pieces_jointes": ()}
    )


def page_dupliquee(
    page: Page,
    id: str,
    titre: str,
    date_mesure: datetime,
    auteur: str,
    avec_valeurs: bool,
) -> Page:
    """Prépare la copie d'une page. C'est toujours un brouillon, même si l'original est validé."""
    copie = page if avec_valeurs else _sans_valeurs(page)
    return copie.model_copy(
        update={
            "id": id,
            "titre": titre,
            "date_mesure": date_mesure,
            "date_saisie": datetime.now().astimezone(),
            "auteur": auteur,
            "statut": "brouillon",
        }
    )
