"""Dessin des résultats en figures matplotlib, sans Qt : pour le rapport et les tests.

L'interface montre les mêmes résultats avec les composants du cahier ; ici, on les fige en
images claires, comme le papier.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace

import numpy as np
from matplotlib.figure import Figure
from matplotlib.patches import Ellipse, Rectangle

from medphysanalysis.script import Graphe, Image, RoiDicom, Serie, SerieDICOM

COULEURS = (
    "#1f5fa8",
    "#d1495b",
    "#2e933c",
    "#e08e00",
    "#7b4fa0",
    "#1b998b",
    "#8a6d3b",
    "#555555",
)
MARQUEURS = ("o", "s", "^", "D", "v", "P", "X", "*")
FORMAT = (7.0, 4.4)


def libelle(serie: Serie) -> str:
    return serie.nom if serie.unite in ("", "1") else f"{serie.nom} ({serie.unite})"


def _barres(serie: Serie, k: float) -> np.ndarray | None:
    return None if serie.u is None else k * np.asarray(serie.u, dtype=float)


COULEUR_EXCLU = "#c0392b"


def sans_exclus(graphe: Graphe) -> Graphe:
    """Le graphe dont les séries n'ont plus les points exclus (NaN) : ils sont tracés à part."""
    masque = graphe.points_exclus
    if graphe.z is not None or not masque.any():
        return graphe

    def masquer(serie: Serie) -> Serie:
        valeurs = np.asarray(serie.valeurs, dtype=float).copy()
        valeurs[masque] = np.nan
        return replace(serie, valeurs=valeurs)

    return replace(graphe, y=tuple(masquer(s) for s in graphe.series))


def marquer_exclus(axes: object, graphe: Graphe, k: float) -> bool:
    """Trace les points exclus : marqueur creux gris, croix rouge et mention « exclu ».

    Ils restent sur le graphe, pour qu'on voie ce qui a été écarté. Renvoie True s'il y en a.
    """
    masque = graphe.points_exclus
    if graphe.z is not None or not masque.any():
        return False
    x = np.asarray(graphe.x.valeurs, dtype=float)[masque]
    ux = _barres(graphe.x, k)
    for rang, serie in enumerate(graphe.series):
        y = np.asarray(serie.valeurs, dtype=float)[masque]
        uy = _barres(serie, k)
        axes.errorbar(
            x,
            y,
            xerr=None if ux is None or not graphe.barres else ux[masque],
            yerr=None if uy is None or not graphe.barres else uy[masque],
            color="#999999",
            marker="o",
            markersize=7,
            markerfacecolor="none",
            linestyle="none",
            elinewidth=0.8,
            capsize=2,
            zorder=4,
        )
        axes.plot(
            x,
            y,
            linestyle="none",
            marker="x",
            markersize=9,
            markeredgewidth=1.8,
            color=COULEUR_EXCLU,
            label="point exclu" if rang == 0 else None,
            zorder=5,
        )
        for xi, yi in zip(x, y, strict=True):
            if np.isfinite(xi) and np.isfinite(yi):
                axes.annotate(
                    "exclu",
                    xy=(xi, yi),
                    xytext=(7, -11),
                    textcoords="offset points",
                    fontsize=8,
                    color=COULEUR_EXCLU,
                    fontstyle="italic",
                )
    return True


def _style(axes: object) -> None:
    axes.grid(True, color="#dddddd", linewidth=0.7)
    axes.set_axisbelow(True)
    for cote, bord in axes.spines.items():
        bord.set_color("#bbbbbb")
        bord.set_visible(cote in ("left", "bottom"))


