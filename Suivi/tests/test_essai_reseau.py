"""Vérifie l'outil d'essai d'un partage réseau, avec un second programme pour le verrou."""

import subprocess
import sys

import pytest

from medphyssuivi import essai_reseau
from medphyssuivi.essai_reseau import FICHIER_VERROU, essayer_verrou, main

TENIR = (
    "import sys; from pathlib import Path; from medphyssuivi import essai_reseau as e; "
    "e.essayer_verrou(Path(sys.argv[1]), 60)"
)


@pytest.fixture
def premier_pc(tmp_path):
    """Un autre programme, qui tient le verrou d'essai."""
    programme = subprocess.Popen(
        [sys.executable, "-X", "utf8", "-c", TENIR, str(tmp_path)],
        stdout=subprocess.PIPE,
        encoding="utf-8",
    )
    while "tient le verrou" not in programme.stdout.readline():
        assert programme.poll() is None
    yield programme
    programme.kill()
    programme.communicate()


def test_l_essai_de_vitesse_ne_laisse_rien(tmp_path, capsys):
    assert essai_reseau.essayer_vitesse(tmp_path, cahiers=1, controles=3)

    assert "RÉUSSI" in capsys.readouterr().out
    assert list(tmp_path.iterdir()) == []


def test_le_second_est_refuse(tmp_path, premier_pc, capsys, monkeypatch):
    monkeypatch.setattr("medphystools.verrou.DELAI_ATTENTE", 0.2)

    assert essayer_verrou(tmp_path)

    sortie = capsys.readouterr().out
    assert "RÉUSSI" in sortie
    assert "même PC" in sortie


def test_un_partage_sans_verrou_est_denonce_des_deux_cotes(
    tmp_path, premier_pc, capsys, monkeypatch
):
    # Un partage qui accorde toujours le verrou, même s'il est déjà pris.
    monkeypatch.setattr("medphystools.verrou._essayer", lambda _descripteur: True)
    monkeypatch.setattr("medphystools.verrou._rendre", lambda _descripteur: None)

    assert not essayer_verrou(tmp_path, 0.1)

    assert "ÉCHEC" in capsys.readouterr().out
    assert "ÉCHEC" in premier_pc.stdout.readline()


def test_seul_l_essai_se_termine_et_rend_le_verrou(tmp_path, capsys):
    assert essayer_verrou(tmp_path, 0.1)
    assert essayer_verrou(tmp_path, 0.1)
    assert "Terminé" in capsys.readouterr().out
    assert not (tmp_path / FICHIER_VERROU).exists()


def test_un_dossier_absent_est_explique(tmp_path, capsys):
    assert main(["vitesse", str(tmp_path / "absent")]) == 2
    assert "accessible" in capsys.readouterr().out
