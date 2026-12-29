"""Configuration des tests : l'interface se teste sans écran, loin des vraies préférences."""

import os
import shutil
import sys
import tempfile
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
for logiciel in ("MEDPHYSNOTEBOOK", "MEDPHYSANALYSIS", "MEDPHYSSUIVI"):
    os.environ[f"{logiciel}_CONFIG"] = tempfile.mkdtemp(prefix="medphyssuivi-tests-")

os.environ["MEDPHYSSUIVI_CACHE"] = tempfile.mkdtemp(prefix="medphyssuivi-cache-")
os.environ["MEDPHYSANALYSIS_CACHE"] = tempfile.mkdtemp(prefix="medphyssuivi-cache-")

sys.path.insert(0, str(Path(__file__).parents[1] / "exemples"))


@pytest.fixture(scope="session")
def demo_modele(tmp_path_factory):
    """La démonstration, créée une seule fois : chaque test en reçoit une copie."""
    from creer_demo import creer_demo

    return creer_demo(tmp_path_factory.mktemp("modele") / "demo")


@pytest.fixture
def demo(demo_modele, tmp_path):
    """Le registre d'une démonstration neuve : trois machines, dont une sans cahier."""
    shutil.copytree(demo_modele.parent, tmp_path / "demo")
    return tmp_path / "demo" / demo_modele.name
