"""Regresiones de la auditoría de 2026-12: casos que el paquete aprobaba del lado inseguro.

Los valores esperados salen de un ejemplo publicado, de equilibrio o de una derivación a mano
escrita en cada test; ninguno está capturado de la implementación.
"""
from __future__ import annotations

from math import log, pi, sqrt

import pytest

from plantstruct.bases_columna import BaseColumnaInput, disenar_base
from plantstruct.composite_beams import (
    IndustrialMezzanineDemand,
    SteelBeamProfile,
    StudConnectorSpec,
    design_industrial_composite_beam,
)
from plantstruct.memos import TankMemoInput, render_tank_memo
from plantstruct.portal_frame import calculate_wind_pressure
from plantstruct.silo_buckling import buckling_resistance
from plantstruct.tanks import TankGeometry, housner_masses


# --------------------------------------------------------------------------- tanques
class TestCompresionSismicaDelManto:
    CASO = dict(D_m=8.0, H_l_m=16.0, H_shell_m=16.8, t_shell_mm=6.0,
                Sa_i_g=0.5, Sa_c_g=0.125, n_bolts=60, bolt_diameter_mm=48.0)

    def test_momento_Mrw_de_un_ejemplo_publicado(self):
        """Tesis ITU (Altun, 2013, §3.5.1.5): M_rw = 61 551 050 lbf·ft con manto y techo incluidos.

        Comprueba la SRSS y que los pesos de manto y techo van en el término impulsivo.
        """
        imp = 0.495 * (4_197_402 * 27.79 + 146_582 * 27.218 + 31_738 * 65.88)
        conv = 0.27 * 701_132 * 52.3
        assert sqrt(imp ** 2 + conv ** 2) == pytest.approx(61_551_050, rel=1e-4)
        # misma expresión en el paquete, con sus propias masas
        g = TankGeometry(20.0, 15.0, 10.0)
        m = housner_masses(g, 0.15, 0.05, W_s_kN=789.0, X_s_m=8.0, W_r_kN=123.0, X_r_m=16.0)
        esp = sqrt((0.15 * (m.W_i_kN * m.h_i_m + 789 * 8 + 123 * 16)) ** 2
                   + (0.05 * m.W_c_kN * m.h_c_m) ** 2)
        assert m.M_overturn_kNm == pytest.approx(esp, rel=1e-9)

    def test_la_compresion_del_vuelco_entra_en_la_memoria(self):
        """Estática de membrana: sigma = P/(pi·D·t) + M/(pi·D²·t/4)."""
        r = render_tank_memo(TankMemoInput(**self.CASO, W_tank_kN=300.0))
        M = r.masses["M_overturn_kNm"] * 1e6      # N·mm
        D, t = 8000.0, 6.0
        esperado = 300e3 / (pi * D * t) + M / (pi * D ** 2 * t / 4)
        assert r.buckling["sigma_axial_demand_MPa"] == pytest.approx(esperado, rel=1e-3)
        assert r.buckling["DCR_axial"] > 0.0

    def test_tanque_con_sigma_mayor_que_Fc_no_cumple(self):
        """G·H·D²/t² = 16·64/36 = 28,4 < 44 -> F_C = 83·6/(2,5·8) + 7,5·sqrt(16) = 54,9 MPa.

        Solo el vuelco del líquido ya da ~85 MPa: antes salía DCR_axial = 0 y CUMPLE.
        """
        r = render_tank_memo(TankMemoInput(**self.CASO))
        assert r.anchorage["is_safe"] and r.shell_thickness["is_ok"]
        assert r.buckling_full["Fc_api650_e6223_MPa"] == pytest.approx(54.9)
        assert r.buckling["sigma_axial_demand_MPa"] > 54.9
        assert r.is_safe is False
        assert "Pandeo: NO CUMPLE" in r.markdown

    def test_el_peso_del_manto_y_techo_aumenta_el_vuelco(self):
        r = render_tank_memo(TankMemoInput(**self.CASO))
        solo_liquido = housner_masses(TankGeometry(8.0, 16.0, 6.0), 0.5, 0.125)
        assert r.masses["M_overturn_kNm"] > solo_liquido.M_overturn_kNm


