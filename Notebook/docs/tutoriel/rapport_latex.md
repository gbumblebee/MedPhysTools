# Écrire un rapport LaTeX avec les valeurs de MedPhysTools

Un script Python calcule, puis écrit ses résultats dans un fichier `valeurs.tex`. Le rapport le lit, et appelle chaque résultat par sa **clé**. Une valeur n'est jamais recopiée à la main : si le calcul change, on relance le script, puis on recompile.

Un exemple complet se trouve dans [`rapport_exemple/`](rapport_exemple) :

```bash
cd docs/tutoriel/rapport_exemple
uv run python exporter_valeurs.py   # écrit valeurs.tex et figures/profil.pdf
pdflatex rapport.tex
```

## 1. Côté Python : écrire les valeurs

```python
from medphystools.latex import RapportLatex

r = RapportLatex()                                   # racine : le dossier du script
r.valeur("activite_ref", p.mesures["activite_ref"])  # une mesure du cahier de labo
r.valeur("contraste", 0.82, 0.03)                    # valeur et U, à k = 2 par défaut
r.valeur("contraste", 0.82, 0.015, k=1)              # … ou en incertitude-type
r.valeur("uniformite", g)                            # un gummy de MetroloPy
r.valeur("lot", "007")                               # un texte, écrit tel quel
r.tableau("profil", df, k=2)                         # DataFrame : la colonne u_X est l'incertitude de X
r.tableau("decroissance", "decroissance", page=p)    # un tableau du cahier, avec ses incertitudes
r.figure("fig_profil", "figures/profil.pdf", legende="Profil de dose.")
r.fichier("photo", p, "photo_montage")               # une photo du cahier, par son identifiant
r.page(p, prefixe="lin")                             # tous les scalaires et tableaux de la page
r.ecrire("rapport/valeurs.tex", rapport="rapport/rapport.tex")
```

- **Les clés** contiennent des lettres sans accent, des chiffres, `_`, `.` et `-`. Une clé ne sert qu'une fois par fichier, figures comprises.
- **Les tableaux** : la colonne `u_X` donne l'incertitude de `X`, élargie au facteur `k` que vous indiquez. Les unités viennent de `df.attrs["unites"]` ou de l'argument `unites={"dose": "Gy"}`. Un tableau du cahier, ou un DataFrame relu par `p.tableau(...)`, reprend l'incertitude composée de chaque case depuis la page, pour les colonnes que vous n'avez pas modifiées. Une colonne `u_X` du cahier n'est en effet souvent qu'une composante de l'incertitude. `colonnes=[...]` choisit les colonnes, `noms={...}` les renomme.
- **Les figures** se donnent par leur chemin relatif à la racine, le dossier du script par défaut, ou `RapportLatex(racine=...)`.

`ecrire` affiche un **bilan**, et le renvoie :

- les clés nouvelles, modifiées et retirées depuis l'export précédent (instantané `valeurs.json`, à côté de `valeurs.tex`) ;
- avec `rapport=`, les clés que le rapport ou ses fichiers inclus utilisent, mais que rien ne définit ;
- une page encore en brouillon, ou une figure introuvable.

## 2. Côté LaTeX : lire les valeurs

Dans le **préambule** :

```latex
\input{valeurs}                    % écrit par le script : ne pas le modifier à la main
\input{criteres}                   % vos critères, écrits à la main
\mptreglages{decimale={,}, k=2}    % facultatif : réglages par défaut, après \input
```

`valeurs.tex` charge lui-même `siunitx`, `longtable`, `booktabs`, `graphicx` et `xcolor`, et `svg` s'il contient une figure SVG. Plusieurs fichiers de valeurs, venant de plusieurs scripts, peuvent être lus par le même rapport.

### Valeurs

| Commande | Écrit |
|---|---|
| `\mptval{activite}` | `100,0 ± 2,1 MBq` : valeur, U à k = 2, unité |
| `\mptval[k=1]{activite}` | `100,0 ± 1,0 MBq` |
| `\mptval[relatif]{activite}` | `100,0 MBq ± 2,1 %` |
| `\mptval[valeur]{activite}` | `100,0 MBq`, arrondie comme avec son incertitude |
| `\mptval[incertitude]{activite}` | `2,1 MBq` |
| `\mptval[incertitude, relatif]{activite}` | `2,1 %` |
| `\mptval[unite=false]{activite}` | `100,0 ± 2,1` |
| `\mptval[chiffres=1]{activite}` | U à 1 chiffre significatif |

