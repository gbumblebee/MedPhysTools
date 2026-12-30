# Guide : écrire un script d'analyse

Ce guide s'adresse au physicien qui écrit un script de post-traitement pour MedPhysAnalysis.
Les exemples complets se trouvent dans `Analysis/exemples/analysis_scripts/`. Pour les voir
fonctionner, lancer la démonstration (section 10).

## 1. Le principe

Un script est **un seul fichier `.py`** rangé dans le dossier des scripts
(`MedPhysTools/analysis_scripts/`). Il contient une fonction `analyser()`. Sa **signature
annotée** dit tout à l'interface :

- les **entrées** lues dans le cahier, par leur nom normalisé ;
- les **paramètres** du post-traitement, avec lesquels l'interface génère un formulaire ;
- les **résultats** renvoyés dans un objet `Resultats`, que l'interface affiche.

`analyser()` est une fonction pure. Elle ne lit pas l'archive, n'écrit aucun fichier et ne
pose aucune question : tout ce dont elle a besoin arrive par ses arguments. C'est ce qui
permet de la mettre en cache, de l'enregistrer et de la rejouer à l'identique.

```python
"""Titre court — première ligne de la docstring.

Le reste de la docstring est affiché dans l'onglet « Infos » de l'interface.
"""

from typing import Annotated

from medphysanalysis.script import Cahier, Grandeur, Mesure, Parametre, Resultats

TITRE = "Mon contrôle"   # facultatif ; sinon la première ligne de la docstring
VERSION = "1.0.0"        # à changer à chaque modification qui change les résultats
AUTEUR = "Prénom Nom"
CATEGORIE = "Médecine nucléaire/CQ TEP"   # facultatif : rangement dans la liste


def analyser(
    dose: Annotated[Mesure, Cahier("dose_mesuree", unite="Gy")],
    tolerance_pct: Annotated[float, Parametre("Tolérance", min=0, max=10, unite="%")] = 3.0,
) -> Resultats:
    ecart = 100 * (dose.valeur / 2.0 - 1)
    return Resultats(
        grandeurs={"ecart": Grandeur(ecart, 100 * dose.u / 2.0, "%", "Écart à 2 Gy")},
        controles=["Le fantôme était bien centré"],
    )
```

Un script peut importer des **modules perso**, rangés dans le dossier des scripts (par
exemple `outils/decroissance.py`, importé par `from outils.decroissance import ...`). Ils
sont rechargés à chaque exécution, copiés dans le cahier avec le script, et leur
modification invalide le cache.

**Ranger les scripts.** À gauche de l'interface, les scripts s'affichent en arbre, avec un
champ de recherche (titre, nom de fichier, catégorie). Deux façons de les ranger, qu'on
peut mélanger :

- **par sous-dossiers** : `analysis_scripts/Médecine nucléaire/CQ TEP/uniformite.py` se range
  sous *Médecine nucléaire > CQ TEP* ;
- **par la constante `CATEGORIE`** du script, qui l'emporte sur le dossier :
  `CATEGORIE = "Médecine nucléaire/CQ TEP"`, des dossiers séparés par `/`.

Les modules perso s'importent toujours depuis la racine du dossier des scripts, même pour un
script rangé dans un sous-dossier (`from outils.decroissance import ...`). Les dossiers
cachés (`.git`) et ceux qui commencent par `_` (`_brouillons/`) ne sont pas parcourus. La
liste est lue sans exécuter les scripts : elle reste rapide avec des centaines de scripts,
et un script cassé y figure quand même.

## 2. Les entrées du cahier : `Cahier(...)`

```python
argument: Annotated[Type, Cahier("nom_normalise", unite=..., colonnes=..., libelle=..., aide=...)]
```

| Type | Ce que reçoit le script |
|---|---|
| `Mesure` | une mesure du cahier : `.valeur`, `.u` (incertitude-type), `.unite`, `.elargie(k)` |
| `str` | un identifiant (n° de lot, de série…) |
| `Tableau` | un `pandas.DataFrame` ; la colonne `u_X` est l'incertitude-type de `X` ; les unités sont dans `df.attrs["unites"]` |
| `Fichier` | le chemin (`Path`) d'une pièce jointe, à lire seulement |
| `SerieDICOM` | une série DICOM : `.volume()`, `.coupe(indice, plan)`, `.nombre_de_coupes(plan)`, `.fichiers` |
| `ParPage[T]` | la même entrée lue dans **chaque** page choisie (suivi de constance) : `.valeurs`, `.dates`, `.pages`, dans l'ordre des dates |

