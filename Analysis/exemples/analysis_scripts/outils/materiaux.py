"""Outils communs aux scripts de scanner : géométrie du fantôme et ajustement de droite.

Un module perso n'est qu'un fichier .py rangé dans le dossier des scripts : il est copié
avec l'analyse quand elle est enregistrée, et sa modification relance le calcul.
"""

import numpy as np

RAYON_INSERTS_MM = 58.0  # distance du centre du fantôme au centre des inserts
DIAMETRE_INSERT_MM = 16.0


def ajuster_droite(
    x: np.ndarray, y: np.ndarray, u: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """Moindres carrés pondérés y = a + b·x : coefficients (a, b) et leur covariance.

    Si les résidus dépassent les incertitudes données (χ² réduit > 1), la covariance est
    dilatée d'autant (correction de Birge).
    """
    poids = 1 / np.asarray(u, float) ** 2
    matrice = np.column_stack([np.ones_like(x), x])
    covariance = np.linalg.inv(matrice.T @ (matrice * poids[:, None]))
    coefficients = covariance @ (matrice.T @ (poids * y))
    ddl = max(len(x) - 2, 1)
    chi2 = float(np.sum(poids * (y - matrice @ coefficients) ** 2)) / ddl
    return coefficients, covariance * max(chi2, 1.0)


def evaluer_droite(
    coefficients: np.ndarray, covariance: np.ndarray, x: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """Valeur de la droite et son incertitude-type en chaque x."""
    x = np.atleast_1d(np.asarray(x, float))
    matrice = np.column_stack([np.ones_like(x), x])
    return matrice @ coefficients, np.sqrt(
        np.einsum("ij,jk,ik->i", matrice, covariance, matrice)
    )
