"""Cœur de MedPhysTools : archive, mesures et modules, utilisables sans interface.

`visualiser` ouvre le visualiseur DICOM depuis un script ou Jupyter. Il n'est chargé qu'à
son premier usage : `import medphystools` ne charge ni Qt ni la lecture DICOM.
"""

from typing import Any

from medphystools.archive import Archive

__all__ = ["Archive", "visualiser"]


def __getattr__(nom: str) -> Any:  # noqa: ANN401 - attribut chargé à la demande
    if nom == "visualiser":
        from medphystools.visualisation import visualiser  # noqa: PLC0415

        return visualiser
    raise AttributeError(f"module 'medphystools' has no attribute '{nom}'")
