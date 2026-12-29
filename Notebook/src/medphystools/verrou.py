"""Verrou d'écriture d'une archive, partagé entre logiciels et entre ordinateurs.

MedPhysNotebook, MedPhysAnalysis et MedPhysSuivi peuvent être ouverts sur la même archive,
sur un ou plusieurs PC. Une seule écriture se fait à la fois : le verrou est posé par le
système sur un octet du fichier `objets/.verrou_ecriture`, y compris sur un partage réseau.
Le système le libère lui-même si le logiciel s'arrête brutalement : il ne reste donc jamais
de verrou abandonné à effacer. Le fichier dit seulement qui écrit, pour l'expliquer aux autres.
"""

import errno
import getpass
import json
import os
import platform
import random
import sys
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from medphystools.disque import chemin_affichable

if sys.platform == "win32":
    import msvcrt
else:
    import fcntl

DELAI_ATTENTE = 10.0
# Irrégulière, pour ne pas toujours retomber pendant l'écriture d'un autre.
_PAUSES = (0.005, 0.04)
# L'octet verrouillé est loin du texte : sous Windows, un octet verrouillé est illisible.
_POSITION = 1 << 30
_DEJA_PRIS = {errno.EACCES, errno.EAGAIN, errno.EDEADLK}

_logiciel = Path(sys.argv[0]).stem if sys.argv and sys.argv[0] else "python"


class ArchiveOccupee(OSError):
    """Un autre logiciel écrit dans l'archive, et n'a pas fini dans le délai d'attente."""


def nommer_logiciel(nom: str) -> None:
    """Donne le nom que les autres logiciels liront s'ils doivent attendre celui-ci."""
    global _logiciel  # noqa: PLW0603 - un seul nom par programme
    _logiciel = nom


def _essayer(descripteur: int) -> bool:
    """Tente de prendre le verrou du système, sans attendre."""
    try:
        if sys.platform == "win32":
            os.lseek(descripteur, _POSITION, os.SEEK_SET)
            msvcrt.locking(descripteur, msvcrt.LK_NBLCK, 1)
        else:
            fcntl.lockf(descripteur, fcntl.LOCK_EX | fcntl.LOCK_NB, 1, _POSITION)
    except OSError as erreur:
        if erreur.errno in _DEJA_PRIS:
            return False
        raise
    return True


def _rendre(descripteur: int) -> None:
    if sys.platform == "win32":
        os.lseek(descripteur, _POSITION, os.SEEK_SET)
        msvcrt.locking(descripteur, msvcrt.LK_UNLCK, 1)
    else:
        fcntl.lockf(descripteur, fcntl.LOCK_UN, 1, _POSITION)


def _utilisateur() -> str:
    try:
        return getpass.getuser()
    except (OSError, KeyError, ImportError):
        return "utilisateur inconnu"


class VerrouEcriture:
    """Le verrou d'une archive. Le même fil peut le prendre plusieurs fois de suite."""

    def __init__(self, chemin: Path, sujet: str = "L'archive") -> None:
        """`sujet` nomme, dans les messages, ce que protège le verrou."""
        self.chemin = chemin
        self.sujet = sujet
        # Entre les fils de ce programme ; le verrou du système sépare les programmes.
        self._fils = threading.RLock()
        self._niveau = 0

    @contextmanager
    def prendre(self) -> Iterator[None]:
        """Réserve l'archive. Lève `ArchiveOccupee` si un autre logiciel la garde trop."""
        with self._fils:
            if self._niveau:
                self._niveau += 1
                try:
                    yield
                finally:
                    self._niveau -= 1
                return
            # Le fichier n'est ouvert que le temps d'écrire : ouvert en permanence, il
            # empêcherait de déplacer l'archive sous Windows.
            self.chemin.parent.mkdir(exist_ok=True)
            options = os.O_RDWR | os.O_CREAT | getattr(os, "O_BINARY", 0)
            descripteur = os.open(self.chemin, options, 0o666)
            try:
                self._attendre(descripteur)
                self._niveau = 1
                try:
                    self._noter(descripteur, self._description())
                    yield
                finally:
                    self._niveau = 0
                    self._noter(descripteur, "")
                    _rendre(descripteur)
            finally:
                os.close(descripteur)

    def _attendre(self, descripteur: int) -> None:
        limite = time.monotonic() + DELAI_ATTENTE
        while not _essayer(descripteur):
            if time.monotonic() >= limite:
                raise ArchiveOccupee(
                    f"{self.sujet} est en cours d'écriture par {self.detenteur()}. Rien n'a "
                    "été enregistré : attendre la fin de cette écriture, puis réessayer."
                )
            time.sleep(random.uniform(*_PAUSES))

    @staticmethod
    def _description() -> str:
        return json.dumps(
            {
                "logiciel": _logiciel,
                "ordinateur": platform.node(),
                "utilisateur": _utilisateur(),
                "depuis": datetime.now().astimezone().isoformat(timespec="seconds"),
            },
            ensure_ascii=False,
        )

    @staticmethod
    def _noter(descripteur: int, texte: str) -> None:
        """Écrit qui tient le verrou. Purement informatif : un échec ne bloque rien."""
        try:
            os.ftruncate(descripteur, 0)
            os.lseek(descripteur, 0, os.SEEK_SET)
            os.write(descripteur, texte.encode("utf-8"))
        except OSError:
            pass

    def detenteur(self) -> str:
        """Décrit le logiciel qui écrit, pour un message."""
        try:
            infos = json.loads(self.chemin.read_text(encoding="utf-8"))
            depuis = datetime.fromisoformat(infos["depuis"])
            return (
                f"{infos['logiciel']}, sur l'ordinateur {infos['ordinateur']} "
                f"({infos['utilisateur']}), depuis le {depuis:%d/%m/%Y à %H:%M:%S}"
            )
        except (OSError, ValueError, KeyError, TypeError):
            return "un autre logiciel"


_VERROUS: dict[str, VerrouEcriture] = {}
_REGISTRE = threading.Lock()


def verrou_de_l_archive(racine: Path) -> VerrouEcriture:
    """Le verrou d'une archive, le même pour tous les objets qui l'ouvrent ici."""
    cle = os.path.normcase(os.path.abspath(chemin_affichable(racine)))
    with _REGISTRE:
        if cle not in _VERROUS:
            _VERROUS[cle] = VerrouEcriture(racine / "objets" / ".verrou_ecriture")
        return _VERROUS[cle]
