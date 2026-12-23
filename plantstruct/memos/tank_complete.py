"""
Memoria completa de estanque API 650 §E — paso a paso.

Combina:
    1. Geometría del estanque
    2. Masas Housner (impulsiva/convectiva) y períodos Ti/Tc
    3. Verificación de espesor por hidrostática + sismo
    4. Momento volcante y verificación de anclaje (J-ratio)
    5. Pandeo del manto (axial + hoop + interacción)
"""
from __future__ import annotations

from dataclasses import dataclass
from math import pi
from typing import Any

from ..tanks import (
    AnchorageInput, ShellBucklingInput, TankGeometry,
    check_anchorage, check_shell_buckling, housner_masses,
    AnchorageJInput, check_anchorage_J, annulus_resisting_force_kN_m,
    estimate_shell_and_roof_weight_kN,
    ShellBucklingFullInput, check_shell_buckling_full,
)
from ..tanks.api650 import GAMMA_STEEL_KN_M3
from ..tanks.shell_buckling import seismic_hoop_stress, seismic_shell_compression_MPa
from ..tanks.shell_design import shell_thickness_one_foot


@dataclass(frozen=True)
class TankMemoInput:
    D_m: float
    H_l_m: float
    H_shell_m: float
    t_shell_mm: float
    Sa_i_g: float
    Sa_c_g: float
    W_tank_kN: float | None = None
    n_bolts: int = 24
    bolt_diameter_mm: float = 25.4
    # rho y G son el mismo dato: basta uno (agua si no se da ninguno). Hasta 0.2.1 eran
    # independientes y un líquido de 1800 kg/m³ se dimensionaba a espesor con G = 1.
    rho_l_kg_m3: float | None = None
    liquid_G: float | None = None
    t_annulus_mm: float | None = None   # anillo de fondo para w_a (§E.6.2.1.1.1); None = t_shell
    Fy_annulus_MPa: float = 250.0
    A_v: float = 0.0               # coeficiente de aceleración vertical (§E.6.1.3)
    Fy_shell_MPa: float = 250.0    # límite elástico del manto para F_C (§E.6.2.2.3)


@dataclass(frozen=True)
class TankMemoResult:
    masses: dict
    anchorage: dict
    buckling: dict
    anchorage_J: dict
    buckling_full: dict
    shell_thickness: dict
    hoop_seismic: dict
    markdown: str
    is_safe: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "masses": self.masses,
            "anchorage": self.anchorage,
            "buckling": self.buckling,
            "anchorage_J": self.anchorage_J,
            "buckling_full": self.buckling_full,
            "shell_thickness": self.shell_thickness,
            "hoop_seismic": self.hoop_seismic,
            "is_safe": self.is_safe,
        }


def _densidad(inp: TankMemoInput) -> tuple[float, float]:
    """Devuelve (rho [kg/m³], G) coherentes; se niega si los dos datos se contradicen."""
    rho, G = inp.rho_l_kg_m3, inp.liquid_G
    if rho is None and G is None:
        return 1000.0, 1.0
    if rho is None:
        return 1000.0 * G, G
    if G is None:
        return rho, rho / 1000.0
    if abs(rho / 1000.0 - G) > 0.01 * G:
        raise ValueError(
            f"rho_l_kg_m3={rho:g} y liquid_G={G:g} se contradicen: describen el mismo líquido "
            "(G = rho/1000). Dé solo uno."
        )
    return rho, G


