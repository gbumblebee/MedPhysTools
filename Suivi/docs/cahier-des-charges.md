# MedPhysSuivi — Suivi des machines dans le temps

**État : validé le 2026-12-29.** Les décisions sont en section 11.

Ce document décrit le troisième logiciel de MedPhysTools. MedPhysNotebook (`Notebook/`) saisit et archive les mesures. MedPhysAnalysis (`Analysis/`) les post-traite et enregistre ses analyses dans le cahier. MedPhysSuivi relit ces analyses, sans rien recalculer, et montre comment chaque machine évolue.

Références : [cahier des charges de MedPhysNotebook](../../Notebook/docs/cahier-des-charges.md) et [de MedPhysAnalysis](../../Analysis/docs/cahier-des-charges.md). Étapes : [phase-3.md](phase-3.md).

## 1. Objectifs et périmètre

En un clic, passer de la liste des machines d'un site à l'évolution de l'une d'elles ; en un clic de plus, d'un point de la courbe au contrôle qui l'a donné.

**Inclus**

- Liste des machines, avec leur état.
- Tableau de bord d'une machine : une carte de contrôle par grandeur suivie (2σ, 3σ, tolérance).
- Choix de la référence, de la tolérance et des points exclus, tracé dans le cahier de la machine.
- Retour au rapport du contrôle ou à sa page du cahier.
- Bilan de suivi commenté, en PDF, enregistré dans le cahier.

**Exclu pour l'instant**

- Nouveau calcul à partir des données brutes : c'est le rôle de MedPhysAnalysis.
- Planning et rappels d'échéance des contrôles.
- Journal des événements d'une machine (maintenance, changement de tube).
- Tests de tendance (règles de Westgard, dérive lente) : seuls 2σ et 3σ sont jugés.
- Décision automatique : le logiciel signale, le physicien conclut.

## 2. Principes

1. **Le cahier reste la seule source.** Suivi n'a pas de base de données propre. Le registre des machines ne contient que des chemins ; les caches locaux s'effacent sans rien perdre.
2. **Aucune donnée existante n'est modifiée.** Suivi ajoute des pièces jointes et, seule exception, crée une page « Bilan de suivi ».
3. **Les mêmes fonctions que les scripts.** Les séries viennent de `ResultatsPrecedents` et les limites de `carte_de_controle()` : un script de constance et Suivi donnent les mêmes chiffres, avec les mêmes réglages.
4. **Tout choix qui change un jugement est tracé** : référence, tolérance et exclusions portent un auteur, une date et un motif.

## 3. Architecture

```
MedPhysTools/
  Suivi/                            # projet uv, dépend de medphysanalysis
    src/medphyssuivi/               # cœur sans Qt
      registre.py                   # machines du site
      series.py                     # grandeurs suivies d'une machine, cache local
      reglages.py                   # référence, tolérance, exclusions
      bilan.py                      # contenu du bilan et brouillon
      bilan_latex.py                # graphes, sources LaTeX et PDF
      bilan_enregistrement.py       # page de bilan dans les cahiers
      interface/                    # seul sous-paquet autorisé à importer Qt
    tests/   docs/   exemples/   lanceurs/
```

`medphyssuivi` dépend de `medphysanalysis`, qui dépend de `medphystools`. Jamais l'inverse.

## 4. Registre des machines

Un fichier TOML, choisi une fois dans les préférences, en général sur un partage réseau. Il se modifie depuis l'interface ou à la main.

```toml
version = 1
site = "CHU de démonstration"

[[machine]]
nom = "Activimètre 1"
service = "Médecine nucléaire"
identifiant = "chu.mednuc.activimetre.capintec-crc55.123"   # facultatif
cahier = "archives/activimetre_1"       # relatif au registre, ou absolu
```

- **Un cahier par machine.** Les séries d'une machine sont celles de tout son cahier.
- **`identifiant`** suit le format du Notebook. S'il est donné et que le cahier ne le déclare pas, la machine est signalée : le chemin désigne sans doute un autre cahier.
- **Un chemin relatif** part du dossier du registre : le partage peut changer de lettre d'un PC à l'autre.
- **Un cahier absent ou illisible** laisse la machine dans la liste, grisée, avec la raison. Les autres s'affichent.
- **Une entrée invalide** (champ manquant ou inconnu, nom ou cahier déjà pris par une autre machine) est expliquée, sans empêcher les autres.
- **Une modification depuis l'interface** ne réécrit que la machine concernée : les commentaires et les entrées à corriger restent (bibliothèque `tomlkit`). Le registre a son propre verrou, dans un fichier voisin. Une machine changée entre-temps par un autre PC n'est pas écrasée.

