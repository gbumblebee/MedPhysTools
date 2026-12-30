"""Mise en forme d'un bilan de suivi : sources LaTeX, graphes et PDF.

Aucune trame n'est à écrire. Une mise en page commune (logo, en-tête) est facultative : un
fichier `.tex` lu à la fin du préambule, voir `exemples/mise_en_page_bilan.tex`.
"""

import math
import re
import shutil
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from matplotlib.figure import Figure
from medphysanalysis.rapport import compiler
from medphystools.latex import echapper

from medphyssuivi import __version__
from medphyssuivi.bilan import (
    Bilan,
    BilanImpossible,
    Constat,
    GrandeurDuBilan,
    SectionBilan,
    constater,
    ecrire_mesure,
    ecrire_nombre,
    ecrire_periode,
    periode_tracee,
    signature,
)
from medphyssuivi.dessin import COULEURS, Periode, dessiner_carte
from medphyssuivi.etat import LIBELLES, Niveau

FICHIER_TEX = "bilan.tex"
MISE_EN_PAGE = "mise_en_page.tex"
_LARGEUR, _HAUTEUR = 17 / 2.54, 6.4 / 2.54  # pouces : la largeur du texte
_SYMBOLES = {
    Niveau.CONFORME: r"$\bullet$",
    Niveau.ALERTE: r"$\blacktriangle$",
    Niveau.ACTION: r"$\blacklozenge$",
    Niveau.HORS_TOLERANCE: r"$\blacksquare$",
    Niveau.NON_JUGE: r"$\bullet$",
}
# Les caractères courants que la police de LaTeX n'a pas.
_MATHEMATIQUES = {
    "−": "-",
    "≤": r"\leq",
    "≥": r"\geq",
    "≠": r"\neq",
    "≈": r"\approx",
    "∞": r"\infty",
    "→": r"\rightarrow",
    "←": r"\leftarrow",
    "↑": r"\uparrow",
    "↓": r"\downarrow",
    "√": r"\surd",
    "⁻": "^{-}",
    "α": r"\alpha",
    "β": r"\beta",
    "γ": r"\gamma",
    "δ": r"\delta",
    "ε": r"\varepsilon",
    "λ": r"\lambda",
    "μ": r"\mu",
    "π": r"\pi",
    "σ": r"\sigma",
    "χ": r"\chi",
    "Δ": r"\Delta",
    "Σ": r"\Sigma",
    "Ω": r"\Omega",
}
# Ce que LaTeX transformerait sans qu'on l'ait demandé : tirets, guillemets.
_LIGATURES = {"--": "-{}-", "<<": "<{}<", ">>": ">{}>", "''": "'{}'", "``": "`{}`"}
_FICHIER_CITE = re.compile(
    r"\\(?:includegraphics|input)\s*(?:\[[^\]]*\])?\s*\{([^{}]+)\}"
)
_CARACTERE_PERDU = re.compile(r"Missing character: There is no (\S+)")


@dataclass(frozen=True)
class BilanCompose:
    """Un bilan mis en forme : son dossier contient `bilan.pdf`, ses sources et ses graphes."""

    pdf: Path
    avertissements: tuple[str, ...] = ()


def texte_latex(texte: str) -> str:
    """Un texte libre, imprimé tel qu'il est écrit. Un retour à la ligne est gardé."""
    texte = unicodedata.normalize("NFC", texte)
    texte = "".join(c if c.isprintable() or c == "\n" else " " for c in texte)
    sortie = echapper(texte)
    # Une ligne ne commence pas par « : » : les espaces de la ponctuation sont insécables.
    sortie = re.sub(r" (?=[:;?!»±]|\\%)", "~", sortie).replace("« ", "«~")
    for avant, apres in _LIGATURES.items():
        # Deux fois : « ---- » contient des paires qui se chevauchent.
        sortie = sortie.replace(avant, apres).replace(avant, apres)
    sortie = "".join(
        rf"\ensuremath{{{_MATHEMATIQUES[c]}}}" if c in _MATHEMATIQUES else c
        for c in sortie
    )
    return "\\par\n".join(ligne.strip() for ligne in sortie.split("\n"))


