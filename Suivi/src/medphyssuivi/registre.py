"""Registre des machines : la liste des cahiers à suivre, dans un fichier TOML.

Le fichier est en général sur un partage réseau et se modifie aussi à la main. Une entrée
fausse est donc expliquée sans empêcher les autres, et une modification faite d'ici garde
tout le reste du fichier : commentaires, ordre et entrées à corriger.
"""

import os
import re
import threading
import tomllib
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import tomlkit
from medphystools import Archive
from medphystools.archive import (
    ArchiveIntrouvable,
    ArchiveInvalide,
    FormatNonPrisEnCharge,
)
from medphystools.disque import ecrire_atomique, insister
from medphystools.page import MOTIF_MACHINE
from medphystools.verrou import VerrouEcriture

VERSION_REGISTRE = 1
_CHAMPS_OBLIGATOIRES = ("nom", "service", "cahier")
_CHAMPS = (*_CHAMPS_OBLIGATOIRES, "identifiant")


class RegistreIllisible(ValueError):
    """Le registre est absent, abîmé, ou d'une version que ce logiciel ne connaît pas."""


class RegistreRefuse(ValueError):
    """La modification demandée donnerait un registre faux."""


@dataclass(frozen=True)
class Machine:
    """Une machine du site et son cahier.

    `cahier` est le chemin tel qu'il est écrit : relatif au dossier du registre, ou absolu.
    `identifiant` suit le format du Notebook et sert à vérifier que c'est le bon cahier.
    """

    nom: str
    service: str
    cahier: str
    identifiant: str | None = None


@dataclass(frozen=True)
class EntreeRefusee:
    """Une entrée du registre à corriger, avec sa position (à partir de 1) et la raison."""

    position: int
    nom: str
    raison: str


@dataclass(frozen=True)
class Registre:
    """Un registre relu : ses machines, et les entrées qui n'ont pas pu être comprises."""

    chemin: Path
    site: str
    machines: tuple[Machine, ...] = ()
    refusees: tuple[EntreeRefusee, ...] = ()

    def chemin_cahier(self, machine: Machine) -> Path:
        """Où se trouve le cahier d'une machine."""
        return _emplacement(self.chemin, machine.cahier)


@dataclass(frozen=True)
class EtatCahier:
    """Ce que donne l'ouverture d'un cahier. `probleme` est vide si tout va bien.

    Un cahier peut s'ouvrir et poser problème, s'il ne déclare pas la machine attendue.
    """

    archive: Archive | None
    probleme: str = ""


# --- Lecture --------------------------------------------------------------------------------


def _emplacement(chemin_registre: Path, cahier: str) -> Path:
    dossier = Path(os.path.abspath(chemin_registre)).parent
    return Path(os.path.normpath(dossier / cahier))


@insister
def _lire_texte(chemin: Path) -> str:
    # Le Bloc-notes de Windows peut ajouter une marque au début du fichier (utf-8-sig).
    return chemin.read_text(encoding="utf-8-sig")


def _lire_contenu(chemin: Path) -> tuple[str, dict[str, object]]:
    """Renvoie le texte du registre et son contenu, une fois sa version vérifiée."""
    try:
        texte = _lire_texte(chemin)
        contenu = tomllib.loads(texte)
    except FileNotFoundError as erreur:
        raise RegistreIllisible(f"Registre introuvable : « {chemin} ».") from erreur
    except OSError as erreur:
        raise RegistreIllisible(
            f"Registre « {chemin} » impossible à ouvrir : {erreur.strerror or erreur}."
        ) from erreur
    except UnicodeDecodeError as erreur:
        raise RegistreIllisible(
            f"Registre « {chemin} » illisible : l'enregistrer en UTF-8."
        ) from erreur
    except tomllib.TOMLDecodeError as erreur:
        conseil = (
            " Écrire les chemins avec des « / », ou entre apostrophes."
            if "\\" in texte
            else ""
        )
        raise RegistreIllisible(
            f"Registre « {chemin} » mal écrit : {erreur}.{conseil}"
        ) from erreur

    version = contenu.get("version")
    if type(version) is not int or version < 1:
        raise RegistreIllisible(
            f"« {chemin} » n'est pas un registre de machines : « version = 1 » manque."
        )
    if version > VERSION_REGISTRE:
        raise RegistreIllisible(
            f"Registre de version {version}, mais ce logiciel lit jusqu'à la version "
            f"{VERSION_REGISTRE} : mettre à jour MedPhysSuivi."
        )
    if not isinstance(contenu.get("machine", []), list):
        raise RegistreIllisible(
            f"Registre « {chemin} » mal écrit : chaque machine commence par [[machine]], "
            "avec deux crochets."
        )
    return texte, contenu