## 5. Grandeurs suivies

Une série est désignée par `script.grandeur`, par exemple `activimetre_linearite.ecart_max`.

- **Découverte.** Toute grandeur numérique d'une analyse enregistrée dans le cahier est proposée, sans configuration, ainsi que les données historiques. On choisit celles à afficher ; ce choix fait partie des réglages (section 6). Une grandeur nouvelle est signalée, non affichée.
- **Points.** Un par page : la dernière analyse enregistrée du script. Sa date est la **date de mesure** de la page, jamais la date d'analyse. Les données historiques s'y ajoutent.
- **Brouillons.** Un point tiré d'une page en brouillon est tracé comme les autres ; l'info-bulle et le bilan le disent.
- **Données historiques sans nom de script** (`ecart_max`) : elles rejoignent tous les scripts qui ont ce résultat. Si aucun ne l'a, elles forment une série à leur seul nom.
- **Ce qui ne se lit pas** (page, analyse, données historiques) est listé, sans cacher le reste. Un résultat modifié hors du logiciel est gardé et signalé.
- **Version du script.** L'info-bulle la donne. Un trait vertical marque un changement de version : un saut peut venir du calcul et non de la machine.
- **Unité.** Celle de l'analyse la plus récente ; les autres sont converties. Une unité incompatible retire la série, avec l'explication.

## 6. Référence, tolérance, exclusions

Par défaut, sans réglage : référence à la première mesure, 10 mesures, pas de tolérance. La carte est alors marquée « réglages par défaut ».

- **Référence.** Clic droit sur un point, *Commencer la référence ici*. Le nombre de mesures se choisit (3 au minimum). La mesure de départ compte dans ce nombre.
- **Tolérance.** Une de ces trois formes, avec un texte libre pour sa source (norme, décision, procédure) :
  - écart **absolu** autour d'une valeur cible, dans l'unité de la grandeur ;
  - écart **relatif**, en % de la valeur cible ;
  - **bornes** : un minimum, un maximum ou les deux.

  Sans valeur cible, l'écart est pris autour du centre de la référence : il se déplace donc avec elle. Les bornes ne dépendent d'aucune mesure. Une valeur égale à une limite est conforme. Un pourcentage de zéro est refusé.
- **Exclusion.** Clic sur un point, *Exclure ce point…*, motif obligatoire. Le point reste tracé, marqué « exclu ». Il se réintègre de la même façon, avec un motif.

**Traçabilité.** Chaque changement ajoute un dossier de pièces jointes à la **page de la première mesure de référence** (la page de données historiques si cette mesure en vient) :

```
pieces_jointes/suivis/2026-12-29T10-02-15_activimetre_linearite.ecart_max/
  suivi.json      # réglages complets, auteur, date, motif, versions des logiciels
```

- `suivi.json` contient **l'état complet** : grandeur, affichée ou non, début de la référence, nombre de mesures, tolérance (absolue, relative ou bornes), cible, source, points exclus avec motif, centre et σ obtenus. Les valeurs y sont dans l'unité du moment ; elles sont converties si le script en change.
- Le dernier `suivi.json` enregistré pour une grandeur, dans tout le cahier, fait foi. L'ordre vient d'un numéro, et non de l'heure : les horloges de deux PC peuvent être décalées. Les anciens restent : c'est l'historique des décisions.
- **Deux PC à la fois.** Si une décision a été prise ailleurs depuis l'affichage, l'enregistrement est refusé et nomme son auteur.
- Un point est désigné par sa page, sa date et sa valeur, jamais par son rang : l'ajout d'une mesure ne décale rien. Un point exclu introuvable ou dont la valeur a changé est signalé, et n'est plus exclu.
- Si la première mesure de référence est introuvable, la référence commence à la mesure suivante, et la carte le signale.
- Une fois la référence complète, si le centre ou σ recalculés diffèrent de ceux enregistrés, une analyse de la période de référence a été refaite ou ajoutée : la carte le signale.
- **Accepter ou oublier.** Dans les réglages, on accepte un centre et un σ recalculés, et on oublie une exclusion dont le point ne se retrouve plus : l'avertissement disparaît, la décision reste. Toute autre décision prise pendant qu'un centre a changé le note aussi.
- Le motif décrit automatiquement ce qui change, et se complète, comme dans MedPhysAnalysis. Il est à écrire soi-même pour exclure un point ou le réintégrer.

## 7. Interface

### 7.1 Accueil : les machines

Une ligne par machine, groupées par service : nom, état, date du dernier contrôle, nombre de grandeurs hors limites. Les cahiers se lisent en arrière-plan ; la liste s'affiche tout de suite et se complète.

