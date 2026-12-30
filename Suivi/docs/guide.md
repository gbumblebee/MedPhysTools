# Guide de MedPhysSuivi

MedPhysSuivi relit les analyses que MedPhysAnalysis a enregistrées dans vos cahiers, et montre
comment chaque machine évolue. Il ne recalcule pas vos mesures et ne modifie jamais un contrôle.

1. [Essayer avec la démonstration](#1-essayer-avec-la-démonstration)
2. [Préparer ses vraies données](#2-préparer-ses-vraies-données)
3. [Créer le registre des machines](#3-créer-le-registre-des-machines)
4. [Régler les cartes de contrôle](#4-régler-les-cartes-de-contrôle)
5. [Faire un bilan](#5-faire-un-bilan)
6. [En cas de problème](#6-en-cas-de-problème)

## 1. Essayer avec la démonstration

Depuis le dossier `Suivi` :

```bash
uv sync
uv run python exemples/creer_demo.py
uv run medphyssuivi ~/Demo_MedPhysSuivi/machines.toml
```

Tout est fictif. Pour repartir de zéro, supprimer le dossier `Demo_MedPhysSuivi` et relancer.

1. La liste montre trois machines. Le scanner a un cahier vide ; celui de l'accélérateur manque,
   comme si son partage réseau était débranché : la raison est dans la colonne « À signaler ».
2. Double-cliquer sur **Activimètre 1**. Rien n'est encore affiché : c'est à vous de choisir.
3. *Grandeurs à afficher…* : cocher « Écart de linéarité maximal », écrire votre nom, enregistrer.
4. La carte apparaît : dix mesures historiques (ronds creux), puis trois contrôles (ronds pleins).
   Survoler un point donne le détail de la mesure.
5. Cliquer sur un contrôle, puis *Ouvrir le cahier de labo* : MedPhysNotebook s'ouvre à sa page.
   Les contrôles de la démonstration n'ont pas de rapport PDF : cette action est donc grisée.
6. *Réglages…* : tolérance 5, autour de 0. Deux lignes violettes apparaissent.
7. *Préparer un bilan…* : écrire un commentaire, puis *Aperçu du PDF*.

## 2. Préparer ses vraies données

- **Un cahier par machine.** Un cahier est une archive MedPhysNotebook. S'il mélange plusieurs
  machines, leurs mesures se mélangent aussi dans les séries.
- **Des analyses enregistrées.** Une grandeur se suit dès qu'un script MedPhysAnalysis l'a rendue
  comme résultat et que l'analyse est enregistrée dans la page. Il y a un point par page : la
  dernière analyse du script. Sa date est celle de la mesure, pas celle de l'analyse.
- **Les anciennes mesures.** Dans MedPhysNotebook, *Fichier > Importer des données historiques…*,
  avec un CSV de colonnes `date;grandeur;valeur;u;unite;commentaire`. La grandeur s'écrit
  `script.grandeur`, comme `activimetre_linearite.ecart_max`, pour rejoindre la série du script.
  Un exemple est dans `Analysis/exemples/historique_activimetre.csv`.

## 3. Créer le registre des machines

Le registre est un petit fichier qui dit où est le cahier de chaque machine. Sur un partage
réseau, il sert à tout le service.

1. *Fichier > Nouveau registre…* : choisir son emplacement, puis le nom du site.
2. *Machine > Ajouter une machine…* : nom, service, puis *Parcourir…* jusqu'au dossier du cahier.
   Si le cahier déclare sa machine, l'identifiant se remplit seul. Il sert à signaler un chemin qui
   mène au mauvais cahier.

Le logiciel rouvre ensuite le dernier registre. Retirer une machine ne touche pas à son cahier.

## 4. Régler les cartes de contrôle

| Forme | État de la mesure |
|---|---|
| rond vert | conforme |
| triangle orange | alerte : écart au centre de plus de 2σ |
| losange rouge | action : plus de 3σ |
| carré violet | hors tolérance |
| rond gris | non jugé : ni σ, ni tolérance |
| croix | exclu |

L'état d'une machine est le plus grave de ses grandeurs affichées, sur leur dernière mesure.

- **Référence.** Le centre et σ viennent par défaut des 10 premières mesures. Pour partir d'une
  autre, après une réparation par exemple : cliquer sur le point, *Commencer la référence ici…*.
  Tant que la référence est incomplète, les limites sont dites provisoires ; il faut au moins
  3 mesures.
- **Tolérance.** *Réglages…*, puis choisir comment l'écrire, avec sa source (norme, procédure) :
  - *Écart absolu* : ± 2 MBq autour d'une valeur cible, ou du centre si elle est vide ;
  - *Écart relatif* : ± 5 % de la valeur cible, ou du centre ;
  - *Bornes* : entre un minimum et un maximum. Un seul des deux suffit, comme « au plus 5 ».

  Pour une grandeur déjà en %, l'écart absolu est en points : 100 ± 5 va de 95 à 105. Les 2σ et 3σ
  restent jugés à part. Mettre à jour MedPhysSuivi sur tous les PC avant d'utiliser l'écart relatif
  ou les bornes : une version antérieure signale ces décisions comme illisibles et garde la
  précédente.
- **Exclusion.** Cliquer sur le point, *Exclure ce point…* et dire pourquoi. Il reste tracé, et se
  réintègre de la même façon.

Chaque décision est enregistrée dans le cahier avec son auteur, sa date et son motif, en pièce
jointe. *Décisions…* les montre toutes. Supprimer la page qui les porte, celle de la première mesure
de référence, les ferait disparaître.

## 5. Faire un bilan

Il faut une distribution LaTeX. Celle choisie dans MedPhysAnalysis est reprise ; sinon, *Fichier >
Distribution LaTeX…*.

1. *Préparer un bilan…* depuis le tableau de bord ; ou *Machine > Bilan de suivi…* depuis la liste,
   pour une ou plusieurs machines.
2. Choisir la période. Elle décide des mesures tracées, comptées et jugées. Le centre et σ viennent
   toujours des mesures de référence, même hors de la période.
3. Commenter chaque carte. Décocher « Dans le bilan » celles à laisser de côté : le PDF les nomme
   comme non retenues. Quitter l'écran ne perd rien : un brouillon est gardé.
4. *Aperçu du PDF*, autant de fois que voulu : rien n'est écrit dans le cahier.
5. *Enregistrer dans le cahier…* crée la page « Bilan de suivi du … », en brouillon. La relire et
   la valider dans MedPhysNotebook.

**Logo et en-tête.** Copier `exemples/mise_en_page_bilan.tex` dans votre dossier, l'adapter, placer
le logo à côté, puis *Fichier > Mise en page des bilans…*.

### Le premier bilan réel : à vérifier

Choisir une machine d'au moins dix contrôles, données historiques comprises. Avant de se fier au
logiciel, comparer avec votre suivi actuel :

- [ ] le nombre de points, leurs dates et leurs valeurs ;
- [ ] le centre et σ, recalculés à part sur les mêmes mesures de référence (σ avec n − 1) ;
- [ ] la tolérance (valeur cible ou bornes) et sa source ;
- [ ] les points hors limites : aucun oublié, aucun en trop ;
- [ ] les points exclus et leur motif ;
- [ ] dans le PDF : commentaires complets, unités et signature.

`points.csv`, joint à la page, contient toutes les valeurs : il s'ouvre dans un tableur pour refaire
le calcul.

## 6. En cas de problème

| Ce qui s'affiche | Que faire |
|---|---|
| Cahier introuvable | Vérifier que le partage réseau est connecté, puis F5. Sinon *Machine > Modifier…*. |
| Le cahier ne déclare pas la machine | Le chemin mène sans doute à un autre cahier : *Machine > Modifier…*. |
| Une grandeur n'apparaît pas | L'analyse est-elle enregistrée dans la page ? Est-elle cochée dans *Grandeurs à afficher…* ? |
| Le centre ou σ ont changé | Une mesure de référence a été refaite, ajoutée ou retirée. Vérifier laquelle, puis accepter dans *Réglages…*. |
| Réglages changés par quelqu'un d'autre | Rien n'a été enregistré : la carte est relue, refaire le choix. |
| Un autre logiciel écrit dans le cahier | Attendre quelques secondes et recommencer. |
| Le PDF n'a pas pu être fait | Lire l'erreur. Essayer *Fichier > Bilans sans mise en page commune*. |

Pour essayer la vitesse et le verrou de votre partage réseau : voir le [README](../README.md).
