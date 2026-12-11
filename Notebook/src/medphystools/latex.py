"""Export de valeurs, de tableaux et de figures vers un rapport LaTeX, sans recopie à la main.

Usage :

    from medphystools.latex import RapportLatex

    r = RapportLatex()                               # racine : le dossier du script
    r.valeur("activite", p.mesures["activite"])      # une mesure du cahier de labo
    r.valeur("contraste_1", 0.82, 0.03)              # valeur et U (k = 2 par défaut)
    r.valeur("uniformite", g)                        # un gummy de Metrolopy
    r.tableau("lineairite", df)                      # DataFrame : X et u_X
    r.tableau("decroissance", "decroissance", page=p)  # un tableau du cahier
    r.figure("profil", "figures/profil.pdf", legende="Profil central")
    r.page(p, prefixe="lin")                         # tous les scalaires et tableaux
    r.ecrire("rapport/valeurs.tex", rapport="rapport/rapport.tex")

Dans le rapport, après `\\input{valeurs}` dans le préambule : `\\mptval{activite}`,
`\\mpttab{lineairite}`, `\\mptfigure{profil}`, `\\mptconforme{contraste_1}{>=}{0.7}`,
`\\mptsources`. Voir `docs/tutoriel/rapport_latex.md`.

Le fichier écrit garde l'incertitude-type u de chaque valeur : LaTeX calcule U = k·u et
l'arrondit (2 chiffres significatifs) au moment de l'écrire, pour le k choisi dans le
rapport. Chaque export dit ce qui a changé depuis le précédent, et quelles clés du rapport
n'existent plus.
"""

from __future__ import annotations

import getpass
import hashlib
import inspect
import json
import math
import os
import platform
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from importlib import metadata, resources
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from medphystools.dates import afficher_date
from medphystools.disque import chemin_affichable
from medphystools.incertitudes import etablir_budget
from medphystools.lecture import MesureLue, PageLue
from medphystools.page import GrandeurDerivee, Indicateur, Scalaire, Tableau

_MOTIF_CLE = re.compile(r"^[A-Za-z0-9_.\-]+$")
_PAQUET = Path(__file__).resolve().parent
_COMMANDES = (
    "mptval",
    "mpttab",
    "mptchemin",
    "mptfigure",
    "mptlegende",
    "mptconforme",
    "mptstatut",
    "mptconformeentre",
    "mptstatutentre",
)
_USAGE = re.compile(
    r"\\(" + "|".join(_COMMANDES) + r")\s*(?:\[[^\]]*\])?\s*\{([^{}]*)\}"
)
_DEFINITION = re.compile(r"\\mptdef(?:val|texte|tab|fig)\{([^{}]*)\}")
_INCLUSION = re.compile(r"\\(?:input|include)\{([^{}]*)\}")
_SPECIAUX = {
    "\\": r"\textbackslash{}",
    "&": r"\&",
    "%": r"\%",
    "$": r"\$",
    "#": r"\#",
    "_": r"\_",
    "{": r"\{",
    "}": r"\}",
    "~": r"\textasciitilde{}",
    "^": r"\textasciicircum{}",
}


def echapper(texte: str) -> str:
    """Rend un texte sûr pour LaTeX : ses caractères spéciaux s'impriment tels quels."""
    return "".join(_SPECIAUX.get(c, c) for c in str(texte))


def _chemin_latex(chemin: str | Path) -> str:
    """Un chemin écrit avec des / : LaTeX les comprend sous Windows comme sous Linux."""
    return str(chemin).replace("\\", "/")


def _chemin_imprime(chemin: str | Path) -> str:
    """Un chemin à imprimer dans le rapport : il peut se couper après chaque /."""
    return (
        r"\texttt{"
        + echapper(_chemin_latex(chemin)).replace("/", r"/\allowbreak{}")
        + "}"
    )


def _date(date: datetime) -> str:
    """Une date de rapport : jour et heure, dans le fuseau de l'ordinateur."""
    return date.astimezone().strftime("%d/%m/%Y à %H:%M")