L'état d'une machine est le plus grave de ses grandeurs affichées, sur leur **dernière mesure non exclue** :

| État | Cas | Couleur |
|---|---|---|
| Hors tolérance | la dernière mesure dépasse la tolérance | violet |
| Action | elle dépasse 3σ | rouge |
| Alerte | elle dépasse 2σ | orange |
| Conforme | aucun des cas précédents | vert |
| Non jugé | ni σ, ni tolérance vérifiable, ou aucune grandeur affichée | gris |

L'ordre du tableau est celui de la gravité. La couleur est toujours doublée d'un texte. Une grandeur affichée qui ne peut plus être jugée est comptée dans la colonne « À signaler », même si les autres sont conformes. Un cahier injoignable est grisé, avec la raison ; il n'a pas d'état.

Le détail de la machine choisie donne ses grandeurs affichées, les avertissements et les grandeurs dont l'affichage reste à choisir.

### 7.2 Tableau de bord d'une machine

- Une carte de contrôle par grandeur affichée, avec la même période en abscisse, en **dates**. Filtres : période, script, grandeurs hors limites.
- L'état d'un point se lit à sa forme et à sa couleur : rond conforme, triangle alerte, losange action, carré hors tolérance, croix exclu. Un point historique est creux. La période de référence a un fond gris.
- La période choisie ne change que le dessin : centre, σ et états restent calculés sur toute la série.
- *Grandeurs à afficher…* liste celles du cahier. Celles laissées non cochées ne sont plus signalées comme nouvelles.
- Chaque carte rappelle la dernière décision, avec son auteur et sa date ; *Décisions…* les montre toutes.
- Au survol d'un point : date, valeur ± U, écart en σ, statut, page, version du script, commentaire ou motif d'exclusion.
- Au clic sur un point :

| Action | Effet | Grisée si |
|---|---|---|
| Ouvrir le rapport de CQ | le PDF du dossier `rapport/` de l'analyse, sinon les PDF joints à la page (au choix s'il y en a plusieurs) | aucun PDF, avec la raison |
| Ouvrir le cahier de labo | lance MedPhysNotebook sur ce cahier, à la page du contrôle | — |
| Commencer la référence ici | section 6 | point exclu |
| Exclure ce point… | section 6 | — |

Un point historique n'a pas de rapport ; *Ouvrir le cahier de labo* mène à la page de données historiques.

### 7.3 Lancement du Notebook

La commande devient `medphysnotebook <archive> --page <id>`. Une page inconnue ouvre l'archive et l'explique.

MedPhysSuivi lance le Notebook installé avec lui, dans un programme à part : il reste ouvert si MedPhysSuivi se ferme. S'il s'arrête sur une erreur dans les premières secondes, le message s'affiche.

## 8. Bilan de suivi

1. Depuis le tableau de bord, *Préparer un bilan…* ; ou, depuis la liste, *Machine > Bilan de suivi…* pour une ou plusieurs machines. On choisit la période, et les grandeurs parmi celles affichées. Une grandeur affichée mais non retenue est nommée dans le bilan.
2. Chaque graphe est montré avec un champ de commentaire. Un brouillon est gardé à mesure dans `analyses_en_cours/` du cahier, un par utilisateur. Un commentaire est signé par la dernière personne qui en a changé le texte.
3. Le PDF est composé sans trame à écrire : tableau récapitulatif (grandeur, dernière valeur, référence, σ, tolérance, statut, brouillon ou non), puis, pour chaque grandeur, titre, graphe vectoriel et commentaire daté et signé. Les réglages et points exclus, avec leurs motifs, sont imprimés. Une trame de mise en page commune (logo, en-tête) est facultative : un fichier `.tex` lu à la fin du préambule et copié avec ses images (`exemples/mise_en_page_bilan.tex`). LaTeX est celui choisi ici, sinon dans MedPhysAnalysis, sinon celui du système.
4. L'enregistrement crée une page « Bilan de suivi du JJ/MM/AAAA » dans le cahier de la machine, en brouillon, de tag `bilan-suivi`. Elle contient les commentaires et, en pièces jointes, le PDF, ses sources LaTeX, les graphes, un CSV des points et les réglages utilisés, dans `pieces_jointes/bilan/`.

**Période.** Elle choisit les mesures tracées, comptées et jugées : l'état est celui de la dernière mesure non exclue de la période. Centre et σ viennent toujours de la période de référence, où qu'elle soit. Le CSV contient toute la série, avec une colonne qui dit si le point est dans la période.

