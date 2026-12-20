# Scripts de post-traitement (exemples)

Chaque script est un fichier `.py` qui contient une fonction `analyser()`. Sa trame de
rapport est le fichier `.tex` de même nom. Les modules perso sont rangés dans `outils/`.
Toutes les pages nécessaires sont dans l'archive de démonstration
(`uv run python exemples/creer_demo.py`, depuis le dossier `Analysis`).

| Script | Page(s) à choisir | Ce qu'il montre |
|---|---|---|
| `activimetre_linearite.py` | une page « Linéarité de l'activimètre » | ajustement exponentiel pondéré (module `outils/decroissance.py`), entrée facultative, choix, case à cocher, exclusion d'un point aberrant, graphes 2D (échelle log, repères), figure libre, tableau de résidus |
| `activimetre_constance.py` | les **3** pages de linéarité (Ctrl+clic) | une valeur par page (`ParPage`), analyses déjà enregistrées relues sans recalcul (`Precedents`), suivi dans le temps avec tolérances |
| `scanner_uniformite.py` | « Scanner — uniformité et bruit » | série DICOM, choix de coupe dans le visualiseur, ROI dans la vue DICOM, image 2D avec superposition, volume 3D, profil, surface 3D, histogramme |
| `scanner_linearite_hu.py` | « Scanner — linéarité des nombres CT » | série DICOM et tableau de la même page, ROI calculées sur les inserts, ajustement bilinéaire ou droite (module `outils/materiaux.py`) avec bande d'incertitude, résidus, conformité insert par insert, exclusion d'un insert |
| `rendement_profondeur.py` | « Rendement en profondeur 6 MV » | trois ajustements (parabole pondérée avec propagation des incertitudes, spline, exponentielle), indices PDD10, PDD20, TPR20,10, R50, comparaison aux valeurs de recette, point aberrant à exclure, échelle log, résidus, gradient |
| `carte_dose_3d.py` | « Carte de dose d'un champ 10 × 10 cm » | tableau (x, y, dose), surface 3D, carte interpolée avec isodoses superposées, volume 3D, contours matplotlib |

Les trames `.tex` montrent les commandes du rapport : `\mptval`, `\mpttab`, `\mptfigure`,
`\mptconforme` et `\mptstatut`. Une tolérance réglée dans les paramètres s'y écrit
`param.<argument>`, comme dans `\mptconforme{ecart_max}{<=}{param.tolerance_pct}`.

Chaque script déclare sa catégorie (`CATEGORIE = "Radiologie/Scanner"`) : l'interface les
range ainsi en arbre. On peut aussi les ranger dans des sous-dossiers.

Voir le guide : `Analysis/docs/guide-scripts.md`.
