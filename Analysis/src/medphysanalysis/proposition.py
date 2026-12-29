"""Proposition automatique des scripts d'une page, et leur exécution groupée.

À l'ouverture d'une page, MedPhysAnalysis propose les scripts dont toutes les entrées
obligatoires y sont trouvées par leur nom normalisé : ceux qu'on peut exécuter tels quels,
sans assignation à la main. Un script qui ne lit que des analyses précédentes (un suivi)
n'est pas proposé : il ne lit rien dans la page.

L'exécution groupée lance les scripts cochés l'un après l'autre, avec leurs paramètres par
défaut ; chaque résultat va dans le cache, comme une exécution ordinaire. L'enregistrement
reste fait script par script, après relecture et contrôles cochés.
"""

from __future__ import annotations

import traceback
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from medphystools.archive import Archive
from medphystools.page import Page

from medphysanalysis.correspondance import (
    Assignation,
    bilan,
    correspondance_automatique,
    pret,
)
from medphysanalysis.declaration import (
    DescriptionScript,
    inventorier_scripts,
    lire_script,
)
from medphysanalysis.execution import (
    EntreesIncompletes,
    Execution,
    executer_description,
)


@dataclass(frozen=True)
class ScriptPropose:
    """Un script exécutable tel quel sur les pages choisies."""

    description: DescriptionScript
    assignations: dict[str, Assignation]

    @property
    def chemin(self) -> Path:
        return self.description.chemin

    @property
    def titre(self) -> str:
        return self.description.titre or self.description.nom


@dataclass
class ResultatGroupe:
    """Ce qu'a donné un script de l'exécution groupée."""

    propose: ScriptPropose
    execution: Execution | None = None
    erreur: str | None = None  # entrées incomplètes, erreur du script ou de l'exécution

    @property
    def reussi(self) -> bool:
        return self.erreur is None and self.execution is not None

    @property
    def resume(self) -> str:
        """Une ligne pour la liste : réussite, ou la première ligne de l'erreur."""
        if not self.reussi:
            lignes = [ligne for ligne in (self.erreur or "").splitlines() if ligne]
            return f"erreur : {lignes[-1] if lignes else 'inconnue'}"
        resultats = self.execution.resultats
        morceaux = [f"{len(resultats.grandeurs)} grandeur(s)"]
        if resultats.avertissements:
            morceaux.append(f"{len(resultats.avertissements)} avertissement(s)")
        if resultats.controles:
            morceaux.append(f"{len(resultats.controles)} contrôle(s) à cocher")
        return "réussi : " + ", ".join(morceaux)


@dataclass
class DescriptionsScripts:
    """Les descriptions des scripts d'un dossier, relues seulement si le fichier a changé.

    Décrire un script le charge : on garde donc chaque description avec la date de
    modification de son fichier. Un script illisible est simplement ignoré ici ; il reste
    expliqué quand on le choisit dans la liste.
    """

    dossier: Path
    _connues: dict[Path, tuple[int, DescriptionScript | None]] = field(
        default_factory=dict
    )

    def toutes(self) -> list[DescriptionScript]:
        descriptions = []
        for repere in inventorier_scripts(self.dossier):
            chemin = repere.chemin
            date = chemin.stat().st_mtime_ns
            connue = self._connues.get(chemin)
            if connue is None or connue[0] != date:
                try:
                    description: DescriptionScript | None = lire_script(
                        chemin, self.dossier
                    )
                except Exception:  # noqa: BLE001 - un script cassé n'empêche pas les autres
                    description = None
                self._connues[chemin] = (date, description)
            if self._connues[chemin][1] is not None:
                descriptions.append(self._connues[chemin][1])
        return descriptions


def proposer(
    descriptions: Sequence[DescriptionScript], pages: Sequence[Page]
) -> list[ScriptPropose]:
    """Les scripts dont toutes les entrées obligatoires sont trouvées dans les pages.

    Seuls les scripts qui lisent au moins une entrée du cahier sont proposés, dans l'ordre
    reçu (celui de la liste des scripts).
    """
    if not pages:
        return []
    proposes = []
    for description in descriptions:
        if not description.entrees:
            continue
        assignations = correspondance_automatique(description, pages)
        etats = bilan(description, pages, assignations)
        trouvees = [e for e in etats if e.assignation.noms]
        if pret(etats) and trouvees:
            proposes.append(ScriptPropose(description, assignations))
    return proposes


def executer_groupe(
    archive: Archive,
    proposes: Sequence[ScriptPropose],
    pages: Sequence[Page],
    cache: Path | None = None,
    avancement: Callable[[int, int, ScriptPropose], None] | None = None,
) -> list[ResultatGroupe]:
    """Exécute les scripts l'un après l'autre, avec leurs paramètres par défaut.

    Une erreur dans un script n'arrête pas les suivants : elle est rendue dans son
    résultat. `avancement(rang, total, script)` est appelé avant chaque script.
    """
    resultats = []
    for rang, propose in enumerate(proposes):
        if avancement is not None:
            avancement(rang, len(proposes), propose)
        resultat = ResultatGroupe(propose)
        try:
            execution = executer_description(
                archive, propose.description, pages, propose.assignations, None, cache
            )
        except EntreesIncompletes as erreur:
            resultat.erreur = str(erreur)
        except Exception:  # noqa: BLE001 - rendue dans le résultat, les autres continuent
            resultat.erreur = traceback.format_exc()
        else:
            resultat.execution = execution
            resultat.erreur = execution.erreur
        resultats.append(resultat)
    return resultats