def _nombre(valeur: float) -> str:
    return repr(float(valeur))


def _verifier_cle(cle: str) -> str:
    if not _MOTIF_CLE.match(cle):
        raise ValueError(
            f"Clé « {cle} » invalide : lettres sans accent, chiffres, _, . et - seulement."
        )
    return cle


# --- Sources : d'où viennent les données --------------------------------------------------


@dataclass(frozen=True)
class SourcePrimaire:
    """Une page du cahier de labo d'où vient au moins une donnée du rapport."""

    archive: str
    chemin_archive: str
    page: str
    titre: str
    statut: str
    creee_le: datetime
    modifiee_le: datetime
    version: str
    dossier: str

    @classmethod
    def depuis(cls, page: PageLue) -> SourcePrimaire:
        historique = page.historique()
        return cls(
            page.archive.configuration.nom,
            str(page.archive.racine),
            page.id,
            page.titre,
            page.statut,
            page.creee_le,
            page.modifiee_le,
            historique[-1].commit[:10] if historique else "",
            str(page.dossier),
        )

    def en_latex(self) -> str:
        return (
            f"Cahier de labo « {echapper(self.archive)} » "
            f"({_chemin_imprime(self.chemin_archive)}) : "
            f"page « {echapper(self.titre)} » (\\texttt{{{echapper(self.page)}}}), "
            f"{echapper(self.statut)}, créée le {_date(self.creee_le)}, "
            f"modifiée le {_date(self.modifiee_le)} "
            f"(version {echapper(self.version)}), dossier "
            f"{_chemin_imprime(self.dossier)}"
        )

    def en_commentaire(self) -> str:
        return (
            f"{self.archive} ({self.chemin_archive}) | page {self.page} « {self.titre} » "
            f"| {self.statut} | créée {self.creee_le.isoformat()} | modifiée "
            f"{self.modifiee_le.isoformat()} | version {self.version} | {self.dossier}"
        )


@dataclass(frozen=True)
class Traitement:
    """Le script ou le notebook qui a produit l'export."""

    chemin: str | None
    empreinte: str | None
    execute_le: datetime
    utilisateur: str
    machine: str
    version: str
    python: str

    def en_latex(self) -> str:
        if self.chemin is None:
            origine = "Session Python interactive"
        else:
            origine = f"Script {_chemin_imprime(self.chemin)}"
        empreinte = (
            f", empreinte SHA-256 {self.empreinte[:12]}" if self.empreinte else ""
        )
        return (
            f"{origine}, exécuté le {_date(self.execute_le)} "
            f"par {echapper(self.utilisateur)} sur {echapper(self.machine)}{empreinte}, "
            f"MedPhysTools {echapper(self.version)}"
        )


def _version() -> str:
    try:
        return metadata.version("medphystools")
    except metadata.PackageNotFoundError:
        return "inconnue"


def _carnet_jupyter() -> Path | None:
    """Le chemin du notebook Jupyter en cours, quand Jupyter ou VS Code le donnent."""
    nom = os.environ.get("JPY_SESSION_NAME")
    if nom and nom.endswith(".ipynb"):
        return Path(nom)
    try:
        from IPython import get_ipython  # noqa: PLC0415
    except ImportError:
        return None
    ipython = get_ipython()
    if ipython is not None:
        chemin = ipython.user_ns.get("__vsc_ipynb_file__")
        if chemin:
            return Path(chemin)
    return None


def _script_appelant() -> Path | None:
    """Le fichier qui a créé le rapport : le premier hors de MedPhysTools dans la pile."""
    for cadre in inspect.stack()[1:]:
        nom = cadre.filename
        if nom.startswith("<") or Path(nom).resolve().is_relative_to(_PAQUET):
            continue
        if "ipykernel_" in nom or "ipython-input" in nom:
            return _carnet_jupyter()
        return Path(nom).resolve()
    return None