def dessiner_graphe(graphe: Graphe, k: float = 2.0) -> Figure:
    """Un graphe 2D ou 3D, barres d'erreur à U = k·u."""
    figure = Figure(figsize=FORMAT, layout="constrained")
    x = np.asarray(graphe.x.valeurs, dtype=float)
    if graphe.z is not None:
        axes = figure.add_subplot(projection="3d")
        y = np.asarray(graphe.series[0].valeurs, dtype=float)
        z = np.asarray(graphe.z.valeurs, dtype=float)
        if graphe.surface:
            valides = np.isfinite(x) & np.isfinite(y) & np.isfinite(z)
            try:
                axes.plot_trisurf(
                    x[valides], y[valides], z[valides], color=COULEURS[0], alpha=0.3
                )
            except (ValueError, RuntimeError):
                pass
        axes.plot(
            x,
            y,
            z,
            color=COULEURS[0],
            marker="o",
            markersize=4,
            linestyle="-" if graphe.relier and not graphe.surface else "none",
        )
        axes.set_xlabel(libelle(graphe.x))
        axes.set_ylabel(libelle(graphe.series[0]))
        axes.set_zlabel(libelle(graphe.z))
    else:
        axes = figure.add_subplot()
        _style(axes)
        complet, graphe = graphe, sans_exclus(graphe)
        for rang, serie in enumerate(graphe.series):
            axes.errorbar(
                x,
                np.asarray(serie.valeurs, dtype=float),
                xerr=_barres(graphe.x, k) if graphe.barres else None,
                yerr=_barres(serie, k) if graphe.barres else None,
                color=COULEURS[rang % len(COULEURS)],
                marker=MARQUEURS[rang % len(MARQUEURS)],
                markersize=6,
                markeredgecolor="white",
                linestyle="-" if graphe.relier else "none",
                linewidth=1.4,
                elinewidth=1,
                capsize=3,
                label=serie.nom,
            )
        for rang, courbe in enumerate(graphe.courbes, start=len(graphe.series)):
            couleur = COULEURS[rang % len(COULEURS)]
            cx, cy = (
                np.asarray(courbe.x, dtype=float),
                np.asarray(courbe.y, dtype=float),
            )
            axes.plot(cx, cy, color=couleur, linewidth=1.5, label=courbe.nom)
            if courbe.u is not None:
                bande = k * np.asarray(courbe.u, dtype=float)
                axes.fill_between(cx, cy - bande, cy + bande, color=couleur, alpha=0.15)
        for repere in graphe.reperes:
            if repere.x is None:
                axes.axhline(
                    repere.y,
                    color=repere.couleur or "#777777",
                    linewidth=1,
                    linestyle="--",
                )
                axes.annotate(
                    repere.nom,
                    xy=(1.0, repere.y),
                    xycoords=("axes fraction", "data"),
                    xytext=(-4, 3),
                    textcoords="offset points",
                    ha="right",
                    fontsize=8,
                )
            else:
                axes.plot(
                    [repere.x],
                    [repere.y],
                    marker="o",
                    markersize=10,
                    markerfacecolor="none",
                    markeredgecolor=repere.couleur or "#333333",
                )
                axes.annotate(
                    repere.nom,
                    xy=(repere.x, repere.y),
                    xytext=(6, 6),
                    textcoords="offset points",
                    fontsize=8,
                )
        exclus = marquer_exclus(axes, complet, k)
        axes.set_xlabel(libelle(graphe.x))
        if len(graphe.series) == 1 and not graphe.courbes and not exclus:
            axes.set_ylabel(libelle(graphe.series[0]))
        else:
            unite = graphe.series[0].unite
            axes.set_ylabel("" if unite in ("", "1") else unite)
            axes.legend(frameon=False, fontsize=8)
        if graphe.echelle_x == "log":
            axes.set_xscale("log", nonpositive="clip")
        if graphe.echelle_y == "log":
            axes.set_yscale("log", nonpositive="clip")
    if graphe.titre:
        axes.set_title(graphe.titre, fontsize=10)
    return figure


def coupe_milieu(donnees: np.ndarray) -> np.ndarray:
    """L'image elle-même en 2D, la coupe du milieu en 3D."""
    return donnees if donnees.ndim == 2 else donnees[donnees.shape[0] // 2]


def dessiner_image(image: Image) -> Figure:
    """Une image 2D, ou la coupe du milieu d'un volume, avec sa superposition et son échelle."""
    figure = Figure(figsize=(5.5, 4.6), layout="constrained")
    axes = figure.add_subplot()
    donnees = coupe_milieu(np.asarray(image.donnees, dtype=float))
    dy, dx = image.espacement[-2], image.espacement[-1]
    etendue = (0, donnees.shape[1] * dx, donnees.shape[0] * dy, 0)
    dessin = axes.imshow(donnees, cmap="gray", extent=etendue)
    barre = figure.colorbar(dessin, ax=axes, shrink=0.85)
    barre.set_label(image.unite)
    if image.superposition is not None:
        superposition = coupe_milieu(np.asarray(image.superposition, dtype=float))
        masquee = np.ma.masked_where(superposition == 0, superposition)
        axes.imshow(masquee, cmap="jet", alpha=0.45, extent=etendue)
    axes.set_xlabel("x (mm)")
    axes.set_ylabel("y (mm)")
    titre = image.titre
    if np.asarray(image.donnees).ndim == 3:
        milieu = np.asarray(image.donnees).shape[0] // 2
        titre = f"{titre} — coupe {milieu}".strip(" —")
    if titre:
        axes.set_title(titre, fontsize=10)
    return figure


def dessiner_dicom(
    serie: SerieDICOM,
    coupe: int | None,
    plan: str = "axial",
    rois: Sequence[RoiDicom] = (),
    titre: str = "",
) -> Figure:
    """Une coupe d'une série DICOM avec ses ROI, fenêtrée automatiquement."""
    from medphystools.volumes import fenetre_automatique  # noqa: PLC0415

    volume = serie.volume()
    indice = serie.nombre_de_coupes(plan) // 2 if coupe is None else coupe
    donnees = serie.coupe(indice, plan)
    bas, haut = fenetre_automatique(volume)
    figure = Figure(figsize=(5.5, 4.8), layout="constrained")
    axes = figure.add_subplot()
    axes.imshow(donnees, cmap="gray", vmin=bas, vmax=haut)
    for rang, roi in enumerate(rois):
        if roi.indice is not None and roi.indice != indice:
            continue
        (x1, y1), (x2, y2) = roi.coin1, roi.coin2
        couleur = COULEURS[rang % len(COULEURS)]
        if roi.forme == "rectangle":
            forme = Rectangle((min(x1, x2), min(y1, y2)), abs(x2 - x1), abs(y2 - y1))
        else:
            forme = Ellipse(((x1 + x2) / 2, (y1 + y2) / 2), abs(x2 - x1), abs(y2 - y1))
        forme.set(fill=False, edgecolor=couleur, linewidth=1.5)
        axes.add_patch(forme)
        axes.annotate(roi.nom, xy=(max(x1, x2), min(y1, y2)), color=couleur, fontsize=8)
    axes.set_axis_off()
    axes.set_title(titre or f"{serie.nom} — {plan}, coupe {indice}", fontsize=10)
    return figure