- **Nom normalisé** : l'interface cherche d'abord la variable de ce nom dans les pages
  choisies. Si elle ne la trouve pas, l'utilisateur choisit à la main parmi les variables
  compatibles (même nature, unité compatible).
- **Unité** : si l'unité est donnée, la valeur est convertie dans cette unité. Une unité
  incompatible est refusée.
- **Colonnes** : pour un tableau, `colonnes={"heure": "h", "activite": "MBq"}` donne les
  colonnes attendues et leur unité. Les colonnes du cahier sont renommées et converties ;
  une colonne nommée autrement s'associe avec le bouton « Colonnes… ».
- **Entrée facultative** : écrire `Mesure | None` avec la valeur par défaut `= None`. Elle
  peut alors rester vide, et le script reçoit `None`.

Une entrée simple est lue dans la page **la plus récente** parmi les pages choisies. Une
entrée `ParPage` est lue dans toutes les pages choisies.

## 3. Les paramètres : `Parametre(...)`

```python
argument: Annotated[Type, Parametre("Libellé", aide=..., min=..., max=..., pas=..., decimales=..., unite=...)] = defaut
```

La valeur par défaut est **obligatoire**. Les paramètres ne viennent pas du cahier : ce sont
les choix de la personne qui fait l'analyse. Ils sont enregistrés avec l'analyse et
imprimés dans le rapport.

| Type | Champ du formulaire |
|---|---|
| `float`, `int` | nombre, borné par `min` et `max` |
| `bool` | case à cocher |
| `str` | texte libre |
| `Literal["a", "b"]` | liste de choix |
| `Exclusion` | exclusion de points d'un tableau : `Parametre(..., sur="argument_du_tableau")` |
| `Coupe` | choix d'une coupe d'une série DICOM : `Parametre(..., sur="argument_de_la_serie")` |

### Exclure des points

```python
exclus: Annotated[Exclusion, Parametre("Points exclus", sur="decroissance")] = Exclusion()
...
gardes = exclus.garder(decroissance)   # le tableau sans les lignes exclues
exclus.masque                          # tableau de booléens, True = ligne exclue
exclus.motifs                          # {indice de ligne: motif}
```

L'interface affiche les lignes du tableau. L'utilisateur coche « Exclure » et doit donner un
**motif** pour chaque point exclu. **Le cahier n'est jamais modifié** : l'exclusion est un
paramètre de l'analyse, enregistré et imprimé dans le rapport (clé `exclusions`).

**Exclure d'un clic sur le graphe.** C'est le plus commode pour un ajustement. Le graphe
trace **tous** les points, exclus compris, et dit lesquels le sont et quel paramètre un clic
modifie :

```python
Graphe(
    x=Serie("heure", tableau["heure"], "h"),            # toutes les lignes du tableau
    y=Serie("activite", tableau["activite"], "MBq", tableau["u_activite"]),
    courbes=[Courbe("ajustement", t_fin, a_fin, u_fin)],  # calculée sur les points gardés
    exclus=exclus,         # les points exclus restent tracés, marqués « exclu »
    exclusion="exclus",    # le nom de l'argument Exclusion : le clic le modifie
)
```

Un clic sur un point demande le motif, puis l'ajustement est recalculé sans lui. Un clic sur
un point exclu le réintègre, après confirmation. Le point exclu **reste toujours sur le
graphe** : marqueur creux, croix rouge et mention « exclu », dans l'interface comme dans le
PDF du rapport. Si le graphe ne montre qu'une partie des lignes (un zoom, une plage de
profondeurs), `lignes=` donne la ligne du tableau de chaque point :

```python
autour = np.flatnonzero(np.abs(profondeur - d_max) <= 6)
Graphe(x=Serie("profondeur", profondeur[autour], "mm"), ..., exclus=exclus,
       exclusion="exclus", lignes=autour)
```

**Exclure un contrôle entier d'un suivi.** `sur=` peut aussi désigner une entrée
`ParPage[...]` : chaque ligne est alors une page, dans l'ordre chronologique.

```python
activites: Annotated[ParPage[Mesure], Cahier("activite_ref")],
exclus: Annotated[Exclusion, Parametre("Contrôles exclus", sur="activites")] = Exclusion(),
...
gardees = activites.garder(exclus)      # les contrôles non exclus
Graphe(..., exclus=exclus, exclusion="exclus")   # tous les contrôles, un clic en exclut un
```

