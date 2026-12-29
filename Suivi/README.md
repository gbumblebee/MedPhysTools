# MedPhysSuivi

Suivi des machines dans le temps, à partir des analyses enregistrées dans les cahiers
MedPhysNotebook : liste des machines, cartes de contrôle, et bilan commenté en PDF.

- **Installer :** depuis ce dossier, `uv sync`.
- **Découvrir :** `uv run python exemples/creer_demo.py` crée un registre de trois machines
  fictives dans `~/Demo_MedPhysSuivi`.
- **Lancer :** `uv run medphyssuivi [registre]`. Sans argument, le dernier registre est repris.
- **Windows, sans fenêtre de commande :** double-cliquer sur
  `lanceurs/windows/medphyssuivi.vbs`. `creer_raccourci_bureau.vbs` met sur le Bureau un
  raccourci avec le logo. Si le service bloque les `.vbs`, `lancer.bat` fait la même chose.
  En cas d'arrêt sur une erreur, le détail est dans `%TEMP%\medphyssuivi_journal.txt`.
- **Linux :** `lanceurs/linux/installer_lanceur.sh` l'ajoute à la liste des applications.
- **Mac :** double-cliquer une fois sur `lanceurs/mac/installer_application.command`, qui met
  `MedPhysSuivi.app` dans `~/Applications`. Relancer ce script si le dossier est déplacé. Pas
  encore essayé sur un vrai Mac.
- **Apprendre :** le [guide](docs/guide.md), de la démonstration au premier bilan réel.
- **Bilans :** ils demandent une distribution LaTeX (TeX Live, MiKTeX).

## Essayer son partage réseau

Avec des données fictives, effacées à la fin ; aucun vrai cahier n'est lu ni modifié. Mettre
un dossier du partage où l'on peut écrire :

    uv run medphyssuivi-essai vitesse "Z:/essai"
    uv run medphyssuivi-essai verrou "Z:/essai"

Pour le verrou, lancer la commande sur un PC, puis la même sur un autre dans la minute : le
second doit afficher RÉUSSI.

## Le registre des machines

Un fichier TOML, en général sur un partage réseau. Il se modifie dans
le logiciel (menu Machine) ou à la main :

```toml
version = 1
site = "CHU de démonstration"

[[machine]]
nom = "Activimètre 1"
service = "Médecine nucléaire"
identifiant = "chu.mednuc.activimetre.capintec-crc55.123"   # facultatif
cahier = "archives/activimetre_1"                           # relatif à ce fichier, ou absolu
```

Écrire les chemins avec des `/`, ou entre apostrophes : `'\\serveur\partage\activimetre_1'`.

## Documentation

- `docs/guide.md` : l'utilisation, pas à pas.
- `docs/cahier-des-charges.md` : la conception.
- `docs/phase-3.md` : les étapes et leur état.