def render_tank_memo(inp: TankMemoInput) -> TankMemoResult:
    rho_l, liquid_G = _densidad(inp)
    gamma_l = 9.81 * liquid_G  # misma g que usa shell_buckling para deducir G
    g = TankGeometry(D_m=inp.D_m, H_l_m=inp.H_l_m,
                     t_shell_mm=inp.t_shell_mm,
                     rho_l_kg_m3=rho_l)
    # W_t = peso de manto + techo (§E.6.2.1.1.1). Hasta 2026-10-31 se tomaba
    # 1,05·W_liquido: el líquido no resiste el levantamiento (solo el anillo w_a)
    # y con él el uplift salía siempre nulo.
    if inp.W_tank_kN is not None:
        W_tank = inp.W_tank_kN
        W_tank_source = "dato de entrada"
    else:
        W_tank = estimate_shell_and_roof_weight_kN(inp.D_m, inp.H_shell_m, inp.t_shell_mm)
        W_tank_source = "estimado: manto de t_shell + techo plano de 5 mm, acero 78,5 kN/m3"
    # Manto y techo entran en el vuelco y el cortante (§E.6.1.5). Si solo se conoce el peso
    # total, se reparte en la proporción de la estimación geométrica.
    W_est = estimate_shell_and_roof_weight_kN(inp.D_m, inp.H_shell_m, inp.t_shell_mm)
    W_manto = pi * inp.D_m * inp.H_shell_m * inp.t_shell_mm / 1000.0 * GAMMA_STEEL_KN_M3
    W_s = W_tank * W_manto / W_est
    m = housner_masses(g, Sa_i=inp.Sa_i_g, Sa_c=inp.Sa_c_g,
                       W_s_kN=W_s, X_s_m=inp.H_shell_m / 2.0,
                       W_r_kN=W_tank - W_s, X_r_m=inp.H_shell_m)
    # La memoria siempre lleva pernos (n_bolts >= 4): se usa la expresión de tanque anclado.
    sigma_c = seismic_shell_compression_MPa(
        inp.D_m, inp.t_shell_mm, W_tank, m.M_overturn_kNm, inp.A_v)
    t_a = inp.t_annulus_mm if inp.t_annulus_mm is not None else inp.t_shell_mm
    G_e = liquid_G * (1.0 - 0.4 * inp.A_v)
    w_a = annulus_resisting_force_kN_m(t_a, inp.Fy_annulus_MPa, inp.H_l_m, G_e, inp.D_m)

    # --- Anclaje básico ---
    a = check_anchorage(AnchorageInput(
        D_m=inp.D_m, W_tank_kN=W_tank, M_overturn_kNm=m.M_overturn_kNm,
        n_bolts=inp.n_bolts, bolt_diameter_mm=inp.bolt_diameter_mm,
    ))

    # --- Pandeo básico ---
    b = check_shell_buckling(ShellBucklingInput(
        D_m=inp.D_m, H_shell_m=inp.H_shell_m, H_liquid_m=inp.H_l_m,
        t_shell_mm=inp.t_shell_mm,
        sigma_axial_imposed_MPa=sigma_c, gamma_l_kN_m3=gamma_l,
    ))

    # --- J-ratio (API 650 §E.6.2) ---
    aj = check_anchorage_J(AnchorageJInput(
        D_m=inp.D_m, M_rw_kNm=m.M_overturn_kNm, W_t_kN=W_tank,
        bolt_diameter_mm=inp.bolt_diameter_mm, w_a_kN_m=w_a, A_v=inp.A_v,
    ))

    # --- Pandeo completo ---
    bf = check_shell_buckling_full(ShellBucklingFullInput(
        D_m=inp.D_m, H_shell_m=inp.H_shell_m, H_liquid_m=inp.H_l_m,
        t_shell_mm=inp.t_shell_mm,
        sigma_axial_imposed_MPa=sigma_c, gamma_l_kN_m3=gamma_l,
        Fy_MPa=inp.Fy_shell_MPa,
    ))
    pandeo_ok = b.is_safe and bf.is_safe
    hs = seismic_hoop_stress(
        inp.D_m, inp.H_l_m, inp.t_shell_mm, inp.Sa_i_g, inp.Sa_c_g, inp.A_v, liquid_G,
        Sd_MPa=b.sigma_hoop_allowable_MPa, Fy_MPa=inp.Fy_shell_MPa)
    hoop_ok = hs.DCR <= 1.0

    # --- Espesor por hidrostática (API 650 §5.6 — 1-Foot Method) ---
    try:
        sc = shell_thickness_one_foot(
            D_m=inp.D_m, H_m=inp.H_l_m, G=liquid_G,
        )
        shell_thick_dict = {
            "t_design_mm": sc.t_design_mm,
            "t_test_mm": sc.t_test_mm,
            "t_required_mm": sc.t_required_mm,
            "governing": sc.governing,
            "actual_mm": inp.t_shell_mm,
            "is_ok": inp.t_shell_mm >= sc.t_required_mm,
        }
        t_check_ok = inp.t_shell_mm >= sc.t_required_mm
    except ValueError as exc:
        # Una excepcion TRAGADA no puede producir un veredicto FAVORABLE.
        #
        # Antes: `{"t_required_mm": 0, "is_ok": True}` y `t_check_ok = True`. El
        # `0` no es «no hace falta espesor», es «no se calculo» -- y ademas es el
        # valor MAS HOLGADO posible, porque `t_actual >= 0` es cierto siempre.
        #
        # El disparador REAL no es una geometria imposible (`TankGeometry
        # .validate()` ya la rechaza antes, medido): es `D > 60 m`, donde el
        # Metodo del Pie NO APLICA por norma y hay que usar Variable-Design-
        # Point. Una limitacion de metodo legitima se convertia en un aprobado,
        # y justo en los tanques grandes.
        #
        # `t_check_ok = None` significa NO EVALUADO, distinto de `False` (que
        # afirma que el espesor no cumple).
        shell_thick_dict = {"t_required_mm": None, "is_ok": None,
                            "governing": "NO CALCULADO",
                            "not_evaluated_reason": str(exc)}
        sc = None
        t_check_ok = None

    # --- Geometría resumen ---
    R_m = inp.D_m / 2.0
    V_m3 = pi * R_m ** 2 * inp.H_l_m

    # --- Markdown paso a paso ---
    md_sections = []

    # Encabezado
    md_sections.append(
        "# Memoria de calculo — Estanque API 650 §E\n\n"
        "## Geometria\n"
        f"- Diametro: D = {inp.D_m:.1f} m\n"
        f"- Altura liquido: H_l = {inp.H_l_m:.1f} m\n"
        f"- Altura manto: H_shell = {inp.H_shell_m:.1f} m\n"
        f"- Espesor manto: t = {inp.t_shell_mm:.1f} mm\n"
        f"- Volumen: V = {V_m3:.0f} m3\n"
        f"- Peso liquido: W_l = {g.W_l_kN:.0f} kN\n"
        f"- Peso manto + techo: W_t = {W_tank:.0f} kN ({W_tank_source})\n"
    )

    # Paso 1: Masas Housner
    md_sections.append(
        "\n## Paso 1 — Masas Housner (impulsiva/convectiva)\n"
        f"- Masa impulsiva: W_i = {m.W_i_kN:.0f} kN (h_i = {m.h_i_m:.2f} m)\n"
        f"- Masa convectiva: W_c = {m.W_c_kN:.0f} kN (h_c = {m.h_c_m:.2f} m)\n"
        f"- **Periodo impulsivo: T_i = {m.T_i_s:.3f} s** (API 650 E.4.5.1, C_i = {m.C_i:.2f})\n"
        f"- **Periodo convectivo: T_c = {m.T_c_s:.2f} s**\n"
        f"- **Sismicidad:** A_i = {inp.Sa_i_g:.2f} g, A_c = {inp.Sa_c_g:.2f} g\n"
        f"- **Cortante basal (SRSS): V = {m.V_base_kN:.0f} kN**\n"
        f"- **Momento volcante (SRSS, base del manto): M_rw = {m.M_overturn_kNm:.0f} kN*m**\n"
    )

    # Paso 2: Espesor por hidrostática
    if sc is None:
        # Antes, cuando no se podia calcular, este paso NO SE IMPRIMIA: el que
        # leia la memoria no tenia forma de saber que faltaba, y mas abajo veia
        # «Espesor: OK». El hueco se declara donde deberia haber estado el
        # calculo.
        md_sections.append(
            "\n## Paso 2 — Verificacion de espesor (API 650 §5.6)\n"
            f"- **NO CALCULADO**: {shell_thick_dict.get('not_evaluated_reason', 'sin motivo declarado')}\n"
            f"- t_actual = {inp.t_shell_mm:.1f} mm, sin requisito con el que compararlo\n"
        )
    if sc is not None:
        md_sections.append(
            "\n## Paso 2 — Verificacion de espesor (API 650 §5.6)\n"
            f"- t_design = {sc.t_design_mm:.1f} mm (condicion diseno)\n"
            f"- t_test = {sc.t_test_mm:.1f} mm (prueba hidrostatica)\n"
            f"- t_requerido = {sc.t_required_mm:.1f} mm (gobernante: {sc.governing})\n"
            f"- t_actual = {inp.t_shell_mm:.1f} mm\n"
            f"- Verificacion: {'OK' if t_check_ok else 'NO CUMPLE'}\n"
        )

    # Paso 3: Anclajes
    md_sections.append(
        "\n## Paso 3 — Anclajes (API 650 §E.6.2)\n"
        f"- Uplift/perno = {a.F_uplift_per_bolt_kN:.0f} kN\n"
        f"- Capacidad/perno = {a.F_allowable_per_bolt_kN:.0f} kN\n"
        f"- DCR = {a.DCR:.2f}\n"
        f"- w_t = {aj.w_t_kN_m:.1f} kN/m, w_a = {aj.w_a_kN_m:.1f} kN/m (anillo t_a = {t_a:.1f} mm)\n"
        f"- J-ratio = {aj.J:.3f} -> {aj.anchorage_type}\n"
        f"- Pernos requeridos (J): {aj.N_bolts_required}\n"
        f"- Silleta: t_base_plate = {aj.t_base_plate_mm:.1f} mm, "
        f"L_anchor = {aj.L_anchor_mm:.0f} mm\n"
    )

    # Paso 4: Pandeo del manto
    md_sections.append(
        "\n## Paso 4 — Pandeo del manto y traccion anular\n"
        f"- sigma_hoop = {b.sigma_hoop_demand_MPa:.1f} MPa "
        f"(admisible S_d = {b.sigma_hoop_allowable_MPa:.1f} MPa; traccion, no pandeo)\n"
        f"- sigma_c = {b.sigma_axial_demand_MPa:.1f} MPa (peso + vuelco sismico, API 650 E.6.2.2, tanque anclado)\n"
        f"- F_C = {bf.Fc_api650_e6223_MPa:.1f} MPa (E.6.2.2.3) -> DCR = {bf.DCR_axial_Fc:.3f}\n"
        f"- DCR_axial (alpha*E*t/R) = {b.DCR_axial:.3f}\n"
        f"- DCR_hoop (traccion anular) = {b.DCR_hoop:.3f}\n"
        f"- sigma_T sismica = {hs.sigma_T_MPa:.1f} MPa (N_h = {hs.N_h_kN_m:.0f}, N_i = {hs.N_i_kN_m:.0f}, "
        f"N_c = {hs.N_c_kN_m:.0f} kN/m) <= {hs.allowable_MPa:.1f} MPa -> DCR = {hs.DCR:.3f}\n"
        f"- DCR_interaction = {b.DCR_interaction:.3f}\n"
        f"- Rotter alpha_diamond = {bf.alpha_diamond:.3f}\n"
        f"- Pandeo diamante: Fbi = {bf.Fbi_diamond_MPa:.1f} MPa\n"
        f"- Modo gobernante: {bf.governing_mode}\n"
    )

    # Resumen
    # `t_check_ok is True`, no `t_check_ok`: con `None` (no evaluado) el
    # veredicto global NO puede ser CUMPLE. Y «NO CALCULADO» no es «NO CUMPLE»:
    # los dos son desfavorables, pero le dicen cosas distintas al que lee la
    # memoria -- uno manda a redimensionar, el otro a usar otro metodo.
    is_safe = a.is_safe and pandeo_ok and hoop_ok and (t_check_ok is True)
    _espesor = ("NO CALCULADO" if t_check_ok is None
                else ("OK" if t_check_ok else "NO CUMPLE"))
    md_sections.append(
        "\n## Resultado\n"
        f"- Espesor: {_espesor}\n"
        f"- Anclajes: {'OK' if a.is_safe else 'NO CUMPLE'}\n"
        f"- Pandeo: {'OK' if pandeo_ok else 'NO CUMPLE'}\n"
        f"- Traccion anular sismica: {'OK' if hoop_ok else 'NO CUMPLE'}\n"
        f"- **VERIFICACION GLOBAL: {'CUMPLE' if is_safe else 'NO CUMPLE'}**\n"
    )

    md = "".join(md_sections)

    return TankMemoResult(
        masses=m.to_dict(), anchorage=a.to_dict(),
        buckling=b.to_dict(),
        anchorage_J=aj.to_dict(),
        buckling_full=bf.to_dict(),
        shell_thickness=shell_thick_dict, hoop_seismic=hs.to_dict(),
        markdown=md, is_safe=is_safe,
    )


__all__ = ["TankMemoInput", "TankMemoResult", "render_tank_memo"]