La fenêtre d'exclusion et le clic montrent la date et le titre de chaque contrôle ; le rapport
cite « contrôle du 14/11/2026 : motif ». Exemple : `activimetre_constance.py`.

### Choisir une coupe

```python
coupe: Annotated[Coupe, Parametre("Coupe analysée", sur="serie")] = Coupe()
...
image = serie.coupe(coupe.indice, coupe.plan)
```

`Coupe()` vaut « coupe du milieu ». L'interface ouvre le visualiseur du cahier : la coupe
qu'on y affiche devient la coupe choisie. Quand le script s'exécute, `coupe.indice` est
toujours un entier.

## 4. Les résultats : `Resultats(...)`

Chaque dictionnaire associe une **clé** à un résultat. Une clé doit être unique dans tout
l'objet `Resultats`, car c'est aussi la clé du rapport LaTeX (section 6).

| Champ | Contenu | Affichage |
|---|---|---|
| `grandeurs` | `Grandeur(valeur, u, unite, libelle)`, `Mesure`, nombre incertain GTC, nombre | tableau avec facteur d'élargissement k |
| `tableaux` | `DataFrame` (colonnes `u_X`, `attrs["unites"]`) | tableau |
| `graphes` | `Graphe(...)` | comme les graphes du cahier : zoom, annotation |
| `figures` | `matplotlib.figure.Figure` libre | figure |
| `images` | `Image(donnees 2D ou 3D, espacement, unite, superposition=...)` | visualiseur du cahier |
| `dicom` | `VueDicom(serie, coupe, plan, rois=[RoiDicom(...)])` | visualiseur du cahier, avec les ROI |
| `controles` | phrases (`str`) | cases à cocher **avant** l'enregistrement |
| `avertissements` | phrases | bandeau d'alerte |
| `textes` | `str` | clés texte pour le rapport |

Le `Graphe` peut contenir :

- des séries `x`, `y` (et `z` pour la 3D), données comme `Serie(nom, valeurs, unite, u)` ;
- des courbes ajustées : `courbes=[Courbe(nom, x, y, u)]` ;
- des repères de tolérance : `reperes=[Repere(nom, y)]`, avec une
  couleur facultative (`couleur="#c0392b"`) ;
- des échelles : `echelle_x="log"` ;
- une surface 3D : `surface=True`.

Voir `scanner_uniformite.py` et `carte_dose_3d.py` pour tous les cas.

## 5. Sauvegarde et relecture sans recalcul

**Il n'y a rien à écrire dans le script pour sauvegarder ses résultats.** Il suffit de les
renvoyer dans `Resultats` : MedPhysAnalysis s'occupe du reste.

1. **Cache local** : chaque exécution est rangée dans un cache, par une empreinte qui couvre
   le script, ses modules perso, les données des pages, les correspondances, les paramètres
   et les versions des logiciels. Relancer avec les mêmes données relit le cache, sans
   recalcul. Le cache se trouve dans l'archive même, dans `analyses_en_cours/`, à côté de
   `pages/` : toutes les données restent dans un seul dossier. Git ne le suit pas, et on peut
   l'effacer sans rien perdre d'autre que des calculs à refaire. La variable d'environnement
   `MEDPHYSANALYSIS_CACHE` le déplace ailleurs.
2. **Dans le cahier** : le bouton « Enregistrer dans le cahier » ajoute aux pièces jointes de
   la page la plus récente le dossier `analyses/<date>_<script>/`, qui contient :
   - `analyse.json` : entrées, correspondances, paramètres, exclusions, auteur, motif,
     empreintes ;
   - `scripts/` : le script et ses modules perso ;
   - `resultats.json` et `resultats.npz` : les grandeurs, tableaux, graphes et images ;
   - `figures/`, `captures/` (captures annotées) et `rapport/` (trame, `valeurs.tex`, PDF).
3. **Relire** : dans la liste « Analyses enregistrées », le bouton *Relire* affiche les
   résultats enregistrés sans rien recalculer, et reprend les pages, correspondances et
   paramètres de l'analyse.

Il est inutile de sauvegarder ses résultats soi-même dans un fichier : un script qui écrit
des fichiers casse la reproductibilité.

### Réutiliser des résultats enregistrés : `Precedents(...)`

Pour un suivi de constance, un script peut recevoir les résultats déjà enregistrés d'un
autre script, sans le relancer :

```python
linearite: Annotated[ResultatsPrecedents, Precedents("activimetre_linearite")]
...
df = linearite.serie("ecart_max")   # colonnes : date, page, valeur, u, unite, origine, version
for analyse in linearite:           # AnalyseRelue : page, version, grandeurs, tableaux
    ...
```

