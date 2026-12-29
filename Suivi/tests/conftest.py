"""Configuration des tests : l'interface se teste sans écran, loin des vraies préférences."""

import os
import sys
import tempfile
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
for logiciel in ("MEDPHYSNOTEBOOK", "MEDPHYSANALYSIS", "MEDPHYSSUIVI"):
    os.environ[f"{logiciel}_CONFIG"] = tempfile.mkdtemp(prefix="medphyssuivi-tests-")

sys.path.insert(0, str(Path(__file__).parents[1] / "exemples"))


@pytest.fixture
def demo(tmp_path):
    """Le registre d'une démonstration neuve : trois machines, dont une sans cahier."""
    from creer_demo import creer_demo

    return creer_demo(tmp_path / "demo")