def _empreinte_fichier(chemin: Path) -> str | None:
    try:
        return hashlib.sha256(chemin.read_bytes()).hexdigest()
    except OSError:
        return None


# --- Ce qu'on exporte ---------------------------------------------------------------------


@dataclass
class _Valeur:
    cle: str
    x: float
    u: float | None
    unite: str
    source: str | None
    description: str = ""


@dataclass
class _Texte:
    cle: str
    texte: str
    source: str | None


@dataclass
class _Colonne:
    nom: str
    unite: str
    valeurs: list[Any]
    incertitudes: list[float] | None
    texte: bool


@dataclass
class _Tableau:
    cle: str
    colonnes: list[_Colonne]
    legende: str
    sources: list[str]


@dataclass
class _Figure:
    cle: str
    chemin: str
    absolu: Path
    extension: str
    legende: str
    source: str | None


def _est_gummy(objet: object) -> bool:
    return type(objet).__module__.split(".")[0] == "metrolopy" and hasattr(objet, "x")


def _est_gtc(objet: object) -> bool:
    return type(objet).__module__.split(".")[0] == "GTC" and hasattr(objet, "u")


def _unite_metrolopy(objet: object) -> str:
    texte = str(getattr(objet, "unit", "") or "").strip()
    return "1" if texte in ("", "one", "1") else texte


@dataclass
class BilanExport:
    """Ce qu'un export a écrit, et ce qui mérite l'attention avant de compiler."""

    chemin: Path
    nouvelles: list[str] = field(default_factory=list)
    modifiees: list[str] = field(default_factory=list)
    retirees: list[str] = field(default_factory=list)
    cles_inconnues: list[str] = field(default_factory=list)
    avertissements: list[str] = field(default_factory=list)

    @property
    def a_verifier(self) -> bool:
        return bool(
            self.modifiees
            or self.retirees
            or self.cles_inconnues
            or self.avertissements
        )

    def __str__(self) -> str:
        lignes = [f"Valeurs écrites dans {self.chemin}."]
        if self.nouvelles:
            lignes.append(f"Nouvelles clés : {', '.join(self.nouvelles)}.")
        if self.modifiees:
            lignes.append(
                f"Modifiées depuis le dernier export : {', '.join(self.modifiees)}."
            )
        if self.retirees:
            lignes.append(
                f"Retirées depuis le dernier export : {', '.join(self.retirees)}."
            )
        if self.cles_inconnues:
            lignes.append(
                "Utilisées dans le rapport mais définies nulle part : "
                f"{', '.join(self.cles_inconnues)}."
            )
        lignes.extend(self.avertissements)
        return "\n".join(lignes)

    __repr__ = __str__


