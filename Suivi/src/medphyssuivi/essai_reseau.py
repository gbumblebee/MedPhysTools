"""Essai d'un partage réseau : vitesse de lecture, et verrou entre deux ordinateurs.

    uv run medphyssuivi-essai vitesse "Z:/un dossier du partage"
    uv run medphyssuivi-essai verrou "Z:/un dossier du partage"

L'essai n'écrit que des données fictives, dans un dossier à lui qu'il efface ensuite. Il ne
lit ni ne modifie aucun vrai cahier.
"""

import argparse
import contextlib
import json
import platform
import tempfile
import time
from collections.abc import Callable
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from medphystools import Archive
from medphystools.fichiers import empreinte_fichier
from medphystools.page import Page, PieceJointe, vers_json
from medphystools.verrou import ArchiveOccupee, VerrouEcriture, nommer_logiciel

from medphyssuivi.extraits import CacheExtraits
from medphyssuivi.series import lire_series

FICHIER_VERROU = ".essai_medphyssuivi.verrou"
MACHINES_VISEES = 20
OBJECTIF_LISTE = 10.0
OBJECTIF_TABLEAU = 2.0


def _dire(texte: str) -> None:
    print(texte, flush=True)  # noqa: T201 - outil en ligne de commande


# --- Vitesse --------------------------------------------------------------------------------


def creer_cahier_fictif(racine: Path, controles: int) -> Archive:
    """Un cahier de contrôles mensuels, avec deux analyses chacun, écrit directement."""
    archive = Archive.creer(racine, "Essai", "Essai", date(2016, 1, 1))
    debut = datetime(2016, 1, 1, tzinfo=timezone.utc)
    for rang in range(controles):
        quand = debut + timedelta(days=30 * rang)
        id_page = f"{quand:%Y-%m-%d}_essai_{rang:04d}"
        dossier = archive.racine / "pages" / id_page
        pieces = []
        for script in ("a", "b"):
            relatif = f"pieces_jointes/analyses/2026-01-01T00-00-00_{script}"
            (dossier / relatif).mkdir(parents=True)
            grandeurs = {
                f"g{i}": {"valeur": rang + i, "u": 1.0, "unite": "MBq"}
                for i in range(5)
            }
            for nom, contenu in {
                "analyse.json": {
                    "script": {"nom": script, "version": "1"},
                    "date_enregistrement": quand.isoformat(),
                },
                # Un vrai fichier contient aussi des graphes : même ordre de taille.
                "resultats.json": {"grandeurs": grandeurs, "graphes": "x" * 50_000},
            }.items():
                fichier = dossier / relatif / nom
                fichier.write_text(json.dumps(contenu), encoding="utf-8")
                pieces.append(
                    PieceJointe(
                        chemin=f"{relatif}/{nom}", empreinte=empreinte_fichier(fichier)
                    )
                )
        page = Page(
            id=id_page,
            titre="Contrôle fictif",
            date_mesure=quand,
            date_saisie=quand,
            auteur="Essai",
            pieces_jointes=tuple(pieces),
        )
        (dossier / "page.json").write_text(vers_json(page), encoding="utf-8")
    return archive


def _chronometrer(action: Callable[[], object]) -> float:
    debut = time.perf_counter()
    action()
    return time.perf_counter() - debut


def essayer_vitesse(dossier: Path, cahiers: int = 2, controles: int = 60) -> bool:
    """Mesure les trois lectures du suivi ; renvoie True si les objectifs sont tenus."""
    with (
        tempfile.TemporaryDirectory(dir=dossier, prefix="essai_medphyssuivi_") as essai,
        tempfile.TemporaryDirectory(prefix="medphyssuivi_cache_") as local,
    ):
        _dire(f"Écriture de {cahiers} cahiers fictifs de {controles} contrôles…")
        archives = [
            creer_cahier_fictif(Path(essai) / f"cahier_{rang}", controles)
            for rang in range(cahiers)
        ]
        cache = CacheExtraits(Path(local))
        _dire("Lecture…")

        def lire(rapide: bool) -> Callable[[], object]:
            return lambda: [lire_series(a, cache, rapide) for a in archives]

        premiere = _chronometrer(lire(rapide=False)) / cahiers
        tableau = _chronometrer(lire(rapide=False)) / cahiers
        liste = _chronometrer(lire(rapide=True)) / cahiers * MACHINES_VISEES
    reussi = liste <= OBJECTIF_LISTE and tableau <= OBJECTIF_TABLEAU
    _dire(
        f"\nPar machine de {controles} contrôles, ou pour {MACHINES_VISEES} machines :\n"
        f"  première lecture, une seule fois : {premiere:.2f} s par machine, "
        f"soit {premiere * MACHINES_VISEES:.0f} s pour {MACHINES_VISEES} machines\n"
        f"  ouvrir une machine déjà lue      : {tableau:.2f} s "
        f"(objectif : {OBJECTIF_TABLEAU:.0f} s)\n"
        f"  liste de {MACHINES_VISEES} machines déjà lues   : {liste:.2f} s "
        f"(objectif : {OBJECTIF_LISTE:.0f} s)\n"
        f"{'RÉUSSI : les objectifs sont tenus.' if reussi else 'ÉCHEC : trop lent.'}"
    )
    return reussi


