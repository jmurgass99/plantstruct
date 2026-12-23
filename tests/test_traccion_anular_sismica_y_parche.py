"""Tracción anular sísmica del tanque (API 650 Anexo E) y carga de parche de silos (EN 1991-4).

Las fuerzas N_i y N_c se contrastan con una propiedad independiente: integradas sobre la pared
tienen que devolver el peso impulsivo y el convectivo de Housner.
"""
from math import cosh, pi, tanh

import pytest

from plantstruct.ec1_silos import flow_pressure_funnel, patch_load, patch_load_coefficient
from plantstruct.memos import TankMemoInput, render_tank_memo
from plantstruct.tanks import seismic_hoop_stress

G_W = 9.81


def _integral(f, H, n=4000):
    return sum(f((i + 0.5) * H / n) for i in range(n)) * H / n


class TestTraccionAnularSismica:
    @pytest.mark.parametrize("D,H", [(20.0, 15.0), (30.0, 12.0), (12.0, 9.0)])
    def test_el_termino_impulsivo_integra_el_peso_impulsivo(self, D, H):
        """p = N_i/R repartida como cos(theta): fuerza = pi·∫N_i dY = A_i·W_i, W_i = W·tanh(k)/k, k = 0,866·D/H."""
        k = 0.866 * D / H
        W = G_W * pi / 4 * D ** 2 * H
        F = pi * _integral(lambda y: seismic_hoop_stress(D, H, 10.0, 1.0, 0.0, Y_m=y).N_i_kN_m, H)
        assert F == pytest.approx(W * tanh(k) / k, rel=5e-3)

    @pytest.mark.parametrize("D,H", [(20.0, 15.0), (30.0, 12.0), (8.0, 16.0)])
    def test_el_termino_convectivo_integra_el_peso_convectivo(self, D, H):
        """Reparto de Housner cos(theta)·(1 − cos²(theta)/3): fuerza = 9/8·pi·∫N_c dY = A_c·W_c."""
        W = G_W * pi / 4 * D ** 2 * H
        Wc = 0.230 * D / H * tanh(3.67 * H / D) * W
        F = 9 / 8 * pi * _integral(lambda y: seismic_hoop_stress(D, H, 10.0, 0.0, 1.0, Y_m=y).N_c_kN_m, H)
        assert F == pytest.approx(Wc, rel=5e-3)

    def test_las_ramas_son_continuas(self):
        a = seismic_hoop_stress(16.0, 12.001, 10.0, 0.3, 0.0).N_i_kN_m
        b = seismic_hoop_stress(16.0, 11.999, 10.0, 0.3, 0.0).N_i_kN_m
        assert a == pytest.approx(b, rel=5e-3)

    def test_combinacion_a_mano(self):
        """D = 20, H = 15, t = 12, A_i = 0,3, A_c = 0,1, A_v = 0,2; pie del manto.

        D/H = 1,3333 -> N_i = 2,6·0,3·400 = 312; N_c = 1,85·0,1·400/cosh(2,76) = 9,33
        N_h = 9,81·15·10 = 1471,5; sigma = [1471,5 + sqrt(312² + 9,33² + 294,3²)]/12 = 158,4 MPa
        """
        r = seismic_hoop_stress(20.0, 15.01, 12.0, 0.3, 0.1, A_v=0.2)
        assert r.N_c_kN_m == pytest.approx(1.85 * 0.1 * 400 / cosh(3.68 * 15.01 / 20), rel=1e-6)
        assert r.sigma_T_MPa == pytest.approx(158.4, rel=2e-3)
        assert r.allowable_MPa == pytest.approx(1.33 * 160)

    def test_la_memoria_rechaza_por_traccion_sismica(self):
        """D = 20, H = 15, t = 10 mm, 1,0 g: la estática (147 MPa) cabe en S_d = 160 y t_d = 9,0 mm.

        Con sismo: N_i ≈ 1040 kN/m -> (1471,5 + 1040)/10 ≈ 251 MPa > 1,33·160 = 212,8 MPa.
        """
        r = render_tank_memo(TankMemoInput(D_m=20, H_l_m=15, H_shell_m=16, t_shell_mm=10,
                                           Sa_i_g=1.0, Sa_c_g=0.1, n_bolts=200, bolt_diameter_mm=60))
        assert r.buckling["DCR_hoop"] < 1.0 and r.anchorage["is_safe"]
        assert r.hoop_seismic["DCR"] > 1.0
        assert r.is_safe is False
        assert "Traccion anular sismica: NO CUMPLE" in r.markdown


class TestCargaDeParche:
    def test_ejemplo_publicado_de_dlubal(self):
        """Dlubal KB 001399: d_c = 5, h_c = 8 m, C_op = 0,5, e_f = 0, p_hf(8 m) = 35,29 -> p_pf = 2,20 kPa."""
        assert patch_load_coefficient(8.0, 5.0, C_op=0.5) * 35.29 == pytest.approx(2.20, abs=0.005)

    def test_silo_intermedio_no_queda_por_debajo(self):
        """Antes: 0,21·0,21 = 0,044 fijo; la fórmula da 0,062 con h_c/d_c = 1,6."""
        kw = dict(z=8.0, d_c=5.0, slenderness="intermediate", gamma=16.0, K=0.648, z_o=4.22)
        p_ho = 16.0 * 0.648 * 4.22 * (1 - 2.718281828 ** (-8 / 4.22))
        assert patch_load(**kw, h_c=8.0)[0] == pytest.approx(0.0623 * p_ho, rel=2e-3)
        assert patch_load(**kw)[0] >= patch_load(**kw, h_c=8.0)[0]

    def test_excentricidad_de_llenado(self):
        """E = 2·1/5 = 0,4 -> factor 1 + 2·0,16 = 1,32."""
        assert (patch_load_coefficient(8.0, 5.0, C_op=0.5, e_f=1.0)
                / patch_load_coefficient(8.0, 5.0, C_op=0.5)) == pytest.approx(1.32)

    def test_flow_funnel_avisa_de_que_no_tiene_fuente(self):
        with pytest.warns(UserWarning, match="sin fuente"):
            flow_pressure_funnel(z=5.0, h_c=20.0, d_c=5.0, gamma=8.0, mu=0.4, K=0.5)
