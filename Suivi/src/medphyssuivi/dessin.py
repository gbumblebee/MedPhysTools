"""Dessin d'une carte de contrôle avec un axe de dates, sans Qt : écran et bilan imprimé.

L'état d'un point se lit à sa forme et à sa couleur, jamais à la seule couleur.
"""

import math
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta

import matplotlib.dates as mdates
import numpy as np
from matplotlib.axes import Axes

from medphyssuivi.etat import LIBELLES, Niveau, niveau_du_point
from medphyssuivi.reglages import CarteSuivie
from medphyssuivi.series import Point, SerieSuivie

# Lisibles sur les deux thèmes.
COULEURS: Mapping[Niveau, str] = {
    Niveau.HORS_TOLERANCE: "#9b6bc4",
    Niveau.ACTION: "#d6453a",
    Niveau.ALERTE: "#e08e00",
    Niveau.CONFORME: "#2e933c",
    Niveau.NON_JUGE: "#8a94a0",
}
MARQUEURS: Mapping[Niveau, str] = {
    Niveau.HORS_TOLERANCE: "s",
    Niveau.ACTION: "D",
    Niveau.ALERTE: "^",
    Niveau.CONFORME: "o",
    Niveau.NON_JUGE: "o",
}
# La même légende en texte, pour l'affichage au-dessus des cartes.
SYMBOLES: Mapping[Niveau, str] = {
    Niveau.CONFORME: "●",
    Niveau.ALERTE: "▲",
    Niveau.ACTION: "◆",
    Niveau.HORS_TOLERANCE: "■",
    Niveau.NON_JUGE: "●",
}

Periode = tuple[datetime, datetime]
_HAUTEUR_ETIQUETTE = 10  # en points


@dataclass(frozen=True)
class CouleursDessin:
    """Les couleurs neutres du dessin ; par défaut, celles du papier."""

    fond: str = "#ffffff"
    texte: str = "#1f2933"
    discret: str = "#5f6b7a"
    grille: str = "#e3e6ea"


def instant(point: Point) -> datetime:
    """La date d'un point telle que notée sur place, sans fuseau : celle de l'axe."""
    return point.date.replace(tzinfo=None)


def etendue(series: list[SerieSuivie]) -> Periode | None:
    """La période couverte par des séries, avec une petite marge."""
    dates = [instant(p) for serie in series for p in serie.points]
    if not dates:
        return None
    marge = max((max(dates) - min(dates)) * 0.03, timedelta(days=1))
    return min(dates) - marge, max(dates) + marge


def positions_visibles(serie: SerieSuivie, periode: Periode | None) -> list[int]:
    """Les points d'une série qui ont une valeur et tombent dans la période."""
    return [
        i
        for i, p in enumerate(serie.points)
        if math.isfinite(p.valeur)
        and (periode is None or periode[0] <= instant(p) <= periode[1])
    ]


def dessiner_carte(  # noqa: PLR0913 - chaque réglage du dessin est nommé
    axes: Axes,
    serie: SerieSuivie,
    suivie: CarteSuivie,
    periode: Periode | None = None,
    couleurs: CouleursDessin | None = None,
    k: float = 2.0,
) -> None:
    """Trace une carte de contrôle : points avec U = k·u, limites, référence, exclusions."""
    c = couleurs or CouleursDessin()
    periode = periode or etendue([serie])
    visibles = positions_visibles(serie, periode)
    _preparer(axes, c, serie.unite)
    _tracer_reference(axes, serie, suivie, c)
    _tracer_limites(axes, suivie, c)
    _tracer_versions(axes, serie, periode, c)
    _tracer_points(axes, serie, suivie, visibles, c, k)
    if periode is not None:
        axes.set_xlim(*periode)
    _cadrer(axes, serie, suivie, visibles, k)
    _nommer_limites(axes, serie, suivie, c)
    if not visibles:
        axes.text(
            0.5,
            0.5,
            "Aucune mesure dans cette période",
            transform=axes.transAxes,
            ha="center",
            color=c.discret,
        )


def _preparer(axes: Axes, c: CouleursDessin, unite: str) -> None:
    axes.set_facecolor(c.fond)
    axes.grid(True, color=c.grille, linewidth=0.7)
    axes.set_axisbelow(True)
    for cote, bord in axes.spines.items():
        bord.set_color(c.grille)
        bord.set_visible(cote in ("left", "bottom"))
    axes.tick_params(colors=c.discret, labelsize=8, length=0)
    axes.set_ylabel("" if unite in ("", "1") else unite, color=c.discret, fontsize=9)
    repere = mdates.AutoDateLocator(minticks=3, maxticks=9)
    axes.xaxis.set_major_locator(repere)
    axes.xaxis.set_major_formatter(_format_dates(repere))