Seule la dernière analyse enregistrée de chaque page compte. L'option `depuis=` limite la
recherche aux pages mesurées après une date.

**Mesures antérieures au cahier.** Un ancien tableur s'importe dans MedPhysNotebook par
*Fichier > Importer des données historiques…*, une ligne par mesure :

```
date;grandeur;valeur;u;unite;commentaire
15/01/2025;activimetre_linearite.ecart_max;1,8;0,4;%;ancien tableur
```

`grandeur` est la clé du résultat (`ecart_max`), précédée du nom du script si plusieurs
scripts ont la même clé ; `u` est l'incertitude-type (k = 1). Le script les demande ensuite :

```python
linearite: Annotated[ResultatsPrecedents, Precedents("activimetre_linearite", historique=True)]
```

`serie()` les place avec les analyses, dans l'ordre des dates ; `origine` vaut « historique »
ou « analyse ». Le fichier doit s'arrêter là où le cahier commence : une mesure présente des
deux côtés compterait deux fois.

### Suivre une grandeur : `carte_de_controle(...)`

```python
from medphysanalysis.suivi import carte_de_controle

df = linearite.serie("ecart_max")
carte = carte_de_controle(
    df["date"], df["valeur"], df["u"],
    nom="écart de linéarité", unite="%",
    reference="14/11/2026",   # début de la référence ; vide : la première mesure
    nombre_reference=10,      # mesures qui donnent le centre et σ, celle de départ comprise
    tolerance=5, cible=0,     # tolérance réglementaire : 0 ± 5 %, sans rapport avec σ
)
return Resultats(
    graphes={"carte": carte.graphe},
    tableaux={"carte_points": carte.tableau},     # écart en σ et statut de chaque point
    grandeurs=carte.grandeurs("carte"),           # carte_centre, carte_sigma, carte_alertes…
    avertissements=carte.avertissements,
)
```