def _lire_machine(entree: object) -> Machine:
    """Vérifie une entrée. Lève `ValueError` avec toutes ses erreurs."""
    if not isinstance(entree, dict):
        raise ValueError("ce n'est pas une description de machine")
    erreurs = [
        f"« {champ} » manque"
        for champ in _CHAMPS_OBLIGATOIRES
        if champ not in entree or entree[champ] == ""
    ]
    erreurs += [f"« {champ} » est inconnu" for champ in entree if champ not in _CHAMPS]
    valeurs: dict[str, str] = {}
    for champ in _CHAMPS:
        valeur = entree.get(champ, "")
        if not isinstance(valeur, str):
            erreurs.append(f"« {champ} » doit être un texte entre guillemets")
        elif valeur.strip():
            valeurs[champ] = valeur.strip()
        elif valeur:
            erreurs.append(f"« {champ} » est vide")
    identifiant = valeurs.get("identifiant")
    if identifiant is not None and not re.fullmatch(MOTIF_MACHINE, identifiant):
        erreurs.append(
            f"l'identifiant « {identifiant} » n'a pas la forme "
            "site.service.modalite.fabricant-modele.numero-serie"
        )
    if erreurs:
        raise ValueError(" ; ".join(erreurs))
    return Machine(**valeurs)


def lire_registre(chemin: str | Path) -> Registre:
    """Relit un registre. Lève `RegistreIllisible` si le fichier entier est inutilisable.

    Une entrée fausse va dans `refusees`. Deux machines ne partagent ni leur nom, ni leur
    cahier : la première est gardée, l'autre refusée.
    """
    chemin = Path(chemin)
    _, contenu = _lire_contenu(chemin)
    machines: list[Machine] = []
    refusees: list[EntreeRefusee] = []
    noms: dict[str, str] = {}
    cahiers: dict[str, str] = {}
    for position, entree in enumerate(contenu.get("machine", []), start=1):
        nom = entree.get("nom") if isinstance(entree, dict) else None
        try:
            machine = _lire_machine(entree)
            cle_nom = machine.nom.casefold()
            cle_cahier = os.path.normcase(_emplacement(chemin, machine.cahier))
            if cle_nom in noms:
                raise ValueError("ce nom est déjà celui d'une autre machine")
            if cle_cahier in cahiers:
                raise ValueError(
                    f"son cahier est déjà celui de « {cahiers[cle_cahier]} » : "
                    "un cahier par machine"
                )
        except ValueError as erreur:
            texte = nom if isinstance(nom, str) else ""
            refusees.append(EntreeRefusee(position, texte, str(erreur)))
            continue
        noms[cle_nom] = cahiers[cle_cahier] = machine.nom
        machines.append(machine)
    site = contenu.get("site")
    return Registre(
        chemin=chemin,
        site=site if isinstance(site, str) else "",
        machines=tuple(machines),
        refusees=tuple(refusees),
    )


def examiner_cahier(registre: Registre, machine: Machine) -> EtatCahier:
    """Ouvre le cahier d'une machine, sans rien y écrire, et explique ce qui l'empêche."""
    chemin = registre.chemin_cahier(machine)
    try:
        if not chemin.is_dir():
            return EtatCahier(None, f"Cahier introuvable : « {chemin} ».")
        archive = Archive(chemin)
    except (ArchiveIntrouvable, ArchiveInvalide, FormatNonPrisEnCharge) as erreur:
        return EtatCahier(None, str(erreur))
    except OSError as erreur:
        return EtatCahier(
            None,
            f"Cahier « {chemin} » impossible à ouvrir : {erreur.strerror or erreur}.",
        )
    attendu = machine.identifiant
    if attendu is not None and attendu not in archive.configuration.machines:
        return EtatCahier(
            archive,
            f"Le cahier « {chemin} » ne déclare pas la machine « {attendu} » : son chemin "
            "désigne sans doute un autre cahier.",
        )
    return EtatCahier(archive)


# --- Écriture -------------------------------------------------------------------------------

_VERROUS: dict[str, VerrouEcriture] = {}
_ACCES_VERROUS = threading.Lock()


def _verrou(chemin: Path) -> VerrouEcriture:
    """Le verrou du registre, dans un fichier voisin : deux PC peuvent le modifier."""
    cle = os.path.normcase(os.path.abspath(chemin))
    with _ACCES_VERROUS:
        if cle not in _VERROUS:
            _VERROUS[cle] = VerrouEcriture(
                chemin.with_name(f".{chemin.name}.verrou"), "Le registre des machines"
            )
        return _VERROUS[cle]


def creer_registre(chemin: str | Path, site: str) -> Registre:
    """Crée un registre sans machine. Refuse de remplacer un fichier existant."""
    chemin = Path(chemin)
    with _verrou(chemin).prendre():
        if chemin.exists():
            raise FileExistsError(f"« {chemin} » existe déjà.")
        document = tomlkit.document()
        document["version"] = VERSION_REGISTRE
        document["site"] = site
        ecrire_atomique(chemin, tomlkit.dumps(document))
    return lire_registre(chemin)


