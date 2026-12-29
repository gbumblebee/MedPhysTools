"""Configuration des tests : l'interface se teste sans écran, loin des vraies préférences."""

import json
import os
import shutil
import sys
import tempfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from medphystools import Archive
from medphystools.donnees_historiques import creer_page_historique, lire_historique
from medphystools.page import Page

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


DEBUT = datetime(2026, 1, 10, 9, tzinfo=timezone.utc)


@pytest.fixture
def activimetre(demo):
    from creer_demo import ACTIVIMETRE

    from medphyssuivi.registre import examiner_cahier, lire_registre

    return examiner_cahier(lire_registre(demo), ACTIVIMETRE).archive


@pytest.fixture
def cahier(tmp_path):
    """Un cahier vide."""
    return Archive.creer(tmp_path / "cahier", "CHU X", "G.", date(2026, 1, 1))


@pytest.fixture
def controler(cahier, tmp_path):
    """Ajoute au cahier une page, avec une analyse écrite directement, sans script."""

    def ajouter(
        jour, valeur=1.0, unite="MBq", version="1.0", script="lin", page=None, rang=0
    ):
        if page is None:
            quand = DEBUT + timedelta(days=jour)
            page = cahier.nouvel_identifiant(quand, "controle")
            cahier.creer_page(
                Page(
                    id=page,
                    titre=f"Contrôle {jour}",
                    date_mesure=quand,
                    date_saisie=quand,
                    auteur="G.",
                )
            )
        nom = f"2026-06-01T10-00-{rang:02d}_{script}"
        dossier = tmp_path / "preparation" / page / nom
        dossier.mkdir(parents=True)
        analyse = {
            "script": {"nom": script, "titre": f"Titre {version}", "version": version},
            "date_enregistrement": f"2026-06-01T10:00:{rang:02d}+00:00",
        }
        grandeur = {"valeur": valeur, "u": 0.1, "unite": unite, "libelle": "Activité"}
        (dossier / "analyse.json").write_text(json.dumps(analyse), "utf-8")
        (dossier / "resultats.json").write_text(
            json.dumps({"grandeurs": {"a": grandeur}}), "utf-8"
        )
        cahier.joindre_dossier(page, dossier, f"analyses/{nom}")
        return page

    return ajouter


def importer(archive, dossier, lignes):
    chemin = dossier / "h.csv"
    chemin.write_text(f"date;grandeur;valeur;u;unite;commentaire\n{lignes}", "utf-8")
    return creer_page_historique(archive, lire_historique(chemin), "G.")
