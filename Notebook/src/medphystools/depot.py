"""Dépôt Git d'une archive, géré avec dulwich : rien à installer, Git reste compatible.

Le dépôt n'est ouvert que le temps de chaque opération : sous Windows, un fichier resté
ouvert empêcherait de déplacer l'archive.
"""

import os
import threading
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from dulwich.object_store import iter_tree_contents, tree_lookup_path
from dulwich.objects import Commit
from dulwich.repo import Repo

from medphystools.disque import chemin_affichable, insister

CONTENU_GITIGNORE = """\
objets/
corbeille/
# Dossier de travail de MedPhysAnalysis : analyses pas encore enregistrées.
analyses_en_cours/
index.sqlite
index.sqlite-*
pages/*/pieces_jointes/
pages/*/brut/*
!pages/*/brut/*.csv
.*.tmp
"""

# Un verrou par dépôt, partagé par tous les objets qui l'ouvrent dans ce programme. Sous
# Windows, un fichier ouvert en lecture par un fil ne peut pas être remplacé par un autre :
# un commit échouerait si l'historique était relu au même moment.
_VERROUS_DEPOTS: dict[str, threading.RLock] = {}
_VERROU_REGISTRE = threading.Lock()


def _verrou_du_depot(chemin: str) -> threading.RLock:
    """Renvoie le verrou d'un dépôt, le même pour toutes les écritures de son chemin."""
    cle = os.path.normcase(os.path.abspath(chemin))
    with _VERROU_REGISTRE:
        return _VERROUS_DEPOTS.setdefault(cle, threading.RLock())


def _identite(auteur: str) -> bytes:
    """Construit l'identité Git d'un auteur, à partir de son seul nom."""
    nom = " ".join(auteur.replace("<", " ").replace(">", " ").split()) or "inconnu"
    return f"{nom} <auteur@medphystools.invalid>".encode()


def date_du_commit(commit: Commit) -> datetime:
    """Renvoie la date d'un commit, avec son fuseau horaire."""
    fuseau = timezone(timedelta(seconds=commit.commit_timezone))
    return datetime.fromtimestamp(commit.commit_time, tz=fuseau)


def auteur_du_commit(commit: Commit) -> str:
    """Renvoie le nom de l'auteur d'un commit, sans son adresse."""
    return commit.author.decode("utf-8").rsplit(" <", 1)[0]


def _lire_tete(depot: Repo) -> bytes:
    """Renvoie l'identifiant du dernier commit.

    Une archive a toujours au moins un commit. À l'instant où un autre logiciel en ajoute
    un, Windows peut refuser la lecture, que dulwich prend pour un dépôt vide : c'est un
    fichier occupé, à relire (`insister`).
    """
    try:
        return depot.head()
    except KeyError as erreur:
        raise PermissionError(
            "Le dernier commit de l'archive est illisible."
        ) from erreur


