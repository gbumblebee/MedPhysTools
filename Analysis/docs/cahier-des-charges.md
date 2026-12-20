# MedPhysAnalysis — Post-traitement des CQ à partir du cahier de labo

Dec 20, 2026 · @gbumblebee

Ce document décrit le second logiciel de MedPhysTools. Le premier, MedPhysNotebook (dossier `Notebook/`), est le cahier de labo : il saisit et archive les données brutes. MedPhysAnalysis les relit, exécute des scripts de post-traitement écrits par l'utilisateur, affiche leurs résultats pour vérification, produit le rapport PDF et l'ajoute au cahier en pièce jointe.

Référence : [cahier des charges de MedPhysNotebook](../../Notebook/docs/cahier-des-charges.md). Ses principes (section 2), son modèle de données (section 4), sa traçabilité (section 5) et son référentiel de normes (section 9) restent valables ici. Ce document remplace sa section 8 (contrat d'un module) et précise sa section 10 (rapports).

## 1. Objectifs et périmètre

Un CQ se post-traite en quatre gestes : choisir un script et une ou plusieurs pages du cahier, vérifier que toutes les entrées ont été trouvées, régler les paramètres du post-traitement en regardant les résultats se mettre à jour, puis enregistrer l'analyse et son rapport dans le cahier.

**Inclus**

- Scripts `.py` écrits par l'utilisateur, qui déclarent dans la signature d'une seule fonction ce qu'ils lisent dans le cahier, les paramètres qu'ils acceptent et, dans leur valeur de retour, ce qu'il faut afficher.
- Correspondance automatique des entrées avec les variables du cahier, par leurs noms normalisés, et correction manuelle quand une variable manque.
- Formulaire de paramètres généré à partir de la signature : choix de méthode, facteur d'élargissement, exclusion de points, choix de coupe DICOM, etc.
- Affichage des résultats : grandeurs avec incertitude, tableaux, graphes 2D et 3D, images 2D et 3D, séries DICOM dans le visualiseur du cahier, points de contrôle à cocher.
- Annotation des graphes et des images, comme dans le cahier.
- Sauvegarde des résultats, relus sans recalcul tant que rien n'a changé.
- Rapport LaTeX lié au script, compilé en PDF.
- Archivage de l'analyse complète (scripts, paramètres, résultats, rapport) dans les pièces jointes du cahier, pour la rejouer à l'identique.

**Exclu pour l'instant**

- Comparaison automatique aux normes et statut de conformité proposé (section 9 du cahier des charges du Notebook) : en attendant, les critères s'écrivent à la main dans le `.tex` avec `\mptconforme`.
- Exécution dans un processus séparé : les scripts s'exécutent dans le processus de l'application (section 6).

## 2. Principes

1. **Le cahier est la donnée brute : il n'est jamais modifié.** La seule écriture de MedPhysAnalysis dans l'archive est l'ajout de pièces jointes, par l'API du cœur du Notebook (versionnage, verrou d'écriture, motif). Une exclusion de points, un choix de coupe ou une correspondance manuelle sont des paramètres de l'analyse, jamais des modifications de la page.
2. **Le script déclare, l'application fait le reste.** Le script ne connaît ni Qt, ni l'archive, ni les fichiers de sortie. Il reçoit des valeurs, renvoie des résultats. L'application lit la déclaration, prépare les entrées, appelle la fonction, affiche, enregistre.
3. **Un script se lance aussi sans interface**, en ligne de commande ou depuis un notebook Jupyter, avec la même fonction et les mêmes résultats.
4. **Toute analyse se rejoue.** Les scripts utilisés, modules perso compris, sont copiés avec l'analyse, avec les empreintes de toutes ses entrées et les versions des logiciels.
5. **Un petit catalogue de types.** Chaque type d'entrée interactive demande un composant d'interface : on n'en ajoute un que quand un vrai CQ en a besoin.

## 3. Architecture et dossiers

```
MedPhysTools/                     # dépôt Git du logiciel
  Notebook/                       # MedPhysNotebook : cahier de labo, paquet medphystools
  Analysis/                       # MedPhysAnalysis : paquet medphysanalysis, son propre pyproject uv
    src/medphysanalysis/          # cœur sans Qt : déclarations, correspondance, exécution, cache, archivage, rapport
    src/medphysanalysis/interface/   # seul sous-paquet autorisé à importer Qt
    tests/
    docs/
    exemples/                     # scripts d'exemple, testés, versionnés avec le logiciel
  analysis_scripts/               # scripts de l'utilisateur : dépôt Git indépendant, ignoré par celui de MedPhysTools
    activimetre_linearite.py      # un script = un fichier
    activimetre_linearite.tex     # sa trame de rapport, même nom
    outils/                       # modules perso importés par les scripts
      decroissance.py
```

- **Dépendances.** MedPhysAnalysis dépend de `medphystools` (le paquet du Notebook) en dépendance locale `uv`. Il en reprend la lecture de l'archive (`Archive`, `PageLue`), `RapportLatex`, le composant graphe, le visualiseur DICOM, les photos annotées et l'ajout de pièces jointes. Le Notebook ne dépend jamais de MedPhysAnalysis.
- **Le dossier des scripts** est choisi dans les préférences. Par défaut, c'est `MedPhysTools/analysis_scripts/`, au même niveau que `Notebook/` et `Analysis/`. Il a son propre dépôt Git : on sait quelle version d'un script a servi, en plus de la copie gardée dans la page. Le dépôt de MedPhysTools l'ignore.
- **Les bibliothèques externes** d'un script (pylinac, hazen…) s'ajoutent à l'environnement de MedPhysAnalysis avec `uv add`. Elles ne sont pas copiées avec l'analyse : leurs versions y sont notées.

## 4. Le contrat d'un script

Un script est un fichier `.py` du dossier des scripts. Il contient des constantes d'identité et une fonction `analyser()`, dont la signature déclare les entrées et les paramètres. Il peut importer des modules perso du même dossier.

```python
"""Activimètre — linéarité par décroissance du Tc-99m.

Méthode : ajustement exponentiel de l'activité mesurée, écart relatif de chaque point
à la décroissance théorique. Référence : ...
"""

from typing import Annotated, Literal

import pandas as pd

from medphysanalysis.script import (
    Cahier, Coupe, Exclusion, Graphe, Mesure, Parametre, Resultats, SerieDICOM, Tableau,
)
from outils.decroissance import ajuster_exponentielle   # module perso

TITRE = "Activimètre — linéarité"
VERSION = "1.0.0"
AUTEUR = "G."


def analyser(
    # --- Entrées lues dans le cahier, par leur nom normalisé ---
    decroissance: Annotated[
        Tableau, Cahier("decroissance", colonnes={"heure": "h", "activite": "MBq"})
    ],
    periode: Annotated[Mesure, Cahier("T12_Tc99m", unite="h")],
    fond: Annotated[Mesure | None, Cahier("bruit_de_fond", unite="MBq")] = None,
    # --- Paramètres du post-traitement ---
    methode: Literal["moindres carrés", "pondérée"] = "pondérée",
    k: Annotated[float, Parametre("Facteur d'élargissement", min=1, max=3)] = 2.0,
    exclus: Annotated[Exclusion, Parametre(sur="decroissance")] = Exclusion(),
) -> Resultats:
    donnees = decroissance[~exclus.masque]
    ...
    return Resultats(
        grandeurs={"ecart_max": ecart_max, "periode_ajustee": t12},
        tableaux={"residus": residus},
        graphes={"ajustement": Graphe.points_et_courbe(...)},
        controles=[f"{exclus.nombre} point(s) exclu(s)", "Résidus sans tendance"],
    )
```

### 4.1 Entrées lues dans le cahier

Une entrée du cahier est un argument annoté par `Cahier("nom")`, où `nom` est le nom normalisé de la variable dans la page (une grandeur, un tableau, un fichier, une série DICOM). Les gabarits du Notebook fixent ces noms.

| Type | Ce que reçoit le script | Options de `Cahier` |
|---|---|---|
| `Mesure` | une valeur avec unité et incertitude (`MesureLue` du Notebook) | `unite` : unité attendue, contrôlée et convertie |
| `Texte` | un identifiant, texte exact | |
| `Tableau` | un DataFrame avec unités et incertitudes | `colonnes` : colonnes attendues et leurs unités |
| `Fichier` | un chemin vérifié par empreinte | |
| `SerieDICOM` | une série DICOM importée dans le cahier | `modalite` |
| `ParPage[T]` | une valeur de type `T` par page choisie, avec la date et l'identifiant de chaque page (suivi de constance) | les mêmes que `T` |
| `ResultatsPrecedents` | les résultats déjà enregistrés d'un script sur d'autres pages, relus sans recalcul | `script`, `grandeurs`, `depuis` |

- **Facultative** : une entrée annotée `T | None` peut rester vide. Une entrée obligatoire bloque l'exécution tant qu'elle n'est pas trouvée ou assignée.
- **Unités** : une unité attendue incompatible bloque l'assignation ; une unité compatible est convertie.

### 4.2 Paramètres du post-traitement

Un paramètre est un argument qui n'est pas lu dans le cahier. Sa valeur par défaut est obligatoire. `Parametre(...)` donne son libellé, ses bornes, son unité et une aide ; sans lui, le libellé vient du nom de l'argument.

| Type | Composant |
|---|---|
| `float`, `int` | champ numérique, avec bornes |
| `bool` | case à cocher |
| `str` | champ texte |
| `Literal[...]` | liste déroulante |
| `Exclusion` | le tableau ou le graphe nommé par `sur`, avec une case à cocher par ligne. Le script reçoit un masque. **Chaque exclusion exige un motif**, enregistré avec l'analyse et imprimé dans le rapport. |
| `Coupe` | le visualiseur DICOM du cahier, sur la série nommée par `sur`, avec un curseur de coupe. Le script reçoit le numéro de coupe. |

D'autres types interactifs (ROI dessinée, profil) viendront au besoin, un par un.

### 4.3 Résultats

`analyser()` renvoie un objet `Resultats`. Chaque élément a une clé, qui est aussi sa clé dans le rapport (`\mptval{ecart_max}`).

| Champ | Contenu | Affichage |
|---|---|---|
| `grandeurs` | valeurs avec unité et incertitude : `MesureLue`, nombre incertain GTC, ou `Grandeur(valeur, u, unite)` | tableau valeur ± U (k choisi à l'affichage), absolu et relatif |
| `tableaux` | DataFrame ; la colonne `u_X` est l'incertitude de `X` ; unités dans `df.attrs["unites"]` | grille |
| `graphes` | `Graphe` décrit par ses données, au format des graphes du cahier | composant graphe du cahier : survol, zoom, réglages, annotation |
| `figures` | figure matplotlib libre, pour les cas particuliers | affichée telle quelle, annotable par capture |
| `images` | `Image(tableau numpy 2D ou 3D, espacement, unité)` | visualiseur 2D/3D |
| `dicom` | série DICOM du cahier avec des calques (ROI, contours) | visualiseur DICOM du cahier |
| `controles` | phrases que l'utilisateur doit cocher avant d'enregistrer | liste à cocher |
| `avertissements` | messages | bandeau |
| `textes` | textes libres destinés au rapport | |

## 5. Correspondance des entrées

À l'ouverture d'un script sur une ou plusieurs pages, l'application cherche chaque entrée dans la page par son nom normalisé et affiche un panneau de correspondance :

| Entrée | Attendu | Trouvé | État |
|---|---|---|---|
| decroissance | tableau (heure h, activite MBq) | `decroissance` | ✓ |
| periode | mesure en h | — | ✗ à assigner |
| fond | mesure en MBq, facultative | — | laissée vide |

- Une entrée non trouvée se choisit dans un menu qui liste les variables compatibles de la page (même nature, unités compatibles), puis, pour un tableau, ses colonnes.
- On ne peut laisser vide qu'une entrée facultative.
- La correspondance est enregistrée avec l'analyse, et proposée de nouveau pour les pages du même gabarit.

## 6. Exécution, sauvegarde des résultats et rejeu

- **Exécution.** Le script s'exécute dans le processus de l'application. Il est rechargé à chaque exécution, ainsi que ses modules perso : une modification du fichier est prise en compte sans relancer l'application. Une erreur affiche la trace complète, sans fermer l'application.
- **Recalcul immédiat.** Une modification de paramètre relance le calcul. Un calcul long peut être lancé à la demande plutôt qu'automatiquement.
- **Empreinte d'une exécution.** Elle combine les empreintes des scripts et modules perso, des entrées (données des pages), de la correspondance, des paramètres et des versions des logiciels.
- **Sauvegarde automatique.** Après chaque exécution, les résultats sont enregistrés (`resultats.json` pour les valeurs et les textes, `resultats.npz` pour les tableaux numériques et les images) avec cette empreinte. Le script n'a rien à faire pour cela.
- **Relecture sans recalcul.** À la réouverture (le lendemain par exemple), si l'empreinte n'a pas changé, les résultats sont relus directement. Si quelque chose a changé, l'application dit quoi (script, donnée corrigée, version) et propose de relancer.
- **Cache de travail.** Les résultats pas encore enregistrés dans le cahier vivent dans le dossier `analyses_en_cours/` de l'archive, que Git ne suit pas (la variable `MEDPHYSANALYSIS_CACHE` peut le déplacer). Toutes les données restent ainsi dans le dossier de l'archive. Il peut être supprimé : on perd seulement des calculs à refaire. Une analyse enregistrée se relit depuis les pièces jointes de la page.
- **Suivi de constance.** Une entrée `ResultatsPrecedents` relit les résultats déjà enregistrés d'autres pages, sans relancer leurs calculs.
- **Rejeu.** Une analyse archivée se rejoue depuis sa copie dans la page : mêmes scripts, mêmes paramètres, mêmes entrées. L'application compare les résultats obtenus aux résultats enregistrés, et signale toute donnée d'entrée corrigée depuis.
- **En ligne de commande.** `executer("activimetre_linearite.py", pages=[...], parametres={...})` renvoie les `Resultats` ; `uv run medphysanalysis rejouer <page> <analyse>` rejoue une analyse archivée.

## 7. Annotations

Comme dans le cahier, annoter un graphe ou une image revient à en faire une capture : une image figée, avec ses annotations enregistrées à part (point, flèche, rectangle, ellipse, tracé, texte). L'image n'est jamais modifiée. La capture garde l'empreinte de l'exécution dont elle vient : si les résultats changent, l'application signale que la capture est périmée. Les captures sont enregistrées avec l'analyse et utilisables dans le rapport comme figures.

## 8. Rapport

- **Trame.** Le rapport d'un script est le fichier `.tex` de même nom dans le dossier des scripts, écrit et modifié par l'utilisateur. Il utilise les commandes du Notebook (`\mptval`, `\mpttab`, `\mptfigure`, `\mptconforme`, `\mptsources`).
- **Valeurs.** L'application écrit `valeurs.tex` avec `RapportLatex` : chaque clé de `Resultats`, chaque paramètre (`param.k`, `param.methode`), les exclusions et leurs motifs, les captures annotées, et les sources (pages, dates, scripts, empreintes). Le bilan des clés manquantes ou retirées s'affiche avant la compilation.
- **Compilation.** L'application compile directement avec LuaLaTeX (TeX Live portable) et affiche le PDF. Pour une compilation à la main, elle exporte le dossier du rapport (trame, `valeurs.tex`, figures). Le PDF obtenu se joint ensuite à la page depuis le Notebook.
- **Pas de régénération d'un rapport validé** : une nouvelle exécution crée une nouvelle analyse.

## 9. Archivage dans le cahier

L'enregistrement d'une analyse ajoute un dossier de pièces jointes à la page. Quand l'analyse porte sur plusieurs pages, il est ajouté à la page la plus récente, et son `analyse.json` cite les autres ; les autres pages ne changent pas.

```
pieces_jointes/analyses/2026-12-20T10-02_activimetre_linearite/
  analyse.json      # script, version, auteur, date ; pages sources et leurs versions ;
                    # correspondance ; paramètres ; exclusions et motifs ; contrôles cochés ;
                    # empreintes ; versions de Python, medphystools, medphysanalysis, bibliothèques
  scripts/          # copie du script et des modules perso qu'il a importés
    activimetre_linearite.py
    outils/decroissance.py
  resultats.json
  resultats.npz
  captures/         # captures annotées (annotations dans analyse.json)
  rapport/          # trame .tex, valeurs.tex, figures, PDF
```

- **Modules perso copiés** : ceux que le script a réellement importés depuis le dossier des scripts, relevés à l'exécution.
- **Jamais d'écrasement** : chaque enregistrement crée un nouveau dossier, horodaté.
- **Motif** : sur une page validée, l'ajout porte un motif automatique, « Ajout de l'analyse activimetre_linearite v1.0.0 », que l'utilisateur peut compléter.
- **Contrôles** : l'enregistrement exige que tous les contrôles soient cochés.

## 10. Interface Qt

Une application de bureau PySide6 qui ouvre une archive du Notebook en lecture, avec une fenêtre en onglets à gauche, comme le cahier, et son thème clair ou sombre.

| Zone | Rôle |
|---|---|
| Choix | dossier des scripts (liste des scripts et de leur titre), pages de l'archive (filtres du Notebook) |
| Entrées | panneau de correspondance (section 5) |
| Paramètres | formulaire généré (section 4.2), exclusion de points sur le tableau ou le graphe, choix de coupe dans le visualiseur |
| Résultats | un onglet par nature : grandeurs, tableaux, graphes, images, DICOM, contrôles ; annotation par capture |
| Rapport | bilan des clés, compilation, aperçu du PDF |
| Enregistrement | motif, contrôles, ajout au cahier |

Le formulaire est généré par MedPhysAnalysis à partir des annotations, avec les composants Qt du Notebook ; magicgui, prévu à l'origine, n'est pas utilisé car il ne connaît pas les types du cahier.

## 11. Qualité

Mêmes règles que le Notebook : docstrings et noms métier en français, annotations de type, tests écrits avec le code (`uv run pytest`), `uv run ruff check .`, interface testée sans écran avec `pytest-qt`, cœur sans Qt. Chaque script d'exemple a un test qui l'exécute sur une archive de démonstration et vérifie ses résultats.

## 12. Points ouverts

| Point | Proposition | Statut |
|---|---|---|
| Emplacement du cache de travail | `analyses_en_cours/` dans l'archive, hors Git | décidé (2026-12-20) |
| Fichiers intermédiaires écrits par un script (calcul lourd) | un dossier de travail fourni au script, archivé avec l'analyse | à décider au premier besoin |
| Exécution dans un sous-processus | si une analyse longue bloque l'interface | plus tard |
| Comparaison automatique aux normes | section 9 du cahier des charges du Notebook | plus tard |
