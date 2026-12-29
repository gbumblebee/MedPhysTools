# MedPhysSuivi

Suivi des machines dans le temps, à partir des analyses enregistrées dans les cahiers
MedPhysNotebook : liste des machines, cartes de contrôle, et bilan commenté en PDF.

- **Installer :** depuis ce dossier, `uv sync`.
- **Découvrir :** `uv run python exemples/creer_demo.py` crée un registre de trois machines
  fictives dans `~/Demo_MedPhysSuivi`.
- **Revenir à un contrôle :** cliquer sur un point ouvre son rapport PDF, ou MedPhysNotebook à sa
  page. Rien à installer de plus : le Notebook vient avec `uv sync`.
- **Faire un bilan :** *Préparer un bilan…* sur le tableau de bord, ou Machine > Bilan de suivi…
  pour plusieurs machines. Il faut une distribution LaTeX : celle choisie dans MedPhysAnalysis
  est reprise, sinon Fichier > Distribution LaTeX…. Pour un logo et un en-tête communs, copier et
  adapter `exemples/mise_en_page_bilan.tex`, puis Fichier > Mise en page des bilans….
- **Lancer :** `uv run medphyssuivi`, puis Fichier > Ouvrir un registre ; ou donner son chemin :
  `uv run medphyssuivi ~/Demo_MedPhysSuivi/machines.toml`.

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

- `docs/cahier-des-charges.md` : la conception.
- `docs/phase-3.md` : les étapes et leur état.
