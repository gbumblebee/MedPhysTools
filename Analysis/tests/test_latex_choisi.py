"""Choix de la distribution LaTeX : dossier choisi, puis MEDPHYSANALYSIS_LATEX, puis PATH."""

import os
import stat
import sys

import pytest

from medphysanalysis import rapport

EXTENSION = ".exe" if sys.platform == "win32" else ""


def faux_latex(dossier):
    dossier.mkdir(parents=True)
    programme = dossier / f"lualatex{EXTENSION}"
    programme.write_bytes(b"")
    programme.chmod(programme.stat().st_mode | stat.S_IEXEC)
    return programme


@pytest.fixture(autouse=True)
def sans_choix(monkeypatch):
    monkeypatch.delenv("MEDPHYSANALYSIS_LATEX", raising=False)
    yield
    rapport.definir_dossier_latex(None)


def test_la_racine_d_une_installation_texlive_suffit(tmp_path):
    programme = faux_latex(tmp_path / "TexLive" / "bin" / "windows")
    assert rapport.dossier_bin_latex(tmp_path / "TexLive") == programme.parent
    assert rapport.dossier_bin_latex(programme.parent) == programme.parent
    rapport.definir_dossier_latex(tmp_path / "TexLive")
    assert os.path.samefile(rapport.programme_latex(), programme)
    assert "distribution choisie" in rapport.decrire_latex()


def test_un_dossier_sans_latex_ne_retombe_pas_sur_le_systeme(tmp_path):
    rapport.definir_dossier_latex(tmp_path)
    assert rapport.programme_latex() is None
    assert str(tmp_path) in rapport.decrire_latex()
    assert "Aucun LaTeX" in rapport.compiler(tmp_path, "rien.tex").journal


def test_la_variable_d_environnement_puis_le_choix_de_l_application(
    tmp_path, monkeypatch
):
    variable = faux_latex(tmp_path / "variable")
    choisi = faux_latex(tmp_path / "choisi")
    monkeypatch.setenv("MEDPHYSANALYSIS_LATEX", str(variable.parent))
    assert os.path.samefile(rapport.programme_latex(), variable)
    rapport.definir_dossier_latex(choisi.parent)
    assert os.path.samefile(rapport.programme_latex(), choisi)