class TestDensidadDelLiquido:
    BASE = dict(D_m=20.0, H_l_m=15.0, H_shell_m=15.75, t_shell_mm=10.0, Sa_i_g=0.05, Sa_c_g=0.02,
                n_bolts=60, bolt_diameter_mm=48.0)

    def test_espesor_con_liquido_pesado(self):
        """t_d = 4,9·20·(15 − 0,3)·1,8/160 = 16,207 mm > 10 mm."""
        r = render_tank_memo(TankMemoInput(**self.BASE, rho_l_kg_m3=1800.0))
        assert r.shell_thickness["t_design_mm"] == pytest.approx(16.20675, rel=1e-6)
        assert r.shell_thickness["is_ok"] is False
        # sigma = rho·g·H·D/(2t) = 1800·9,80665·15·20/(2·0,010) = 264,8 MPa
        assert r.buckling["sigma_hoop_demand_MPa"] == pytest.approx(264.78, rel=1e-3)
        assert r.is_safe is False

    def test_G_y_rho_son_el_mismo_dato(self):
        a = render_tank_memo(TankMemoInput(**self.BASE, rho_l_kg_m3=900.0))
        b = render_tank_memo(TankMemoInput(**self.BASE, liquid_G=0.9))
        assert a.to_dict() == b.to_dict()
        with pytest.raises(ValueError, match="liquid_G"):
            render_tank_memo(TankMemoInput(**self.BASE, rho_l_kg_m3=1800.0, liquid_G=1.0))

    def test_api_full_design(self):
        pytest.importorskip("fastapi")
        from fastapi.testclient import TestClient

        from plantstruct.api.app import create_app
        c = TestClient(create_app())
        j = c.post("/api/tanks/api650/full-design", json=dict(
            D=20, H=15, t_shell=10, liquid_density=1800, Sa=0.05, Ss=0.02,
            n_bolts=60, bolt_diameter_mm=48)).json()
        assert "t_requerido = 16.2 mm" in j["memo_md"]
        assert "GLOBAL: NO CUMPLE" in j["memo_md"]
        j = c.post("/api/tanks/api650/full-design", json=dict(
            D=8, H=16, t_shell=6, liquid_density=1000, Sa=0.5, Ss=0.125,
            n_bolts=60, bolt_diameter_mm=48)).json()
        assert j["buckling"]["status"] == "unsafe"
        assert j["buckling"]["DCR_axial"] > 1.0


# --------------------------------------------------------------------------- bases de columna
ANCLAJE = dict(hef_mm=600.0, ca1_mm=900.0, ca2_mm=900.0, s_anchor_mm=300.0,
               Abrg_mm2=4000.0, db_anchor_mm=36.0)


class TestAplastamientoConMomento:
    """AISC DG1 §3.3-3.4: e_crit = N/2 − P/(2q); Y = N − 2e; T = q·Y − P. Aquí f_p,max = 13,8125 MPa."""

    def test_excentricidad_pequena_que_aplasta_el_hormigon(self):
        """P = 3000 kN, M = 200 kN·m: la placa se dimensiona a f_p,max solo con P; con M no cabe."""
        r = disenar_base(BaseColumnaInput(P_kN=3000.0, M_kNm=200.0, **ANCLAJE))
        assert r.bearing_ok is False
        assert r.cumple is False

    def test_axil_puro_sigue_cumpliendo(self):
        r = disenar_base(BaseColumnaInput(P_kN=3000.0, **ANCLAJE))
        assert r.bearing_ok is True and r.cumple is True

    def test_placa_mayor_dada_por_el_usuario(self):
        """N = B = 700: e = 66,7; Y = 700 − 133,3 = 566,7; f_p = 3e6/(700·566,7) = 7,563 MPa."""
        r = disenar_base(BaseColumnaInput(P_kN=3000.0, M_kNm=200.0, N_mm=700.0, B_mm=700.0, **ANCLAJE))
        assert r.fp_MPa == pytest.approx(7.563, rel=1e-3)
        assert r.Tu_anchor_kN == 0.0 and r.cumple is True

    def test_traccion_por_equilibrio(self):
        """P = 200, M = 150, placa 350x300, f = 125: el resultado cumple los dos equilibrios.

        q = 13,8125·300 = 4143,75 N/mm. Y = 300 − sqrt(300² − 2·200e3·875/4143,75) = 225,6 mm
        T = 4143,75·225,6 − 200e3 = 734,8 kN. Antes daba 500 kN y aprobaba con 600 de capacidad.
        """
        r = disenar_base(BaseColumnaInput(P_kN=200.0, M_kNm=150.0, **ANCLAJE))
        T, Y, q = r.Tu_anchor_kN * 1e3, r.Y_mm, 13.8125 * 300.0
        assert T == pytest.approx(734.8e3, rel=1e-3)
        assert q * Y == pytest.approx(200e3 + T, rel=1e-9)
        assert T * 125.0 + q * Y * (175.0 - Y / 2) == pytest.approx(150e6, rel=1e-9)
        assert r.cumple is False


