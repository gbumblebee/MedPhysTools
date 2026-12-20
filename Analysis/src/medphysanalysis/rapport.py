"""Rapport LaTeX d'une analyse : `valeurs.tex`, trame du script, compilation en PDF.

La trame est le fichier `.tex` de même nom que le script, écrit par l'utilisateur. Elle lit
`valeurs.tex` par `\\input{valeurs}` et appelle chaque résultat par sa clé, avec les
commandes du Notebook : `\\mptval{cle}`, `\\mpttab{cle}`, `\\mptfigure{cle}`,
`\\mptconforme`, `\\mptsources`.

Clés écrites en plus des résultats :

- `param.<argument>` : chaque paramètre, nombre (avec son unité) ou texte ; `exclusions` : les lignes exclues et leurs motifs ;
- `script.nom`, `script.titre`, `script.version`, `analyse.date`, `analyse.auteur` ;
- `page.id`, `page.titre`, `page.date`, `page.machine` : la page la plus récente ;
- `capture_1`, `capture_2`… : les captures annotées.

Les graphes, images et vues DICOM sont dessinés en PDF ou PNG dans `figures/`.
"""

from __future__ import annotations

import math
import os
import shutil
import subprocess
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from medphystools.archive import Archive
from medphystools.latex import BilanExport, RapportLatex
from medphystools.lecture import PageLue

from medphysanalysis.archivage import Capture
from medphysanalysis.dessins import dessiner_dicom, dessiner_graphe, dessiner_image
from medphysanalysis.execution import Execution, info_page
from medphysanalysis.script import Coupe, Exclusion, SerieDICOM

DOSSIER_FIGURES = "figures"


@dataclass
class Compilation:
    """Le résultat d'une compilation : le PDF s'il existe, et le journal de LaTeX."""

    pdf: Path | None
    journal: str
    commande: list[str] = field(default_factory=list)

    @property
    def reussie(self) -> bool:
        return self.pdf is not None


def _texte_parametre(valeur: object) -> str | float:
    if isinstance(valeur, Exclusion):
        if not valeur.motifs:
            return "aucune"
        return "; ".join(
            f"ligne {ligne + 1} : {motif}"
            for ligne, motif in sorted(valeur.motifs.items())
        )
    if isinstance(valeur, Coupe):
        return f"{valeur.plan}, coupe {valeur.indice}"
    if isinstance(valeur, bool):
        return "oui" if valeur else "non"
    if isinstance(valeur, (int, float)):
        return float(valeur)
    return str(valeur)


def serie_du_cahier(archive: Archive, page: str, nom: str) -> SerieDICOM:
    """Une série DICOM du cahier, par sa page et son nom."""
    contenu = archive.lire_page(page)
    fichier = contenu.grandeur(nom)
    return SerieDICOM(
        nom,
        fichier.dicom.modalite,  # type: ignore[union-attr]
        archive.chemin_fichier(page, nom),
        info_page(contenu),
    )


