"""Environnements complémentaires : des bibliothèques incompatibles avec MedPhysTools.

Un environnement est un dossier `environnements/<nom>/` du dossier des scripts, avec un
`pyproject.toml` (ses bibliothèques), son `uv.lock` et des modules `.py`. Depuis
`analyser()`, un script en appelle une fonction, qui tourne dans un autre processus :

    from medphysanalysis.script import executer_dans

    snr = executer_dans("hazen", "irm:snr", fichiers=serie.chemin)

L'environnement Python est créé par uv à la demande, hors du dossier des scripts et de
l'archive. Chaque appel est noté (empreintes des fichiers, versions des bibliothèques)
pour l'analyse enregistrée, qui copie aussi les fichiers de l'environnement.

Préparer à l'avance tous les environnements d'un dossier de scripts :

    python -m medphysanalysis.preparer_environnements <dossier des scripts>
"""

from __future__ import annotations

import contextvars
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from medphysanalysis import _pont

DOSSIER_ENVIRONNEMENTS = "environnements"
FICHIERS_PROJET = ("pyproject.toml", "uv.lock")
DELAI_S = 3600.0
"""Durée maximale d'un appel ; au-delà, le processus est arrêté."""


class ErreurEnvironnement(RuntimeError):
    """Un environnement complémentaire est introuvable, ne s'installe pas ou a échoué."""


# --- Journal des appels pendant une exécution -----------------------------------------------


@dataclass
class Journal:
    """Les environnements appelés pendant une exécution, pour l'analyse enregistrée."""

    racine: Path
    appels: dict[str, dict[str, Any]] = field(default_factory=dict)

    def noter(
        self, nom: str, dossier: Path, python: str, versions: dict[str, str]
    ) -> None:
        self.appels[nom] = {
            "dossier": dossier.resolve().relative_to(self.racine.resolve()).as_posix(),
            "fichiers": empreintes_environnement(dossier, self.racine),
            "python": python,
            "versions": versions,
        }


_JOURNAL: contextvars.ContextVar[Journal | None] = contextvars.ContextVar(
    "journal_environnements", default=None
)


@contextmanager
def journal_des_appels(racine: Path) -> Iterator[Journal]:
    """Le temps d'une exécution : les appels sont notés, et cherchés depuis `racine`."""
    journal = Journal(Path(racine))
    jeton = _JOURNAL.set(journal)
    try:
        yield journal
    finally:
        _JOURNAL.reset(jeton)


# --- Fichiers et empreintes -----------------------------------------------------------------


def dossier_environnement(racine: Path, nom: str) -> Path:
    """Le dossier de l'environnement `nom` dans le dossier des scripts `racine`."""
    if not nom or nom != Path(nom).name or nom.startswith((".", "_")):
        raise ErreurEnvironnement(f"Nom d'environnement invalide : {nom!r}.")
    dossier = (Path(racine) / DOSSIER_ENVIRONNEMENTS / nom).resolve()
    if not (dossier / "pyproject.toml").is_file():
        raise ErreurEnvironnement(
            f"Environnement « {nom} » introuvable : il faut un fichier "
            f"{dossier / 'pyproject.toml'}."
        )
    return dossier


def fichiers_environnement(dossier: Path) -> list[Path]:
    """Les fichiers qui définissent l'environnement : projet, verrou et modules `.py`."""
    fichiers = [dossier / f for f in FICHIERS_PROJET if (dossier / f).is_file()]
    for chemin in sorted(dossier.rglob("*.py")):
        relatif = chemin.relative_to(dossier).parts[:-1]
        if any(p.startswith((".", "_")) for p in relatif):
            continue
        fichiers.append(chemin)
    return fichiers


def _empreinte(chemin: Path) -> str:
    return hashlib.sha256(chemin.read_bytes()).hexdigest()


def empreintes_environnement(dossier: Path, racine: Path) -> dict[str, str]:
    """Empreinte de chaque fichier de l'environnement, par chemin relatif à `racine`."""
    return {
        f.resolve().relative_to(Path(racine).resolve()).as_posix(): _empreinte(f)
        for f in fichiers_environnement(dossier)
    }


def environnements_inchanges(appels: dict[str, Any], racine: Path) -> bool:
    """Vrai si les fichiers des environnements notés dans une analyse n'ont pas changé."""
    for appel in appels.values():
        dossier = Path(racine) / appel["dossier"]
        if not (dossier / "pyproject.toml").is_file():
            return False
        if empreintes_environnement(dossier, racine) != appel.get("fichiers"):
            return False
    return True


