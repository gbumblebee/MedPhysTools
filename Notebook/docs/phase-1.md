# Phase 1 — Saisie : découpage en étapes

**État : étapes 0 à 11 codées, puis les retours des essais Linux du 2026-11-22 (import tel quel, identifiants de fichiers, outils et API du visualiseur). Jalon « premier essai réel » à faire. Le DICOM n'a encore été essayé que sur des fichiers synthétiques.** Premier CQ réel complet prévu vers début février 2027.

**Objectif :** une application Qt avec les espaces Archive et Saisie, pour tenir un cahier de labo libre à la place du tableur.

**Critère de passage :** un CQ réel saisi au lieu du tableur.

Référence : [cahier des charges](cahier-des-charges.md), sections 6, 11 et 14.

## Règles

- Chaque étape dépend de la précédente, sauf indication contraire.
- Une étape n'est terminée que si ses critères sont couverts par des tests et si `uv run pytest` et `uv run ruff check .` passent.
- La logique métier reste dans le cœur et se teste sans Qt. L'interface se teste sans écran, avec `pytest-qt`.
- L'interface est sobre, moderne et pratique. Chaque valeur affiche son unité et son incertitude.
- **Un DICOM n'entre dans une archive que par l'onglet DICOM**, qui le pseudonymise par défaut. Les pièces jointes, les liens et l'import personnalisé le refusent.

## Jalons

| Jalon | Après l'étape | Ce qui devient possible |
|---|---|---|
| Premier essai réel | 5 | Saisir un vrai CQ sans DICOM : scalaires, tableaux, photos et correction motivée |
| Poste Windows | Dès son arrivée, vers mi-décembre 2026 | Étape W, puis répétée à chaque jalon |
| Critère de passage | 12 | Un CQ réel complet, sous Windows, vers début février 2027 |

## Étapes

### 0. Socle de l'application

**Contenu :** ajout de PySide6 et `pytest-qt`, sous-paquet `medphystools.interface`, fenêtre principale à deux espaces, création et ouverture d'une archive, thème sobre, commande de lancement.

**Validée quand :**
- l'application démarre sans écran dans les tests, et crée puis rouvre une archive ;
- `import medphystools` ne charge toujours pas Qt, et seul `medphystools.interface` l'importe ;
- une archive invalide ou trop récente affiche un message clair, sans plantage.

### W. Compatibilité Windows et version portable

Cette étape se fait à l'arrivée du poste, quelle que soit l'avancée des autres.

**Contenu :** suite de tests du cœur et de l'interface sous Windows, dossier portable avec Python embarqué et `lancer.bat`.

**Validée quand :**
- tous les tests passent sous Windows, y compris les chemins de plus de 260 caractères, dulwich et SQLite ;
- le dossier portable démarre sans installation ni droits administrateur ;
- le même essai passe sur un PC d'hôpital dès que possible : antivirus, `.bat`, partage réseau.

### 1. Espace Archive

**Contenu :** filtres (tags, dates, gabarit, machine, statut, auteur, texte), liste de pages, fiche de page en lecture, chronologie des corrections, alertes.

**Validée quand :**
- les filtres de l'interface donnent les mêmes résultats que `Archive.chercher` ;
- une valeur corrigée s'affiche barrée, avec son motif en info-bulle ;
- les pages illisibles et les modifications hors du logiciel sont signalées ;
- l'interface reste réactive sur 5 000 pages.

### 2. Page libre et onglets

**Contenu :** création d'une page, ajout, renommage, réorganisation et retrait d'onglets, onglet de notes, enregistrement automatique du brouillon, validation, demande de motif pour une correction.

**Validée quand :**
- un nouveau type d'onglet s'ajoute par une déclaration à un seul endroit, démontré par un type de test ;
- un type d'onglet inconnu s'affiche en lecture seule, et ses données restent intactes ;
- réorganiser les onglets ne change pas la relecture d'une grandeur ;
- une page validée ne se modifie qu'avec un motif.

### 3. Scalaires

**Contenu :** saisie de la valeur, de l'unité et des composantes d'incertitude, identifiants, horodatage avec bouton « maintenant », affichage de U en absolu et en relatif, choix de k à l'affichage, raccourcis clavier, mesures répétées.

**Validée quand :**
- une unité fausse est signalée pendant la frappe, et sa suggestion s'accepte en un geste ;
- une valeur sans unité ne s'enregistre pas ; sans incertitude déclarée, elle reçoit 0 par défaut (décision du 2026-11-04) ;
- n valeurs répétées donnent la moyenne et le type A ;
- changer k ne crée aucun commit ;
- une saisie complète au clavier suit l'ordre de la page.

### 4. Tableaux

**Contenu :** grille type tableur, collage depuis Excel, import CSV et tableur, déclaration de l'unité et de l'incertitude par colonne ou par cellule, sélection de valeurs répétées pour le type A, fonctions d'import personnalisées dans un fichier dédié.