def preparer_rapport(
    archive: Archive,
    execution: Execution,
    destination: Path,
    auteur: str = "",
    captures: Sequence[Capture] = (),
    k: float = 2.0,
) -> BilanExport:
    """Prépare le dossier du rapport : trame, `valeurs.tex` et figures.

    Le dossier est vidé avant d'être rempli. Sans trame, une trame par défaut est écrite :
    elle montre toutes les clés et sert de point de départ.
    """
    if execution.resultats is None:
        raise ValueError("Seule une exécution réussie a un rapport.")
    resultats = execution.resultats
    description = execution.description
    shutil.rmtree(destination, ignore_errors=True)
    figures = destination / DOSSIER_FIGURES
    figures.mkdir(parents=True)

    trame = description.rapport
    nom_trame = f"{description.nom}.tex"
    if trame is not None:
        shutil.copyfile(trame, destination / nom_trame)
    else:
        (destination / nom_trame).write_text(
            trame_par_defaut(execution), encoding="utf-8"
        )

    rapport = RapportLatex(racine=destination, script=description.chemin)
    avertissements: list[str] = []

    # Les pages sources : la première valeur notée avec sa page la cite dans \mptsources.
    pages = [PageLue(archive, archive.lire_page(i)) for i in execution.pages]
    cible = max(pages, key=lambda p: p.date_mesure)
    for rang, page in enumerate(sorted(pages, key=lambda p: p.date_mesure), start=1):
        rapport.valeur(f"page.{rang}.id", page.id, page=page)
    rapport.valeur("page.id", cible.id)
    rapport.valeur("page.titre", cible.titre or cible.id)
    rapport.valeur("page.date", cible.date_mesure.strftime("%d/%m/%Y %H:%M"))
    rapport.valeur("page.machine", cible.machine or "—")
    rapport.valeur("script.nom", description.nom)
    rapport.valeur("script.titre", description.titre)
    rapport.valeur("script.version", description.version)
    rapport.valeur("analyse.date", datetime.now().strftime("%d/%m/%Y %H:%M"))
    rapport.valeur("analyse.auteur", auteur or "—")

    exclusions = []
    for parametre in description.parametres:
        valeur = execution.parametres.get(parametre.argument, parametre.defaut)
        cible = (
            description.entree(parametre.parametre.sur)
            if parametre.parametre.sur
            else None
        )
        if isinstance(valeur, Exclusion) and cible is not None and cible.par_page:
            # Exclusion de pages : on cite le contrôle par sa date, pas par un numéro.
            chronologie = sorted(pages, key=lambda p: p.date_mesure)
            texte = "; ".join(
                f"contrôle du {chronologie[rang].date_mesure:%d/%m/%Y} : {motif}"
                if rang < len(chronologie)
                else f"contrôle {rang + 1} : {motif}"
                for rang, motif in sorted(valeur.motifs.items())
            )
            rapport.valeur(f"param.{parametre.argument}", texte or "aucune")
            if valeur.motifs:
                exclusions.append(f"{parametre.libelle} : {texte}")
            continue
        if parametre.nature in ("reel", "entier"):
            # Un nombre reste un nombre : \mptconforme{x}{<=}{param.tolerance} s'en sert.
            rapport.valeur(
                f"param.{parametre.argument}",
                float(valeur),
                None,
                parametre.parametre.unite or "1",
            )
        else:
            rapport.valeur(f"param.{parametre.argument}", _texte_parametre(valeur))
        if isinstance(valeur, Exclusion) and valeur.motifs:
            exclusions.append(f"{parametre.libelle} : {_texte_parametre(valeur)}")
    rapport.valeur("exclusions", " ; ".join(exclusions) or "aucune")

    for cle, grandeur in resultats.grandeurs.items():
        if not math.isfinite(grandeur.valeur):
            avertissements.append(f"« {cle} » n'est pas un nombre fini : non écrite.")
            continue
        incertitude = grandeur.u if math.isfinite(grandeur.u) else None
        rapport.valeur(cle, grandeur.valeur, incertitude, grandeur.unite, k=1.0)
    for cle, texte in resultats.textes.items():
        rapport.valeur(cle, texte)
    for cle, tableau in resultats.tableaux.items():
        rapport.tableau(cle, tableau, k=1.0, unites=tableau.attrs.get("unites") or None)
    for cle, graphe in resultats.graphes.items():
        chemin = figures / f"{cle}.pdf"
        dessiner_graphe(graphe, k).savefig(chemin)
        rapport.figure(cle, chemin, legende=graphe.titre)
    for cle, figure in resultats.figures.items():
        chemin = figures / f"{cle}.pdf"
        if figure.figure is not None:
            figure.figure.savefig(chemin)
        elif figure.pdf is not None and figure.pdf.is_file():
            shutil.copyfile(figure.pdf, chemin)
        else:
            avertissements.append(f"La figure « {cle} » est introuvable.")
            continue
        rapport.figure(cle, chemin, legende=figure.titre)
    for cle, image in resultats.images.items():
        chemin = figures / f"{cle}.png"
        dessiner_image(image).savefig(chemin, dpi=200)
        rapport.figure(cle, chemin, legende=image.titre)
    for cle, vue in resultats.dicom.items():
        chemin = figures / f"{cle}.png"
        serie = vue.serie or serie_du_cahier(archive, vue.page, vue.nom)
        dessiner_dicom(serie, vue.coupe, vue.plan, vue.rois, vue.titre).savefig(
            chemin, dpi=200
        )
        rapport.figure(cle, chemin, legende=vue.titre)
    for rang, capture in enumerate(captures, start=1):
        chemin = figures / f"capture_{rang}{capture.image.suffix}"
        shutil.copyfile(capture.image, chemin)
        rapport.figure(f"capture_{rang}", chemin, legende=capture.legende)

    bilan = rapport.ecrire(
        destination / "valeurs.tex",
        rapport=destination / nom_trame,
        k=k,
        silencieux=True,
    )
    bilan.avertissements.extend(avertissements)
    return bilan


# Distribution LaTeX choisie par l'utilisateur (dossier de TeX Live, MiKTeX…) : prioritaire
# sur la variable MEDPHYSANALYSIS_LATEX, elle-même prioritaire sur le PATH du système.
_DOSSIER_LATEX: Path | None = None
PROGRAMMES_LATEX = ("lualatex", "pdflatex")