U est calculé par LaTeX (U = k·u) et arrondi à 2 chiffres significatifs, la valeur au même rang. Un nombre très petit ou très grand s'écrit `(1,235 ± 0,032) × 10⁻⁵ Gy`. Une valeur sans incertitude s'écrit avec 6 chiffres significatifs au plus.

Une **clé inconnue** s'écrit `??cle??` en rouge gras, et la compilation donne un avertissement : elle ne s'arrête pas.

### Tableaux

`\mpttab{decroissance}` écrit un tableau `longtable` : il continue sur la page suivante, avec son en-tête répété. Chaque case contient la valeur et son incertitude. Mêmes options que `\mptval` : `\mpttab[relatif, k=1]{decroissance}`. `\mptlegende{cle}` donne la légende enregistrée par `legende=`.

### Figures

| Commande | Fait |
|---|---|
| `\mptchemin{fig}` | le chemin seul, pour votre propre mise en page : `\includegraphics[width=5cm]{\mptchemin{fig}}` |
| `\mptfigure{fig}` | l'environnement `figure` complet, avec légende et `\label{fig:fig}` |
| `\mptfigure[largeur=0.5\linewidth, position=t]{fig}` | la même, réglée |

Le format suit l'extension :

- **pdf, png, jpg** : `\includegraphics`.
- **pdf_tex** (export Inkscape « PDF + LaTeX ») : le texte de la figure est écrit par LaTeX, avec les polices du rapport.
- **svg** : demande le paquet `svg`, Inkscape installé et une compilation avec `pdflatex -shell-escape`. C'est rarement permis sur un PC d'hôpital : préférez un PDF ou un pdf_tex.

**La racine.** Chaque chemin commence par `\mptracine`, le chemin de la racine vu du dossier où l'on compile le rapport. Python le calcule à l'export (`ecrire(..., dossier_rapport=...)`, par défaut le dossier de `valeurs.tex`). Si les fichiers changent de place, il suffit de le redéfinir **avant** `\input{valeurs}` :

```latex
\newcommand{\mptracine}{D:/Stage/analyses}
\input{valeurs}
```

### Conformité

Les critères s'écrivent à la main dans un fichier à part, par exemple `criteres.tex` :

```latex
\newcommand{\critereHomogeneite}{3}   % %
\newcommand{\criterePeriodeMin}{5.9}  % h
```

| Commande | Écrit |
|---|---|
| `\mptconforme{homogeneite}{<=}{\critereHomogeneite}` | la valeur, telle que `\mptval`, en **rouge gras** si elle n'est pas conforme |
| `\mptstatut{homogeneite}{<=}{\critereHomogeneite}` | « conforme », ou **non conforme** en rouge gras |
| `\mptconformeentre{periode}{\criterePeriodeMin}{\criterePeriodeMax}` | la même, pour un intervalle |
| `\mptstatutentre{...}{min}{max}` | « conforme » ou « non conforme » |

L'opérateur vaut `<`, `<=`, `>` ou `>=`. Le premier argument est une clé, ou un nombre écrit à la main : `\mptconforme{12.5}{<}{13}`.

**Avec une incertitude**, la décision porte sur le bord défavorable de l'intervalle : pour `<` et `<=`, c'est la valeur **plus** k·u qui doit respecter la limite ; pour `>` et `>=`, la valeur **moins** k·u. k vaut 2 par défaut :

- `\mptstatut[k=1]{...}` décide à k = 1 ;
- `\mptstatut[k=0]{...}` décide sur la valeur seule.

### Traçabilité

`\mptsources`, au début ou à la fin du rapport, liste :

- **les données primaires** : pour chaque page du cahier de labo utilisée, le cahier et son dossier, la page, son statut, ses dates de création et de dernière modification, sa version et son dossier ;
- **les post-traitements** : chaque script ou notebook, son chemin, sa date d'exécution, l'utilisateur, la machine, son empreinte SHA-256 et la version de MedPhysTools.

Le même détail est écrit en commentaire en tête de `valeurs.tex`, ainsi que la page d'origine de chaque valeur.

## 3. Le bon ordre

1. Écrire les critères dans `criteres.tex`, d'après les normes.
2. Lancer le script : il écrit `valeurs.tex` et affiche son bilan. Lire les clés modifiées, et celles qui manquent.
3. Compiler le rapport. Chercher dans le journal les avertissements `Package mpt Warning`.
4. Une page encore en brouillon peut changer : valider la page dans MedPhysNotebook avant le rapport final.