class Depot:
    """Le dépôt Git situé à la racine d'une archive."""

    def __init__(self, racine: Path) -> None:
        self.racine = racine
        # dulwich reçoit le chemin sans le préfixe `\\?\` des chemins longs : il y
        # ajoute des chemins relatifs écrits avec `/` (`refs/heads`, `pages/...`), que
        # Windows refuse derrière ce préfixe.
        self._chemin_git = chemin_affichable(racine)
        self._acces = _verrou_du_depot(self._chemin_git)
        self._verrou = threading.Lock()
        self._commits: list[Commit] = []
        self._tete_connue: bytes | None = None

    @contextmanager
    def _ouvrir(self) -> Iterator[Repo]:
        """Ouvre le dépôt, seul : aucune autre opération sur lui ne se fait en même temps."""
        with self._acces, Repo(self._chemin_git) as depot:
            yield depot

    @classmethod
    def initialiser(cls, racine: Path) -> "Depot":
        """Crée le dépôt et le configure pour rester relisible par Git sous Windows."""
        (racine / ".gitignore").write_bytes(CONTENU_GITIGNORE.encode("utf-8"))
        with Repo.init(chemin_affichable(racine)) as depot:
            configuration = depot.get_config()
            configuration.set((b"core",), b"autocrlf", False)
            configuration.set((b"core",), b"longpaths", True)
            configuration.write_to_path()
        return cls(racine)

    @insister
    def enregistrer(self, message: str, chemins: Iterable[str], auteur: str) -> str:
        """Crée un commit avec ces fichiers, relatifs à la racine, et renvoie son identifiant.

        Seuls les fichiers nommés entrent dans le commit. Un fichier disparu est retiré
        du dépôt.
        """
        fuseau = datetime.now().astimezone().utcoffset() or timedelta(0)
        decalage = int(fuseau.total_seconds())
        identite = _identite(auteur)
        with self._ouvrir() as depot:
            # Aucun script de .git/hooks n'est lancé : une archive copiée d'ailleurs ne
            # doit pas exécuter de code, et Windows ne lance aucun programme dans un
            # dossier de plus de 260 caractères.
            depot.hooks.clear()
            arbre = depot.get_worktree()
            arbre.stage(list(chemins))
            identifiant = arbre.commit(
                message=message.encode("utf-8"),
                author=identite,
                committer=identite,
                author_timezone=decalage,
                commit_timezone=decalage,
            )
        return identifiant.decode("ascii")

    @insister
    def tete(self) -> str:
        """Renvoie l'identifiant du dernier commit."""
        with self._ouvrir() as depot:
            return _lire_tete(depot).decode("ascii")

    @insister
    def commits(self) -> list[Commit]:
        """Renvoie tous les commits, du plus ancien au plus récent.

        Ils sont gardés en mémoire : seuls les nouveaux sont relus, car parcourir tout
        l'historique prend près d'une seconde sur quelques milliers de commits.
        """
        with self._verrou, self._ouvrir() as depot:
            tete = _lire_tete(depot)
            if tete == self._tete_connue:
                return list(self._commits)

            nouveaux: list[Commit] = []
            if self._tete_connue is not None:
                nouveaux = [
                    entree.commit
                    for entree in depot.get_walker(
                        include=[tete], exclude=[self._tete_connue]
                    )
                ][::-1]
            # L'historique doit prolonger celui qu'on connaît. Sinon, on relit tout.
            if nouveaux and nouveaux[0].parents == [self._tete_connue]:
                self._commits.extend(nouveaux)
            else:
                self._commits = [
                    entree.commit for entree in depot.get_walker(include=[tete])
                ][::-1]
            self._tete_connue = tete
            return list(self._commits)

    @insister
    def contenu(self, commit: str | bytes, chemin: str) -> bytes | None:
        """Renvoie un fichier tel qu'il était à un commit, ou None s'il n'existait pas."""
        identifiant = commit.encode("ascii") if isinstance(commit, str) else commit
        with self._ouvrir() as depot:
            try:
                arbre = depot[identifiant].tree
                _, objet = tree_lookup_path(
                    depot.object_store.__getitem__, arbre, chemin.encode("utf-8")
                )
            except KeyError:
                return None
            return depot[objet].data

    @insister
    def contenu_actuel(self, chemin: str) -> bytes | None:
        """Renvoie un fichier tel qu'il est dans le dernier commit."""
        with self._ouvrir() as depot:
            tete = _lire_tete(depot)
        return self.contenu(tete, chemin)

    @insister
    def fichiers_suivis(self, prefixe: str = "") -> dict[str, bytes]:
        """Renvoie le contenu des fichiers du dernier commit, éventuellement d'un dossier."""
        with self._ouvrir() as depot:
            arbre = depot[_lire_tete(depot)].tree
            return {
                entree.path.decode("utf-8"): depot[entree.sha].data
                for entree in iter_tree_contents(depot.object_store, arbre)
                if entree.path.decode("utf-8").startswith(prefixe)
            }