def definir_dossier_latex(dossier: Path | None) -> None:
    """Choisit la distribution LaTeX ; None revient à la variable d'environnement ou au PATH."""
    global _DOSSIER_LATEX  # noqa: PLW0603 - réglage de l'application, choisi une fois
    _DOSSIER_LATEX = Path(dossier) if dossier else None


def dossier_bin_latex(dossier: Path) -> Path | None:
    """Le dossier des programmes d'une distribution : le dossier donné lui-même, ou, pour la
    racine d'une installation, son sous-dossier `bin/<plateforme>` (TeX Live) ou
    `miktex/bin/x64` (MiKTeX)."""
    candidats = [
        dossier,
        dossier / "miktex" / "bin" / "x64",
        dossier / "miktex" / "bin",
    ]
    if (dossier / "bin").is_dir():
        candidats += [dossier / "bin"] + sorted(
            p for p in (dossier / "bin").iterdir() if p.is_dir()
        )
    for candidat in candidats:
        if any(shutil.which(nom, path=str(candidat)) for nom in PROGRAMMES_LATEX):
            return candidat
    return None


def dossier_latex_choisi() -> Path | None:
    """Le dossier choisi dans l'application, sinon celui de MEDPHYSANALYSIS_LATEX."""
    if _DOSSIER_LATEX is not None:
        return _DOSSIER_LATEX
    variable = os.environ.get("MEDPHYSANALYSIS_LATEX")
    return Path(variable) if variable else None


def programme_latex() -> str | None:
    """LuaLaTeX s'il est installé, sinon pdfLaTeX : d'abord dans la distribution choisie,
    sinon dans le PATH du système."""
    choisi = dossier_latex_choisi()
    if choisi is not None:
        bin_ = dossier_bin_latex(choisi)
        if bin_ is None:
            return None
        for nom in PROGRAMMES_LATEX:
            trouve = shutil.which(nom, path=str(bin_))
            if trouve:
                return trouve
    return shutil.which("lualatex") or shutil.which("pdflatex")


def decrire_latex() -> str:
    """Pour l'interface : quel LaTeX sera utilisé, et d'où il vient."""
    programme = programme_latex()
    choisi = dossier_latex_choisi()
    if programme is None:
        if choisi is not None:
            return f"Aucun lualatex ni pdflatex dans {choisi}."
        return "Aucun LaTeX trouvé dans le système : choisissez le dossier de votre distribution."
    origine = "distribution choisie" if choisi is not None else "PATH du système"
    return f"{programme} ({origine})"


