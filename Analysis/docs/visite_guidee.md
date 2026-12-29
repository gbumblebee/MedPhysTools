# Visite guidée : la démonstration de MedPhysAnalysis

Le script `exemples/creer_demo.py` fabrique, sur votre ordinateur, un cahier de laboratoire
fictif et une copie des six scripts d'exemple. Toutes les mesures et toutes les images sont
inventées : séries scanner de deux fantômes de synthèse, rendement en profondeur 6 MV,
contrôles d'activimètre et carte de dose sur film.

## Créer la démonstration et l'ouvrir

Depuis le dossier `Analysis` :

```bash
uv sync
uv run python exemples/creer_demo.py ~/Demo_MedPhysAnalysis
uv run medphysanalysis ~/Demo_MedPhysAnalysis/archive ~/Demo_MedPhysAnalysis/analysis_scripts
```

Sans chemin, la démonstration est créée dans `~/Demo_MedPhysAnalysis`. Le dossier ne doit
pas exister, ou doit être vide. Pour repartir de zéro, supprimer le dossier et relancer.
Si une distribution LaTeX récente est trouvée, les rapports des analyses déjà enregistrées
sont compilés. Sinon, voir *Fichier > Distribution LaTeX…*.

```
Demo_MedPhysAnalysis/
  archive/                 le cahier, lisible aussi par MedPhysNotebook
    pages/                 les pages et leurs pièces jointes (dont les analyses enregistrées)
    analyses_en_cours/     les calculs pas encore enregistrés (hors Git, effaçable)
  historique_activimetre.csv   d'anciennes mesures, à importer dans MedPhysNotebook
  analysis_scripts/        la copie des scripts, à modifier librement
```

## Le parcours

À gauche, les scripts sont rangés par catégorie : *Médecine nucléaire*, *Radiologie*,
*Radiothérapie*. Choisir un script, puis une page : le calcul se lance seul. Avec la case
« Seulement les pages utiles », seules les pages qui ont les données attendues s'affichent.

| Script | Page | À regarder |
|---|---|---|
| Activimètre — linéarité | une des trois pages « Linéarité de l'activimètre » | Ajustement exponentiel pondéré, résidus, échelle log. Sur la page du 12/12, exclure le point aberrant d'un clic sur le graphe, ou dans *Paramètres* : il faut un motif, et le cahier n'est pas modifié. |
| Activimètre — suivi de constance | les trois pages, avec Ctrl+clic | Relit les trois analyses de linéarité déjà enregistrées, sans les recalculer, et trace le suivi dans le temps avec les tolérances. La carte de contrôle ajoute les limites à 2σ (orange) et 3σ (rouge). Un clic sur un contrôle l'exclut du suivi (avec un motif) : il reste tracé, marqué « exclu ». |
| Scanner — uniformité et bruit | « Scanner — uniformité et bruit » | Onglet *DICOM* : ROI sur la coupe, choix de coupe dans le visualiseur. Onglet *Images* : carte du bruit et volume 3D. Onglet *Graphes* : surface 3D. |
| Scanner — linéarité des nombres CT | « Scanner — linéarité des nombres CT » | ROI posées par le script sur les huit inserts, courbe HU → densité électronique avec sa bande d'incertitude. Le Téflon est hors tolérance. |
| Accélérateur — rendement en profondeur | « Rendement en profondeur 6 MV » | Trois ajustements (parabole pondérée, spline, exponentielle), indices PDD10, TPR20,10 et R50 comparés aux valeurs de recette. Un point aberrant à 120 mm est à exclure : cliquer dessus dans le graphe, donner un motif ; il reste tracé, marqué « exclu ». |
| Carte de dose — homogénéité du champ | « Carte de dose d'un champ 10 × 10 cm » | Carte interpolée avec isodoses, surface et volume 3D. |

Ensuite :

- **Rapport** : préparer et compiler le PDF. Les valeurs viennent des résultats, avec leur
  incertitude ; les tolérances viennent des paramètres.
- **Enregistrer** : cocher les contrôles, puis enregistrer. L'analyse est jointe à la page,
  avec ses résultats, son rapport, ses figures et **la copie exacte des scripts utilisés**.
  Sur une page validée, le motif « Ajout de l'analyse … » est écrit automatiquement.
- **Analyses enregistrées** (en bas à gauche) : *Relire* affiche les résultats sans
  recalcul ; *Rejouer* relance la copie jointe des scripts et compare les résultats.
  Modifier le script du dossier n'y change rien : c'est la version d'origine qui est rejouée.
- **Données historiques** : ouvrir le même cahier dans MedPhysNotebook, puis *Fichier >
  Importer des données historiques…* et choisir `historique_activimetre.csv`. Relancer ensuite le
  suivi de constance : la carte de la linéarité commence en 2025, avec de vraies limites à 2σ
  et 3σ.
- Ouvrir le même cahier dans MedPhysNotebook pour voir les analyses dans l'onglet *Fichiers*
  des pages.

Pour écrire ses propres scripts : [guide des scripts](guide-scripts.md).