La tolérance s'écrit aussi en pourcentage de la cible (`tolerance=5, tolerance_relative=True,
cible=200` : de 190 à 210) ou par des bornes, à la place de `tolerance` (`minimum=190,
maximum=210`, ou une seule des deux). `carte.bornes` donne les valeurs admises.

Au-delà de 2σ, le point est une alerte (cercle orange) ; au-delà de 3σ, une action (cercle
rouge). Un point seulement hors tolérance est cerclé de violet. `carte.dernier_statut` donne
l'état de la dernière mesure. Après un étalonnage ou une réparation, avancer `reference`.
Pour exclure un point d'un clic, passer `exclus=exclus, exclusion="exclus"`, comme pour un
`Graphe` : il ne compte plus dans la référence.

σ calculé sur peu de mesures est lui-même incertain : à 24 % près environ sur 10 mesures, à
50 % près sur 3. Les limites sont donc dites provisoires tant que la référence n'est pas
complète. Exemple : `activimetre_constance.py`.

## 6. Le rapport LaTeX

La trame est le fichier `.tex` **de même nom que le script**, rangé à côté de lui
(`activimetre_linearite.tex`). Sans trame, une trame par défaut est écrite. Le bouton
« Créer la trame à côté du script… » la copie dans le dossier des scripts, pour l'adapter.

Le rapport utilise les commandes du cahier, avec les clés des résultats :

| Commande | Effet |
|---|---|
| `\mptval{cle}` | la valeur et son incertitude, arrondies (k = 1 ; k = 2 selon la trame) |
| `\mpttab{cle}` | un tableau |
| `\mptfigure{cle}` | un graphe, une figure, une image, une vue DICOM ou `capture_N` |
| `\mptconforme{cle}{<=}{limite}` | « conforme » ou « non conforme », en couleur |
| `\mptstatut{cle}{<=}{limite}` | la valeur avec son verdict |
| `\mptconformeentre{cle}{min}{max}` | idem, pour un intervalle |
| `\mptsources` | la traçabilité (pages, versions, empreintes) |

La limite peut être un nombre ou une clé. Une tolérance réglée dans les paramètres se
reprend donc telle quelle : `\mptconforme{ecart_max}{<=}{param.tolerance_pct}`. Le rapport
suit alors le réglage de l'analyse. Un paramètre numérique s'écrit avec son unité :
`\mptval{param.diametre_roi_mm}` donne « 10 mm ».

Clés ajoutées automatiquement :

- pages : `page.id`, `page.titre`, `page.date`, `page.machine`, et `page.N.id` pour
  plusieurs pages ;
- script : `script.nom`, `script.titre`, `script.version` ;
- analyse : `analyse.date`, `analyse.auteur` ;
- paramètres : `param.<argument>` ;
- `exclusions`.

Le rapport se compile depuis l'onglet *Rapport*, avec lualatex (sinon pdflatex). Pour
compiler à la main, « Préparer seulement » écrit le dossier ; on y lance la compilation
soi-même, puis on joint le PDF au cahier depuis MedPhysNotebook.

**Distribution LaTeX.** Par défaut, MedPhysAnalysis prend le LaTeX du système (MiKTeX ou
TeX Live dans le PATH). On peut en choisir un autre par *Fichier > Distribution LaTeX…* ou par
le bouton de l'onglet *Rapport* : il suffit de donner la racine de l'installation, par
exemple `C:\...\TexLive`. Le sous-dossier `bin\windows` est trouvé tout seul. Ce choix est
retenu d'une séance à l'autre, et *Fichier > Utiliser le LaTeX du système* l'annule. Hors de
l'interface (tests, scripts), la variable d'environnement `MEDPHYSANALYSIS_LATEX` joue le
même rôle.

> Une distribution doit être **à jour** : un noyau LaTeX ancien refuse `siunitx`
> (« LaTeX kernel too old »).

Une trame doit compiler avec LuaLaTeX comme avec pdfLaTeX. Elle ne charge donc `fontenc` et
`inputenc` que sous pdfLaTeX (`\ifPDFTeX ... \fi`, voir la trame d'exemple) : sous LuaLaTeX,
`[T1]{fontenc}` fait sortir « » et ° en caractères faux.

## 7. Rejouer une analyse

Les scripts évoluent. Pour garder la trace de la version qui a produit des résultats, chaque
analyse enregistrée contient une **copie** du script, de ses modules perso et de sa trame
`.tex`, avec leurs sous-dossiers, dans `pieces_jointes/analyses/<date>_<script>/scripts/`.
Elle n'indique pas seulement où se trouvait le script.

*Rejouer* relance une analyse enregistrée avec **la copie de ses scripts** conservée dans le
cahier, et non avec la version actuelle du dossier des scripts. Le résultat est comparé à
celui qui a été enregistré :

- **identique** : mêmes résultats ;
- **différent** : la liste des écarts, et des pages dont les données ont été corrigées depuis.

## 8. Bibliothèques externes et environnements complémentaires

**Bibliothèques installées d'office.** MedPhysAnalysis embarque pylinac (dont
`pylinac.nuclear`, réimplémentation des tests NMQC de l'AIEA), scikit-image, SimpleITK,
pymedphys, SpekPy, mri_distortion_toolkit et radioactivedecay, en plus de numpy, scipy,
pandas, matplotlib, pydicom et lmfit. Un script les importe directement. Pour en ajouter une
pour tout le monde : `uv add <paquet>` dans `Analysis/`, puis commit de `pyproject.toml` et
`uv.lock`.

**Une bibliothèque incompatible** (elle exige numpy < 2.4, pydicom < 3…) ne peut pas entrer
dans l'environnement de MedPhysAnalysis. Elle vit dans un **environnement complémentaire** :
un dossier `environnements/<nom>/` du dossier des scripts, versionné avec eux.

```
analysis_scripts/
  irm_snr.py                      # le script, comme d'habitude
  environnements/
    hazen/
      pyproject.toml              # les bibliothèques de cet environnement
      uv.lock                     # leurs versions exactes, créé par uv
      irm.py                      # les fonctions que le script appelle
```

Le `pyproject.toml` :

```toml
[project]
name = "env-hazen"
version = "0"
requires-python = ">=3.12"
dependencies = ["hazen>=2.0"]

[tool.uv]
package = false
```

Le module `irm.py` de l'environnement fait le calcul avec la bibliothèque et renvoie des
valeurs simples. Celui fourni dans `analysis_scripts/environnements/hazen/` lance n'importe
quelle tâche de hazen (`snr`, `uniformity`, `ghosting`, `acr_snr`…, liste par
`irm:taches`) :

```python
def tache(nom, serie, **options):
    # serie : le zip de la série du cahier, extrait dans un dossier temporaire
    ...
    return {"tache": nom, "version_hazen": ..., "fichiers": 2,
            "mesures": [{"nom": "SNR", "type": "measured", "sous_type": "subtraction",
                         "description": "", "valeur": 49.5, "unite": ""}, ...]}
