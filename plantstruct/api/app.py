"""FastAPI app para PlantStruct — estanques API 650."""
from typing import Any


def create_router() -> Any:
    """Devuelve el APIRouter con los endpoints. Mountable en gateway."""
    from fastapi import APIRouter, HTTPException
    from pydantic import BaseModel, Field

    from ..tanks import (
        AnchorageInput, ShellBucklingInput, TankGeometry,
        check_anchorage, check_shell_buckling, housner_masses,
    )
    from ..memos import TankMemoInput, render_tank_memo

    router = APIRouter()

    @router.get("/api/tanks/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    class TankHousnerPayload(BaseModel):
        D_m: float = Field(..., gt=0)
        H_l_m: float = Field(..., gt=0)
        t_shell_mm: float = Field(6.0, gt=0)
        rho_l_kg_m3: float = Field(1000.0, gt=0)
        Sa_i: float = Field(..., ge=0)
        Sa_c: float = Field(..., ge=0)

    @router.post("/api/tanks/api650/housner")
    def housner(payload: TankHousnerPayload):
        g = TankGeometry(
            D_m=payload.D_m, H_l_m=payload.H_l_m,
            t_shell_mm=payload.t_shell_mm, rho_l_kg_m3=payload.rho_l_kg_m3,
        )
        return housner_masses(g, Sa_i=payload.Sa_i, Sa_c=payload.Sa_c).to_dict()

    class AnchoragePayload(BaseModel):
        D_m: float = Field(..., gt=0)
        W_tank_kN: float = Field(..., gt=0)
        M_overturn_kNm: float = Field(..., ge=0)
        n_bolts: int = Field(12, ge=4)
        bolt_diameter_mm: float = Field(25.4, gt=0)
        bolt_Fy_MPa: float = Field(250.0, gt=0)

    @router.post("/api/tanks/anchorage")
    def anchorage(payload: AnchoragePayload):
        try:
            r = check_anchorage(AnchorageInput(**payload.model_dump()))
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        return r.to_dict()

    class ShellPayload(BaseModel):
        D_m: float = Field(..., gt=0)
        H_shell_m: float = Field(..., gt=0)
        H_liquid_m: float = Field(..., gt=0)
        t_shell_mm: float = Field(..., gt=0)
        sigma_axial_imposed_MPa: float = Field(0.0, ge=0)

    @router.post("/api/tanks/shell-buckling")
    def shell_buckling(payload: ShellPayload):
        r = check_shell_buckling(ShellBucklingInput(**payload.model_dump()))
        return r.to_dict()

    # ---------------------------------------------------------------
    # POST /api/tanks/api650/full-design  — diseño completo en un solo paso
    # ---------------------------------------------------------------
    class FullDesignPayload(BaseModel):
        D: float = Field(..., gt=0, description="Diametro del estanque [m]")
        H: float = Field(..., gt=0, description="Altura del liquido [m]")
        t_shell: float = Field(..., gt=0, description="Espesor manto [mm]")
        liquid_density: float = Field(1000.0, gt=0,
                                       description="Densidad liquido [kg/m3]")
        Sa: float = Field(..., ge=0,
                          description="Aceleracion espectral impulsiva [g]")
        Ss: float = Field(..., ge=0,
                          description="Aceleracion espectral convectiva [g]")
        n_bolts: int = Field(24, ge=4)
        bolt_diameter_mm: float = Field(25.4, gt=0)

    @router.post("/api/tanks/api650/full-design")
    def full_design(payload: FullDesignPayload):
        """Diseno completo de estanque API 650 §E.

        Retorna masas Housner, periodos, corte basal, momento volcante,
        verificacion de anclaje (J-ratio), pandeo del manto y memoria en
        markdown.
        """
        # Una sola fuente de cálculo: la memoria. Antes se recalculaba aquí con G = 1 y sin compresión.
        try:
            memo = render_tank_memo(TankMemoInput(
                D_m=payload.D, H_l_m=payload.H,
                H_shell_m=payload.H * 1.05,
                t_shell_mm=payload.t_shell,
                Sa_i_g=payload.Sa, Sa_c_g=payload.Ss,
                n_bolts=payload.n_bolts,
                bolt_diameter_mm=payload.bolt_diameter_mm,
                rho_l_kg_m3=payload.liquid_density,
            ))
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        m, aj, bf = memo.masses, memo.anchorage_J, memo.buckling_full
        hoop = memo.hoop_seismic

        return {
            "masses": {
                "m_i": m["W_i_kN"],
                "m_c": m["W_c_kN"],
            },
            "periods": {
                "T_i": m["T_i_s"],
                "T_c": m["T_c_s"],
            },
            "base_shear": m["V_base_kN"],
            "overturning_moment": m["M_overturn_kNm"],
            "anchorage": {
                "J": aj["J"],
                "N_bolts": aj["N_bolts_required"],
                "type": aj["anchorage_type"],
                "t_base_plate_mm": aj["t_base_plate_mm"],
                "L_anchor_mm": aj["L_anchor_mm"],
            },
            "buckling": {
                "ratio": max(bf["DCR_interaction"], bf["DCR_axial_Fc"]),
                "status": "safe" if bf["is_safe"] and hoop["DCR"] <= 1.0 else "unsafe",
                "governing_mode": bf["governing_mode"],
                "DCR_axial": max(bf["DCR_axial"], bf["DCR_axial_Fc"]),
                "DCR_hoop": max(bf["DCR_hoop"], hoop["DCR"]),
                "alpha_diamond": bf["alpha_diamond"],
            },
            "memo_md": memo.markdown,
        }

    class SiloJanssenPayload(BaseModel):
        height_m: float = Field(..., gt=0)
        diameter_m: float = Field(..., gt=0)
        depth_z_m: float = Field(..., ge=0)
        gamma_kN_m3: float = Field(..., gt=0)
        mu_friction: float = Field(..., gt=0)
        K_ratio: float = Field(..., gt=0)

    @router.post("/api/industrial/silos/janssen", summary="Presiones de llenado en pared de silos según EN 1991-4 §5.2")
    def silo_janssen_pressure(payload: SiloJanssenPayload) -> dict[str, Any]:
        from ..ec1_silos import (
            janssen_pressure, silo_slenderness_class, discharge_pressure_factors,
        )
        try:
            slenderness = silo_slenderness_class(
                h_c=payload.height_m, d_c=payload.diameter_m,
            )
            p_hf, p_vf = janssen_pressure(
                z=payload.depth_z_m,
                gamma=payload.gamma_kN_m3,
                mu=payload.mu_friction,
                K=payload.K_ratio,
                d_h=payload.diameter_m,
            )
            C_h, C_w = discharge_pressure_factors(slenderness)
            p_he = C_h * p_hf

            return {
                "slenderness": slenderness,
                "aspect_ratio_hc_over_dc": payload.height_m / payload.diameter_m,
                "p_hf_filling_horizontal_kPa": p_hf,
                "p_vf_filling_vertical_kPa": p_vf,
                "C_h_discharge_factor": C_h,
                "C_w_discharge_factor": C_w,
                "p_he_discharge_horizontal_kPa": p_he,
                "code": "EN 1991-4:2006 §1.5.31-33 / §5.2 / §5.3",
            }
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    return router


def create_app() -> Any:
    """App FastAPI standalone."""
    from fastapi import FastAPI

    from .. import __version__

    app = FastAPI(title="PlantStruct API", version=__version__)
    app.include_router(create_router())
    return app
