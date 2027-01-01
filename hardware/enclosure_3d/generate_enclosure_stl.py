"""Parametric 3D-printable modular STL generator for GreenhouseGuard.

Generates 4 watertight binary STL files ready to import into TinkerCAD
or any 3D printer slicer (Cura / PrusaSlicer / Bambu Studio):
  1. 01_lower_electronics_bay.stl  (ESP32 Extender, 2x Buck, Relay, 12V Jack, Switch)
  2. 02_upper_control_lid.stl      (3x User/Override Buttons, Buzzer, 3W Speaker Grille)
  3. 03_mg90_servo_bracket.stl     (MG90 360-deg Servo Mount)
  4. 04_sensor_pod_bracket.stl     (External DHT + LDR Bracket)

All dimensions are in millimeters (mm). Built from clean solid prisms so
meshes are manifold and TinkerCAD-ready without boolean artifacts.
"""

from __future__ import annotations

import struct
from pathlib import Path
import numpy as np

OUT_DIR = Path(__file__).resolve().parent


def box_triangles(x0: float, y0: float, z0: float, x1: float, y1: float, z1: float) -> list[tuple]:
    """Return 12 outward-facing triangles for an axis-aligned solid box."""
    if x1 <= x0 or y1 <= y0 or z1 <= z0:
        return []
    v = [
        (x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0),
        (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1),
    ]
    faces = [
        (0, 2, 1), (0, 3, 2),  # bottom (z0)
        (4, 5, 6), (4, 6, 7),  # top (z1)
        (0, 1, 5), (0, 5, 4),  # front (y0)
        (2, 3, 7), (2, 7, 6),  # back (y1)
        (0, 4, 7), (0, 7, 3),  # left (x0)
        (1, 2, 6), (1, 6, 5),  # right (x1)
    ]
    return [(v[a], v[b], v[c]) for a, b, c in faces]


def wall_with_rect_cutouts(
    plane: str,
    fixed_range: tuple[float, float],
    u_range: tuple[float, float],
    v_range: tuple[float, float],
    cutouts: list[tuple[float, float, float, float]],
) -> list[tuple]:
    """Subdivide a wall cleanly around rectangular cutouts (u0, v0, u1, v1)."""
    u_pts = sorted({u_range[0], u_range[1], *[c[0] for c in cutouts], *[c[2] for c in cutouts]})
    v_pts = sorted({v_range[0], v_range[1], *[c[1] for c in cutouts], *[c[3] for c in cutouts]})
    u_pts = [u for u in u_pts if u_range[0] <= u <= u_range[1]]
    v_pts = [v for v in v_pts if v_range[0] <= v <= v_range[1]]

    tris: list[tuple] = []
    f0, f1 = fixed_range
    for i in range(len(u_pts) - 1):
        ua, ub = u_pts[i], u_pts[i + 1]
        uc = 0.5 * (ua + ub)
        for j in range(len(v_pts) - 1):
            va, vb = v_pts[j], v_pts[j + 1]
            vc = 0.5 * (va + vb)
            inside_cut = any(c[0] <= uc <= c[2] and c[1] <= vc <= c[3] for c in cutouts)
            if inside_cut:
                continue
            if plane == "xz":      # fixed Y
                tris.extend(box_triangles(ua, f0, va, ub, f1, vb))
            elif plane == "yz":    # fixed X
                tris.extend(box_triangles(f0, ua, va, f1, ub, vb))
            elif plane == "xy":    # fixed Z
                tris.extend(box_triangles(ua, va, f0, ub, vb, f1))
    return tris


