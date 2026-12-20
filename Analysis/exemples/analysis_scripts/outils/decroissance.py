"""Ajustement d'une décroissance exponentielle : un module perso, importé par un script."""

from dataclasses import dataclass

import numpy as np
from scipy.optimize import curve_fit


@dataclass(frozen=True)
class AjustementExponentiel:
    """A(t) = A0 · exp(-λ t), avec la matrice de covariance de (A0, λ)."""

    a0: float
    lambda_: float
    covariance: np.ndarray

    @property
    def u_a0(self) -> float:
        return float(np.sqrt(self.covariance[0, 0]))

    @property
    def u_lambda(self) -> float:
        return float(np.sqrt(self.covariance[1, 1]))

    @property
    def periode(self) -> float:
        return float(np.log(2) / self.lambda_)

    @property
    def u_periode(self) -> float:
        return float(np.log(2) / self.lambda_**2 * self.u_lambda)

    def evaluer(self, t: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """La fonction ajustée et son incertitude-type, par propagation de la covariance."""
        t = np.asarray(t, dtype=float)
        valeur = self.a0 * np.exp(-self.lambda_ * t)
        derivees = np.vstack(
            (np.exp(-self.lambda_ * t), -self.a0 * t * np.exp(-self.lambda_ * t))
        )
        variance = np.einsum("in,ij,jn->n", derivees, self.covariance, derivees)
        return valeur, np.sqrt(np.maximum(variance, 0.0))


def ajuster_exponentielle(
    t: np.ndarray, a: np.ndarray, u_a: np.ndarray | None = None
) -> AjustementExponentiel:
    """Moindres carrés, pondérés par u_a s'il est donné."""
    t, a = np.asarray(t, dtype=float), np.asarray(a, dtype=float)
    depart = (a[0], np.log(2) / 6.0)
    parametres, covariance = curve_fit(
        lambda x, a0, lam: a0 * np.exp(-lam * x),
        t,
        a,
        p0=depart,
        sigma=None if u_a is None else np.asarray(u_a, dtype=float),
        absolute_sigma=u_a is not None,
    )
    return AjustementExponentiel(float(parametres[0]), float(parametres[1]), covariance)
