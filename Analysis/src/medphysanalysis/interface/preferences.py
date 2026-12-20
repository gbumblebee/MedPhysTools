"""Préférences de MedPhysAnalysis : un petit fichier TOML dans le profil de l'utilisateur.

Elles ne vont jamais dans une archive. Un fichier absent ou abîmé n'empêche rien.
`MEDPHYSANALYSIS_CONFIG` permet de déplacer le dossier, pour les tests.
"""

import os
import tomllib
from pathlib import Path

import tomli_w
from medphystools.disque import ecrire_atomique
from PySide6.QtCore import QStandardPaths


def dossier_preferences() -> Path:
    choisi = os.environ.get("MEDPHYSANALYSIS_CONFIG")
    if choisi:
        return Path(choisi)
    base = QStandardPaths.writableLocation(
        QStandardPaths.StandardLocation.GenericConfigLocation
    )
    return Path(base) / "medphysanalysis"


def _lire() -> dict[str, object]:
    try:
        return tomllib.loads(
            (dossier_preferences() / "preferences.toml").read_text(encoding="utf-8")
        )
    except (OSError, ValueError):
        return {}


def lire(cle: str) -> str | None:
    """Une préférence texte, ou None."""
    valeur = _lire().get(cle)
    return valeur if isinstance(valeur, str) and valeur else None


def retenir(cle: str, valeur: str) -> None:
    """Écrit une préférence. Un échec d'écriture est sans conséquence."""
    contenu = _lire() | {cle: valeur}
    try:
        dossier = dossier_preferences()
        dossier.mkdir(parents=True, exist_ok=True)
        ecrire_atomique(dossier / "preferences.toml", tomli_w.dumps(contenu))
    except OSError:
        return


def dossier_scripts_par_defaut() -> Path | None:
    """Le dossier `analysis_scripts` voisin de `Analysis/`, s'il existe."""
    candidat = Path(__file__).resolve().parents[4] / "analysis_scripts"
    return candidat if candidat.is_dir() else None