def copier_environnements(
    appels: dict[str, Any], racine: Path, destination: Path
) -> None:
    """Copie les fichiers des environnements appelés, chemins relatifs à `racine` gardés."""
    for appel in appels.values():
        for relatif in appel.get("fichiers", {}):
            cible = destination / relatif
            cible.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(Path(racine) / relatif, cible)


# --- Installation ---------------------------------------------------------------------------


def dossier_des_installations() -> Path:
    """Où vivent les environnements Python installés : jamais dans les scripts ni l'archive."""
    choisi = os.environ.get("MEDPHYSANALYSIS_ENVIRONNEMENTS")
    if choisi:
        return Path(choisi)
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("XDG_CACHE_HOME")
    return Path(base or Path.home() / ".cache") / "medphysanalysis" / "environnements"


def installation(dossier: Path) -> Path:
    """Le dossier de l'environnement Python installé pour ce contenu de projet.

    Un même `pyproject.toml` et un même `uv.lock` donnent le même dossier : le dossier des
    scripts et sa copie dans une analyse enregistrée partagent la même installation.
    """
    calcul = hashlib.sha256()
    for nom in FICHIERS_PROJET:
        if (dossier / nom).is_file():
            calcul.update(nom.encode() + b"\0" + (dossier / nom).read_bytes())
    return dossier_des_installations() / f"{dossier.name}-{calcul.hexdigest()[:16]}"


def _uv() -> str:
    trouve = shutil.which("uv")
    if trouve is None:
        raise ErreurEnvironnement(
            "uv est introuvable : il installe les environnements complémentaires. "
            "Lancer MedPhysAnalysis depuis la suite portable, ou ajouter uv au PATH."
        )
    return trouve


def _environnement_processus(dossier: Path) -> dict[str, str]:
    variables = dict(os.environ)
    # L'environnement de MedPhysAnalysis ne doit pas se mêler à celui qu'on appelle.
    for nom in ("VIRTUAL_ENV", "PYTHONPATH", "PYTHONHOME", "UV_PROJECT"):
        variables.pop(nom, None)
    variables["UV_PROJECT_ENVIRONMENT"] = str(installation(dossier))
    variables["PYTHONIOENCODING"] = "utf-8"
    # Aucun __pycache__ dans le dossier des scripts ni dans une copie archivée.
    variables["PYTHONDONTWRITEBYTECODE"] = "1"
    return variables


def _executer_uv(
    arguments: list[str],
    dossier: Path,
    delai_s: float | None,
    repertoire: Path | None = None,
) -> subprocess.CompletedProcess[str]:
    """Lance uv pour l'environnement `dossier`, depuis `repertoire` (par défaut `dossier`).

    Une fonction appelée tourne depuis le dossier d'échange temporaire : les fichiers qu'une
    bibliothèque écrit dans le dossier courant (journaux, images) n'arrivent jamais dans le
    dossier des scripts.
    """
    options: dict[str, Any] = {}
    if sys.platform == "win32":
        # Pas de fenêtre de console qui s'ouvre depuis l'application.
        options["creationflags"] = subprocess.CREATE_NO_WINDOW
    try:
        return subprocess.run(  # noqa: S603 - uv trouvé dans le PATH, arguments construits ici
            [_uv(), *arguments],
            cwd=repertoire or dossier,
            env=_environnement_processus(dossier),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=delai_s,
            check=False,
            **options,
        )
    except subprocess.TimeoutExpired as erreur:
        raise ErreurEnvironnement(
            f"Environnement « {dossier.name} » : pas de réponse après {delai_s:.0f} s."
        ) from erreur


def _uv_hors_ligne_d_abord(
    commande: str, dossier: Path
) -> subprocess.CompletedProcess[str]:
    """Lance `uv <commande>` sur l'environnement : depuis le cache, sinon par internet."""
    # Chemin absolu : uv lit `--project` depuis le dossier de l'environnement lui-même.
    dossier = Path(dossier).resolve()
    sortie = None
    for option in (["--offline"], []):
        sortie = _executer_uv(
            [commande, *option, "--project", str(dossier), "--quiet"], dossier, None
        )
        if sortie.returncode == 0:
            break
    assert sortie is not None
    return sortie


def verrouiller(dossier: Path) -> None:
    """Met `uv.lock` à jour avant tout : le dossier d'installation dépend de son contenu.

    Un `pyproject.toml` modifié donne ainsi un nouveau verrou, puis une nouvelle installation.
    """
    sortie = _uv_hors_ligne_d_abord("lock", dossier)
    if sortie.returncode != 0 and not (dossier / "uv.lock").is_file():
        raise ErreurEnvironnement(
            f"Les bibliothèques de l'environnement « {dossier.name} » ne se résolvent "
            f"pas :\n{sortie.stderr.strip()}"
        )