```

Le script l'appelle avec `executer_dans("environnement", "module:fonction", **arguments)` :

```python
from typing import Annotated

from medphysanalysis.script import Cahier, Grandeur, Resultats, SerieDICOM, executer_dans

def analyser(serie: Annotated[SerieDICOM, Cahier("serie_snr")]) -> Resultats:
    r = executer_dans("hazen", "irm:tache", nom="snr", serie=serie)
    snr = next(
        m["valeur"] for m in r["mesures"]
        if m["nom"] == "SNR" and m["type"] == "measured" and m["sous_type"] == "subtraction"
    )
    return Resultats(grandeurs={"snr": Grandeur(snr, libelle="SNR par soustraction")})
```
- **Ce qui passe d'un processus à l'autre**, dans les deux sens : nombres, textes, `None`,
  listes (les tuples deviennent des listes), dictionnaires à clés texte, chemins, dates,
  tableaux numpy, DataFrame (avec `attrs`). Une `SerieDICOM` arrive comme le chemin du zip de ses
  fichiers `.dcm` (à extraire dans un dossier temporaire, jamais dans l'archive). Le reste est refusé avec un message : le convertir avant l'appel.
- **Erreurs** : une exception dans l'environnement s'affiche dans l'onglet *Erreur*, avec la
  trace de l'autre processus.
- **Installation** : uv crée l'environnement au premier appel (quelques secondes à quelques
  minutes), hors du dossier des scripts. `Demarrer.bat` les prépare à l'avance, hors ligne
  depuis le cache portable si possible. À la main :
  `uv run python -m medphysanalysis.preparer_environnements ..\analysis_scripts`, depuis
  `Analysis/`.
- **Traçabilité** : l'analyse enregistrée note les versions de toutes les bibliothèques de
  l'environnement et en copie les fichiers ; le rejeu les réutilise. Modifier `irm.py` ou le
  `pyproject.toml` invalide le cache, comme un module perso.
- **Coût** : chaque appel démarre un processus, environ une seconde plus l'import des
  bibliothèques. Regrouper le travail en peu d'appels.
- **Un environnement par besoin** : un conflit entre deux bibliothèques n'en touche qu'un.

## 9. Bonnes pratiques

- Changer `VERSION` à chaque modification qui change les résultats.
- Ne jamais lire l'archive ni écrire de fichier depuis `analyser()`.
- Les erreurs du script s'affichent dans l'onglet *Erreur*, avec la trace : il suffit de
  corriger le script puis de cliquer sur *Exécuter* (F5), car le script est rechargé à
  chaque fois.
- Pour une situation anormale qui n'empêche pas le calcul, ajouter un message aux
  `avertissements` plutôt que de lever une exception.
- Mettre dans `controles` ce que l'utilisateur doit vérifier à l'œil (ROI bien placées,
  ajustement correct…).
- Le dossier des scripts est un dépôt Git indépendant : y commiter chaque version.

## 10. La démonstration

Depuis `Analysis/` :

```
uv run python exemples/creer_demo.py "%USERPROFILE%\Demo_MedPhysAnalysis"
uv run medphysanalysis "%USERPROFILE%\Demo_MedPhysAnalysis\archive" "%USERPROFILE%\Demo_MedPhysAnalysis\analysis_scripts"
```

La première commande crée une archive de démonstration et une copie des scripts d'exemple.
La seconde ouvre l'interface. Ensuite :

1. choisir un script à gauche ;
2. choisir une page, ou plusieurs avec Ctrl+clic pour `activimetre_constance` ;
3. le calcul se lance seul.

Les six scripts d'exemple et ce qu'ils montrent sont décrits dans le `README.md` du dossier
des scripts : ajustements pondérés avec bande d'incertitude, séries DICOM avec ROI, images et
volumes 3D, suivi de constance sur plusieurs pages, exclusion de points. Chacun a sa trame
`.tex` compilable.

Les trois contrôles d'activimètre portent déjà une analyse de linéarité enregistrée, avec son
rapport PDF : la liste « Analyses enregistrées » permet de la relire ou de la rejouer, et
`activimetre_constance` relit ces trois analyses sans les recalculer. Tout est rangé dans le
dossier de l'archive :

```
archive/
  pages/<id>/pieces_jointes/analyses/<date>_<script>/   analyses enregistrées : résultats,
                                                       figures, rapport PDF, scripts
  analyses_en_cours/<script>/<empreinte>/              calculs pas encore enregistrés
```
