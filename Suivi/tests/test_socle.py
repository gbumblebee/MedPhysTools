"""Vérifie le socle : le cœur s'importe et ne charge jamais Qt."""

import subprocess
import sys
from pathlib import Path

import medphyssuivi


def test_le_coeur_ne_charge_pas_qt():
    racine = Path(medphyssuivi.__file__).parent
    modules = ["medphyssuivi"] + [
        f"medphyssuivi.{f.stem}" for f in racine.glob("*.py") if f.stem != "__init__"
    ]
    # Dans un processus neuf, pour ne pas dépendre de ce que pytest a déjà importé.
    code = f"import sys, {', '.join(modules)}; print(' '.join(sys.modules))"
    resultat = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    )
    charges = {nom.split(".")[0] for nom in resultat.stdout.split()}
    assert "medphystools" in charges
    assert not charges & {"PySide6", "shiboken6", "pyqtgraph", "qtpy"}