**Validée quand :**
- un collage depuis Excel avec virgule décimale donne les bonnes valeurs ;
- une colonne d'identifiants garde `007` ;
- une colonne numérique sans unité est refusée ; sans incertitude déclarée, elle reçoit 0 par défaut (décision du 2026-11-04) ;
- une erreur dans une fonction d'import personnalisée s'affiche sans faire planter l'application.

### 5. Pièces jointes et photos annotées

**Contenu :** glisser-déposer, vignettes, annotation des photos, liens vers des fichiers en copie ou en référence.

**Validée quand :**
- annoter une photo laisse le fichier d'origine identique, empreinte comprise ;
- les annotations se retrouvent après réouverture, quelle que soit la taille d'affichage ;
- un fichier altéré ou manquant est signalé à l'affichage.

**Jalon : premier essai sur un vrai CQ sans DICOM.**

### 6. Graphes 2D et 3D

**Contenu :** une colonne contre une autre, barres d'incertitude, échelle log, graphes 3D, onglet de graphes dont les réglages sont stockés dans la page.

**Validée quand :**
- les réglages d'un graphe se retrouvent après réouverture ;
- les données affichées et leurs barres d'erreur correspondent au tableau et à ses incertitudes, à k choisi ;
- un graphe s'affiche sans OpenGL, pour les PC d'hôpital et le bureau à distance.

### 7. Erreurs communes, calculatrice GUM et grandeurs dérivées

**Contenu :** exploitation de `erreur_commune` dans les calculs d'une page, évaluateur d'expressions sûr, type de grandeur dérivée avec sa formule, passage éventuel au format 2 de la page.

**Validée quand :**
- le rapport de deux mesures à certificat commun donne le résultat attendu, calculé à la main ;
- `A0 * exp(-ln(2) * t / T12)` donne la valeur, U et le budget ;
- une formule ne peut pas exécuter de code arbitraire ;
- une grandeur dérivée garde sa formule et ne remplace jamais une valeur brute ;
- l'archive figée du format 1 se relit toujours.

### 8. Ajustements et indicateurs

**Contenu :** ajustements lmfit dans le cahier de labo (modèles usuels et personnalisés), fonction ajustée avec son incertitude, indicateurs usuels sur les points ou sur l'ajustement : minimum, maximum, moyenne, dérivée, intégrale. Enregistrement dans un tableau de la courbe suréchantillonnée, sans extrapolation, pour la retracer. Enregistrement dans `page.json` des coefficients, de leur matrice de corrélation et des résultats des indicateurs. Onglet dédié pour les afficher.

**Validée quand :**
- un ajustement exponentiel retrouve des paramètres connus, sur des données synthétiques ;
- l'incertitude de la fonction ajustée concorde avec un calcul de référence et tient compte des covariances ;
- les hypothèses sont documentées, notamment le traitement des incertitudes sur X ;
- coefficients, incertitudes et matrice de corrélation se retrouvent à l'identique après réouverture ;
- la fonction se réévalue depuis les coefficients sauvegardés avec la même incertitude ;
- la courbe enregistrée a plus de points que les données et reste dans leur intervalle ;
- un indicateur enregistré se relit avec sa méthode, ses données d'origine, son intervalle et son incertitude ;
- un ajustement ou un indicateur enregistré ne modifie aucune valeur brute ;
- chaque indicateur est vérifié sur une fonction dont le résultat est connu.

### 9. Import DICOM et pseudonymisation

**Contenu :** ajout de `pydicom`, pseudonymisation par défaut à l'import, option « fantôme » qui conserve le fichier tel quel, choix enregistré dans la page, noms de fichiers neutres, compression sans perte, empreinte des pixels, référence DICOM renseignée depuis les fichiers.

**Validée quand :**
- un import sans option particulière est pseudonymisé ;
- un fichier désigné comme fantôme reste identique, et le logiciel avertit si ses balises ressemblent à celles d'un patient ;
- sans l'option fantôme, aucune balise identifiante de la liste retenue ne reste dans la copie, sur des fichiers de test ;
- sans l'option fantôme, aucun nom présent dans le nom du fichier n'atteint `page.json`, Git ou l'index ;
- les pixels restent identiques, empreinte des pixels comprise ;
- les limites sont affichées : un texte incrusté dans l'image n'est pas détecté.

### 10. Visualiseur DICOM polyvalent

**Contenu :** défilement des coupes, fenêtrage, valeurs mises à l'échelle, balises principales, images multi-frames et formats compressés, onglet DICOM, cache des empreintes pour les grosses séries.

**Validée quand :**
- des fichiers de test CT, dose, TEP et TEMP s'affichent avec les bonnes valeurs physiques ;
- un fichier non pris en charge donne un message clair, sans plantage ;
- les balises identifiantes d'un fichier pseudonymisé ne s'affichent pas ;
- une grosse série s'ouvre sans bloquer l'interface.