def write_binary_stl(path: Path, triangles: list[tuple], header_text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    header = header_text.encode("ascii", errors="ignore")[:80].ljust(80, b" ")
    with path.open("wb") as f:
        f.write(header)
        f.write(struct.pack("<I", len(triangles)))
        for p1, p2, p3 in triangles:
            a = np.array(p1, dtype=np.float32)
            b = np.array(p2, dtype=np.float32)
            c = np.array(p3, dtype=np.float32)
            n = np.cross(b - a, c - a)
            norm = float(np.linalg.norm(n))
            if norm > 0:
                n = n / norm
            f.write(struct.pack("<3f", float(n[0]), float(n[1]), float(n[2])))
            f.write(struct.pack("<3f", float(a[0]), float(a[1]), float(a[2])))
            f.write(struct.pack("<3f", float(b[0]), float(b[1]), float(b[2])))
            f.write(struct.pack("<3f", float(c[0]), float(c[1]), float(c[2])))
            f.write(struct.pack("<H", 0))


def build_lower_electronics_bay() -> list[tuple]:
    """160 x 140 x 55 mm lower bay for ESP32 Extender, 2x Buck, Relay, 12V Jack & Switch."""
    W, D, H, T = 160.0, 140.0, 55.0, 2.5
    tris: list[tuple] = []

    # Solid bottom floor + 4 internal corner standoffs for PCB/tray support
    tris.extend(box_triangles(0, 0, 0, W, D, T))
    for sx, sy in [(6, 6), (W - 14, 6), (6, D - 14), (W - 14, D - 14)]:
        tris.extend(box_triangles(sx, sy, T, sx + 8, sy + 8, T + 5.0))

    # Front wall (Y = 0..T): 3 ventilation slots
    front_cuts = [(25, 16, 55, 22), (65, 16, 95, 22), (105, 16, 135, 22)]
    tris.extend(wall_with_rect_cutouts("xz", (0, T), (0, W), (T, H), front_cuts))

    # Back wall (Y = D-T..D): 12V DC Jack (12x12), Master Switch (20x13), 2x 15mm tube/cable ports
    back_cuts = [
        (16, 16, 28, 28),      # 12V DC Barrel Jack
        (40, 16, 60, 29),      # Master Rocker Switch
        (85, 18, 100, 33),     # F1-style 15x15mm pass-through (Pump/Fan)
        (115, 18, 130, 33),    # F2-style 15x15mm pass-through (Sensors/Servo)
    ]
    tris.extend(wall_with_rect_cutouts("xz", (D - T, D), (0, W), (T, H), back_cuts))

    # Left wall (X = 0..T): ESP32 USB port cutout (16x12) + vent slots
    left_cuts = [
        (20, 14, 36, 26),      # ESP32 Micro-USB / USB-C access
        (55, 20, 85, 26),
        (95, 20, 125, 26),
    ]
    tris.extend(wall_with_rect_cutouts("yz", (0, T), (T, D - T), (T, H), left_cuts))

    # Right wall (X = W-T..W): ventilation slots
    right_cuts = [(25, 20, 55, 26), (65, 20, 95, 26), (105, 20, 130, 26)]
    tris.extend(wall_with_rect_cutouts("yz", (W - T, W), (T, D - T), (T, H), right_cuts))

    return tris


def build_upper_control_lid() -> list[tuple]:
    """160 x 140 x 45 mm snap-on upper lid with buttons, buzzer & 8-ohm 3W speaker grille."""
    W, D, H, T = 160.0, 140.0, 45.0, 2.5
    tris: list[tuple] = []

    # Top plate (Z = H-T..H): 40x40mm speaker grille (slotted) + top air vents
    top_cuts = [
        (58, 45, 98, 52), (58, 58, 98, 65), (58, 71, 98, 78), (58, 84, 98, 91),  # Speaker grille
        (16, 25, 42, 31), (16, 40, 42, 46),  # Left vent
        (118, 25, 144, 31), (118, 40, 144, 46),  # Right vent
    ]
    tris.extend(wall_with_rect_cutouts("xy", (H - T, H), (0, W), (0, D), top_cuts))

    # Front control wall (Y = 0..T): Servo Switch (GPIO32), Pump Btn (GPIO33), User Btn (GPIO21), Buzzer
    front_cuts = [
        (20, 14, 34, 28),      # GPIO 32 Servo Override Switch
        (52, 14, 65, 27),      # GPIO 33 Pump Pushbutton
        (83, 14, 96, 27),      # GPIO 21 User AI Pushbutton
        (118, 15, 130, 27),    # Buzzer sound hole
    ]
    tris.extend(wall_with_rect_cutouts("xz", (0, T), (0, W), (0, H - T), front_cuts))

    # Back, Left, Right skirt walls (with 2mm inner alignment lip below)
    tris.extend(wall_with_rect_cutouts("xz", (D - T, D), (0, W), (0, H - T), [(60, 12, 100, 24)]))
    tris.extend(wall_with_rect_cutouts("yz", (0, T), (T, D - T), (0, H - T), []))
    tris.extend(wall_with_rect_cutouts("yz", (W - T, W), (T, D - T), (0, H - T), []))

    # Inner alignment tabs (fit inside Lower Bay)
    lip = 2.6
    tris.extend(box_triangles(lip, lip, -5.0, lip + 2.0, 28.0, 0.0))
    tris.extend(box_triangles(W - lip - 2.0, lip, -5.0, W - lip, 28.0, 0.0))
    tris.extend(box_triangles(lip, D - 28.0, -5.0, lip + 2.0, D - lip, 0.0))
    tris.extend(box_triangles(W - lip - 2.0, D - 28.0, -5.0, W - lip, D - lip, 0.0))
    return tris


def build_mg90_servo_bracket() -> list[tuple]:
    """L-shaped mounting bracket with 23.2 x 12.6 mm MG90 servo pocket."""
    tris: list[tuple] = []
    # Vertical plate holding MG90 (40 x 4 x 28 mm)
    tris.extend(wall_with_rect_cutouts("xz", (0, 4.0), (0, 40.0), (0, 28.0), [(8.4, 7.7, 31.6, 20.3)]))
    # Horizontal mounting flange (40 x 22 x 4 mm) with 2 screw slots
    tris.extend(wall_with_rect_cutouts("xy", (0, 4.0), (0, 40.0), (4.0, 22.0), [(6.0, 11.0, 10.0, 15.0), (30.0, 11.0, 34.0, 15.0)]))
    return tris


def build_sensor_pod_bracket() -> list[tuple]:
    """External sensor pod keeping DHT11/22 & LDR outside the warm electronics box."""
    tris: list[tuple] = []
    W, D, H, T = 52.0, 34.0, 24.0, 2.5
    tris.extend(box_triangles(0, 0, 0, W, D, T))
    tris.extend(wall_with_rect_cutouts("xz", (0, T), (0, W), (T, H), [(8, 8, 22, 18), (30, 8, 42, 18)]))
    tris.extend(wall_with_rect_cutouts("xz", (D - T, D), (0, W), (T, H), [(10, 6, 42, 18)]))
    tris.extend(wall_with_rect_cutouts("yz", (0, T), (T, D - T), (T, H), []))
    tris.extend(wall_with_rect_cutouts("yz", (W - T, W), (T, D - T), (T, H), []))
    return tris


def main() -> None:
    parts = {
        "01_lower_electronics_bay.stl": (build_lower_electronics_bay(), "GreenhouseGuard Lower Electronics Bay (160x140x55mm)"),
        "02_upper_control_lid.stl": (build_upper_control_lid(), "GreenhouseGuard Upper Control & Speaker Lid (160x140x45mm)"),
        "03_mg90_servo_bracket.stl": (build_mg90_servo_bracket(), "GreenhouseGuard MG90 Servo Mount Bracket"),
        "04_sensor_pod_bracket.stl": (build_sensor_pod_bracket(), "GreenhouseGuard External DHT + LDR Sensor Pod"),
    }
    for fname, (tris, title) in parts.items():
        out_path = OUT_DIR / fname
        write_binary_stl(out_path, tris, title)
        print(f"Generated {fname}: {len(tris)} triangles ({out_path.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