def _format_dates(repere: mdates.AutoDateLocator) -> mdates.AutoDateFormatter:
    """Des dates en chiffres : elles ne dépendent pas de la langue du système."""
    formateur = mdates.AutoDateFormatter(repere)
    for pas in formateur.scaled:
        if pas >= mdates.DAYS_PER_YEAR:
            formateur.scaled[pas] = "%Y"
        elif pas >= mdates.DAYS_PER_MONTH:
            formateur.scaled[pas] = "%m/%Y"
        elif pas >= 1:
            formateur.scaled[pas] = "%d/%m/%Y"
        else:
            formateur.scaled[pas] = "%d/%m %H:%M"
    return formateur


def _tracer_reference(
    axes: Axes, serie: SerieSuivie, suivie: CarteSuivie, c: CouleursDessin
) -> None:
    """Un fond léger sur la période de référence."""
    dates = [
        instant(p)
        for p, retenu in zip(
            serie.points, suivie.carte.tableau["reference"], strict=True
        )
        if retenu
    ]
    if not dates:
        return
    demi = timedelta(hours=12)
    axes.axvspan(
        min(dates) - demi, max(dates) + demi, color=c.discret, alpha=0.1, linewidth=0
    )
    axes.annotate(
        "référence",
        xy=(min(dates) - demi, 1),
        xycoords=("data", "axes fraction"),
        xytext=(3, -10),
        textcoords="offset points",
        fontsize=8,
        color=c.discret,
        annotation_clip=True,
    )


def _limites(suivie: CarteSuivie) -> list[tuple[str, float, Niveau | None]]:
    carte = suivie.carte
    limites: list[tuple[str, float, Niveau | None]] = []
    if math.isfinite(carte.centre):
        limites.append(("centre", carte.centre, None))
    if math.isfinite(carte.sigma):
        for n, niveau in ((2, Niveau.ALERTE), (3, Niveau.ACTION)):
            limites.append((f"+{n}σ", carte.centre + n * carte.sigma, niveau))
            limites.append((f"−{n}σ", carte.centre - n * carte.sigma, niveau))
    if carte.tolerance is not None and math.isfinite(carte.cible):
        for signe in (1, -1):
            valeur = carte.cible + signe * carte.tolerance
            limites.append(("tolérance", valeur, Niveau.HORS_TOLERANCE))
    return limites


def _tracer_limites(axes: Axes, suivie: CarteSuivie, c: CouleursDessin) -> None:
    for nom, valeur, niveau in _limites(suivie):
        tolerance = niveau is Niveau.HORS_TOLERANCE
        axes.axhline(
            valeur,
            color=c.discret if niveau is None else COULEURS[niveau],
            linewidth=1.4 if tolerance else 1,
            linestyle="-" if niveau is None or tolerance else "--",
            zorder=1.5,
        )


def _nommer_limites(
    axes: Axes, serie: SerieSuivie, suivie: CarteSuivie, c: CouleursDessin
) -> None:
    """Écrit le nom des limites, une fois l'axe cadré."""
    # « tolérance » s'écrit à droite, sauf si « référence » y est déjà.
    retenues = suivie.carte.tableau["reference"]
    dates = [instant(p) for p, r in zip(serie.points, retenues, strict=True) if r]
    a_gauche = bool(dates) and mdates.date2num(min(dates)) > sum(axes.get_xlim()) / 2
    limites = [(nom, valeur) for nom, valeur, _ in _limites(suivie)]
    centre = suivie.carte.centre
    bas, haut = axes.get_ylim()
    points_par_unite = axes.bbox.height / axes.figure.dpi * 72 / (haut - bas)
    for nom, valeur in limites:
        if nom == "tolérance":
            # Au-delà de la ligne, dans le graphe : la marge est celle des σ, et les deux
            # limites peuvent être confondues.
            sens = 1 if valeur >= suivie.carte.cible else -1
            position = (4 if a_gauche else -4, 3 * sens)
            alignement = {
                "ha": "left" if a_gauche else "right",
                "va": "bottom" if sens > 0 else "top",
            }
        else:
            # Dans la marge. Des limites serrées s'écartent du centre pour rester lisibles.
            rang = 0 if nom == "centre" else int(nom[1]) - 1
            sens = 1 if valeur >= centre else -1
            ecart = abs(valeur - centre) * points_par_unite
            decalage = sens * max(rang * _HAUTEUR_ETIQUETTE - ecart, 0)
            position = (4, decalage)
            alignement = {"ha": "left", "va": "center"}
        axes.annotate(
            nom,
            xy=(0 if nom == "tolérance" and a_gauche else 1, valeur),
            xycoords=("axes fraction", "data"),
            xytext=position,
            textcoords="offset points",
            fontsize=8,
            color=c.texte,
            annotation_clip=True,
            **alignement,
        )


