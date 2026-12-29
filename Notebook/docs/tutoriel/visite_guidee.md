# Visite guidée : un cahier de démonstration

Pour découvrir MedPhysNotebook en quelques minutes, le script `cahier_vitrine.py` fabrique une archive fictive. Elle tient en une seule page, qui utilise tous les types d'onglets. Toutes les valeurs, toutes les images et tous les fichiers sont inventés. Un fantôme cylindrique de synthèse tient lieu de patient.

## Créer le cahier et l'ouvrir

Depuis le dossier `Notebook` :

```bash
uv run python docs/tutoriel/cahier_vitrine.py ~/Visite_guidee
uv run medphysnotebook ~/Visite_guidee
```

Sans chemin, le cahier est créé dans `~/Visite_guidee`. Le dossier ne doit pas déjà exister. On peut aussi l'ouvrir depuis l'application : Fichier > Ouvrir une archive…. Pour repartir de zéro, il suffit de supprimer le dossier et de relancer le script.

## Le parcours

Dans l'espace **Archive**, la page « Visite guidée de MedPhysNotebook » s'affiche en lecture seule : informations, mesures, graphes et notes. L'onglet **Historique** de la fiche montre chaque version enregistrée : création, ajouts, validation, puis une correction avec son motif. On y voit aussi le numéro de série corrigé, barré dans la fiche.

**Modifier** ouvre la page dans l'espace **Saisie**, onglet par onglet :

| Onglet | Ce qu'il montre |
|---|---|
| Bienvenue | Notes avec titres, une équation ($D_w = M\,k_{TP}\,N_{D,w}$) et des tags `{{D_w}}` qui affichent les valeurs. Cliquer sur **Aperçu** pour voir le rendu. Une photo annotée (flèche, rectangle). |
| Mesures | Grandeurs avec unité et budget d'incertitude (types A et B, loi rectangulaire, certificat à k = 2). `M` est la moyenne de cinq lectures répétées. Deux identifiants, dont un corrigé après validation. |
| Tableaux | Quatre tableaux, à choisir en haut : rendement en profondeur (avec une colonne d'incertitude), profil de champ, comptages d'une source (avec une colonne de dates et une incertitude calculée par formule `sqrt(N)`) et carte de dose. Les colonnes calculées s'affichent à droite. |
| Rendement | Graphe 2D avec barres d'incertitude et indicateurs : maximum (R100) et intégrale. |
| Profil | Ajustement gaussien : coefficients, χ² réduit, onglet **Détails** (corrélations) et indicateur de largeur à mi-hauteur. |
| Décroissance | Ajustement d'une période radioactive sur les comptages. |
| Carte 3D | Surface tracée à partir de trois colonnes. Glisser sur le graphe pour le faire tourner. |
| Calculs | Formules avec propagation des incertitudes. Le bouton **Budget…** donne la part de chaque source. On y trouve $k_{TP}$, la dose dans l'eau, l'écart à la période tabulée, une correction de décroissance ligne par ligne et une dérivée. |
| Images DICOM | Cliquer sur la ligne `scanner`. Le scanner du fantôme s'affiche avec la dose superposée et les structures du RTSTRUCT (contour externe, PTV, insert os), toutes du même repère. On voit aussi les ROI, le profil et les annotations déjà tracés. **Afficher en grand** ouvre le visualiseur complet : statistiques des ROI, profils, export RTSTRUCT. |
| Fichiers | Un fichier brut en copie, deux pièces jointes (photo, certificat PDF) et les trois séries DICOM, avec leur état d'intégrité. |

La page est validée, puis corrigée : toute nouvelle modification demandera un motif. On peut donc essayer de changer une valeur pour voir la demande de motif, puis cliquer sur **Annuler les modifications**.

## À essayer ensuite

- **PDF…** dans la fiche : exporter la page en cahier PDF.
- **Fichier > Importer des données historiques…** : reprendre les mesures d'un ancien tableur (`date;grandeur;valeur;u;unite;commentaire`). Un fichier d'exemple est dans `Analysis/exemples/historique_activimetre.csv`.
- **Nouvelle page…** dans l'espace Saisie : partir du gabarit `visite@1`, enregistré dans le cahier.
- Lire la même archive depuis Python, avec le [tutoriel Jupyter](lire_une_archive.ipynb).
- Écrire un rapport LaTeX avec les valeurs exportées : voir [rapport_latex.md](rapport_latex.md).
