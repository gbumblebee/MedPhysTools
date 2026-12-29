# Phase 2 — MedPhysAnalysis : découpage en étapes

**État au 2026-12-20 : étapes 0 à 11 codées et testées (27 tests, dont 6 pilotent l'interface
sans écran) ; étape 12 : guide écrit (`docs/guide-scripts.md`), premier CQ réel à faire.**

**2026-12-28 : étape 13 (environnements complémentaires) codée et testée
(`tests/test_environnements.py`) ; environnement `hazen` d'exemple dans le dossier des scripts,
vérifié sur une mesure de SNR par soustraction.**

**2026-12-29 : étape 16 (données historiques) codée et testée (`Notebook/tests/test_donnees_historiques.py`,
`tests/test_historique.py`).**

**2026-12-29 : étape 15 (carte de contrôle) codée et testée (`tests/test_suivi.py`).**

**2026-12-29 : chargement des scripts accéléré (chemins des modules résolus une seule fois, dossiers
déjà nettoyés oubliés) et module perso modifié toujours relu, même dans la même seconde.**

**2026-12-28 : étape 14 (scripts proposés et exécution groupée) codée et testée
(`tests/test_proposition.py`, deux tests d'interface).**

Reste à vérifier par l'utilisateur :
- la compilation des rapports est vérifiée avec TeX Live, choisi par *Fichier >
  Distribution LaTeX…* ou par `MEDPHYSANALYSIS_LATEX`. Le MiKTeX du système est trop ancien
  pour `siunitx` ; sans autre distribution, les 2 tests de compilation sont sautés ;
- l'essai à la main de l'interface sur la démonstration, puis sur un CQ réel.

Choix faits par défaut, à confirmer :
- motif obligatoire pour chaque point exclu ;
- enregistrement possible seulement quand tous les contrôles sont cochés et l'auteur donné ;
- dossier de travail dans l'archive, `analyses_en_cours/`, ignoré par Git (ou `MEDPHYSANALYSIS_CACHE`) ; les analyses enregistrées, avec rapport PDF et figures, sont dans `pages/<id>/pieces_jointes/analyses/` ;
- une capture annotée faite sur d'autres résultats (paramètres changés depuis) est marquée
  périmée et n'est ni mise dans le rapport ni enregistrée.

**Objectif :** post-traiter un CQ du cahier avec un script `.py` de l'utilisateur, vérifier ses résultats dans une interface, et ajouter l'analyse et son rapport PDF au cahier.

**Critère de passage :** premier rapport PDF validé manuellement, sur un CQ réel (activimètre), enregistré dans le cahier et rejoué à l'identique.

Référence : [cahier des charges de MedPhysAnalysis](cahier-des-charges.md).

## Règles

- Chaque étape dépend de la précédente, sauf indication contraire.
- Une étape n'est terminée que si ses critères sont couverts par des tests et si `uv run pytest` et `uv run ruff check .` passent, dans `Analysis/` et dans `Notebook/` quand elle le touche.
- Le cœur (`medphysanalysis`) se teste sans Qt ; seul `medphysanalysis.interface` importe Qt.
- MedPhysAnalysis n'écrit dans une archive que des pièces jointes, par l'API du Notebook.

## Étapes

### 0. Socle

**Contenu :** projet `uv` dans `Analysis/`, paquet `medphysanalysis`, dépendance locale vers `medphystools`, configuration ruff et pytest ; dossier `analysis_scripts/` d'exemple avec son dépôt Git ; `analysis_scripts/` ignoré par le dépôt MedPhysTools.

**Validée quand :**
- `uv run pytest` passe dans `Analysis/` avec un test qui lit une page d'une archive de démonstration ;
- `import medphysanalysis` ne charge pas Qt.

### 1. Déclaration d'un script

**Contenu :** module `medphysanalysis.script` (types `Cahier`, `Parametre`, `Mesure`, `Texte`, `Tableau`, `Fichier`, `SerieDICOM`, `Exclusion`, `Coupe`, `Resultats`, `Grandeur`, `Graphe`, `Image`) ; lecture d'un script en une description : identité, entrées, paramètres, valeurs par défaut.

**Validée quand :**
- un script d'exemple donne la description attendue ;
- un script mal formé (pas de `analyser`, paramètre sans défaut, type inconnu, annotation manquante) est refusé avec un message clair qui nomme l'argument fautif.

### 2. Correspondance des entrées

**Contenu :** recherche des entrées dans une page par nom normalisé ; contrôle de nature et d'unité ; variables compatibles proposées ; bilan trouvée / absente / facultative laissée vide ; assignation manuelle.

**Validée quand :**
- une page conforme au gabarit est entièrement trouvée ;
- une unité incompatible est refusée, une unité compatible est convertie ;
- une entrée obligatoire absente bloque l'exécution.

### 3. Exécution et résultats

**Contenu :** préparation des entrées, chargement frais du script et de ses modules perso, appel de `analyser()`, normalisation des `Resultats`, relevé des modules perso importés ; `executer(...)` en Python.

**Validée quand :**
- le script d'exemple s'exécute sans interface sur l'archive de démonstration et donne les résultats attendus ;
- une exclusion change le résultat sans modifier la page ;
- une erreur du script renvoie sa trace sans casser l'appelant ;
- une modification d'un module perso est prise en compte à l'exécution suivante.

### 4. Sauvegarde des résultats

**Contenu :** empreinte d'une exécution, `resultats.json` et `resultats.npz`, cache de travail, relecture sans recalcul, explication de ce qui a changé.

**Validée quand :**
- relire une exécution inchangée ne rappelle pas `analyser()` ;
- un changement de script, de paramètre ou de donnée d'entrée est détecté et nommé ;
- un cache supprimé se reconstruit en relançant.

### 5. Archivage dans le cahier

**Contenu :** côté Notebook, une fonction du cœur qui ajoute un dossier de pièces jointes à une page, avec motif automatique sur une page validée ; côté Analysis, écriture du dossier d'analyse (section 9 du cahier des charges) ; rejeu d'une analyse archivée.

**Validée quand :**
- l'enregistrement ne modifie de la page que sa liste de pièces jointes, et laisse un commit avec motif ;
- deux enregistrements successifs donnent deux dossiers ;
- le rejeu redonne les mêmes résultats, et signale une donnée d'entrée corrigée depuis.

### 6. Rapport

**Contenu :** écriture de `valeurs.tex` depuis les `Resultats`, les paramètres, les exclusions et les sources ; bilan des clés ; compilation LuaLaTeX ; export du dossier du rapport.

**Validée quand :**
- la trame d'exemple compile en PDF ;
- une clé utilisée par la trame mais absente des résultats est signalée avant compilation.

### 7. Interface : choix, entrées et paramètres

**Contenu :** application Qt, ouverture d'une archive, choix du script et des pages, panneau de correspondance, formulaire de paramètres généré.

**Validée quand :**
- chaque type de paramètre de la section 4.2 a son composant, testé sans écran ;
- une entrée absente s'assigne depuis le panneau et l'exécution devient possible.

### 8. Interface : résultats

**Contenu :** onglets grandeurs, tableaux, graphes, figures, images, contrôles, avertissements ; recalcul à la modification d'un paramètre ; relecture depuis le cache.

**Validée quand :** chaque champ de `Resultats` s'affiche, et un changement de paramètre met l'affichage à jour.

### 9. Paramètres interactifs

**Contenu :** exclusion de points sur le tableau et le graphe, avec motif ; choix de coupe dans le visualiseur DICOM du cahier.

**Validée quand :** une exclusion cochée sur le graphe se retrouve dans le masque reçu par le script, et son motif dans `analyse.json`.

### 10. Annotations

**Contenu :** capture annotée des graphes, figures, images et coupes DICOM, avec les outils du cahier ; signalement d'une capture périmée.

**Validée quand :** une capture annotée apparaît dans le rapport et dans le dossier d'analyse.

### 11. Plusieurs pages et suivi de constance

**Contenu :** `ParPage[T]`, `ResultatsPrecedents`, choix de plusieurs pages, enregistrement dans la page la plus récente.

**Validée quand :** un script de constance relit les résultats de trois pages sans relancer leurs calculs.

### 12. Guide et premier CQ réel

**Contenu :** guide « écrire un script » (contrat, types, résultats, sauvegarde, rapport, rejeu), script activimètre complet avec sa trame, essai sous Windows.

**Validée quand :** critère de passage de la phase atteint.

### 13. Environnements complémentaires (ajoutée le 2026-12-28)

**Contenu :** `executer_dans(environnement, "module:fonction", **arguments)` (cahier des charges, section 6.1) : environnement uv par dossier `environnements/<nom>/` du dossier des scripts, créé à la demande hors des scripts et de l'archive ; échange des arguments et du résultat par fichiers (JSON et npz) ; erreurs de l'autre processus avec leur trace ; empreintes, versions et copie des fichiers de l'environnement dans l'analyse ; cache invalidé par un fichier d'environnement modifié ; rejeu sur la copie ; préparation à l'avance par `python -m medphysanalysis.preparer_environnements` et `Demarrer.bat`. Bibliothèques compatibles de physique médicale ajoutées d'office à `Analysis/pyproject.toml`.

**Validée quand :** un script appelle une fonction d'un environnement qui a sa propre version d'une bibliothèque, reçoit tableaux numpy, DataFrame et chemins, voit une erreur de l'autre processus avec sa trace, et l'analyse enregistrée puis rejouée réutilise la copie de l'environnement.

### 14. Scripts proposés et exécution groupée (ajoutée le 2026-12-28)

**Contenu :** cahier des charges, section 5.1. Module `proposition.py` (sans Qt) : descriptions des scripts relues seulement quand leur fichier change, proposition des scripts exécutables tels quels sur les pages choisies, exécution groupée avec ses paramètres par défaut. Interface : liste à cocher sous les pages, *Tout cocher*, *Tout décocher*, *Exécuter les scripts cochés*, statut de chaque script, double-clic pour ouvrir ses résultats.

**Validée quand :** une page propose exactement les scripts dont elle a les entrées ; un script cassé n'empêche pas les autres d'être proposés ; une erreur dans l'exécution groupée n'arrête pas les scripts suivants ; un script ouvert après l'exécution groupée relit son résultat du cache.

### 15. Carte de contrôle (ajoutée le 2026-12-29)

**Contenu :** cahier des charges, section 6. `carte_de_controle()` dans `suivi.py` (sans Qt) : centre et σ des n premières mesures à partir d'une date de référence, limites à 2σ (orange) et 3σ (rouge), tolérance réglementaire distincte, exclusions, avertissements. Couleur facultative des repères (`Repere.couleur`), dans l'interface et dans le rapport. L'exemple `activimetre_constance` s'en sert.

**Validée quand :** le centre, σ et les statuts sont ceux d'un calcul fait à la main ; un point exclu ne compte plus dans la référence ; une référence insuffisante est signalée ; les couleurs se retrouvent après enregistrement et dans le rapport.

### 16. Données historiques (ajoutée le 2026-12-29)

**Contenu :** côté Notebook, `donnees_historiques.py` (sans Qt) et *Fichier > Importer des données historiques…* : lecture vérifiée d'un CSV ou d'un classeur Excel, aperçu, création d'une page avec un tableau par grandeur et le fichier joint. Côté Analysis, `Precedents(..., historique=True)` : `serie()` réunit ces mesures et les analyses enregistrées.

**Validée quand :** un fichier correct redonne exactement ses valeurs ; un fichier faux n'écrit rien et liste toutes ses erreurs ; une mesure ne peut pas être importée deux fois ; un suivi mêle anciennes mesures et analyses dans l'ordre des dates, et se recalcule si une ancienne valeur est corrigée.
