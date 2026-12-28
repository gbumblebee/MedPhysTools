"""Configuration des tests : l'interface Qt se teste sans écran, sur la démonstration."""

import os
import sys
import tempfile
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if sys.platform == "win32":
    os.environ.setdefault(
        "QT_QPA_FONTDIR", os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
    )
# Les tests ne touchent jamais aux préférences ni au cache réels de l'utilisateur.
os.environ["MEDPHYSNOTEBOOK_CONFIG"] = tempfile.mkdtemp(prefix="medphysanalysis-tests-")
os.environ["MEDPHYSANALYSIS_CONFIG"] = os.environ["MEDPHYSNOTEBOOK_CONFIG"]
os.environ["MEDPHYSANALYSIS_CACHE"] = tempfile.mkdtemp(prefix="medphysanalysis-cache-")
os.environ["MEDPHYSANALYSIS_ENVIRONNEMENTS"] = tempfile.mkdtemp(
    prefix="medphysanalysis-environnements-"
)

sys.path.insert(0, str(Path(__file__).parents[1] / "exemples"))


@pytest.fixture(scope="session")
def demo_modele(tmp_path_factory):
    """La démonstration, créée une seule fois : chaque test en reçoit une copie."""
    from creer_demo import creer_demo

    # Sans analyses enregistrées : chaque test part d'un cahier vierge de toute analyse.
    return creer_demo(tmp_path_factory.mktemp("modele") / "demo", analyses=False)


@pytest.fixture
def demo(demo_modele, tmp_path):
    """Une copie de la démonstration : archive, dossier des scripts, cache propre."""
    import shutil

    from medphystools import Archive

    archive, scripts = demo_modele
    copie = tmp_path / "demo"
    shutil.copytree(archive.parent, copie)
    return Archive(copie / "archive"), copie / "analysis_scripts", tmp_path / "cache"


def ids_par_tag(archive, tag):
    pages = [archive.lire_page(i) for i in archive.identifiants()]
    return [p.id for p in sorted(pages, key=lambda p: p.date_mesure) if tag in p.tags]