class RapportLatex:
    """Rassemble les résultats d'un post-traitement et les écrit en commandes LaTeX.

    `racine` est le dossier par rapport auquel les chemins des figures sont donnés : par
    défaut, celui du script ou du notebook qui crée le rapport. Dans le fichier LaTeX, elle
    devient la commande `\\mptracine`, qu'il suffit de redéfinir si le dossier change.
    """

    def __init__(
        self, racine: str | Path | None = None, script: str | Path | None = None
    ) -> None:
        self.script = (
            Path(script).resolve() if script is not None else _script_appelant()
        )
        if racine is not None:
            self.racine = Path(racine).resolve()
        elif self.script is not None:
            self.racine = self.script.parent
        else:
            self.racine = Path.cwd().resolve()
        self._elements: dict[str, _Valeur | _Texte | _Tableau | _Figure] = {}
        self._sources: dict[str, SourcePrimaire] = {}

    # --- Sources --------------------------------------------------------------------------

    def _noter_source(self, page: PageLue | None) -> str | None:
        if page is None:
            return None
        cle = f"{page.archive.racine}|{page.id}"
        if cle not in self._sources:
            self._sources[cle] = SourcePrimaire.depuis(page)
        return cle

    def _ranger(self, element: _Valeur | _Texte | _Tableau | _Figure) -> None:
        _verifier_cle(element.cle)
        if element.cle in self._elements:
            raise ValueError(
                f"La clé « {element.cle} » est déjà utilisée dans ce rapport."
            )
        self._elements[element.cle] = element

    # --- Valeurs --------------------------------------------------------------------------

    def valeur(
        self,
        cle: str,
        valeur: Any,  # noqa: ANN401 - plusieurs formats, reconnus ici
        incertitude: float | None = None,
        unite: str | None = None,
        k: float = 2.0,
        page: PageLue | None = None,
        description: str = "",
    ) -> None:
        """Ajoute une valeur, avec son incertitude et son unité.

        `valeur` peut être :
        - une mesure du cahier (`p.mesures["activite"]`), avec sa page d'origine ;
        - un `gummy` de Metrolopy, ou une grandeur de GTC ;
        - un nombre, avec `incertitude` élargie au facteur `k` (2 par défaut) ;
        - un couple (valeur, incertitude) ;
        - un texte, écrit tel quel.

        `unite` convertit une mesure du cahier, et donne l'unité d'un nombre.
        """
        origine = page
        if isinstance(valeur, str):
            self._ranger(_Texte(cle, valeur, self._noter_source(origine)))
            return
        if (
            isinstance(valeur, (tuple, list))
            and len(valeur) == 2
            and incertitude is None
        ):
            valeur, incertitude = valeur
        if isinstance(valeur, MesureLue):
            if incertitude is not None:
                raise ValueError("Une mesure du cahier porte déjà son incertitude.")
            mesure = valeur.en(unite) if unite else valeur
            x, u, unite_lue = mesure.valeur, mesure.elargie(1.0), mesure.unite
            origine = origine or valeur.origine
        elif isinstance(valeur, (Scalaire, GrandeurDerivee, Indicateur)):
            budget = (
                etablir_budget(valeur.valeur, valeur.unite, valeur.composantes)
                if isinstance(valeur, Scalaire)
                else valeur.budget()
            )
            x, u, unite_lue = budget.valeur, budget.elargie(1.0), budget.unite
        elif _est_gummy(valeur):
            x, u, unite_lue = float(valeur.x), float(valeur.u), _unite_metrolopy(valeur)
        elif _est_gtc(valeur):
            x, u, unite_lue = float(valeur.x), float(valeur.u), "1"
        else:
            try:
                x = float(valeur)
            except (TypeError, ValueError) as erreur:
                raise TypeError(
                    f"Valeur de « {cle} » non reconnue : {type(valeur).__name__}."
                ) from erreur
            u = None if incertitude is None else abs(float(incertitude)) / k
            unite_lue = "1"
        if unite is not None and not isinstance(valeur, MesureLue):
            unite_lue = unite
        if not math.isfinite(x):
            raise ValueError(f"La valeur de « {cle} » n'est pas un nombre fini.")
        self._ranger(
            _Valeur(cle, x, u, unite_lue, self._noter_source(origine), description)
        )

    # --- Tableaux -------------------------------------------------------------------------

    def tableau(
        self,
        cle: str,
        donnees: pd.DataFrame | Tableau | str,
        page: PageLue | None = None,
        k: float | None = None,
        unites: dict[str, str] | None = None,
        colonnes: Sequence[str] | None = None,
        noms: dict[str, str] | None = None,
        legende: str = "",
    ) -> None:
        """Ajoute un tableau : l'incertitude de chaque case est écrite avec sa valeur.

        `donnees` peut être :
        - un DataFrame, où la colonne `u_X` est l'incertitude de `X`, élargie au facteur
          `k` (2 par défaut) ;
        - un tableau du cahier, par son nom ou sa description, avec `page` : l'incertitude
          de chaque case vient alors des composantes de la page ;
        - un DataFrame relu du cahier (`p.tableau(...)`) : les colonnes restées identiques à
          la page en reprennent l'incertitude.

        `colonnes` choisit et ordonne les colonnes, `noms` les renomme à l'affichage.
        """
        sources: list[str] = []
        if isinstance(donnees, (str, Tableau)):
            if page is None:
                raise ValueError("Un tableau du cahier se donne avec sa page : page=p.")
            nom = donnees if isinstance(donnees, str) else donnees.nom
            donnees = page.tableau_avec_incertitudes(nom)
        if not isinstance(donnees, pd.DataFrame):
            raise TypeError(
                f"Tableau « {cle} » non reconnu : {type(donnees).__name__}."
            )
        k = k if k is not None else float(donnees.attrs.get("k", 2.0))
        unites_lues = {**donnees.attrs.get("unites", {}), **(unites or {})}
        du_cahier, composantes, page_source = self._incertitudes_du_cahier(donnees)
        if page_source is not None:
            sources.append(self._noter_source(page_source))
        choisies = (
            list(colonnes)
            if colonnes is not None
            else [
                c
                for c in donnees.columns
                if c not in composantes
                and not (str(c).startswith("u_") and str(c)[2:] in donnees.columns)
            ]
        )
        resultat = []
        for nom in choisies:
            serie = donnees[nom]
            texte = not pd.api.types.is_numeric_dtype(serie)
            incertitudes = None
            # La page d'abord : une colonne u_X du cahier n'est souvent qu'une composante.
            if not texte and nom in du_cahier:
                incertitudes = du_cahier[nom]
            elif not texte and f"u_{nom}" in donnees.columns and nom not in composantes:
                incertitudes = [abs(float(u)) / k for u in donnees[f"u_{nom}"]]
            resultat.append(
                _Colonne(
                    (noms or {}).get(nom, str(nom)),
                    unites_lues.get(nom, "") if not texte else "",
                    list(serie),
                    incertitudes,
                    texte,
                )
            )
        self._ranger(_Tableau(cle, resultat, legende, [s for s in sources if s]))

    def _incertitudes_du_cahier(
        self, donnees: pd.DataFrame
    ) -> tuple[dict[str, list[float]], set[str], PageLue | None]:
        """Pour un DataFrame relu du cahier : l'incertitude composée des colonnes restées
        identiques à la page, et les colonnes de composantes, déjà comptées dedans."""
        origine = donnees.attrs.get("origine")
        if not origine or donnees.attrs.get("k") is not None:
            return {}, set(), None
        from medphystools.archive import Archive  # noqa: PLC0415

        page = Archive(origine["archive"]).page(origine["page"])
        description = page.contenu.grandeur(origine["tableau"])
        composantes = {
            c.nom
            for c in getattr(description, "colonnes", ())
            if c.nature == "incertitude"
        }
        reference = page.tableau_avec_incertitudes(origine["tableau"])
        resultat = {}
        for nom in donnees.columns:
            if f"u_{nom}" not in reference.columns or nom not in reference.columns:
                continue
            ici = pd.to_numeric(donnees[nom], errors="coerce").to_numpy(dtype=float)
            la_bas = reference[nom].to_numpy(dtype=float)
            if ici.shape == la_bas.shape and np.array_equal(
                ici, la_bas, equal_nan=True
            ):
                resultat[nom] = list(reference[f"u_{nom}"])
        return resultat, composantes, page

    # --- Figures --------------------------------------------------------------------------

    def figure(
        self,
        cle: str,
        chemin: str | Path,
        legende: str = "",
        page: PageLue | None = None,
    ) -> None:
        """Ajoute une figure, par son chemin relatif à la racine (ou absolu).

        Dans le rapport, `\\mptchemin{cle}` donne son chemin et `\\mptfigure{cle}` tout
        l'environnement : pdf, png, jpg, pdf_tex (Inkscape) ou svg (paquet svg).
        """
        absolu = Path(chemin)
        if not absolu.is_absolute():
            absolu = self.racine / absolu
        # Sans le préfixe `\\?\` des chemins longs, que LaTeX ne connaît pas.
        absolu = Path(chemin_affichable(absolu.resolve()))
        try:
            relatif = os.path.relpath(absolu, self.racine)
        except ValueError:
            # Sous Windows, une figure sur un autre lecteur n'a pas de chemin relatif.
            relatif = str(absolu)
        nom = absolu.name.lower()
        extension = "pdf_tex" if nom.endswith(".pdf_tex") else absolu.suffix.lower()[1:]
        self._ranger(
            _Figure(
                cle,
                _chemin_latex(relatif),
                absolu,
                extension,
                legende,
                self._noter_source(page),
            )
        )

    def fichier(
        self, cle: str, page: PageLue, identifiant: str, legende: str = ""
    ) -> None:
        """Ajoute une figure du cahier de labo, par l'identifiant de son fichier."""
        self.figure(cle, page.fichiers[identifiant], legende, page)

    # --- Une page entière -----------------------------------------------------------------

    def page(self, page: PageLue, prefixe: str | None = None) -> list[str]:
        """Ajoute tous les scalaires, résultats de calcul et tableaux d'une page.

        Les clés sont les noms de la page, précédés de `prefixe.` s'il est donné. Renvoie les
        clés ajoutées.
        """
        ajoutees = []
        for grandeur in page.contenu.mesures:
            cle = f"{prefixe}.{grandeur.nom}" if prefixe else grandeur.nom
            if isinstance(grandeur, (Scalaire, GrandeurDerivee, Indicateur)):
                self.valeur(cle, page.mesures[grandeur.nom])
            elif isinstance(grandeur, Tableau):
                self.tableau(cle, grandeur.nom, page=page)
            elif grandeur.nature == "identifiant":
                self.valeur(cle, grandeur.valeur, page=page)
            else:
                continue
            ajoutees.append(cle)
        return ajoutees

    # --- Écriture -------------------------------------------------------------------------

    def _traitement(self) -> Traitement:
        return Traitement(
            str(self.script) if self.script is not None else None,
            _empreinte_fichier(self.script) if self.script is not None else None,
            datetime.now().astimezone(),
            getpass.getuser(),
            platform.node(),
            _version(),
            platform.python_version(),
        )

    def _lignes_element(
        self, element: _Valeur | _Texte | _Tableau | _Figure
    ) -> list[str]:
        if isinstance(element, _Valeur):
            u = "" if element.u is None or math.isnan(element.u) else _nombre(element.u)
            lignes = [
                f"\\mptdefval{{{element.cle}}}{{{_nombre(element.x)}}}{{{u}}}"
                f"{{{echapper(element.unite)}}}"
            ]
        elif isinstance(element, _Texte):
            lignes = [f"\\mptdeftexte{{{element.cle}}}{{{echapper(element.texte)}}}"]
        elif isinstance(element, _Tableau):
            lignes = self._lignes_tableau(element)
        else:
            lignes = [
                f"\\mptdeffig{{{element.cle}}}{{{element.chemin}}}{{{element.extension}}}"
                f"{{{echapper(element.legende)}}}"
            ]
        return lignes

    @staticmethod
    def _cellule(colonne: _Colonne, rang: int) -> str:
        valeur = colonne.valeurs[rang] if rang < len(colonne.valeurs) else None
        if valeur is None or (isinstance(valeur, float) and math.isnan(valeur)):
            return ""
        if colonne.texte:
            if isinstance(valeur, (datetime, pd.Timestamp)):
                return echapper(afficher_date(valeur))
            return echapper(valeur)
        u = None if colonne.incertitudes is None else colonne.incertitudes[rang]
        texte_u = "" if u is None or math.isnan(u) else _nombre(u)
        return f"\\mptcellule{{{_nombre(valeur)}}}{{{texte_u}}}"

    def _lignes_tableau(self, tableau: _Tableau) -> list[str]:
        spec = "".join("l" if c.texte else "c" for c in tableau.colonnes)
        entetes = []
        for colonne in tableau.colonnes:
            texte = echapper(colonne.nom)
            if colonne.unite and colonne.unite != "1":
                texte += f" ({echapper(colonne.unite)})"
            entetes.append(texte)
        lignes_corps = []
        nombre = max((len(c.valeurs) for c in tableau.colonnes), default=0)
        for rang in range(nombre):
            cellules = [self._cellule(c, rang) for c in tableau.colonnes]
            lignes_corps.append("  " + " & ".join(cellules) + r" \\")
        lignes = [
            f"\\mptdeftab{{{tableau.cle}}}{{{spec}}}{{{' & '.join(entetes)}}}{{%",
            *lignes_corps,
            "}",
        ]
        if tableau.legende:
            lignes.append(
                f"\\mptdeflegende{{{tableau.cle}}}{{{echapper(tableau.legende)}}}"
            )
        return lignes

    def _signature(self, element: _Valeur | _Texte | _Tableau | _Figure) -> str:
        """Ce qui doit changer pour qu'une clé soit dite modifiée depuis le dernier export."""
        if isinstance(element, _Figure):
            contenu = f"{element.chemin}|{_empreinte_fichier(element.absolu)}"
        else:
            contenu = "\n".join(self._lignes_element(element))
        return hashlib.sha256(contenu.encode("utf-8")).hexdigest()

    def ecrire(
        self,
        chemin: str | Path,
        dossier_rapport: str | Path | None = None,
        rapport: str | Path | None = None,
        decimale: str = ",",
        k: float = 2.0,
        chiffres: int = 2,
        silencieux: bool = False,
    ) -> BilanExport:
        """Écrit le fichier de valeurs, à lire par `\\input` dans le préambule du rapport.

        `dossier_rapport` est le dossier où l'on compile le rapport (par défaut celui du
        fichier écrit) : `\\mptracine` y mène à la racine. `rapport`, le fichier principal,
        permet de vérifier que toutes ses clés existent. `decimale`, `k` et `chiffres`
        sont les réglages par défaut, que le rapport peut changer par `\\mptreglages`.
        Un instantané `.json` à côté du fichier permet de dire ce qui a changé.
        """
        destination = Path(chemin).resolve()
        dossier = (
            Path(dossier_rapport).resolve() if dossier_rapport else destination.parent
        )
        traitement = self._traitement()
        try:
            racine = _chemin_latex(os.path.relpath(self.racine, dossier))
        except ValueError:
            # Sous Windows, un rapport sur un autre lecteur garde le chemin absolu.
            racine = _chemin_latex(self.racine)
        commandes = resources.files("medphystools").joinpath(
            "ressources/commandes_latex.tex"
        )
        lignes = [
            "% MedPhysTools : valeurs d'un rapport. Fichier écrit par un script : ne pas le",
            "% modifier à la main, il serait réécrit au prochain export.",
            f"% Écrit le {traitement.execute_le.isoformat()} par {traitement.utilisateur}"
            f" sur {traitement.machine}",
            f"% Script : {traitement.chemin or 'session Python interactive'}",
            f"% Empreinte SHA-256 du script : {traitement.empreinte or 'aucune'}",
            f"% MedPhysTools {traitement.version}, Python {traitement.python}",
            f"% Racine des chemins : {self.racine}",
            "% Données primaires :",
            *(f"%   {source.en_commentaire()}" for source in self._sources.values()),
            "",
            commandes.read_text(encoding="utf-8").rstrip(),
            "",
            "% Racine des figures, vue du dossier où l'on compile le rapport. Pour la changer,",
            "% la définir avec \\newcommand avant \\input de ce fichier.",
            f"\\providecommand{{\\mptracine}}{{{racine}}}",
            f"\\mptreglages{{decimale={{{decimale}}}, k={k:g}, chiffres={chiffres}}}",
        ]
        if any(
            isinstance(e, _Figure) and e.extension == "svg"
            for e in self._elements.values()
        ):
            lignes.append("\\RequirePackage{svg}")
        lignes.append("")
        for element in self._elements.values():
            source = getattr(element, "source", None) or next(
                iter(getattr(element, "sources", []) or []), None
            )
            if source is not None:
                lignes.append(f"% {element.cle} : page {self._sources[source].page}")
            lignes.extend(self._lignes_element(element))
        lignes.append("")
        lignes.extend(
            f"\\mptdefprimaire{{{source.en_latex()}}}"
            for source in self._sources.values()
        )
        lignes.append(f"\\mptdeftraitement{{{traitement.en_latex()}}}")
        texte = "\n".join(lignes) + "\n"

        bilan = self._comparer(destination, rapport)
        destination.parent.mkdir(parents=True, exist_ok=True)
        temporaire = destination.with_name(f".{destination.name}.tmp")
        temporaire.write_text(texte, encoding="utf-8")
        temporaire.replace(destination)
        instantane = {
            "ecrit_le": traitement.execute_le.isoformat(),
            "cles": {cle: self._signature(e) for cle, e in self._elements.items()},
        }
        destination.with_suffix(".json").write_text(
            json.dumps(instantane, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        if not silencieux:
            print(bilan)  # noqa: T201 - le bilan s'adresse à l'utilisateur du script
        return bilan

    def _comparer(self, destination: Path, rapport: str | Path | None) -> BilanExport:
        bilan = BilanExport(destination)
        precedent: dict[str, str] = {}
        instantane = destination.with_suffix(".json")
        if instantane.is_file():
            try:
                precedent = json.loads(instantane.read_text(encoding="utf-8"))["cles"]
            except (ValueError, KeyError):
                precedent = {}
        for cle, element in self._elements.items():
            if cle not in precedent:
                bilan.nouvelles.append(cle)
            elif precedent[cle] != self._signature(element):
                bilan.modifiees.append(cle)
        bilan.retirees = sorted(set(precedent) - set(self._elements))
        if rapport is not None:
            definies = set(self._elements)
            utilisees, autres = _cles_du_rapport(Path(rapport), destination)
            bilan.cles_inconnues = sorted(utilisees - definies - autres)
        for source in self._sources.values():
            if source.statut == "brouillon":
                bilan.avertissements.append(
                    f"La page {source.page} est encore un brouillon : ses valeurs peuvent "
                    "changer."
                )
        for element in self._elements.values():
            if isinstance(element, _Figure) and not element.absolu.is_file():
                bilan.avertissements.append(
                    f"La figure « {element.cle} » est introuvable : {element.absolu}."
                )
        return bilan


def _est_nombre(texte: str) -> bool:
    try:
        float(texte.replace(",", "."))
    except ValueError:
        return False
    return True


def _cles_du_rapport(rapport: Path, ignore: Path) -> tuple[set[str], set[str]]:
    """Les clés utilisées par un rapport et ses fichiers inclus, et celles qu'ils définissent.

    Le fichier en cours d'écriture est ignoré : ses clés sont celles de l'export.
    """
    utilisees: set[str] = set()
    definies: set[str] = set()
    vus: set[Path] = set()
    a_lire = [rapport.resolve()]
    while a_lire:
        fichier = a_lire.pop()
        if fichier in vus or fichier == ignore:
            continue
        vus.add(fichier)
        try:
            texte = fichier.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        texte = re.sub(r"(?<!\\)%.*", "", texte)
        for _commande, cle in _USAGE.findall(texte):
            cle = cle.strip()
            if cle and not _est_nombre(cle) and not cle.startswith("\\"):
                utilisees.add(cle)
        definies.update(c.strip() for c in _DEFINITION.findall(texte))
        for inclus in _INCLUSION.findall(texte):
            chemin = (rapport.parent / inclus).resolve()
            a_lire.append(chemin if chemin.suffix else chemin.with_suffix(".tex"))
    return utilisees, definies