def preparer(dossier: Path) -> None:
    """Crée ou met à jour l'environnement Python d'un dossier d'environnement.

    Hors ligne d'abord (cache uv), internet ensuite. Lève `ErreurEnvironnement` si uv échoue.
    """
    verrouiller(dossier)
    sortie = _uv_hors_ligne_d_abord("sync", dossier)
    if sortie.returncode != 0:
        raise ErreurEnvironnement(
            f"L'environnement « {dossier.name} » ne s'installe pas :\n"
            f"{sortie.stderr.strip()}"
        )


# --- Appel ----------------------------------------------------------------------------------


def _racine_courante() -> Path:
    journal = _JOURNAL.get()
    if journal is not None:
        return journal.racine
    # Appel direct d'analyser() (Jupyter, tests) : le dossier du script appelant.
    cadre = sys._getframe(2)  # noqa: SLF001 - l'appelant d'executer_dans
    fichier = cadre.f_globals.get("__file__")
    return Path(fichier).resolve().parent if fichier else Path.cwd()


def executer_dans(environnement: str, fonction: str, /, **arguments: Any) -> Any:  # noqa: ANN401
    """Appelle `fonction` (« module:fonction ») de l'environnement complémentaire nommé.

    Les arguments et la valeur renvoyée passent d'un processus à l'autre : nombres, textes,
    listes, dictionnaires, chemins, dates, tableaux numpy, DataFrame, `SerieDICOM` (par le
    chemin du zip de ses fichiers). Une erreur dans l'environnement lève `ErreurEnvironnement`,
    avec la trace de l'autre processus.
    """
    module, separateur, nom_fonction = fonction.partition(":")
    if not separateur or not module or not nom_fonction:
        raise ErreurEnvironnement(
            f"Fonction {fonction!r} : écrire « module:fonction », par exemple « irm:snr »."
        )
    racine = _racine_courante()
    dossier = dossier_environnement(racine, environnement)
    verrouiller(dossier)
    tableaux: dict[str, Any] = {}
    demande = {
        "module": module,
        "fonction": nom_fonction,
        "arguments": _pont.encoder(arguments, tableaux, "arguments"),
        "_tableaux": tableaux,
    }
    with tempfile.TemporaryDirectory(prefix="medphysanalysis_pont_") as temporaire:
        echange = Path(temporaire)
        _pont.ecrire(echange, _pont.ENTREE, _pont.TABLEAUX_ENTREE, demande)
        sortie = _executer_uv(
            [
                "run",
                "--frozen",  # le verrou vient d'être mis à jour : on l'applique tel quel
                "--project",
                str(dossier),
                "--quiet",
                "python",
                "-I",  # isolé : ni PYTHONPATH, ni dossier courant, ni site utilisateur
                "-B",  # pas de __pycache__ (-I ignore PYTHONDONTWRITEBYTECODE)
                str(Path(_pont.__file__).resolve()),
                str(echange),
                str(dossier.resolve()),
            ],
            dossier,
            DELAI_S,
            repertoire=echange,
        )
        if not (echange / _pont.SORTIE).is_file():
            raise ErreurEnvironnement(
                f"L'environnement « {environnement} » n'a pas démarré "
                f"(code {sortie.returncode}) :\n{sortie.stderr.strip()}"
            )
        reponse, tableaux_sortie = _pont.lire(
            echange, _pont.SORTIE, _pont.TABLEAUX_SORTIE
        )
    if "erreur" in reponse:
        raise ErreurEnvironnement(
            f"Erreur dans l'environnement « {environnement} », fonction {fonction} :\n"
            f"{reponse['erreur']}"
        )
    journal = _JOURNAL.get()
    if journal is not None:
        journal.noter(environnement, dossier, reponse["python"], reponse["versions"])
    return _pont.decoder(reponse["resultat"], tableaux_sortie)


# --- Liste des environnements --------------------------------------------------------------


def lister_environnements(racine: Path) -> list[Path]:
    """Les dossiers d'environnement d'un dossier de scripts."""
    # Chemins absolus : uv lit `--project` depuis le dossier de l'environnement lui-même.
    base = (Path(racine) / DOSSIER_ENVIRONNEMENTS).resolve()
    if not base.is_dir():
        return []
    return [
        d
        for d in sorted(base.iterdir())
        if d.is_dir()
        and not d.name.startswith((".", "_"))
        and (d / "pyproject.toml").is_file()
    ]
