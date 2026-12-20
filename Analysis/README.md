# MedPhysAnalysis

Post-traitement des contrôles de qualité à partir du cahier de labo MedPhysNotebook : un
script `.py` par contrôle, une interface pour relier ses entrées au cahier, régler ses
paramètres, vérifier et annoter ses résultats, compiler le rapport et ranger l'analyse dans
le cahier.

## Lancer

- **Première fois :** dans ce dossier, `uv sync`.
- **Partout :** `uv run medphysanalysis [archive] [dossier des scripts]`. Sans argument, la
  dernière archive et le dernier dossier des scripts sont repris (par défaut
  `../analysis_scripts`).
- **Windows, sans fenêtre de commande :** double-cliquer sur
  `lanceurs/windows/medphysanalysis.vbs`. `creer_raccourci_bureau.vbs` met sur le Bureau un
  raccourci avec le logo. Si le service bloque les `.vbs`, `lancer.bat` fait la même chose.
  En cas d'arrêt sur une erreur, le détail est dans `%TEMP%\medphysanalysis_journal.txt`.
- **Linux :** `lanceurs/linux/installer_lanceur.sh` l'ajoute à la liste des applications.
- **Mac :** double-cliquer une fois sur `lanceurs/mac/installer_application.command`, qui met
  `MedPhysAnalysis.app`, avec son logo, dans `~/Applications`. Relancer ce script si le
  dossier est déplacé. En cas d'arrêt sur une erreur, le détail est dans
  `~/Library/Logs/medphysanalysis_journal.txt`. Pas encore essayé sur un vrai Mac.
- **Découvrir :** `uv run python exemples/creer_demo.py` crée une archive et des scripts de
  démonstration dans `~/Demo_MedPhysAnalysis` : voir la [visite guidée](docs/visite_guidee.md).
- **Rapports :** LaTeX du système, ou une autre distribution (TeX Live…) choisie par
  *Fichier > Distribution LaTeX…*.
- **Changer le logo :** remplacer `src/medphysanalysis/interface/ressources/logo.svg`, puis
  lancer `uv run python ../Notebook/outils/generer_logo.py src/medphysanalysis/interface/ressources`.

## Documentation

- `docs/guide-scripts.md` : écrire un script d'analyse.
- `docs/cahier-des-charges.md` : la conception ; `docs/phase-2.md` : les étapes et leur état.
