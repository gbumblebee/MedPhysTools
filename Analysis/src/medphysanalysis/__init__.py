"""MedPhysAnalysis : post-traitement des CQ à partir du cahier de labo MedPhysNotebook.

Le cœur ne dépend jamais de Qt : seul `medphysanalysis.interface` l'importe.

    from medphysanalysis import executer, lire_script
"""

__version__ = "0.1.0"

from medphysanalysis.declaration import ScriptInvalide, lire_script  # noqa: E402
from medphysanalysis.execution import EntreesIncompletes, Execution, executer  # noqa: E402

__all__ = [
    "EntreesIncompletes",
    "Execution",
    "ScriptInvalide",
    "executer",
    "lire_script",
]