def composer(
    bilan: Bilan, dossier: Path, mise_en_page: Path | None = None
) -> BilanCompose:
    """Écrit les sources et les graphes dans `dossier`, puis compile le PDF.

    Lève `BilanImpossible`, avec l'erreur de LaTeX, si le PDF ne se fait pas.
    """
    (dossier / "figures").mkdir(parents=True)
    if mise_en_page is not None:
        _copier_mise_en_page(mise_en_page, dossier)
    periode = periode_tracee(bilan)
    corps = []
    rang = 0
    for section in bilan.sections:
        figures = []
        for grandeur in section.grandeurs:
            rang += 1
            figure = f"figures/{rang:02d}_{_nom_simple(grandeur.serie.nom)}.pdf"
            _dessiner(grandeur, periode, dossier / figure)
            figures.append(figure)
        corps.append(_section(bilan, section, figures))
    source = _document(bilan, corps, mise_en_page is not None)
    (dossier / FICHIER_TEX).write_text(source, encoding="utf-8")
    compilation = compiler(dossier, FICHIER_TEX)
    if compilation.pdf is None:
        raise BilanImpossible(f"Le PDF n'a pas pu être fait.\n\n{compilation.journal}")
    perdus = sorted(set(_CARACTERE_PERDU.findall(compilation.journal)))
    avertissements = ()
    if perdus:
        avertissements = (
            "Caractères absents de la police, donc non imprimés dans le PDF : "
            f"{' '.join(perdus)}",
        )
    return BilanCompose(compilation.pdf, avertissements)


def _copier_mise_en_page(source: Path, dossier: Path) -> None:
    """Copie la mise en page et les fichiers qu'elle cite : les sources se suffisent."""
    try:
        texte = source.read_text(encoding="utf-8")
        (dossier / MISE_EN_PAGE).write_text(texte, encoding="utf-8")
        for cite in _FICHIER_CITE.findall(texte):
            for suffixe in ("", ".pdf", ".png", ".jpg", ".jpeg", ".tex"):
                relatif = f"{cite.strip()}{suffixe}"
                if Path(relatif).is_absolute() or ".." in Path(relatif).parts:
                    continue  # laissé où il est
                if (source.parent / relatif).is_file():
                    cible = dossier / relatif
                    cible.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(source.parent / relatif, cible)
    except (OSError, UnicodeDecodeError) as erreur:
        raise BilanImpossible(
            f"La mise en page « {source} » est illisible : {erreur}"
        ) from erreur


def _nom_simple(nom: str) -> str:
    sans_accent = unicodedata.normalize("NFKD", nom).encode("ascii", "ignore").decode()
    return re.sub(r"[^A-Za-z0-9]+", "_", sans_accent).strip("_") or "graphe"


def _dessiner(grandeur: GrandeurDuBilan, periode: Periode | None, chemin: Path) -> None:
    figure = Figure(figsize=(_LARGEUR, _HAUTEUR))
    axes = figure.add_subplot()
    figure.subplots_adjust(left=0.1, right=0.92, bottom=0.11, top=0.96)
    dessiner_carte(axes, grandeur.serie, grandeur.suivie, periode)
    figure.savefig(chemin)


# --- Document -----------------------------------------------------------------------------------


def _document(bilan: Bilan, corps: list[str], mise_en_page: bool) -> str:
    seule = len(bilan.sections) == 1
    titre = "Bilan de suivi"
    if seule:
        titre += f" : {bilan.sections[0].machine.nom}"
    couleurs = [
        rf"\definecolor{{etat{niveau.name.lower().replace('_', '')}}}{{HTML}}"
        rf"{{{COULEURS[niveau].lstrip('#').upper()}}}"
        for niveau in Niveau
    ]
    identite = [
        rf"{{\LARGE\bfseries {texte_latex(titre)}\par}}\medskip",
        rf"{texte_latex(bilan.site)}\par" if bilan.site else "",
        rf"Établi le {bilan.date:%d/%m/%Y} par {texte_latex(bilan.auteur or '—')}\par",
        rf"Période : {ecrire_periode(bilan)}\par",
    ]
    return "\n".join(
        [
            "% Bilan écrit par MedPhysSuivi. Se compile avec LuaLaTeX ou pdfLaTeX.",
            r"\documentclass[a4paper,11pt]{article}",
            r"\usepackage{iftex}",
            r"\ifPDFTeX\usepackage[T1]{fontenc}\usepackage[utf8]{inputenc}\fi",
            r"\usepackage[french]{babel}",
            r"\usepackage{amssymb,array,booktabs,graphicx,longtable,xcolor}",
            r"\setlength{\textwidth}{17cm}\setlength{\oddsidemargin}{-0.04cm}",
            r"\setlength{\textheight}{24.5cm}\setlength{\topmargin}{-1.5cm}",
            r"\setlength{\parindent}{0pt}\setlength{\parskip}{4pt}",
            r"\setcounter{secnumdepth}{0}",
            "% Un caractère absent de la police est écrit dans le journal, puis signalé.",
            r"\tracinglostchars=2",
            *couleurs,
            "% Mise en page commune, facultative : elle peut redéfinir ce qui précède.",
            r"\input{mise_en_page}" if mise_en_page else "% (aucune)",
            r"\begin{document}",
            "% Le texte s'imprime comme il est écrit, sans espace ajoutée avant « : ».",
            r"\NoAutoSpacing",
            *identite,
            "\n\\clearpage\n".join(corps),
            r"\bigskip",
            rf"{{\footnotesize MedPhysSuivi {__version__}. Les valeurs sont celles des "
            r"analyses enregistrées dans le cahier ; rien n'est recalculé ici, sauf le "
            r"centre et $\sigma$ des mesures de référence.\par}",
            r"\end{document}",
            "",
        ]
    )


