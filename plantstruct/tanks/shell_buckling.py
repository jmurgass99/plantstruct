"""
Pandeo del manto de estanques cilíndricos verticales — API 650 §5.10 / §E.6.2.2
y comprobación de la tracción anular hidrostática.

Esfuerzos:
    σ_axial  = compresión longitudinal impuesta (techo, cargas, momento sísmico)   [entrada]
    σ_hoop   = γ·H_l·D/(2·t)   tracción anular por la presión hidrostática
    σ_cr,ax  = α·E·t/R        pandeo axial, α = 0,6 (API 650 §5.10.3)
    σ_b      = flexión por momento volcante (solo en la verificación completa)   [entrada]
    F_C      = pandeo admisible sísmico API 650 §E.6.2.2.3 (estabilizado por presión interna)
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
import math
from typing import Any


@dataclass(frozen=True)
class ShellBucklingInput:
    D_m: float
    H_shell_m: float
    H_liquid_m: float
    t_shell_mm: float
    sigma_axial_imposed_MPa: float = 0.0   # tributario de techo, momento sísmico, etc.
    E_MPa: float = 200_000.0
    gamma_l_kN_m3: float = 9.81            # peso específico líquido
    Sd_MPa: float = 160.0                  # tensión admisible de diseño del manto (A36: 160 MPa)


@dataclass(frozen=True)
class ShellBucklingResult:
    sigma_axial_demand_MPa: float
    sigma_hoop_demand_MPa: float
    sigma_axial_critical_MPa: float
    sigma_hoop_allowable_MPa: float   # S_d: la tracción anular se compara con la admisible
    DCR_axial: float
    DCR_hoop: float                   # utilización a TRACCIÓN anular
    DCR_interaction: float            # = DCR_axial (la tracción anular no interacciona desfavorablemente)
    is_safe: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "sigma_axial_demand_MPa": self.sigma_axial_demand_MPa,
            "sigma_hoop_demand_MPa": self.sigma_hoop_demand_MPa,
            "sigma_axial_critical_MPa": self.sigma_axial_critical_MPa,
            "sigma_hoop_allowable_MPa": self.sigma_hoop_allowable_MPa,
            "DCR_axial": self.DCR_axial,
            "DCR_hoop": self.DCR_hoop,
            "DCR_interaction": self.DCR_interaction,
            "is_safe": self.is_safe,
        }


def _hoop_stress_MPa(gamma_l_kN_m3: float, H_liquid_m: float, D_m: float, t_mm: float) -> float:
    return gamma_l_kN_m3 * H_liquid_m * D_m / (2.0 * t_mm / 1000.0) / 1000.0


def api650_allowable_shell_buckling_stress_fc(
    D_m: float,
    t_mm: float,
    H_liquid_m: float,
    Fy_MPa: float,
    G: float = 1.0,
) -> float:
    """Esfuerzo admisible de compresión longitudinal F_C según API 650 §E.6.2.2.3 (unidades SI).

    Parámetro de esbeltez hidrostática:
        g_hd = G · H · D² / t²   (con H y D en m, t en mm)
      - Si g_hd >= 44:  F_C = 83 · t / D <= 0.5 · F_ty
      - Si g_hd <  44:  F_C = 83 · t / (2.5 · D) + 7.5 · sqrt(G · H) <= 0.5 · F_ty
    """
    _validar_geometria(D_m, t_mm, "api650_allowable_shell_buckling_stress_fc")
    if Fy_MPa <= 0:
        raise ValueError("Fy_MPa debe ser > 0")
    if H_liquid_m < 0 or G <= 0:
        raise ValueError("H_liquid_m >= 0 y G > 0 requeridos")
    ghd = G * H_liquid_m * (D_m ** 2) / (t_mm ** 2)
    if ghd >= 44.0:
        fc = 83.0 * t_mm / D_m
    else:
        fc = 83.0 * t_mm / (2.5 * D_m) + 7.5 * math.sqrt(G * H_liquid_m)
    return min(fc, 0.5 * Fy_MPa)


def seismic_shell_compression_MPa(
    D_m: float, t_mm: float, W_t_kN: float, M_rw_kNm: float, A_v: float = 0.0,
) -> float:
    """Compresión longitudinal máxima en la base del manto de un tanque ANCLADO (API 650 §E.6.2.2).

        sigma_c = [w_t·(1 + 0,4·A_v) + 1,273·M_rw/D²] / t_s

    Es la estática de un tubo delgado: P/(pi·D·t) + M/(pi·D²·t/4), con 4/pi = 1,273. NO vale
    para tanques autoanclados con J > 0,785, donde el fondo se levanta y la compresión es mayor.
    """
    _validar_geometria(D_m, t_mm, "seismic_shell_compression_MPa")
    if W_t_kN < 0 or M_rw_kNm < 0 or A_v < 0:
        raise ValueError("W_t, M_rw y A_v deben ser >= 0")
    w_t = W_t_kN / (math.pi * D_m)
    return (w_t * (1.0 + 0.4 * A_v) + 4.0 * M_rw_kNm / (math.pi * D_m ** 2)) / t_mm


@dataclass(frozen=True)
class SeismicHoopResult:
    N_h_kN_m: float
    N_i_kN_m: float
    N_c_kN_m: float
    sigma_T_MPa: float
    allowable_MPa: float
    DCR: float

    def to_dict(self) -> dict[str, float]:
        return asdict(self)


def seismic_hoop_stress(
    D_m: float, H_liquid_m: float, t_mm: float, A_i: float, A_c: float, A_v: float = 0.0,
    G: float = 1.0, Y_m: float | None = None, Sd_MPa: float = 160.0, Fy_MPa: float = 250.0,
) -> SeismicHoopResult:
    """Tracción anular hidrostática + hidrodinámica a profundidad Y (API 650 §E.6.1.4, SI).

        sigma_T = [N_h + sqrt(N_i² + N_c² + (A_v·N_h)²)] / t   <=   min(1,33·S_d; 0,9·F_y)

    Y se mide desde la superficie; por defecto el pie del manto. El término vertical va sin
    dividir por 2,5 (lectura conservadora: las fuentes consultadas no permiten confirmar el
    divisor). No se aplica eficiencia de junta.
    """
    _validar_geometria(D_m, t_mm, "seismic_hoop_stress")
    Y = H_liquid_m if Y_m is None else Y_m
    if H_liquid_m <= 0 or not 0.0 <= Y <= H_liquid_m:
        raise ValueError("H_liquid_m > 0 y 0 <= Y_m <= H_liquid_m requeridos")
    if min(A_i, A_c, A_v) < 0 or min(G, Sd_MPa, Fy_MPa) <= 0:
        raise ValueError("A_i, A_c, A_v >= 0 y G, Sd_MPa, Fy_MPa > 0 requeridos")
    if D_m / H_liquid_m >= 4.0 / 3.0:
        y = Y / H_liquid_m
        N_i = 8.48 * A_i * G * D_m * H_liquid_m * (y - 0.5 * y * y) * math.tanh(0.866 * D_m / H_liquid_m)
    elif Y < 0.75 * D_m:
        y = Y / (0.75 * D_m)
        N_i = 5.22 * A_i * G * D_m ** 2 * (y - 0.5 * y * y)
    else:
        N_i = 2.6 * A_i * G * D_m ** 2
    N_c = (1.85 * A_c * G * D_m ** 2 * math.cosh(3.68 * (H_liquid_m - Y) / D_m)
           / math.cosh(3.68 * H_liquid_m / D_m))
    N_h = 9.81 * G * Y * D_m / 2.0
    sigma = (N_h + math.sqrt(N_i ** 2 + N_c ** 2 + (A_v * N_h) ** 2)) / t_mm
    allow = min(1.33 * Sd_MPa, 0.9 * Fy_MPa)
    return SeismicHoopResult(N_h, N_i, N_c, sigma, allow, sigma / allow)


def check_shell_buckling(inp: ShellBucklingInput,
                          alpha_imperfection: float = 0.6
                          ) -> ShellBucklingResult:
    """Pandeo axial con α de imperfecciones + tracción anular frente a S_d."""
    _validar_geometria(inp.D_m, inp.t_shell_mm, "check_shell_buckling")
    R_mm = inp.D_m * 1000.0 / 2.0
    t = inp.t_shell_mm

    sigma_hoop = _hoop_stress_MPa(inp.gamma_l_kN_m3, inp.H_liquid_m, inp.D_m, t)
    sigma_axial = inp.sigma_axial_imposed_MPa

    sigma_cr_ax = alpha_imperfection * inp.E_MPa * t / R_mm

    DCR_ax = sigma_axial / sigma_cr_ax if sigma_cr_ax > 0 else float("inf")
    DCR_hoop = sigma_hoop / inp.Sd_MPa if inp.Sd_MPa > 0 else float("inf")
    DCR_inter = DCR_ax

    is_safe = DCR_ax <= 1.0 and DCR_hoop <= 1.0

    return ShellBucklingResult(
        sigma_axial_demand_MPa=sigma_axial,
        sigma_hoop_demand_MPa=sigma_hoop,
        sigma_axial_critical_MPa=sigma_cr_ax,
        sigma_hoop_allowable_MPa=inp.Sd_MPa,
        DCR_axial=DCR_ax, DCR_hoop=DCR_hoop, DCR_interaction=DCR_inter,
        is_safe=is_safe,
    )


# ===========================================================================
# Verificación completa: axial + tracción anular + flexión + interacción + Rotter
# ===========================================================================

@dataclass(frozen=True)
class ShellBucklingFullInput:
    """Entrada para verificación completa de pandeo del manto."""
    D_m: float
    H_shell_m: float
    H_liquid_m: float
    t_shell_mm: float
    sigma_axial_imposed_MPa: float = 0.0
    sigma_bending_MPa: float = 0.0
    E_MPa: float = 200_000.0
    gamma_l_kN_m3: float = 9.81
    alpha_imperfection: float = 0.6
    Sd_MPa: float = 160.0
    Fy_MPa: float | None = None


@dataclass(frozen=True)
class ShellBucklingFullResult:
    """Resultado completo de pandeo del manto."""
    sigma_axial_demand_MPa: float
    sigma_hoop_demand_MPa: float
    sigma_bending_demand_MPa: float

    Fbi_axial_MPa: float
    Fh_hoop_allowable_MPa: float
    Fb_bending_MPa: float

    DCR_axial: float
    DCR_hoop: float
    DCR_bending: float
    DCR_axial_diamond: float
    DCR_interaction: float

    alpha_diamond: float
    Fbi_diamond_MPa: float

    is_safe: bool
    governing_mode: str

    axial_basis: str = "API650_alpha_imperfection"
    Fc_api650_e6223_MPa: float | None = None
    DCR_axial_Fc: float | None = None

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {
            "sigma_axial_demand_MPa": self.sigma_axial_demand_MPa,
            "sigma_hoop_demand_MPa": self.sigma_hoop_demand_MPa,
            "sigma_bending_demand_MPa": self.sigma_bending_demand_MPa,
            "Fbi_axial_MPa": self.Fbi_axial_MPa,
            "Fh_hoop_allowable_MPa": self.Fh_hoop_allowable_MPa,
            "Fb_bending_MPa": self.Fb_bending_MPa,
            "DCR_axial": self.DCR_axial,
            "DCR_hoop": self.DCR_hoop,
            "DCR_bending": self.DCR_bending,
            "DCR_axial_diamond": self.DCR_axial_diamond,
            "DCR_interaction": self.DCR_interaction,
            "alpha_diamond": self.alpha_diamond,
            "Fbi_diamond_MPa": self.Fbi_diamond_MPa,
            "is_safe": self.is_safe,
            "governing_mode": self.governing_mode,
            "axial_basis": self.axial_basis,
        }
        if self.Fc_api650_e6223_MPa is not None:
            d["Fc_api650_e6223_MPa"] = self.Fc_api650_e6223_MPa
            d["DCR_axial_Fc"] = self.DCR_axial_Fc
        return d


def _validar_geometria(D_m: float, t_shell_mm: float, quien: str) -> None:
    if not D_m > 0:
        raise ValueError(f"{quien}: D_m={D_m:g} m debe ser > 0")
    if not t_shell_mm > 0:
        raise ValueError(
            f"{quien}: t_shell_mm={t_shell_mm:g} mm debe ser > 0. Un espesor no "
            "positivo no es un manto delgado, es un dato mal leído."
        )


def _rotter_diamond_knockdown(R_mm: float, t_mm: float) -> float:
    Rt = R_mm / t_mm if t_mm > 0 else float("inf")
    return 1.0 / (1.0 + 0.005 * Rt)


def check_shell_buckling_full(inp: ShellBucklingFullInput
                               ) -> ShellBucklingFullResult:
    """Verificación completa del manto."""
    _validar_geometria(inp.D_m, inp.t_shell_mm, "check_shell_buckling_full")
    R_mm = inp.D_m * 1000.0 / 2.0
    t = inp.t_shell_mm
    L_mm = inp.H_shell_m * 1000.0
    E = inp.E_MPa

    sigma_axial = inp.sigma_axial_imposed_MPa
    sigma_bending = inp.sigma_bending_MPa
    sigma_hoop = _hoop_stress_MPa(inp.gamma_l_kN_m3, inp.H_liquid_m, inp.D_m, t)

    Fbi_axial = inp.alpha_imperfection * E * t / R_mm
    Fh_hoop = inp.Sd_MPa
    Fb_bending = E * t ** 2 / (R_mm * max(L_mm, 1.0))

    DCR_axial = sigma_axial / Fbi_axial if Fbi_axial > 0 else float("inf")
    DCR_hoop = sigma_hoop / Fh_hoop if Fh_hoop > 0 else float("inf")
    DCR_bending = sigma_bending / Fb_bending if Fb_bending > 0 else float("inf")

    DCR_interaction = DCR_axial ** 2 + DCR_bending ** 2

    alpha_diamond = _rotter_diamond_knockdown(R_mm, t)
    Fbi_diamond = alpha_diamond * E * t / R_mm
    DCR_axial_diamond = (sigma_axial / Fbi_diamond if Fbi_diamond > 0
                         else float("inf"))

    fc_e6223 = None
    if inp.Fy_MPa is not None and inp.Fy_MPa > 0 and inp.H_liquid_m >= 0:
        G_rel = max(inp.gamma_l_kN_m3 / 9.81, 0.1)
        fc_e6223 = api650_allowable_shell_buckling_stress_fc(
            inp.D_m, t, inp.H_liquid_m, inp.Fy_MPa, G=G_rel
        )

    dcr_max = max(DCR_axial, DCR_hoop, DCR_bending)
    if DCR_interaction > 1.0:
        governing = "interaction"
    elif dcr_max == DCR_axial:
        governing = "axial"
    elif dcr_max == DCR_hoop:
        governing = "hoop"
    else:
        governing = "bending"

    # F_C (§E.6.2.2.3) es el admisible de la norma y suele ser bastante menor que
    # alpha·E·t/R: si se conoce Fy, entra en el veredicto, con toda la compresión
    # longitudinal (axial + flexión).
    DCR_axial_Fc = (sigma_axial + abs(sigma_bending)) / fc_e6223 if fc_e6223 else None
    if DCR_axial_Fc is not None and DCR_axial_Fc > max(dcr_max, DCR_interaction):
        governing = "axial_Fc_E6223"

    is_safe = (DCR_axial <= 1.0 and DCR_hoop <= 1.0
               and DCR_bending <= 1.0 and DCR_interaction <= 1.0
               and (DCR_axial_Fc is None or DCR_axial_Fc <= 1.0))

    return ShellBucklingFullResult(
        sigma_axial_demand_MPa=sigma_axial,
        sigma_hoop_demand_MPa=sigma_hoop,
        sigma_bending_demand_MPa=sigma_bending,
        Fbi_axial_MPa=Fbi_axial,
        Fh_hoop_allowable_MPa=Fh_hoop,
        Fb_bending_MPa=Fb_bending,
        DCR_axial=DCR_axial,
        DCR_hoop=DCR_hoop,
        DCR_bending=DCR_bending,
        DCR_axial_diamond=DCR_axial_diamond,
        DCR_interaction=DCR_interaction,
        alpha_diamond=alpha_diamond,
        Fbi_diamond_MPa=Fbi_diamond,
        is_safe=is_safe,
        governing_mode=governing,
        Fc_api650_e6223_MPa=fc_e6223,
        DCR_axial_Fc=DCR_axial_Fc,
    )


__all__ = [
    "ShellBucklingInput", "ShellBucklingResult", "check_shell_buckling",
    "ShellBucklingFullInput", "ShellBucklingFullResult", "check_shell_buckling_full",
    "api650_allowable_shell_buckling_stress_fc",
    "seismic_shell_compression_MPa",
    "SeismicHoopResult",
    "seismic_hoop_stress",
]