# --------------------------------------------------------------------------- vigas mixtas
IPE450 = SteelBeamProfile(name="IPE 450", d_mm=450.0, bf_mm=190.0, tf_mm=14.6, tw_mm=9.4, A_mm2=9880.0,
                          Ix_mm4=337.4e6, Zx_mm3=1702e3, Fy_MPa=355.0)


def _demanda(**kw) -> IndustrialMezzanineDemand:
    base = dict(span_m=12.0, spacing_m=2.5, dead_load_superimposed_kpa=1.2, live_load_kpa=5.0,
                slab_thickness_mm=130.0, deck_height_mm=50.0, concrete_f_c_MPa=25.0)
    return IndustrialMezzanineDemand(**{**base, **kw})


STUD = StudConnectorSpec(rib_width_mm=100.0)


class TestVigaMixta:
    def test_AISC_no_cuenta_dos_veces_la_chapa(self):
        """Hormigón útil = 130 − 50 = 80 mm y conexión completa; eje neutro en la losa.

        T = 9880·355 = 3507,4 kN; a = T/(0,85·25·2500) = 66,02 mm < 80
        phi·Mn = 0,9·T·(225 + 130 − 66,02/2) = 1016,4 kN·m  (antes 1174)
        """
        r = design_industrial_composite_beam(_demanda(), IPE450, STUD)
        T = 9880 * 355.0
        a = T / (0.85 * 25 * 2500)
        assert r.moment_capacity_kNm == pytest.approx(0.9 * T * (225 + 130 - a / 2) / 1e6, rel=1e-6)

    @pytest.mark.parametrize("norma", ["AISC_360_16", "EUROCODE_4"])
    def test_flecha_total_sin_apuntalar_incluye_la_fase_de_obra(self, norma):
        """El hormigón fresco lo lleva el acero solo: 5wL⁴/(384·E·I_a) es una cota inferior.

        w = 9880e-6·7850·9,80665/1000 + (0,105·2,5)·2400·9,80665/1000 + 0,15·2,5 = 7,314 kN/m
        -> 29,3 mm. Antes la flecha TOTAL salía 17,7 (EC4) y 23,4 mm (AISC).
        """
        w = 9880e-6 * 7850 * 9.80665 / 1e3 + 0.105 * 2.5 * 2400 * 9.80665 / 1e3 + 0.375
        obra = 5 * w * 12000.0 ** 4 / (384 * 2e5 * 337.4e6)
        r = design_industrial_composite_beam(_demanda(standard=norma), IPE450, STUD)
        assert r.deflection_total_mm > obra + r.deflection_live_mm
        ap = design_industrial_composite_beam(_demanda(standard=norma, shored_construction=True), IPE450, STUD)
        assert ap.deflection_total_mm < r.deflection_total_mm

    @pytest.mark.parametrize("norma", ["AISC_360_16", "EUROCODE_4"])
    def test_la_carga_puntual_entra_en_la_flecha(self, norma):
        """Centro de vano: P·L³/(48EI) frente a 5wL⁴/(384EI) -> cociente 8P/(5wL) = 1,6 con P = wL."""
        sin = design_industrial_composite_beam(_demanda(standard=norma), IPE450, STUD)
        con = design_industrial_composite_beam(_demanda(standard=norma, point_load_live_kN=150.0), IPE450, STUD)
        assert con.deflection_live_mm / sin.deflection_live_mm == pytest.approx(2.6, rel=1e-3)

    def test_EC4_inercia_por_Steiner(self):
        """Homogeneizada con n = 2·E_a/E_cm (§5.4.2.2(11)), E_cm = 22000·3,3^0,3 = 31 476 MPa.

        I = I_a + A_a·A_c/(A_a + A_c)·z² + b·h³/(12n); antes I_a + A_c·z².
        """
        n = 2 * 2e5 / (22000 * 3.3 ** 0.3)
        Ac = 2500 * 80 / n
        inercia = 337.4e6 + 9880 * Ac / (9880 + Ac) * 315.0 ** 2 + 2500 / n * 80 ** 3 / 12
        esperado = 5 * 12.5 * 12000.0 ** 4 / (384 * 2e5 * inercia)
        r = design_industrial_composite_beam(_demanda(standard="EUROCODE_4"), IPE450, STUD)
        assert r.deflection_live_mm == pytest.approx(esperado, rel=1e-3)

    def test_EC4_reduce_los_pernos_por_la_chapa(self):
        """k_t = 0,7·(100/50)·(95/50 − 1) = 1,26, limitado a 0,85 (Tabla 6.2).

        P_Rd macizo = min(0,8·450·283,5/1,25; 0,29·361·sqrt(25·31476)/1,25) = 74,3 kN -> 63,1 kN;
        N_pl,a = 3507,4; N_cf = 0,85·16,67·2500·80 = 2833 kN -> 45 pernos por semivano (macizo: 39).
        """
        r = design_industrial_composite_beam(_demanda(standard="EUROCODE_4"), IPE450, STUD)
        assert r.num_studs_half_span == 45

    def test_EC4_sin_ancho_de_nervio_no_se_aprueba(self):
        r = design_industrial_composite_beam(_demanda(standard="EUROCODE_4"), IPE450)
        assert r.is_viable is False
        assert any("rib_width_mm" in d for d in r.diagnostics)