def _etat(niveau: Niveau) -> str:
    nom = niveau.name.lower().replace("_", "")
    return (
        rf"\textcolor{{etat{nom}}}{{{_SYMBOLES[niveau]}}}~"
        rf"{texte_latex(LIBELLES[niveau])}"
    )


def _unite(grandeur: GrandeurDuBilan) -> str:
    unite = grandeur.serie.unite
    return "" if unite in ("", "1") else unite


def _tolerance(grandeur: GrandeurDuBilan) -> str:
    """La tolérance dans l'unité de la grandeur, même si elle a été choisie en %."""
    carte = grandeur.suivie.carte
    if carte.tolerance is None:
        minimum, maximum = carte.bornes
        if minimum is None and maximum is None:
            return "—"
        if maximum is None:
            return f"≥ {ecrire_nombre(minimum)}"
        if minimum is None:
            return f"≤ {ecrire_nombre(maximum)}"
        return f"{ecrire_nombre(minimum)} à {ecrire_nombre(maximum)}"
    ecart = f"± {ecrire_nombre(carte.tolerance)}"
    if grandeur.decision.reglages.cible is None:
        return f"centre {ecart}"
    return f"{ecrire_nombre(carte.cible)} {ecart}"


def _section(bilan: Bilan, section: SectionBilan, figures: list[str]) -> str:
    constats = [constater(g, bilan.periode) for g in section.grandeurs]
    lignes = []
    if len(bilan.sections) > 1:
        lignes.append(rf"\section{{{texte_latex(section.machine.nom)}}}")
    lignes += [
        rf"{texte_latex(section.machine.service)}\par"
        if section.machine.service
        else "",
        rf"Identifiant : {texte_latex(section.machine.identifiant)}\par"
        if section.machine.identifiant
        else "",
        r"\subsection{Récapitulatif}",
        *_recapitulatif(section, constats),
        r"{\small L'état est celui de la dernière mesure non exclue de la période. "
        r"Référence et $\sigma$ : moyenne et écart-type des mesures de référence, prises "
        r"dans toute la série. U : incertitude élargie ($k = 2$).\par}",
        r"{\small Sur les graphes : rond conforme, triangle alerte, losange action, carré "
        r"hors tolérance, croix exclu ; symbole creux : donnée historique ; fond gris : "
        r"période de référence ; barres : U.\par}",
    ]
    if section.a_signaler:
        lignes += [r"\subsection{À signaler}", *_liste(section.a_signaler)]
    for grandeur, constat, figure in zip(
        section.grandeurs, constats, figures, strict=True
    ):
        lignes.append(_grandeur(grandeur, constat, figure))
    return "\n".join(ligne for ligne in lignes if ligne)


def _recapitulatif(section: SectionBilan, constats: list[Constat]) -> list[str]:
    lignes = [
        r"{\small\setlength{\tabcolsep}{4pt}",
        r"\begin{longtable}{@{}>{\raggedright\arraybackslash}p{4.1cm}lllll"
        r">{\raggedright\arraybackslash}p{2.9cm}@{}}",
        r"\toprule",
        r"Grandeur & Date & Valeur ± U & Référence & $\sigma$ & Tolérance & État \\",
        r"\midrule\endhead",
        r"\bottomrule\endlastfoot",
    ]
    for grandeur, constat in zip(section.grandeurs, constats, strict=True):
        carte, unite = grandeur.suivie.carte, _unite(grandeur)
        quand, valeur, etat = "—", "—", "Aucune mesure"
        if constat.position is not None:
            point = grandeur.serie.points[constat.position]
            quand = f"{point.date:%d/%m/%Y}"
            valeur = ecrire_mesure(point.valeur, point.u)
            etat = _etat(constat.niveau) + (
                r" \emph{(brouillon)}" if point.brouillon else ""
            )
        nom = grandeur.libelle + (f" ({unite})" if unite else "")
        cellules = [
            texte_latex(nom),
            quand,
            texte_latex(valeur),
            texte_latex(ecrire_nombre(carte.centre, carte.sigma)),
            texte_latex(ecrire_nombre(carte.sigma, carte.sigma)),
            texte_latex(_tolerance(grandeur)),
            etat,
        ]
        lignes.append(" & ".join(cellules) + r" \\")
    return [*lignes, r"\end{longtable}}"]


