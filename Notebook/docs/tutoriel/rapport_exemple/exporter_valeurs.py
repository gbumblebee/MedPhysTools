"""Exemple : un post-traitement qui écrit les valeurs d'un rapport LaTeX.

Lancer depuis ce dossier : `uv run python exporter_valeurs.py`, puis compiler `rapport.tex`.
L'archive de démonstration du tutoriel remplace ici votre propre archive.
"""

import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402

from medphystools import Archive  # noqa: E402
from medphystools.latex import RapportLatex  # noqa: E402

ICI = Path(__file__).resolve().parent
sys.path.insert(0, str(ICI.parent))
from archive_demo import creer_archive_demo  # noqa: E402

# 1. Les données primaires : une page du cahier de labo.
chemin_archive, identifiant = creer_archive_demo()
p = Archive(chemin_archive).page(identifiant)

# 2. Le post-traitement : ici, un profil de dose inventé, avec son incertitude à k = 2.
profil = pd.DataFrame(
    {
        "position": [-20.0, -10.0, 0.0, 10.0, 20.0],
        "dose": [1.952, 1.991, 2.004, 1.987, 1.948],
        "u_dose": [0.041, 0.040, 0.040, 0.040, 0.041],
    }
)
profil.attrs["unites"] = {"position": "mm", "dose": "Gy"}
ecart = 100 * (profil["dose"].max() - profil["dose"].min()) / profil["dose"].mean()

(ICI / "figures").mkdir(exist_ok=True)
figure, axe = plt.subplots(figsize=(4.5, 2.8))
axe.errorbar(profil["position"], profil["dose"], profil["u_dose"], marker="o", capsize=3)
axe.set_xlabel("Position (mm)")
axe.set_ylabel("Dose (Gy)")
figure.tight_layout()
figure.savefig(ICI / "figures" / "profil.pdf")
plt.close(figure)

# 3. L'export : une clé par résultat.
r = RapportLatex()  # racine : le dossier de ce script
r.valeur("activite_ref", p.mesures["activite_ref"])
r.valeur("periode", p.mesures["T12"])
r.valeur("lot", p.mesures["lot"].valeur)
r.valeur("homogeneite", ecart, 0.8, unite="%")  # U = 0,8 % à k = 2
r.tableau("decroissance", "decroissance", page=p, colonnes=["flacon", "heure", "activite"])
r.tableau("profil", profil, k=2, noms={"dose": "dose mesurée"})
r.figure("fig_profil", "figures/profil.pdf", legende="Profil de dose transverse.")
r.ecrire(ICI / "valeurs.tex", rapport=ICI / "rapport.tex")