**Texte.** Il s'imprime comme il est écrit. Un caractère que la police n'a pas est signalé ; le texte complet est aussi dans la page du cahier.

Un graphe sans commentaire est signalé avant l'enregistrement, sans l'empêcher.

**Plusieurs machines.** Le PDF peut couvrir plusieurs machines, une section chacune. Le PDF complet est alors exporté dans un dossier choisi, et chaque cahier reçoit une page avec sa seule section : un cahier ne contient jamais les données d'une autre machine.

**En cas d'échec.** Tous les PDF sont composés avant la première écriture : si l'un échoue, aucun cahier n'est touché. Si un cahier refuse ensuite sa page, les autres la reçoivent, et le bilan reste ouvert sur les seules machines en échec.

## 9. Écriture partagée et rapidité

- **Verrou entre logiciels** (étape 0, dans le cœur du Notebook). Toute écriture d'une archive, par n'importe lequel des trois logiciels et depuis n'importe quel PC, prend le même verrou. Il est posé par le système d'exploitation sur `objets/.verrou_ecriture`, que Git ne suit pas : si un logiciel s'arrête brutalement, le système le libère, et il n'y a jamais de verrou abandonné à effacer. Un logiciel qui attend plus de 10 s renonce sans rien écrire, et dit qui écrit : logiciel, ordinateur, utilisateur, heure. Un partage réseau qui ne gère pas les verrous refuse l'écriture.
- **Page modifiée ailleurs.** Une page ouverte dans le Notebook garde les pièces jointes qu'un autre logiciel y ajoute. Si autre chose a changé, l'enregistrement est refusé et expliqué, sans rien effacer.
- **Lecture légère.** Lire une analyse charge aujourd'hui toutes ses images. Suivi n'a besoin que de `resultats.json` et `analyse.json` : une fonction de lecture limitée aux grandeurs s'ajoute à `medphysanalysis`.
- **Cache local**, sur le PC et non sur le réseau, effaçable : un fichier par cahier, avec les valeurs utiles de chaque page. Une page est reprise si `page.json` a la même empreinte, et ses fichiers d'analyse la même taille et la même date. Une page qui pose problème est relue à chaque fois.
- **Deux lectures.** Un tableau de bord vérifie chaque page. La liste des machines fait confiance au dernier commit du cahier : s'il n'a pas bougé, aucune page n'est ouverte. Un fichier modifié à la main n'y apparaît donc qu'une fois la machine ouverte.
- **Essai d'un partage.** `medphyssuivi-essai vitesse <dossier>` et `medphyssuivi-essai verrou <dossier>`, avec des données fictives.
- **Objectif**, à mesurer sur un vrai partage réseau : la liste de 20 machines s'affiche tout de suite et se complète en moins de 10 s une fois le cache rempli ; un tableau de bord s'ouvre en moins de 2 s.

## 10. Qualité

Mêmes règles que les deux autres logiciels : noms métier et docstrings en français, annotations de type, cœur sans Qt, tests écrits avec le code, interface testée sans écran, `uv run pytest` et `uv run ruff check .`. Une démonstration de plusieurs machines fictives se crée d'une commande.

## 11. Décisions

| Point | Proposition | Statut |
|---|---|---|
| Logiciel séparé, registre partagé, un cahier par machine | sections 3 et 4 | décidé (2026-12-28) |
| 2σ orange, 3σ rouge, tolérance distincte | section 6 | décidé (2026-12-28) |
| Bilan commenté, page créée dans le cahier | section 8 | décidé (2026-12-28) |
| Trace du choix de référence | pièce jointe de la page de référence | décidé (2026-12-29) |
| Exclusions et tolérance | dans le même `suivi.json` que la référence | décidé (2026-12-29) |
| Grandeur nouvelle | signalée, affichée seulement si on la choisit | décidé (2026-12-29) |
| Pages en brouillon | tracées et signalées, plutôt qu'écartées | décidé (2026-12-29) |
| Tolérance absolue, relative ou bornes | section 6 ; `suivi.json` passe au format 2 si elle est relative ou en bornes : une version antérieure de MedPhysSuivi signale alors la décision comme illisible | demandé (2026-12-30) |
| Hors tolérance plus grave que 3σ | oui : c'est un critère réglementaire | décidé (2026-12-29) |
| Bilan de plusieurs machines | PDF complet exporté, une section par cahier | décidé (2026-12-29) |
| Droits d'écriture dans le registre | ceux du partage réseau, sans gestion dans le logiciel | décidé (2026-12-29) |
| Test sur un vrai partage réseau | à faire par l'utilisateur, à l'étape 3 | à faire |
