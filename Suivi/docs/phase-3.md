# Phase 3 — MedPhysSuivi : découpage en étapes

**État au 2026-12-29 : étapes 0 à 2 terminées. Étape 3 codée ; reste l'essai de l'utilisateur sur son partage réseau. Étapes 4 à 8 terminées. Étape 9 : lanceurs et guide faits ; reste le premier bilan réel, par l'utilisateur.**

**Objectif :** voir d'un clic l'évolution de toutes les machines d'un site, et en tirer un bilan commenté enregistré dans leur cahier.

**Critère de passage :** un bilan de suivi réel, sur au moins une machine et dix contrôles (données historiques comprises), relu et accepté par l'utilisateur.

Référence : [cahier des charges de MedPhysSuivi](cahier-des-charges.md).

## Règles

- Chaque étape dépend de la précédente. Elle est terminée quand ses critères sont couverts par des tests et que `uv run pytest` et `uv run ruff check .` passent dans chaque dossier touché.
- Le cœur se teste sans Qt.

## Étapes

### 0. Verrou d'écriture entre logiciels (Notebook)

**Contenu :** cahier des charges, section 9. Verrou du système pris par toute écriture de l'archive, avec son détenteur (logiciel, PC, utilisateur, heure), attente courte puis message clair. Page modifiée par un autre logiciel pendant qu'elle est ouverte. Lecture pendant l'écriture d'un autre.

**Validée quand :** deux processus qui écrivent ensemble ne perdent ni ne mélangent rien pendant que d'autres lisent ; un logiciel arrêté brutalement ne bloque pas les autres ; une analyse jointe à une page ouverte dans le Notebook y reste ; toutes les suites passent. Le verrou reste à essayer entre deux PC, sur le vrai partage réseau (étape 3).

### 1. Socle et registre

**Contenu :** projet uv `Suivi/`, paquet `medphyssuivi`, `CLAUDE.md` et `README.md` complétés ; lecture, écriture et contrôle du registre ; démonstration de trois machines, dont une au cahier absent.

**Validée quand :** un registre correct est relu à l'identique ; chaque entrée fausse est expliquée sans bloquer les autres ; `import medphyssuivi` ne charge pas Qt.

### 2. Séries d'une machine

**Contenu :** lecture limitée aux grandeurs (Analysis), découverte des grandeurs, données historiques, conversion d'unités, versions de script, brouillons.

**Validée quand :** les séries sont celles de `ResultatsPrecedents.serie()` ; aucune image n'est lue ; une analyse illisible est signalée sans cacher les autres.

### 3. Cache local et mesure sur le réseau

**Contenu :** cache par empreinte ; petit outil de mesure des temps de lecture, que l'utilisateur lance sur son partage.

**Validée quand :** une analyse nouvelle ou modifiée est relue, les autres non ; un cache effacé se reconstruit ; les objectifs de la section 9 sont tenus sur le partage réel, ou révisés.

### 4. Réglages tracés

**Contenu :** `suivi.json` : écriture, relecture, dernier en vigueur, exclusions désignées par leur mesure, écart entre centre ou σ enregistrés et recalculés.

**Validée quand :** un réglage relu redonne la même carte ; une mesure ajoutée ne décale pas une exclusion ; une valeur changée est signalée ; seules des pièces jointes s'ajoutent au cahier.

### 5. Interface : liste des machines

**Contenu :** état d'une machine (`etat.py`, sans Qt), fenêtre, registre modifiable, lecture des cahiers en arrière-plan.

**Validée quand :** chaque état du tableau 7.1 s'affiche, texte compris ; un cahier absent ne bloque ni la liste ni les autres machines.

### 6. Interface : tableau de bord

**Contenu :** cartes avec un axe de dates, filtres, info-bulles, référence, tolérance et exclusion à la souris. Dessin sans Qt (`dessin.py`), repris par le bilan.

**Validée quand :** une référence choisie sur un point change les limites et se retrouve à la réouverture ; une exclusion sans motif est refusée.

### 7. Retour au contrôle

**Contenu :** ouverture du PDF ; `--page` dans la commande `medphysnotebook` ; lancement du Notebook.

**Validée quand :** chaque action du tableau 7.2 fait ce qui est dit, et une action impossible est grisée avec sa raison.

### 8. Bilan de suivi

**Contenu :** commentaires, brouillon, PDF, page dans le cahier, plusieurs machines.

**Validée quand :** le PDF compile avec TeX Live ; la page contient PDF, sources, CSV et réglages ; un cahier ne reçoit que sa propre machine.

### 9. Lanceurs, guide et premier bilan réel

**Contenu :** lanceurs Windows, Linux et Mac ; [guide](guide.md), avec la liste de ce qu'il faut vérifier sur le premier bilan réel.

**Validée quand :** critère de passage de la phase atteint.