# --------------------------------------------------------------------------- viento
class TestPresionDePico:
    @pytest.mark.parametrize("cat,z0,zmin", [(0, 0.003, 1), (1, 0.01, 1), (2, 0.05, 2), (3, 0.3, 5), (4, 1.0, 10)])
    @pytest.mark.parametrize("z", [1.0, 5.0, 10.0, 30.0])
    def test_expresion_general(self, cat, z0, zmin, z):
        """q_p = [1 + 7·I_v]·½·rho·v_m² (4.8), c_r = k_r·ln(z/z0) (4.4), I_v = 1/ln(z/z0) (4.7)."""
        ln = log(max(z, zmin) / z0)
        vm = 26.0 * 0.19 * (z0 / 0.05) ** 0.07 * ln
        esperado = (1 + 7 / ln) * 0.5 * 1.25 * vm ** 2 / 1000
        assert calculate_wind_pressure(26.0, z, cat) == pytest.approx(esperado, rel=1e-9)

    def test_terreno_II_a_10_m(self):
        """c_e(10 m, II): ln 200 = 5,2983; c_r = 1,00668; c_e = (1 + 7/5,2983)·1,01340 = 2,352."""
        assert calculate_wind_pressure(40.0, 10.0, "II") == pytest.approx(2.352, rel=1e-3)  # q_b = 1 kPa

    @pytest.mark.parametrize("z", [0.0, -3.0, 201.0])
    def test_altura_fuera_de_rango(self, z):
        with pytest.raises(ValueError, match="height_z_m"):
            calculate_wind_pressure(26.0, z, 2)


# --------------------------------------------------------------------------- silos
class TestPandeoConPlastificacion:
    def test_nunca_supera_el_limite_elastico(self):
        """r/t = 100, clase B: alpha·sigma_cr = 521 MPa; un S235 no puede resistirlos."""
        r = buckling_resistance(E=210000, t=10, r=1000, quality_class="B", fyk=235.0)
        assert r["sigma_Rk"] <= 235.0

    def test_datos_publicados_de_un_silo(self):
        """Skejic y Cavor (2015): t = 14, r = 3000, S355, Q = 25 -> sigma_cr = 593 MPa y lambda = 0,774.

        Su chi (0,581) incluye el efecto favorable de la presión interior, que aquí no se
        considera: el nuestro tiene que quedar por debajo.
        """
        r = buckling_resistance(E=210000, t=14, r=3000, quality_class="B", fyk=355.0)
        assert r["sigma_cr"] == pytest.approx(593, rel=1e-3)
        assert r["lambda_x"] == pytest.approx(0.774, rel=1e-3)
        assert r["chi"] < 0.581

    def test_rama_plastica_a_mano(self):
        """alpha = 0,41046; lambda = sqrt(235/1270,5) = 0,43008; lambda_p = sqrt(alpha/0,4) = 1,01299;
        chi = 1 − 0,6·(0,23008/0,81299) = 0,8302 -> 195,1 MPa."""
        r = buckling_resistance(E=210000, t=10, r=1000, quality_class="B", fyk=235.0)
        assert r["sigma_Rk"] == pytest.approx(195.1, rel=1e-3)

    def test_rama_elastica_y_continuidad(self):
        """lambda >= lambda_p: chi·f_y = alpha·sigma_cr; en lambda_p ambas ramas dan 1 − beta."""
        r = buckling_resistance(E=210000, t=5, r=5000, quality_class="C", fyk=355.0)
        assert r["sigma_Rk"] == pytest.approx(r["alpha"] * r["sigma_cr"])
        scr = 0.605 * 210000 * 10 / 1000
        alfa = buckling_resistance(E=210000, t=10, r=1000, quality_class="B", fyk=235.0)["alpha"]
        for eps in (0.999999, 1.000001):
            r2 = buckling_resistance(E=210000, t=10, r=1000, quality_class="B", fyk=scr * alfa / 0.4 * eps)
            assert r2["chi"] == pytest.approx(0.4, abs=1e-5)

    def test_sin_fyk_avisa(self):
        with pytest.warns(UserWarning, match="fyk"):
            buckling_resistance(E=210000, t=10, r=1000, quality_class="B")
