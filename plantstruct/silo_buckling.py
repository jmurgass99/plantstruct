"""plantstruct.silo_buckling
===========================
Cálculo de pandeo meridional de láminas cilíndricas en silos y depósitos (EN 1993-1-6).
Consolidado desde SiloBucklingJm.
"""
from __future__ import annotations
import math
import warnings
from typing import Literal

_C_MERIDIONAL = 0.605

#: Curva de capacidad meridional, EN 1993-1-6 Anexo D: esbeltez límite de plastificación,
#: factor del rango plástico y exponente de interacción.
LAMBDA_X0 = 0.20
BETA = 0.60
ETA = 1.0

QUALITY_Q = {
    "A": 40.0,
    "B": 25.0,
    "C": 16.0,
    "Q40": 40.0,
    "Q25": 25.0,
    "Q16": 16.0,
}


def meridional_critical_stress(E: float, t: float, r: float) -> float:
    """Tensión crítica elástica meridional sigma_cr = 0.605 * E * t / r."""
    if E <= 0.0:
        raise ValueError("E must be positive")
    if t <= 0.0:
        raise ValueError("t must be positive")
    if r <= 0.0:
        raise ValueError("r must be positive")
    return _C_MERIDIONAL * E * t / r


def imperfection_alpha(r: float, t: float, quality_class: str) -> float:
    """Factor de reducción por imperfecciones alpha (EN 1993-1-6 Anexo D)."""
    q_key = quality_class.upper() if isinstance(quality_class, str) else quality_class
    if q_key not in QUALITY_Q:
        raise ValueError(f"unknown quality_class {quality_class!r}; use one of {sorted(QUALITY_Q)}")
    if r <= 0.0 or t <= 0.0:
        raise ValueError("r and t must be positive")
    Q = QUALITY_Q[q_key]
    dwk_over_t = (1.0 / Q) * math.sqrt(r / t)
    return 0.62 / (1.0 + 1.91 * dwk_over_t ** 1.44)


def buckling_resistance(E: float, t: float, r: float, quality_class: str | None = None, alpha: float | None = None,
                        fyk: float | None = None) -> dict[str, float]:
    """Resistencia característica de pandeo meridional sigma_Rk = chi * f_yk (EN 1993-1-6 §8.5.2).

        lambda = sqrt(f_yk/sigma_cr)          lambda_p = sqrt(alpha/(1 - beta))
        lambda <= lambda_0:  chi = 1
        intermedio:          chi = 1 - beta·((lambda - lambda_0)/(lambda_p - lambda_0))^eta
        lambda >= lambda_p:  chi = alpha/lambda²   (es decir, sigma_Rk = alpha·sigma_cr)

    Sin ``fyk`` se devuelve la resistencia ELÁSTICA alpha·sigma_cr, que en cilindros robustos
    supera el límite elástico del acero, y se emite un aviso. No se considera el efecto
    favorable de la presión interior ni el pandeo de pie de elefante.

    Requiere quality_class o alpha explícito. No asume una calidad de fabricación por defecto
    (asumir 'B' en silencio infla la capacidad 1.513x respecto a calidad normal 'C').
    """
    sigma_cr = meridional_critical_stress(E=E, t=t, r=r)
    if alpha is None:
        if quality_class is None:
            raise ValueError(
                "quality_class or alpha must be provided explicitly (no default fabrication quality assumed; "
                f"use one of {sorted(QUALITY_Q)})"
            )
        alpha = imperfection_alpha(r=r, t=t, quality_class=quality_class)
    if not 0.0 < alpha <= 1.0:
        raise ValueError("alpha must be in (0, 1]")
    if fyk is None:
        warnings.warn(
            "buckling_resistance sin fyk: sigma_Rk es la resistencia elastica alpha*sigma_cr, "
            "sin limitar por plastificacion; puede superar el limite elastico.",
            UserWarning, stacklevel=2,
        )
        return {"sigma_cr": sigma_cr, "alpha": alpha, "sigma_Rk": alpha * sigma_cr}
    if fyk <= 0.0:
        raise ValueError("fyk must be positive")
    lam = math.sqrt(fyk / sigma_cr)
    lam_p = math.sqrt(alpha / (1.0 - BETA))
    if lam <= LAMBDA_X0:
        chi = 1.0
    elif lam >= lam_p:
        chi = alpha / lam ** 2
    else:
        chi = 1.0 - BETA * ((lam - LAMBDA_X0) / (lam_p - LAMBDA_X0)) ** ETA
    chi = min(chi, 1.0)
    return {
        "sigma_cr": sigma_cr, "alpha": alpha, "lambda_x": lam, "lambda_p": lam_p,
        "chi": chi, "sigma_Rk": chi * fyk,
    }


__all__ = [
    "meridional_critical_stress",
    "imperfection_alpha",
    "buckling_resistance",
    "QUALITY_Q",
]
