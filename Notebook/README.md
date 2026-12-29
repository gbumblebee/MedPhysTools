# MedPhysTools

Outils du physicien médical. **MedPhysNotebook** en est la première application : un cahier de labo avec une archive versionnée. Le paquet Python s'appelle `medphystools`.

## Lancer le logiciel

- **Windows, sans fenêtre de commande :** après un premier `uv sync`, double-cliquer sur `lanceurs/windows/medphysnotebook.vbs`. `creer_raccourci_bureau.vbs` met sur le Bureau un raccourci avec le logo. Si le service bloque les `.vbs`, `lancer.bat` fait la même chose. En cas d'arrêt sur une erreur, le détail est dans `%TEMP%\medphysnotebook_journal.txt`.
- **Linux :** `uv run medphysnotebook`, ou `lanceurs/linux/installer_lanceur.sh` pour l'ajouter à la liste des applications.
- **Mac :** après un premier `uv sync`, double-cliquer une fois sur `lanceurs/mac/installer_application.command`, qui met `MedPhysNotebook.app`, avec son logo, dans `~/Applications`. Relancer ce script si le dossier est déplacé. En cas d'arrêt sur une erreur, le détail est dans `~/Library/Logs/medphysnotebook_journal.txt`. Pas encore essayé sur un vrai Mac.
- **Ouvrir une page précise :** `uv run medphysnotebook <archive> --page <identifiant>`. MedPhysSuivi s'en sert pour revenir à un contrôle.
- **Découvrir le logiciel :** la [visite guidée](docs/tutoriel/visite_guidee.md) crée un cahier fictif dont la page montre tout ce que l'on peut faire.
- **Changer le logo :** remplacer `src/medphystools/interface/ressources/logo.svg`, puis lancer `uv run python outils/generer_logo.py`.
