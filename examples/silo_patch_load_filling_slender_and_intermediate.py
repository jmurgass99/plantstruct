"""Carga de parche de llenado (EN 1991-4 §5.2.1.2) en un silo esbelto y en uno intermedio.

Trigo, γ = 9 kN/m³, K = 0,54, μ = 0,38, D = 6 m. p_pf = C_pf·p_hf con
C_pf = 0,21·C_op·(1 + 2E²)·(1 − e^(−1,5·(h_c/d_c − 1))), en una banda de altura s = π·d_c/16.
Se toma C_op = 0,5 como dato de entrada: confírmelo en la Tabla E.1 para su sólido. La carga de
parche de descarga es mayor y el paquete no la calcula.

Ejecutar:  python examples/silo_patch_load_filling_slender_and_intermediate.py
"""
from math import pi

from plantstruct.ec1_silos import janssen_pressure, patch_load, patch_load_coefficient, silo_slenderness_class

D = 6.0
GAMMA, K, MU = 9.0, 0.54, 0.38


def main() -> None:
    z_o = D / (4 * K * MU)
    print(f"z_o = {z_o:.2f} m; banda del parche s = π·d_c/16 = {pi * D / 16:.2f} m")
    for h_c in (18.0, 9.6):
        cls = silo_slenderness_class(h_c, D)
        print(f"\nh_c = {h_c:.1f} m ({cls}): C_pf = {patch_load_coefficient(h_c, D):.4f}; con e_f = 0,6 m: {patch_load_coefficient(h_c, D, e_f=0.6):.4f}")
        for z in (h_c / 3, 2 * h_c / 3, h_c):
            p_h, _ = janssen_pressure(z, GAMMA, MU, K, D)
            p_pf, _ = patch_load(z, D, cls, GAMMA, K, z_o, h_c=h_c)
            print(f"  z = {z:5.1f} m: p_hf = {p_h:6.2f} kPa, ±p_pf = {p_pf:5.2f} kPa")


if __name__ == "__main__":
    main()