### 11. Gabarits dans l'interface

**Contenu :** export d'une page en gabarit par choix des variables, nouvelle page depuis un gabarit, affichage des variables à remplir et des écarts.

**Validée quand :**
- le gabarit créé depuis une page lui est conforme ;
- une page créée depuis ce gabarit indique ce qu'il reste à remplir ;
- une unité incohérente est bloquée à la saisie.

### 12. Sortie de phase

**Contenu :** CQ réel complet, temps comparé au tableur, retours d'ergonomie corrigés, matrice exigences ↔ tests à jour.

**Validée quand :**
- un CQ réel est saisi dans l'application, sous Windows, au lieu du tableur ;
- la saisie prend moins de temps qu'avec le tableur, chronomètre à l'appui ;
- la page se relit en une ligne de Python.

## Hors phase 1

- **Hub et rapports :** modules d'analyse, magicgui, assignation des entrées, normes et rapports LaTeX (phase 2).
- **Intégrité et exports :** vérification globale et export `.eln` (phase 3).
- **Section 16 du cahier des charges :** registre des équipements, journal machine et sauvegarde, sauf décision contraire.
- **Accès au PACS et outils externes** (3D Slicer, ImageJ).

## Décisions

| Sujet | Décision |
| --- | --- |
| Emplacement de l'interface | Sous-paquet `medphystools.interface`, seul autorisé à importer Qt |
| Pseudonymisation | Sur demande. Dans l'interface, l'import garde par défaut les fichiers tels quels, nom compris, pour un CQ (décision du 2026-11-22). Si leurs balises ressemblent à un patient, une question propose de pseudonymiser (bouton par défaut), de garder, ou d'annuler. Un nom qui évoque un CQ (CQ, QC, fantôme, Jaszczak, NEMA, Catphan…) ne déclenche pas la question. Depuis un script, `importer_series` pseudonymise si l'on ne précise rien. UID conservés |
| Ajustements | Dans le cahier de labo ; courbe suréchantillonnée sans extrapolation en tableau, pour le tracé seulement ; coefficients et corrélations dans `page.json` et dans un onglet dédié |
| Indicateurs | Minimum, maximum, intégrale, dérivée, etc. enregistrés dans `page.json` |
| Premier CQ réel | Vers début février 2027 |
| Pièces jointes | Copiées dans le dossier de la page dès qu'on les joint, hors de Git. Deux fichiers de même nom sont gardés (`image_2.png`). Retirer une pièce laisse le fichier sur le disque, car l'historique y renvoie |
| Erreurs communes | Un repère correspond à une seule erreur d'écart type 1, multipliée par l'incertitude de chaque mesure. Valable dans une page, formule comme API de lecture |
| Formules | Jamais exécutées : seuls nombres, noms, cellules `tableau.colonne[n]`, + - * / **, `exp ln log10 sqrt sin cos tan` et `pi` sont interprétés |
| Ajustements | Un onglet par ajustement. Fait à la demande, puis figé : si les points changent, il est signalé à refaire. Modèles usuels ou formule personnalisée, dont les coefficients demandent alors leur unité |
| Pondération | Par l'incertitude propre des points, sans remise à l'échelle du χ² ; variance effective pour x ; erreurs communes propagées à part, voir `docs/incertitudes.md` |
| Indicateurs | Sur les points ou sur l'ajustement, depuis l'onglet de graphes ou d'ajustement. Enregistrés avec méthode, données d'origine, intervalle et abscisse. Utilisables dans un calcul, comme les coefficients (`fit.T12`, `pic.x`). Repère facultatif sur le graphe |
| Export du cahier en PDF | Menu Fichier pour toute l'archive, après un avertissement sur sa taille et sa durée ; bouton de la fiche pour une page, sans avertissement. Écrit par Qt, sans LaTeX : rien à installer sur un PC d'hôpital. Une page par CQ, puis ses onglets dans l'ordre. Chaque page de l'archive est un document Qt écrit puis libéré : la barre d'avancement est réelle, sauf à l'intérieur d'une page. Les images DICOM et les pièces jointes autres que les photos n'y sont pas, seulement listées. L'archive reste la référence |
| Capture d'un graphe | Image PNG en pièce jointe, insérée dans le premier onglet de notes. Elle reste figée : sa légende donne la date et le k, et un message signale que le tableau a changé depuis |
| Tags dans les notes | `{{nom}}` donne la valeur, U et k. La note garde le tag, jamais la valeur : le texte affiché d'une page validée suit donc les corrections, qui restent tracées avec leur motif. Un tag cassé s'affiche en rouge |
| Colonne calculée | Une formule avec `tableau.colonne` se calcule ligne par ligne. Elle s'affiche dans tous les tableaux concernés, en lecture seule et marquée « calculée », mais reste dans `page.json` : les CSV bruts ne changent jamais. Mêmes nombres de lignes exigés |
| Saisie d'une composante | Une nouvelle composante est préremplie avec k = 2 et la source « None », modifiables. k s'efface pour le type A et les lois non normales. Une composante déjà enregistrée ne change pas |
| Résultat d'un calcul | Figé à l'enregistrement. Un brouillon le met à jour au tour d'enregistrement suivant ; une page validée le propose, à enregistrer avec son propre motif. La fiche signale un résultat périmé |
| Format de la page | La grandeur dérivée entre dans le format 2, déjà courant : pas de format 3 |
| Graphes | matplotlib en 2D et en 3D : même code, aucun appel à OpenGL, et les mêmes figures pour les rapports. Un seul axe y par graphe, des unités incompatibles sont refusées. Un graphe par onglet, 8 séries au plus. Le graphe montre la dernière version enregistrée du tableau |
| Import personnalisé | Peut renvoyer un tableau, des scalaires et des informations. Une valeur sans unité reste à compléter ; sans incertitude, elle reçoit 0 par défaut ; un nom déjà pris devient `nom_2`, rien n'est écrasé |
| Commentaire d'une pièce jointe | Modifiable dans l'onglet Fichiers ; la légende reste propre à la photo affichée dans une note |
| Fichier importé dans un tableau | Copié automatiquement en pièce jointe ; le commentaire du tableau dit où |
| DICOM avant l'étape 9 | Refusés par l'interface, en pièce jointe comme en lien, d'après l'extension ou la marque `DICM` |
| Vérification à l'affichage | Empreinte calculée jusqu'à 100 Mo ; au-delà, l'état affiché est « non vérifié » |
| Suppression d'une page | Brouillon : confirmation. Page validée ou corrigée : motif obligatoire et identifiant à retaper. Commit de nature `suppression`, dossier de la page dans `corbeille/<id>/`, `objets/` non touché, numéro jamais réutilisé |
| Facteur de Student à l'affichage | Refusé : U = k·u, k = 2 par défaut |
| Liste déroulante des pages dans Saisie | Refusée : l'espace Archive suffit |
| Incertitude « identique / propre à chaque ligne » | Refusée : la colonne d'incertitude actuelle convient |
| Stockage d'une série DICOM | Une série devient un zip compressé sans perte dans `objets/`, aux noms neutres (`00001.dcm`), décrit dans la page par `dicom` (traitement, modalité, UID, empreinte des pixels). Le nom d'origine n'est conservé nulle part |
| Balises retirées | Identité, personnes (tout élément de type « nom de personne »), institution, textes libres, balises privées, surcouches et courbes, à tous les niveaux. Restent les UID, les données techniques, la machine et **les dates d'examen**, utiles au CQ : choix confirmé par l'utilisateur le 2026-11-02. Le poids, l'âge et le sexe partent aussi : le SUV n'est donc pas recalculé |
| Noms de structures | Les noms de ROI (`ROIName`) restent, indispensables à la lecture d'un RTSTRUCT. Un nom de patient saisi dans un nom de ROI ne serait pas détecté |
| Fichier gardé tel quel | Conservé octet pour octet (`mode = fantome` dans la page). Le visualiseur affiche une liste fermée : nom et identifiant du patient, date, descriptions de l'étude et de la série, protocole, puis les balises techniques. Un fichier pseudonymisé n'a plus ces balises, il ne peut donc rien montrer |
| Référence DICOM | Trois choix à l'import : pseudonymiser, fantôme, ou UID seuls sans copie, avec le nœud saisi par l'utilisateur. Une référence ne s'affiche pas : l'accès au PACS est hors phase 1 |
| Affichage des images | QPainter et numpy plutôt que pyqtgraph : rien de plus à installer, et le visualiseur reste indépendant des pages et de l'archive pour resservir au CQ |
| Vue 3D | Calculée sur le processeur, sans OpenGL, sur un volume réduit à 96³ et dans un fil à part : environ 0,1 s par image. C'est un aperçu : les valeurs se lisent sur les coupes |
| Superposition | Toute série (dose, TEP, TEMP…) se superpose à l'image si elle partage son Frame of Reference UID : l'onglet DICOM propose « Automatique » (dose de même repère), « Aucune » ou une série choisie. Repères différents : refus par défaut, et une case « Superposer quand même, par les coordonnées DICOM (sans recalage) » ; l'image, la lecture et la capture le signalent (décision du 2026-11-22). Palette au choix, dose par défaut pour RTDOSE, chaud pour TEP et TEMP ; seuil bas et saturation en % du maximum. Les structures exigent toujours le même repère |
| Dose | Dose = valeur stockée × `DoseGridScaling`. Un fichier sans ce facteur est refusé plutôt qu'affiché en entiers bruts |
| Cache des empreintes | `objets/.cache_empreintes.json`, hors Git, par taille et date du fichier. Calculé en fil de fond à l'ouverture d'un onglet DICOM. Une modification qui conserverait taille et date ne serait pas vue à l'affichage |
| Incertitude calculée d'une colonne | Nature de colonne du tableau, avec une formule comme `sqrt(N)` sur les valeurs des colonnes numériques du même tableau, et non une ligne de l'onglet de calculs : une colonne sans incertitude ne peut pas s'enregistrer, donc pas encore être lue par un calcul. Résultat : incertitude-type exacte, type B, sans incertitude propre. Hors du CSV, recalculée à la lecture. Une ligne impossible ou négative bloque l'enregistrement |
| Titres dans les notes | Ligne commençant par `# `, `## ` ou `### `, avec une liste pour l'appliquer. Le texte garde le marqueur ; le titre apparaît dans l'aperçu, la fiche et le PDF. Pas d'autre mise en forme |
| Équations dans les notes | Formule entre `$`, dessinée par mathtext, le moteur de matplotlib : rien à installer, donc compatible avec la version portable. Partie de LaTeX seulement, sans matrices ni équations alignées. Le texte garde la formule. Une formule illisible reste visible et marquée. Un tag dans une équation n'est pas remplacé |
| Création d'un gabarit | Bouton « Créer un gabarit… » de l'espace Saisie : variables cochées, colonnes par colonnes pour un tableau, sans les résultats de calcul. La page source reste une page libre. Un nom déjà pris donne une nouvelle version |
| Page depuis un gabarit | Choix à la création. Les onglets sont créés, et les lignes et colonnes attendues sont préparées avec leur nom et leur unité à chaque ouverture du brouillon : tant qu'elles restent telles quelles, elles ne comptent pas comme une saisie et rien n'est enregistré. Un bandeau dit ce qu'il reste à remplir. La validation est refusée tant qu'il reste quelque chose, y compris un tableau sans ligne |
| Unité incohérente avec le gabarit | Champ marqué et saisie non enregistrée dès la frappe. Une unité différente mais compatible, comme mCi pour MBq, est acceptée |
| Courbe dérivée et primitive | Fonctions `derivee(t.y, t.x)` et `primitive(t.y, t.x)` de l'onglet de calculs, avec un bouton pour choisir les colonnes. Le résultat est une colonne calculée, tracée comme les autres. La primitive vaut 0 à la première ligne. x doit être strictement monotone |
| Séries DICOM et onglet de fichiers | Une série importée apparaît aussi dans l'onglet de fichiers, en lecture seule : elle se retire depuis son onglet DICOM, et disparaît alors des deux. Le fichier reste dans `objets/`, car l'historique y renvoie. Elle reste une copie, et non une référence par chemin : le fichier d'origine n'est pas pseudonymisé et son chemin peut contenir un nom |
| Onglets d'un gabarit | Gabarit au format 2, le format 1 reste lisible. Il peut garder le texte des notes, sans leurs photos, et un préréglage par onglet de graphes ou d'ajustement, sans résultat. Choix par cases à cocher à la création. Une nouvelle page met les notes, puis les données, puis les ajustements et les graphes. Les indicateurs et les calculs ne sont pas repris : un onglet qui trace une colonne calculée est donc grisé |
| Ajustement préparé | Exception au « fait à la demande, puis figé » : tant que la page issue d'un gabarit est un brouillon, l'ajustement se refait seul à chaque enregistrement de ses points. Une page validée reste figée. Retirer l'ajustement retire aussi son préréglage. Modèle usuel : départ estimé. Formule personnalisée : les coefficients de la page source servent de départ, et ses unités sont gardées |
| Modification hors du logiciel | À chaque ouverture dans l'application, un fichier suivi par Git qui a changé devient une nouvelle version, enregistrée telle quelle, un commit par page, de nature `modification externe` et d'auteur `hors logiciel`. Exception voulue par l'utilisateur au motif saisi par une personne, même sur une page validée : le motif est écrit par le logiciel. Sur une page validée, le statut reste « validée » puisque le fichier n'est pas réécrit : la fiche et le PDF le signalent, et l'ancienne valeur s'affiche barrée. Un script qui relit l'archive n'écrit rien. Pendant la session, l'écart reste signalé et se reprend avec un motif |
| Saisie pendant la vérification | L'espace Saisie est désactivé le temps de la vérification à l'ouverture : une saisie écrit ses fichiers avant son commit, et passerait pour une modification externe |
| Enregistrements simultanés | Toute écriture de l'archive (fichiers puis commit) se fait sous un même verrou, que prend aussi la version automatique de la vérification à l'ouverture. Sans lui, la vérification pouvait prendre un fichier écrit mais pas encore commité pour une modification hors du logiciel, et deux commits simultanés se refusaient (décision du 2026-12-11). Depuis le 2026-12-29, ce verrou vaut aussi entre logiciels et entre PC (`medphystools/verrou.py`) : il est posé par le système sur `objets/.verrou_ecriture`, qui le libère si un logiciel s'arrête brutalement. Après 10 s d'attente, l'écriture est refusée en nommant le logiciel et l'ordinateur qui écrivent |
| Page changée par un autre logiciel | Une page ouverte dans l'espace Saisie garde les pièces jointes ajoutées entre-temps, par exemple une analyse de MedPhysAnalysis. Tout autre changement fait refuser l'enregistrement : la saisie reste à l'écran, et rouvrir la page montre la version de l'archive (décision du 2026-12-29) |
| Pièces jointes et objets modifiés à la main | Pas de version automatique, car leur ancien contenu n'est pas conservé : ils restent signalés à l'affichage de leur page. La vérification de toute l'archive reste en phase 3 |
| Chemin d'une page ou d'un fichier | Clic droit « Copier le chemin d'accès » : une ligne de l'espace Archive donne le dossier de la page ; une ligne des onglets de fichiers et DICOM ou de la fiche, ou une photo, donne son fichier. Une série DICOM est le zip de `objets/`, ce que dit le menu : son nom est une empreinte et ne révèle rien. Une série restée sur le PACS n'a pas de chemin, l'action est grisée et le dit |
| Duplication d'une page | Clic droit « Dupliquer la page… » dans l'espace Archive. Deux choix : tout copier, ou copier sans les valeurs. La date de mesure est à renseigner. La copie est un brouillon, et son historique nomme la page d'origine. Les fichiers de `objets/` sont partagés, les pièces jointes copiées. Sans les valeurs : le texte des notes, les noms, unités, colonnes avec leur incertitude déclarée, formules et réglages restent ; les valeurs, photos, fichiers, mesures DICOM, indicateurs et onglets de type inconnu partent. Les nombres écrits dans une note ou une formule restent. Une formule personnalisée garde ses coefficients comme départ. Les lignes de scalaires et les calculs en attente sont gardés dans leur onglet (champ facultatif `prevus`, format 8 de la page ; décision du 2026-12-11) |
| Séries DICOM attendues | Copier sans les valeurs, ou créer une page d'après un gabarit qui a repris un onglet DICOM, garde chaque série comme emplacement nommé « Aucun DICOM associé », avec sa modalité et son commentaire (champ facultatif `attendus` de l'onglet DICOM, format 9 de la page ; onglet préparé `dicom`, format 3 du gabarit). Ni fichier, ni réglage d'affichage, ni ROI, profil ou annotation. L'onglet porte le point d'alerte, et la validation signale l'emplacement vide. Une série importée prend l'emplacement choisi dans la table, sinon le premier de même modalité, avec son nom et son commentaire (décision du 2026-12-15) |
| Heure actuelle d'une décroissance | Elle s'écrit dans la formule, avec son fuseau, au moment de l'ajout, et n'est jamais relue : une valeur qui changerait à chaque ouverture serait incompatible avec une page validée. Pour une heure plus récente, on ajoute un autre calcul |
| Fonction de décroissance | `decroissance(valeur, periode, date_cible[, date_de_reference])`, boîte de dialogue dans l'onglet de calculs et clic droit sur une colonne de tableau. Période ou constante reconnue à son unité ; un Bq, qui pour pint est un 1/s, est refusé. On peut remonter dans le passé. Le nom `lambda` est réservé par la syntaxe : l'erreur propose `lambda_` ou `λ` |
| Colonne de dates | Nature « Date et heure », en dernier dans la liste, format 4 de la page. Fichier en ISO 8601 avec fuseau ; écran en `04/11/2026 14:30:05`, avec le fuseau seulement s'il diffère de celui de l'ordinateur. Une date sans heure est refusée. Non tracée dans les graphes pour l'instant |
| Suppression d'une colonne | Le bouton « Retirer » est remplacé par le clic droit, sur une cellule ou la description. Confirmation seulement si la colonne contient des valeurs |
| Affichage d'un tableau | Toutes les colonnes, données brutes, ou données calculées. Une incertitude calculée compte comme calculée. N'agit que sur l'écran, n'est pas enregistré, et revient à « toutes » quand on ajoute une colonne |
| Démarrage | Fenêtre maximisée et non plein écran : la barre de titre reste. Informations de la page repliées par défaut. Logo (png, ico, icns) dans `src/medphystools/interface/ressources/`, refait par `outils/generer_logo.py` |
| Lanceurs | `lanceurs/windows/medphysnotebook.vbs` lance `python.exe` dans une fenêtre cachée et écrit ses messages dans `%TEMP%\medphysnotebook_journal.txt`, montré si le programme s'arrête sur une erreur. `creer_raccourci_bureau.vbs` donne le raccourci avec le logo. `lancer.bat` sert de secours si le service bloque les .vbs. Essayés sous Wine, à vérifier sous Windows à l'étape W. Mac : `lanceurs/mac/installer_application.command` crée `~/Applications/MedPhysNotebook.app` (icône `logo.icns`, journal dans `~/Library/Logs`), essayé seulement sous Linux, jamais sur un vrai Mac (2026-11-27). Les scripts `.sh` et `.command` gardent des fins LF |
| Menus de clic droit | Un menu est enfant de la fenêtre, pas du widget cliqué : un enregistrement automatique reconstruit les vignettes, et emporterait un menu ouvert |
| Mémoire du visualiseur | Un seul volume en mémoire dans tout le logiciel : seule la série affichée est lue, fichier par fichier. Changer de série libère l'ancienne avant la lecture et arrête une lecture en cours. Un onglet caché rend sa mémoire après 30 s, et sa série se relit au retour. Au-delà de 2 Go, le volume passe dans un fichier temporaire chargé à la demande ; limite d'affichage à 16 Go |
| Noms | Le projet s'appelle MedPhysTools (paquet Python `medphystools`), et l'application MedPhysNotebook (commande `medphysnotebook`). Les préférences de l'ancien nom sont recopiées une fois dans le nouveau dossier, et l'ancien reste en place. Les archives existantes ne changent pas |
| Incertitude par défaut | Dans les onglets de scalaires et de tableau, une valeur sans incertitude déclarée reçoit à l'enregistrement une composante de type B, de valeur 0 et de source `incertitude nulle par défaut`. Le bouton affiche « U = 0 (défaut)… », et le cahier cite cette source. Une colonne d'incertitude l'évite. Le cœur et l'API continuent d'exiger une composante : le 0 est écrit dans la page, jamais supposé à la lecture |
| Colonnes de longueurs différentes | Une cellule peut être vide, format 5 de la page. Elle s'écrit vide dans le CSV et se relit `nan` ou `None`, jamais remplacée par une valeur. Un calcul sur une cellule vide reste sans résultat, un ajustement écarte la ligne, un graphe y laisse un trou. Une cellule d'incertitude vide ne déclare rien. Une colonne attendue par un gabarit et entièrement vide reste à remplir. Les colonnes calculées exigent toujours des tableaux de même nombre de lignes entre eux |
| Tableaux longs ou larges dans le PDF | Un tableau long continue sur la feuille suivante, avec son en-tête répété. Un tableau trop large se coupe en parties numérotées, qui rappellent chacune le numéro de ligne. Un nombre n'est jamais coupé en deux |
| Identifiants PACS | Study et Series Instance UID, déjà dans la page : donc disponibles aussi pour les séries déjà importées. Colonne dans les onglets DICOM et Fichiers et dans la fiche, avec le clic droit « Copier les identifiants PACS ». Le PDF les liste dans « Pièces jointes », avec le chemin du zip dans `objets/`. Le chemin d'origine et le numéro d'examen restent absents, car ils peuvent identifier le patient |
| Identifiant d'un fichier | Un seul espace de noms par page : le nom d'un fichier brut ou d'une série DICOM sert d'identifiant ; une pièce jointe ou une photo en reçoit un, facultatif, dans la colonne « Identifiant » de l'onglet Fichiers (format 6 de la page). `p.fichiers["id"]` les lit tous ; `arc.fichier("id", tags=…)` et `arc.chercher_fichiers("id")` cherchent dans toute l'archive (décision du 2026-11-22) |
| Page relue avant écriture | L'archive refuse d'écrire une page qui ne se relirait pas : un élément construit par `model_copy` échappait aux règles du modèle (défaut trouvé le 2026-11-22 avec l'identifiant des pièces jointes) |
| Visualiseur partagé | Un seul visualiseur, `VisualiseurVolume`, pour l'onglet DICOM et pour `medphystools.visualiser(...)` (fenêtre Qt depuis un script ou Jupyter). Les calculs sont dans `medphystools.outils_image`, sans Qt. Dans Jupyter, `%gui qt` est branché automatiquement ; sinon l'appel attend la fermeture de la fenêtre, comme `plt.show()` |
| Outils du visualiseur | Profil, ROI rectangle, ellipse, polygone, main levée (sur une coupe), sphère (3D), seuil (sur la coupe ou le volume, absolu ou en % du maximum, région d'un seul tenant autour du clic), flèche et texte. Tout est gardé en mm dans le repère patient, et reste quand la même série, ou une série de même repère, est relue. Un pixel compte dans une ROI si son centre y est, sans correction de volume partiel : c'est un outil de lecture rapide |
| Mesures dans la page | Bouton « Tableau dans la page ». Profils : un tableau (`distance`, puis une colonne par profil, au même pas exact) et un onglet de graphes. ROI : un tableau, une ligne par ROI, avec la superposition si elle est affichée, et la définition de la ROI en JSON. Les unités inconnues du registre (coups, SUV, sans unité) sont écrites `1` ou `g/mL`, et le commentaire du tableau le dit. Hors d'une page : export CSV |
| Captures du visualiseur | Bouton « Capture SVG » dans la barre d'outils du visualiseur. Un seul SVG réunit les 4 vues dans la disposition de l'écran (axiale, sagittale, coronale, 3D), chacune dans son groupe `vue1`… `vue4`. Pour chaque vue : l'image (avec la superposition) en fond, puis structures, ROI, profils et annotations en calques modifiables dans Inkscape (décision du 2026-12-15). Dans une page, le SVG est joint et s'affiche dans le premier onglet de notes. Les flèches sont des triangles pleins, sans `marker`, que Qt ne dessine pas |
| Export vers LaTeX | `RapportLatex` : clés de lettres, chiffres, `_`, `.` et `-`, une par valeur, tableau ou figure. Formats reconnus seuls : mesure du cahier (avec sa page), `gummy` de MetroloPy, GTC, deux nombres (U à `k`, 2 par défaut), texte ; DataFrame avec `X` et `u_X` (k donné), tableau du cahier (incertitude composée de la page, qui passe avant une colonne `u_X` du cahier, souvent une simple composante). Le fichier garde u ; LaTeX calcule U = k·u et l'arrondit à 2 chiffres significatifs, avec `l3fp`, puis l'écrit avec siunitx, la virgule par défaut. Les commandes sont recopiées dans chaque `valeurs.tex` : un seul fichier à lire, plusieurs scripts possibles (décision du 2026-11-22) |
| Conformité dans un rapport | Les critères sont écrits à la main dans un fichier à part. `\mptconforme[k]{valeur}{op}{limite}` écrit la valeur, en rouge gras si elle n'est pas conforme ; `\mptstatut` écrit « conforme » ou « non conforme ». Avec une incertitude, c'est le bord défavorable (x + k·u pour < et <=, x − k·u pour > et >=) qui doit respecter la limite ; k = 0 décide sur la valeur seule |
| Racine des figures | Les chemins sont donnés à Python relativement au dossier du script ; `\mptracine` mène du dossier où l'on compile à ce dossier, et se redéfinit avant `\input{valeurs}`. pdf, png, jpg, pdf_tex (Inkscape) et svg (paquet svg, `-shell-escape` et Inkscape : déconseillé sur un PC d'hôpital) |
| Garde-fou et traçabilité d'un rapport | Instantané `valeurs.json` : clés nouvelles, modifiées et retirées ; avec `rapport=`, clés utilisées mais définies nulle part. Pages en brouillon et figures absentes signalées. Une clé inconnue s'imprime `??cle??` en rouge, sans arrêter la compilation. En-tête de commentaires et `\mptsources` : pages (cahier, dossier, dates de création et de dernière modification, version) et script (chemin, date d'exécution, utilisateur, machine, empreinte, version de MedPhysTools) |
| Sommaire du PDF du cahier | Numéro de la feuille de chaque page, date de mesure, date de création (saisie), titre cliquable avec l'identifiant dessous, statut ; un signet par page. Le cahier est écrit une fois avec un sommaire provisoire ; le sommaire seul, aux colonnes de largeur fixe, est réécrit avec les numéros, puis remis en tête par pypdf, devenu une dépendance du logiciel. Les pages restent dans l'ordre des dates de mesure (décision du 2026-11-22) |
| Mesures du visualiseur dans la page | ROI, profils et annotations sont gardés dans l'onglet DICOM (`OngletDicom.mesures`, format 7 de la page), par repère comme dans le visualiseur, ou sous le nom d'une série sans repère. Ils se retrouvent à la réouverture de la page, et dans la grande fenêtre ouverte depuis l'onglet, qui partage les mesures de l'onglet et peut aussi créer les tableaux de la page. Depuis la fiche d'une page, la grande fenêtre montre les mesures gardées sans rien enregistrer. Une série retirée emporte les mesures de son repère si aucune autre série ne le partage (décision du 2026-11-23) |
| ROI en RTSTRUCT | Bouton « Exporter en RTSTRUCT… » du panneau des ROI, et `Visualisation.exporter_rtstruct` depuis Python. Chaque ROI est calculée en voxels sur l'image, puis contournée coupe par coupe de l'image, à mi-chemin entre voxels dedans et dehors : relu en comptant les centres de voxels, le RTSTRUCT redonne exactement les voxels des statistiques. Patient, étude et image de chaque contour sont repris des en-têtes de la série. Écrit dans un fichier choisi, pas dans la page (décision du 2026-11-23) |
| Reprendre une annotation | Avec les outils « Naviguer », « Flèche » ou « Texte », une flèche se prend par sa pointe, sa queue ou son trait, un texte par son ancre ou son texte, et se déplace sur sa coupe ; Échap annule. Clic droit sur une ligne de ROI, de profil ou d'annotation : « Aller sur la coupe » ou « Retirer » (décision du 2026-11-23) |