# --- Verrou ---------------------------------------------------------------------------------


def essayer_verrou(dossier: Path, duree: float = 60.0) -> bool:
    """À lancer sur un PC, puis sur l'autre : le second doit être refusé.

    Le premier lancé garde le verrou pendant `duree` secondes.
    """
    chemin = dossier / FICHIER_VERROU
    verrou = VerrouEcriture(chemin, "Le verrou d'essai")
    note = _lire_note(chemin)
    _dire(f"Ce PC ({platform.node()}) demande le verrou…")
    try:
        with verrou.prendre():
            if note:
                _dire(
                    f"ÉCHEC : ce PC a obtenu le verrou alors que {_auteur(note)} semblait "
                    "le tenir. Si l'essai précédent a été interrompu, recommencer. Sinon, "
                    "ce partage ne sépare pas les deux PC : ne pas y écrire à plusieurs."
                )
                return False
            reussi = _tenir(chemin, duree)
        with contextlib.suppress(OSError):  # l'autre PC l'a peut-être encore ouvert
            chemin.unlink()
        return reussi
    except ArchiveOccupee:
        _dire(
            f"RÉUSSI : ce PC a été refusé, car le verrou est tenu par {_auteur(note)}."
        )
        if platform.node() in _auteur(_lire_note(chemin) or note):
            _dire("Attention : c'est le même PC. Refaire l'essai depuis un autre.")
        return True
    except OSError as erreur:
        _dire(f"ÉCHEC : ce partage ne gère pas les verrous ({erreur}).")
        return False


def _tenir(chemin: Path, duree: float) -> bool:
    _dire(
        f"Ce PC tient le verrou pendant {duree:.0f} s. Lancer maintenant la même commande "
        "sur l'autre PC : il doit afficher RÉUSSI."
    )
    mienne = _lire_note(chemin)
    limite = time.monotonic() + duree
    while time.monotonic() < limite:
        time.sleep(min(0.5, duree))
        actuelle = _lire_note(chemin)
        if actuelle != mienne:
            _dire(
                "ÉCHEC : l'autre PC a pris le verrou en même temps que celui-ci. "
                "Ne pas écrire à plusieurs sur ce partage."
            )
            return False
    _dire("Terminé. Le résultat est celui affiché par l'autre PC.")
    return True


def _lire_note(chemin: Path) -> str:
    try:
        return chemin.read_text(encoding="utf-8")
    except (OSError, ValueError):
        return ""


def _auteur(note: str) -> str:
    try:
        return f"l'ordinateur {json.loads(note)['ordinateur']}"
    except (ValueError, KeyError, TypeError):
        return "un autre ordinateur"


# --- Commande -------------------------------------------------------------------------------


def main(arguments: list[str] | None = None) -> int:
    analyseur = argparse.ArgumentParser(
        prog="medphyssuivi-essai",
        description="Essaie un partage réseau, avec des données fictives.",
    )
    analyseur.add_argument("essai", choices=("vitesse", "verrou"))
    analyseur.add_argument("dossier", type=Path, help="un dossier du partage")
    choix = analyseur.parse_args(arguments)
    if not choix.dossier.is_dir():
        _dire(f"« {choix.dossier} » n'est pas un dossier accessible.")
        return 2
    nommer_logiciel("MedPhysSuivi")
    essai = essayer_vitesse if choix.essai == "vitesse" else essayer_verrou
    return 0 if essai(choix.dossier) else 1
