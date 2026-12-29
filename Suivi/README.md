# MedPhysSuivi

Suivi des machines dans le temps, à partir des analyses enregistrées dans les cahiers
MedPhysNotebook. En cours de développement : le cœur existe, pas encore l'interface.

- **Installer :** depuis ce dossier, `uv sync`.
- **Découvrir :** `uv run python exemples/creer_demo.py` crée un registre de trois machines
  fictives dans `~/Demo_MedPhysSuivi`.

## Essayer son partage réseau

Avec des données fictives, effacées à la fin ; aucun vrai cahier n'est lu ni modifié. Mettre
un dossier du partage où l'on peut écrire :

    uv run medphyssuivi-essai vitesse "Z:/essai"
    uv run medphyssuivi-essai verrou "Z:/essai"

Pour le verrou, lancer la commande sur un PC, puis la même sur un autre dans la minute : le
second doit afficher RÉUSSI.

## Le registre des machines

Un fichier TOML, en général sur un partage réseau. Il se modifie à la main :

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
