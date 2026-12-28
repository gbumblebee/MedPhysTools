"""Prépare à l'avance les environnements complémentaires d'un dossier de scripts.

    python -m medphysanalysis.preparer_environnements <dossier des scripts>

Chaque dossier `environnements/<nom>/` est installé, hors ligne d'abord (cache uv), par
internet sinon. Code de sortie 1 si l'un d'eux ne s'installe pas ; les autres le sont quand
même.
"""

import sys
from pathlib import Path

from medphysanalysis.environnements import (
    ErreurEnvironnement,
    lister_environnements,
    preparer,
)


def main(arguments: list[str] | None = None) -> int:
    arguments = sys.argv[1:] if arguments is None else arguments
    if len(arguments) != 1:
        print(__doc__)
        return 2
    environnements = lister_environnements(Path(arguments[0]))
    if not environnements:
        print("Aucun environnement complémentaire.")
        return 0
    echecs = 0
    for dossier in environnements:
        try:
            preparer(dossier)
            print(f"[OK]     {dossier.name}")
        except ErreurEnvironnement as erreur:
            echecs += 1
            print(f"[ECHEC]  {erreur}")
    return 1 if echecs else 0


if __name__ == "__main__":
    sys.exit(main())
