"""Démarrage, logo et lanceurs Windows, Linux et Mac, comme ceux de MedPhysNotebook."""

import os
import plistlib
import subprocess
import sys
from pathlib import Path

import pytest
from PIL import Image
from PySide6.QtGui import QIcon

from medphysanalysis.interface import application

RACINE = Path(__file__).parent.parent


def test_l_application_s_ouvre_en_grand_avec_son_logo(demo):
    archive, scripts, _ = demo
    code = (
        "import sys\n"
        "from PySide6.QtCore import QTimer\n"
        "from PySide6.QtWidgets import QApplication\n"
        "from medphysanalysis.interface import application\n"
        "from medphysanalysis.interface.fenetre import FenetreAnalyse\n"
        "sys.argv = ['medphysanalysis', sys.argv[1], sys.argv[2]]\n"
        "origine = QApplication.exec\n"
        "def relever():\n"
        "  try:\n"
        "    f = next(w for w in QApplication.topLevelWidgets()\n"
        "             if isinstance(w, FenetreAnalyse))\n"
        "    print('grand', f.isMaximized(), 'plein', f.isFullScreen())\n"
        "    print('logo', not f.windowIcon().isNull())\n"
        "    print('bureau', QApplication.desktopFileName())\n"
        "    print('scripts', len(f.choix._scripts()))\n"
        "  finally:\n"  # une erreur ne doit pas laisser la fenêtre ouverte
        "    QApplication.quit()\n"
        "def lancer(*_):\n"
        "    QTimer.singleShot(50, relever)\n"
        "    return origine()\n"
        "QApplication.exec = lancer\n"
        "sys.exit(application.main())\n"
    )
    resultat = subprocess.run(
        [sys.executable, "-c", code, str(archive.racine), str(scripts)],
        capture_output=True,
        text=True,
        env=os.environ | {"QT_QPA_PLATFORM": "offscreen"},
        timeout=120,
    )
    assert resultat.returncode == 0, resultat.stderr
    assert "grand True plein False" in resultat.stdout
    assert "logo True" in resultat.stdout
    assert "bureau medphysanalysis" in resultat.stdout
    assert "scripts 6" in resultat.stdout


def test_les_fichiers_du_logo_sont_complets(qapp):
    dossier = application.DOSSIER_RESSOURCES
    assert not QIcon(str(application.LOGO)).isNull()
    assert (dossier / "logo.svg").is_file()
    with Image.open(dossier / "logo.ico") as icone:
        assert {(16, 16), (32, 32), (48, 48), (256, 256)} <= set(icone.info["sizes"])
    with Image.open(dossier / "logo.icns") as icone:
        assert {(16, 16, 2), (128, 128, 1), (512, 512, 1), (512, 512, 2)} <= set(
            icone.info["sizes"]
        )


@pytest.mark.parametrize(
    "nom", ["medphysanalysis.vbs", "creer_raccourci_bureau.vbs", "lancer.bat"]
)
def test_un_lanceur_windows_est_en_ascii_avec_des_fins_crlf(nom):
    """Windows Script Host et cmd lisent mal le reste. `.gitattributes` protège ces fins."""
    octets = (RACINE / "lanceurs" / "windows" / nom).read_bytes()
    assert octets.isascii()
    assert octets.count(b"\n") == octets.count(b"\r\n") > 0
    assert "eol=crlf" in (RACINE / ".gitattributes").read_text(encoding="utf-8")


def test_le_lanceur_vise_le_bon_module_sans_fenetre_de_commande():
    texte = (RACINE / "lanceurs" / "windows" / "medphysanalysis.vbs").read_text("ascii")
    assert f"-m {application.__spec__.name}" in texte
    assert "coquille.Run(commande, 0, True)" in texte
    assert r"\.venv\Scripts\python.exe" in texte
    assert "medphysanalysis_journal.txt" in texte
    raccourci = (
        RACINE / "lanceurs" / "windows" / "creer_raccourci_bureau.vbs"
    ).read_text("ascii")
    assert r"\medphysanalysis.vbs" in raccourci
    assert r"\src\medphysanalysis\interface\ressources\logo.ico,0" in raccourci
    assert r"\medphysanalysis.lnk" in raccourci
    batch = (RACINE / "lanceurs" / "windows" / "lancer.bat").read_text("ascii")
    assert f"-m {application.__spec__.name}" in batch


@pytest.mark.parametrize(
    "nom", ["linux/installer_lanceur.sh", "mac/installer_application.command"]
)
def test_un_lanceur_unix_est_executable_avec_des_fins_lf(nom):
    """Un `#!/bin/sh` suivi d'un CR ne se lance pas. `.gitattributes` protège ces fins."""
    chemin = RACINE / "lanceurs" / nom
    assert b"\r" not in chemin.read_bytes()
    assert os.access(chemin, os.X_OK)
    suivi = subprocess.run(
        ["git", "ls-files", "-s", str(chemin)],
        cwd=RACINE,
        capture_output=True,
        text=True,
        check=False,
    )
    if suivi.stdout:  # une fois suivi par git, le bit d'exécution doit y être
        assert suivi.stdout.startswith("100755"), "bit d'exécution perdu dans git"
    attributs = (RACINE / ".gitattributes").read_text(encoding="utf-8")
    assert f"*{chemin.suffix} text eol=lf" in attributs


@pytest.mark.skipif(sys.platform == "win32", reason="lanceur pour Linux, écrit en sh")
def test_le_lanceur_linux_vise_le_python_et_le_logo_du_dossier(tmp_path):
    subprocess.run(
        ["sh", str(RACINE / "lanceurs" / "linux" / "installer_lanceur.sh")],
        env=os.environ | {"XDG_DATA_HOME": str(tmp_path)},
        capture_output=True,
        check=True,
    )
    entree = (tmp_path / "applications" / "medphysanalysis.desktop").read_text("utf-8")
    lignes = dict(ligne.split("=", 1) for ligne in entree.splitlines() if "=" in ligne)
    assert Path(lignes["Icon"]) == application.LOGO.resolve()
    assert (
        Path(lignes["Exec"].strip('"'))
        == RACINE.resolve() / ".venv/bin/medphysanalysis"
    )
    assert lignes["StartupWMClass"] == "medphysanalysis"


@pytest.mark.skipif(sys.platform == "win32", reason="lanceur pour Mac, écrit en sh")
def test_l_application_mac_a_son_logo_et_lance_le_python_du_dossier(tmp_path):
    subprocess.run(
        ["sh", str(RACINE / "lanceurs" / "mac" / "installer_application.command")],
        env=os.environ | {"MEDPHYSANALYSIS_APPLICATIONS": str(tmp_path)},
        capture_output=True,
        check=True,
    )
    contenu = tmp_path / "MedPhysAnalysis.app" / "Contents"
    with open(contenu / "Info.plist", "rb") as fichier:
        infos = plistlib.load(fichier)
    assert infos["CFBundleIconFile"] == "logo.icns"
    assert infos["CFBundleIdentifier"].endswith(".medphysanalysis")
    assert (contenu / "Resources" / "logo.icns").read_bytes() == (
        application.DOSSIER_RESSOURCES / "logo.icns"
    ).read_bytes()
    programme = contenu / "MacOS" / infos["CFBundleExecutable"]
    assert os.access(programme, os.X_OK)
    texte = programme.read_text("utf-8")
    assert f'racine="{RACINE.resolve()}"' in texte
    assert f"-m {application.__spec__.name} >" in texte
    subprocess.run(["sh", "-n", str(programme)], check=True)
