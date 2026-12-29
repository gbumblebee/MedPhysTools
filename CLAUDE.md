# MedPhysTools — consignes pour Claude Code

Trois logiciels, chacun dans son dossier, avec son propre projet uv : lancer les commandes depuis ce dossier.

- **Notebook/** : MedPhysNotebook, le cahier de labo (paquet `medphystools`). Spécification : Notebook/docs/cahier-des-charges.md.
- **Analysis/** : MedPhysAnalysis, le post-traitement des CQ à partir du cahier (paquet `medphysanalysis`, qui dépend de `medphystools`, jamais l'inverse). Spécification : Analysis/docs/cahier-des-charges.md ; étapes : Analysis/docs/phase-2.md.
- **Suivi/** : MedPhysSuivi, le suivi des machines dans le temps (paquet `medphyssuivi`, qui dépend de `medphysanalysis` et de `medphystools`, jamais l'inverse). Spécification : Suivi/docs/cahier-des-charges.md ; étapes : Suivi/docs/phase-3.md.
- **analysis_scripts/** (ignoré par ce dépôt : dépôt Git indépendant) : scripts de post-traitement et trames .tex de l'utilisateur.

Lire la spécification du logiciel concerné avant toute tâche.

## Conventions
- Langue : docstrings, commentaires et noms métier en français.
- Les scripts d'analyse sont des fonctions pures à entrées typées (Analysis/docs/cahier-des-charges.md, section 4).
- Les cœurs (Notebook/src/medphystools/, Analysis/src/medphysanalysis/, Suivi/src/medphyssuivi/) ne dépendent jamais de Qt : seuls les sous-paquets `interface` l'importent.
- Données brutes jamais modifiées ; tout changement est versionné ; le motif est obligatoire sur une page validée. MedPhysAnalysis n'écrit dans une archive que des pièces jointes, par l'API de medphystools, et son dossier de travail `analyses_en_cours/`, que Git ne suit pas. MedPhysSuivi n'y ajoute que des pièces jointes et des pages « Bilan de suivi ».
- Annotations de type obligatoires ; code simple, lisible par un physicien.

## Commandes (depuis Notebook/, Analysis/ ou Suivi/)
- Tests : uv run pytest
- Lint et formatage : uv run ruff check . && uv run ruff format .
- Ajouter une dépendance : uv add <paquet> (jamais pip install)

## Méthode
- Travailler phase par phase, petite étape par petite étape.
- Écrire les tests avec le code ; ne pas passer à la suite si les tests échouent.