def cahier_relatif(chemin_registre: str | Path, cahier: str | Path) -> str:
    """Écrit le chemin d'un cahier pour le registre : relatif si c'est possible.

    Le partage réseau n'a pas la même lettre sur tous les PC. Un cahier d'un autre disque
    garde son chemin absolu.
    """
    absolu = Path(os.path.abspath(cahier))
    try:
        relatif = os.path.relpath(absolu, Path(os.path.abspath(chemin_registre)).parent)
    except ValueError:  # Sous Windows, deux disques différents.
        return absolu.as_posix()
    return Path(relatif).as_posix()


def _modifier(
    chemin: Path, changement: Callable[[tomlkit.items.AoT, Registre], None]
) -> Registre:
    """Relit le registre, applique un changement aux entrées, vérifie, puis écrit."""
    with _verrou(chemin).prendre():
        avant = lire_registre(chemin)
        texte, _ = _lire_contenu(chemin)
        document = tomlkit.parse(texte)
        if not isinstance(document.get("machine"), tomlkit.items.AoT):
            document["machine"] = tomlkit.aot()
        changement(document["machine"], avant)
        # Vérifié avant de remplacer le fichier : il ne doit jamais devenir illisible.
        nouveau = tomlkit.dumps(document)
        tomllib.loads(nouveau)
        ecrire_atomique(chemin, nouveau)
        return lire_registre(chemin)


def _verifier_nouvelle(
    machine: Machine, registre: Registre, sauf: Machine | None = None
) -> None:
    """Refuse une machine qui ne se relirait pas, ou en double avec une autre."""
    try:
        _lire_machine(_en_champs(machine))
    except ValueError as erreur:
        raise RegistreRefuse(f"Machine « {machine.nom} » : {erreur}.") from erreur
    emplacement = os.path.normcase(registre.chemin_cahier(machine))
    for autre in registre.machines:
        if autre == sauf:
            continue
        if autre.nom.casefold() == machine.nom.strip().casefold():
            raise RegistreRefuse(f"La machine « {autre.nom} » existe déjà.")
        if os.path.normcase(registre.chemin_cahier(autre)) == emplacement:
            raise RegistreRefuse(
                f"Ce cahier est déjà celui de « {autre.nom} » : un cahier par machine."
            )


def _en_champs(machine: Machine) -> dict[str, str]:
    champs = {
        "nom": machine.nom,
        "service": machine.service,
        "identifiant": machine.identifiant,
        "cahier": machine.cahier,
    }
    return {champ: valeur for champ, valeur in champs.items() if valeur is not None}


def _position(entrees: tomlkit.items.AoT, machine: Machine) -> int:
    """Retrouve une machine dans le fichier, telle qu'elle a été lue."""
    for position, entree in enumerate(entrees):
        try:
            if _lire_machine(entree.unwrap()) == machine:
                return position
        except ValueError:
            continue
    raise RegistreRefuse(
        f"La machine « {machine.nom} » a été modifiée ou retirée entre-temps : "
        "relire le registre."
    )


def ajouter_machine(chemin: str | Path, machine: Machine) -> Registre:
    """Ajoute une machine à la fin du registre et renvoie le registre relu."""

    def ajouter(entrees: tomlkit.items.AoT, registre: Registre) -> None:
        _verifier_nouvelle(machine, registre)
        entree = tomlkit.table()
        entree.update(_en_champs(machine))
        entree.trivia.indent = "\n"  # Une ligne vide avant, pour la lecture à la main.
        entrees.append(entree)

    return _modifier(Path(chemin), ajouter)


def modifier_machine(
    chemin: str | Path, ancienne: Machine, nouvelle: Machine
) -> Registre:
    """Remplace une machine, à sa place. `ancienne` est la machine telle qu'elle a été lue."""

    def modifier(entrees: tomlkit.items.AoT, registre: Registre) -> None:
        entree = entrees[_position(entrees, ancienne)]
        _verifier_nouvelle(nouvelle, registre, sauf=ancienne)
        champs = _en_champs(nouvelle)
        for champ in _CHAMPS:
            if champ in champs and entree.get(champ) != champs[champ]:
                entree[champ] = champs[champ]
            elif champ not in champs and champ in entree:
                del entree[champ]

    return _modifier(Path(chemin), modifier)


def retirer_machine(chemin: str | Path, machine: Machine) -> Registre:
    """Retire une machine du registre. Son cahier n'est pas touché."""

    def retirer(entrees: tomlkit.items.AoT, _registre: Registre) -> None:
        del entrees[_position(entrees, machine)]

    return _modifier(Path(chemin), retirer)