def _tracer_versions(
    axes: Axes, serie: SerieSuivie, periode: Periode | None, c: CouleursDessin
) -> None:
    for position in serie.changements_de_version:
        point = serie.points[position]
        quand = instant(point)
        if periode is not None and not periode[0] <= quand <= periode[1]:
            continue
        axes.axvline(quand, color=c.discret, linewidth=1, linestyle=":", zorder=1.4)
        axes.annotate(
            f"script v{point.version}",
            xy=(quand, 0),
            xycoords=("data", "axes fraction"),
            xytext=(3, 4),
            textcoords="offset points",
            fontsize=8,
            color=c.discret,
        )


def _tracer_points(  # noqa: PLR0913
    axes: Axes,
    serie: SerieSuivie,
    suivie: CarteSuivie,
    visibles: list[int],
    c: CouleursDessin,
    k: float,
) -> None:
    exclus = [i for i in visibles if i in suivie.positions_exclues]
    gardes = [i for i in visibles if i not in suivie.positions_exclues]
    points = serie.points
    axes.plot(
        [instant(points[i]) for i in gardes],
        [points[i].valeur for i in gardes],
        color=c.discret,
        linewidth=1,
        alpha=0.7,
        zorder=2,
    )
    axes.errorbar(
        [instant(points[i]) for i in visibles],
        [points[i].valeur for i in visibles],
        yerr=[k * _incertitude(points[i]) for i in visibles],
        linestyle="none",
        ecolor=c.discret,
        elinewidth=1,
        capsize=2,
        zorder=2.5,
    )
    for niveau in Niveau:
        du_niveau = [i for i in gardes if niveau_du_point(suivie, i) is niveau]
        # Un point historique est creux : il n'a ni analyse ni rapport.
        for historique in (False, True):
            choisis = [i for i in du_niveau if points[i].historique is historique]
            if choisis:
                axes.plot(
                    [instant(points[i]) for i in choisis],
                    [points[i].valeur for i in choisis],
                    linestyle="none",
                    marker=MARQUEURS[niveau],
                    markersize=7,
                    markerfacecolor=c.fond if historique else COULEURS[niveau],
                    markeredgecolor=COULEURS[niveau] if historique else c.fond,
                    markeredgewidth=1.6 if historique else 1,
                    zorder=3 + niveau / 10,
                )
    for i in exclus:
        axes.plot(
            [instant(points[i])],
            [points[i].valeur],
            linestyle="none",
            marker="x",
            markersize=8,
            markeredgewidth=1.8,
            color=c.discret,
            zorder=4,
        )
        axes.annotate(
            "exclu",
            xy=(instant(points[i]), points[i].valeur),
            xytext=(7, -10),
            textcoords="offset points",
            fontsize=8,
            fontstyle="italic",
            color=c.discret,
            annotation_clip=True,
        )


def _incertitude(point: Point) -> float:
    return point.u if math.isfinite(point.u) else 0.0


def _cadrer(
    axes: Axes, serie: SerieSuivie, suivie: CarteSuivie, visibles: list[int], k: float
) -> None:
    """Cadre l'axe des valeurs sur les limites et les points visibles."""
    valeurs = [valeur for _, valeur, _ in _limites(suivie)]
    for i in visibles:
        point = serie.points[i]
        ecart = k * _incertitude(point)
        valeurs += [point.valeur - ecart, point.valeur + ecart]
    if not valeurs:
        return
    bas, haut = float(np.min(valeurs)), float(np.max(valeurs))
    marge = (haut - bas) * 0.1 or abs(haut) * 0.05 or 1.0
    axes.set_ylim(bas - marge, haut + marge)


def decrire_point(
    serie: SerieSuivie, suivie: CarteSuivie, position: int, k: float = 2.0
) -> str:
    """Tout ce qu'on sait d'un point, en texte : info-bulle et titre du menu."""
    point = serie.points[position]
    unite = "" if serie.unite in ("", "1") else f" {serie.unite}"
    mesure = f"{point.valeur:.5g}"
    if _incertitude(point):
        mesure += f" ± {k * point.u:.2g}"
    lignes = [f"{point.date:%d/%m/%Y %H:%M}", f"{mesure}{unite}" + f" (k = {k:g})"]
    if not _incertitude(point):
        lignes[1] = f"{mesure}{unite}"
    motif = suivie.positions_exclues.get(position)
    if motif is not None:
        lignes.append(f"Exclu : {motif}")
    else:
        lignes.append(LIBELLES[niveau_du_point(suivie, position)])
    ecart = suivie.carte.tableau["ecart_sigma"].iloc[position]
    if math.isfinite(ecart):
        lignes.append(f"Écart au centre : {ecart:+.2f} σ")
    if suivie.carte.tableau["reference"].iloc[position]:
        lignes.append("Mesure de référence")
    lignes.append(
        f"Page : {point.titre_page}" + (" (brouillon)" if point.brouillon else "")
    )
    if point.historique:
        lignes.append("Donnée historique")
    elif point.version:
        lignes.append(f"Script version {point.version}")
    if point.commentaire:
        lignes.append(point.commentaire)
    return "\n".join(lignes)