def compiler(
    destination: Path,
    nom_trame: str,
    racine_scripts: Path | None = None,
    passes: int = 2,
    delai_s: float = 180.0,
) -> Compilation:
    """Compile la trame en PDF dans son dossier, en deux passes pour les références.

    `racine_scripts` est ajouté au chemin de recherche de LaTeX : une trame peut y lire des
    fichiers communs, comme des critères écrits à la main.
    """
    programme = programme_latex()
    if programme is None:
        return Compilation(
            None, f"Aucun LaTeX trouvé (lualatex ou pdflatex). {decrire_latex()}"
        )
    commande = [programme, "-interaction=nonstopmode", "-halt-on-error", nom_trame]
    environnement = dict(os.environ)
    # Les outils appelés par LaTeX (kpsewhich, mktexfmt…) viennent de la même distribution.
    environnement["PATH"] = os.pathsep.join(
        [str(Path(programme).parent), environnement.get("PATH", "")]
    )
    if racine_scripts is not None:
        separateur = ";" if os.name == "nt" else ":"
        environnement["TEXINPUTS"] = f".{separateur}{racine_scripts}{separateur}"
    journal = ""
    for _ in range(passes):
        try:
            sortie = subprocess.run(  # noqa: S603 - programme trouvé sur le système, arguments fixes
                commande,
                cwd=destination,
                env=environnement,
                capture_output=True,
                timeout=delai_s,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as erreur:
            return Compilation(None, f"Compilation impossible : {erreur}", commande)
        journal = sortie.stdout.decode("utf-8", errors="replace")
        if sortie.returncode != 0:
            return Compilation(None, _erreur_latex(journal), commande)
    pdf = destination / Path(nom_trame).with_suffix(".pdf")
    return Compilation(pdf if pdf.is_file() else None, journal, commande)


CONSEIL_MISE_A_JOUR = (
    "Votre distribution LaTeX est à moitié à jour : son noyau est plus ancien que ses "
    "paquets. Mettez-la à jour (MiKTeX Console > Mises à jour, ou "
    "« miktex packages update »), ou choisissez une autre distribution, comme TeX Live "
    "(Fichier > Distribution LaTeX…), puis relancez la compilation."
)


def _erreur_latex(journal: str) -> str:
    """Les lignes utiles d'un journal en échec : l'erreur et son contexte."""
    lignes = journal.splitlines()
    extrait = "\n".join(lignes[-30:])
    for rang, ligne in enumerate(lignes):
        if ligne.startswith("!"):
            extrait = "\n".join(lignes[rang : rang + 8])
            break
    if "kernel too old" in journal or "IfDocumentMetadataTF" in journal:
        extrait = f"{CONSEIL_MISE_A_JOUR}\n\n{extrait}"
    return extrait


def latex_a_jour() -> bool:
    """Vrai si LaTeX compile un document qui utilise siunitx, comme les rapports."""
    programme = programme_latex()
    if programme is None:
        return False
    import tempfile  # noqa: PLC0415

    with tempfile.TemporaryDirectory() as dossier:
        (Path(dossier) / "essai.tex").write_text(
            "\\documentclass{article}\\usepackage{siunitx}\\begin{document}"
            "\\SI{1}{\\metre}\\end{document}\n",
            encoding="utf-8",
        )
        return compiler(Path(dossier), "essai.tex", passes=1).reussie


def trame_par_defaut(execution: Execution) -> str:
    """Une trame qui montre toutes les clés : à copier à côté du script, puis à adapter."""
    description = execution.description
    resultats = execution.resultats
    assert resultats is not None
    lignes = [
        "% Trame de rapport écrite par MedPhysAnalysis : à adapter, puis à enregistrer",
        f"% à côté du script, sous le nom {description.nom}.tex.",
        "\\documentclass[a4paper,11pt]{article}",
        "% Polices : LuaLaTeX lit l'Unicode directement ; pdfLaTeX a besoin de T1 et utf8.",
        "\\usepackage{iftex}",
        "\\ifPDFTeX\\usepackage[T1]{fontenc}\\usepackage[utf8]{inputenc}\\fi",
        "\\usepackage[french]{babel}",
        "% Marges de 2 cm, sans le paquet geometry.",
        "\\setlength{\\textwidth}{17cm}\\setlength{\\oddsidemargin}{-0.04cm}",
        "\\setlength{\\textheight}{24.5cm}\\setlength{\\topmargin}{-1.5cm}",
        "\\input{valeurs}",
        "",
        f"\\title{{{_echapper(description.titre)}}}",
        "\\author{\\mptval{analyse.auteur}}",
        "\\date{Analyse du \\mptval{analyse.date}}",
        "\\begin{document}",
        "\\maketitle",
        "",
        "\\section{Identification}",
        "Page \\mptval{page.id} (\\mptval{page.titre}), mesure du \\mptval{page.date},",
        "machine \\mptval{page.machine}. Script \\mptval{script.nom},",
        "version \\mptval{script.version}.",
        "",
        "\\section{Paramètres}",
        "\\begin{itemize}",
    ]
    for parametre in description.parametres:
        lignes.append(
            f"  \\item {_echapper(parametre.libelle)} : \\mptval{{param.{parametre.argument}}}"
        )
    lignes += [
        "  \\item Exclusions : \\mptval{exclusions}",
        "\\end{itemize}",
        "",
        "\\section{Résultats}",
    ]
    if resultats.grandeurs:
        lignes.append("\\begin{itemize}")
        for cle, grandeur in resultats.grandeurs.items():
            nom = _echapper(grandeur.libelle or cle)
            lignes.append(
                f"  \\item {nom} : \\mptval{{{cle}}} (\\mptval[relatif]{{{cle}}})"
            )
        lignes.append("\\end{itemize}")
    for cle in resultats.textes:
        lignes.append(f"\\paragraph{{{_echapper(cle)}}} \\mptval{{{cle}}}")
    for cle in resultats.tableaux:
        lignes += ["", f"\\mpttab{{{cle}}}"]
    for cle in [
        *resultats.graphes,
        *resultats.figures,
        *resultats.images,
        *resultats.dicom,
    ]:
        lignes += ["", f"\\mptfigure[largeur=0.75\\linewidth]{{{cle}}}"]
    lignes += [
        "",
        "\\section*{Remarques du physicien}",
        "\\vspace{3cm}",
        "",
        "\\section*{Traçabilité}",
        "\\mptsources",
        "\\end{document}",
        "",
    ]
    return "\n".join(lignes)


def _echapper(texte: str) -> str:
    from medphystools.latex import echapper  # noqa: PLC0415

    return echapper(texte)