def _liste(textes: tuple[str, ...] | list[str]) -> list[str]:
    return [
        r"\begin{itemize}",
        *(rf"\item {texte_latex(texte)}" for texte in textes),
        r"\end{itemize}",
    ]


def _grandeur(grandeur: GrandeurDuBilan, constat: Constat, figure: str) -> str:
    """Titre, graphe, ce qu'on y voit, réglages et commentaire d'une grandeur."""
    commentaire = grandeur.commentaire
    lignes = [
        # Le titre reste avec son graphe.
        r"\begin{minipage}{\linewidth}",
        rf"\subsection{{{texte_latex(grandeur.libelle)}}}",
        rf"{{\footnotesize {texte_latex(grandeur.serie.nom)}\par}}",
        rf"\includegraphics[width=\linewidth]{{{figure}}}\par",
        r"\end{minipage}\par",
        texte_latex(_compter(constat)) + r"\par",
        r"\textbf{Commentaire}\par",
    ]
    if commentaire is None:
        lignes.append(r"\emph{Sans commentaire.}\par")
    else:
        lignes.append(texte_latex(commentaire.texte) + r"\par")
        lignes.append(rf"\emph{{{texte_latex(signature(commentaire))}}}\par")
    lignes.append(r"{\small\textbf{Réglages}\par")
    lignes += [texte_latex(ligne) + r"\par" for ligne in _reglages(grandeur)]
    lignes.append("}")
    return "\n".join(lignes)


def _compter(constat: Constat) -> str:
    """« 12 mesures dans la période : 10 conformes, 2 alertes. »"""
    if not constat.mesures:
        return "Aucune mesure dans la période."
    noms = {
        Niveau.CONFORME: "conforme"
        if constat.niveaux.get(Niveau.CONFORME) == 1
        else "conformes",
        Niveau.ALERTE: "en alerte (> 2σ)",
        Niveau.ACTION: "en action (> 3σ)",
        Niveau.HORS_TOLERANCE: "hors tolérance",
        Niveau.NON_JUGE: "sans jugement",
    }
    details = [f"{nombre} {noms[niveau]}" for niveau, nombre in constat.niveaux.items()]
    if constat.exclus:
        details.append(f"{constat.exclus} exclue" + ("s" if constat.exclus > 1 else ""))
    mesures = "mesure" if constat.mesures == 1 else "mesures"
    phrase = f"{constat.mesures} {mesures} dans la période : {', '.join(details)}."
    if constat.brouillons:
        phrase += f" Dans une page encore en brouillon : {constat.brouillons}."
    return phrase


def _reglages(grandeur: GrandeurDuBilan) -> list[str]:
    """Référence, tolérance, dernière décision, points exclus et avertissements."""
    serie, suivie, decision = grandeur.serie, grandeur.suivie, grandeur.decision
    carte, reglages = suivie.carte, decision.reglages
    unite = f" {_unite(grandeur)}" if _unite(grandeur) else ""
    references = [
        p.date
        for p, retenu in zip(serie.points, carte.tableau["reference"], strict=True)
        if retenu
    ]
    if references:
        texte = (
            f"Référence : mesures du {min(references):%d/%m/%Y} au {max(references):%d/%m/%Y}, "
            f"{len(references)} sur {reglages.nombre_reference} demandées"
        )
        if math.isfinite(carte.sigma):
            texte += (
                f" ; centre {ecrire_nombre(carte.centre, carte.sigma)}{unite}, "
                f"σ = {ecrire_nombre(carte.sigma, carte.sigma)}{unite}"
            )
        lignes = [texte + "."]
    else:
        lignes = ["Référence : aucune mesure."]
    if not reglages.a_tolerance:
        lignes.append("Tolérance : aucune.")
    else:
        source = f" ({reglages.source})" if reglages.source else ""
        relative = ""
        if reglages.relative:
            de = "du centre" if reglages.cible is None else "de la valeur cible"
            relative = f", soit {ecrire_nombre(reglages.tolerance)} % {de}"
        lignes.append(f"Tolérance : {_tolerance(grandeur)}{unite}{relative}{source}.")
    lignes.append(
        f"Dernière décision : {decision.motif}, par {decision.auteur} le "
        f"{decision.date.astimezone():%d/%m/%Y}."
    )
    for position, motif in sorted(suivie.positions_exclues.items()):
        point = serie.points[position]
        lignes.append(
            f"Point exclu du {point.date:%d/%m/%Y} "
            f"({ecrire_mesure(point.valeur, point.u)}{unite}) : {motif}"
        )
    return [*lignes, *(f"Attention : {a}" for a in suivie.avertissements)]
