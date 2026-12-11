"""Configuration des tests : l'interface Qt se teste sans écran."""

import gc
import os
import sys
import tempfile

import pytest
from menus_reels import Menus

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if sys.platform == "win32":
    # Sous Windows, la plateforme sans écran ne trouve pas les polices du système et en
    # prend une de secours, deux fois plus large : les tailles mesurées seraient fausses.
    os.environ.setdefault(
        "QT_QPA_FONTDIR", os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
    )
# Les tests ne doivent jamais toucher aux préférences réelles de l'utilisateur.
os.environ["MEDPHYSNOTEBOOK_CONFIG"] = tempfile.mkdtemp(prefix="medphysnotebook-tests-")


@pytest.fixture
def menus():
    """Relève les menus de clic droit réellement ouverts pendant un test."""
    resultat = Menus()
    yield resultat
    resultat.arreter()


def pytest_runtest_teardown() -> None:
    """Libère les cycles d'objets si l'interface a coupé le ramasse-miettes automatique."""
    if not gc.isenabled() and gc.get_count()[0] > gc.get_threshold()[0]:
        gc.collect()


@pytest.fixture(autouse=True)
def _reponse_devant_un_patient(request, monkeypatch):
    """Une boîte modale bloquerait la suite : devant un patient, les tests pseudonymisent.

    C'est le bouton par défaut de la vraie question. Un test qui veut une autre réponse la
    remplace par la sienne ; la vraie question se teste à part, en simulant ses boutons.
    """
    if "vraie_question_patient" in request.keywords:
        return
    from medphystools.interface import onglet_dicom  # noqa: PLC0415

    monkeypatch.setattr(
        onglet_dicom.EditeurDicom,
        "_decider_devant_un_patient",
        lambda _editeur, _balises: "pseudonymise",
    )
