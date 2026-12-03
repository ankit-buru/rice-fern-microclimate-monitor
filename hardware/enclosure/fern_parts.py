"""Printable parts for the TreeWeather logger (all mm). Run: python fern_parts.py <outdir>

Assembly (bottom to top):
1. Logger box (fern_case.py): sealed printed box, logger PCB on a deck above a 2 x 18650 holder, lid with an M12
   cable gland in the middle, M12 gland + vent in the end walls, strap tabs for a limb or stake.
2. Base spider: hub screwed to the lid from inside, three hollow legs holding the stack ~25 mm above the lid.
3. Radiation shield (Gill type): four 45-degree rings and a hat, spaced S apart by posts printed onto each plate.
   Three M3 x SCREW_L screws go up through the bottom ring's bosses and every post into the hat; the spider's
   three M3 x BASE_SCREW_L screws go up through its legs into the same posts.
   The humidity board snaps into a tray hung from two posts under the hat, mid-stack, facing down.
4. Light pod: the hat's flat top carries the UV (AS7331) and light (VEML7700) boards facing up under two PTFE
   diffuser discs, the highest point of the station, so nothing shades them.
5. Fern hood: a 44 mm drip roof with the second humidity board (SHT45) snapped underneath, bolted to the box's end
   wall (or cable-tied to the limb).
Everything prints without supports in the orientation print_parts() returns.

Board sizes are from memory (Adafruit SHT45 25.4 x 17.8; SparkFun AS7331 25.4 x 25.4; VEML7700 25.4 x 17.8;
logger 63.5 x 46). Measure yours, and where each light chip sits on its board (LIGHT_BOARDS chip offsets).
"""
import math
import sys

import numpy as np
from manifold3d import CrossSection, Manifold

SEG = 96
# ---------------------------------------------------------------- parameters
BOARD_W, BOARD_L, BOARD_T = 17.8, 25.4, 1.6   # humidity board (shield and hood)
S, T, TAN = 12.0, 2.4, 1.0            # plate spacing, plate thickness (vertical), slope (1.0 = 45 deg: prints unsupported)
R_IN, R_OUT = 20.0, 38.0
N_RINGS = 4
R_P, POST_D, HOLE_D, TAP_D = 34.0, 7.0, 3.4, 2.8
SCREW_L = 50.0                         # the three stack screws (bottom ring bosses -> hat)
LIP = 2.0                              # upward lip at each ring's inner edge (its bed contact when printed upside down)
TRAY_T = 3.5
Z_BOARD = -13.0                        # humidity board's lower (sensor) face: mid-stack, between rings 2 and 3
HANG_Y, HANG_D = 15.6, 5.6             # the two tray hangers under the hat
# light pod (the hat's raised flat top)
POD_R, POD_WALL, POD_TOP = 32.0, 2.0, 18.0
LIGHT_CLR = 3.5                        # light boards' top face below the pod roof's underside (parts + Qwiic plugs)
# (name, width across x, length along y, chip offset from board centre (x, y))
LIGHT_BOARDS = [("AS7331", 25.4, 25.4, (0.0, 0.0)), ("VEML7700", 17.8, 25.4, (0.0, 0.0))]
WIN_AP, DISC_D, DISC_T = 10.0, 16.0, 1.0   # window aperture, PTFE disc (sits flush in a counterbore)
HOOD_R, HOOD_SKIRT = 22.0, 4.0
HOOD_HOLES_Y, HOOD_HOLE_Z = (-8.0, 8.0), 12.6
# base spider
BASE_SCREW_L = 70.0
BASE_T, CB_D, HEAD_D = 6.0, 3.3, 6.2
HUB_R, GLAND_CLR, LID_R = 20.0, 20.0, 15.0   # hub radius, hole over the lid's cable gland, radius of the lid screws
NUT_AF, NUT_H = 5.7, 2.6               # M3 nut trap (across flats + clearance)


def poly(pts):
    p = np.array(pts, dtype=float)
    x, y = p[:, 0], p[:, 1]
    if 0.5 * np.sum(x * np.roll(y, -1) - np.roll(x, -1) * y) < 0:
        p = p[::-1]
    return CrossSection([p])


def revolve(pts):
    return poly(pts).revolve(SEG)


def cyl(x, y, z0, z1, d, seg=48):
    return Manifold.cylinder(z1 - z0, d / 2, d / 2, seg).translate((x, y, z0))


def box(x0, x1, y0, y1, z0, z1):
    return Manifold.cube((x1 - x0, y1 - y0, z1 - z0)).translate((x0, y0, z0))


def zt(r, k=0):                        # top surface of plate k (0 = hat brim) at radius r, in assembly coordinates
    return -k * S + (R_OUT - r) * TAN


def post_xy():
    return [(R_P * math.cos(a), R_P * math.sin(a)) for a in (math.radians(120 * i) for i in range(3))]


def below_plate(k):                    # solid under plate k's top surface (cuts post ends to sit flush on it)
    rr = R_OUT + 30
    return revolve([(0, -300), (rr, -300), (rr, zt(rr, k)), (0, zt(0, k))])


def posts_under(k):
    m = Manifold()
    for x, y in post_xy():
        m = m + (cyl(x, y, zt(R_P, k) - S - 3, zt(R_P, k) - T + 0.5, POST_D) - below_plate(k + 1))
    return m


def post_holes(k, blind):
    m = Manifold()
    for x, y in post_xy():
        top = zt(R_P, k) - 1.2 if blind else zt(R_P, k) + 5
        m = m + cyl(x, y, zt(R_P, k) - S - 10, top, TAP_D if blind else HOLE_D)
    return m


def snap_rails(z_b, z_hi, length, w=BOARD_W, gap=0.2, wall=1.8, lip=0.8):
    """Two rails along y holding a board of width w by its long edges, the board's lower face resting on lips at
    z_b; the board snaps in from below over 45-degree ramps."""
    x_in = w / 2 + gap
    m = Manifold()
    for s in (-1, 1):
        rail = box(min(s * x_in, s * (x_in + wall)), max(s * x_in, s * (x_in + wall)), -length / 2, length / 2,
                   z_b - lip, z_hi)
        tri = poly([(s * x_in, z_b - lip), (s * x_in, z_b), (s * (x_in - lip), z_b)])
        m = m + rail + tri.extrude(length).rotate((90, 0, 0)).translate((0, length / 2, 0))
    return m


def light_layout():
    """x centre of each light board, packed side by side inside the pod (rails 2 mm each side)."""
    widths = [w + 4 for _, w, _, _ in LIGHT_BOARDS]
    x = -(sum(widths) + 1.5 * (len(widths) - 1)) / 2
    out = []
    for (name, w, l, off), ww in zip(LIGHT_BOARDS, widths):
        out.append((name, w, l, off, x + ww / 2))
        x += ww + 1.5
    return out


def light_board_z():
    return POD_TOP - T - LIGHT_CLR - BOARD_T     # lower face of the light boards


def tray_top():
    return Z_BOARD + BOARD_T + 0.5 + TRAY_T


def hat():
    """Brim cone from R_OUT up to the pod wall, then the pod: a short cylinder with a flat roof carrying the windows.
    Underneath: the stack posts, the light boards' snap rails and the two tray hangers."""
    zr = (R_OUT - POD_R) * TAN                    # where the brim meets the pod wall
    ri = POD_R - POD_WALL
    shell = revolve([(0, POD_TOP - T), (ri, POD_TOP - T), (ri, (R_OUT - ri) * TAN - T), (R_OUT, -T), (R_OUT, 0),
                     (POD_R, zr), (POD_R, POD_TOP), (0, POD_TOP)])
    m = shell + posts_under(0)
    zl = light_board_z()
    for name, w, l, off, xc in light_layout():
        m = m + snap_rails(zl, POD_TOP - T + 0.3, l - 6, w).translate((xc, 0, 0))
    for s in (-1, 1):
        m = m + cyl(0, s * HANG_Y, tray_top(), POD_TOP - T + 0.3, HANG_D)
    m = m - post_holes(0, True)
    for s in (-1, 1):
        m = m - cyl(0, s * HANG_Y, tray_top() - 1, tray_top() + 10, 2.5)          # M3 self-tap, 10 deep
    for name, w, l, off, xc in light_layout():
        x, y = xc + off[0], off[1]
        m = m - cyl(x, y, POD_TOP - T - 1, POD_TOP + 1, WIN_AP) \
              - cyl(x, y, POD_TOP - DISC_T, POD_TOP + 1, DISC_D + 0.4) \
              - Manifold.cylinder(T - DISC_T + 0.02, WIN_AP / 2 + 2.4, WIN_AP / 2, 48).translate(
                  (x, y, POD_TOP - T - 0.01))
    return m


def boss_bottom():                     # lower face of the bottom ring's screw bosses (the M3 x SCREW_L head seat)
    return (zt(R_P, 0) - S + 6) - SCREW_L


def ring(k, last=False):
    zi = zt(R_IN, k)
    shell = revolve([(R_IN, zi - T), (R_OUT, zt(R_OUT, k) - T), (R_OUT, zt(R_OUT, k)), (R_IN + LIP, zt(R_IN + LIP, k)),
                     (R_IN + LIP, zi + LIP), (R_IN, zi + LIP)])
    if not last:
        return shell + posts_under(k) - post_holes(k, False)
    bosses = Manifold()
    for x, y in post_xy():
        bosses = bosses + cyl(x, y, boss_bottom(), zt(R_P, k) - T + 0.5, POST_D + 1)
    return shell + bosses - post_holes(k, False)


def tray():
    """Humidity board tray: a plate with rails below (board faces down) and two tabs screwed up into the hangers."""
    zt_ = tray_top()
    w, l = BOARD_W + 4, BOARD_L
    m = box(-w / 2, w / 2, -l / 2, l / 2, zt_ - TRAY_T, zt_)
    m = m + box(-3, 3, -(HANG_Y + HANG_D / 2), HANG_Y + HANG_D / 2, zt_ - TRAY_T, zt_)
    m = m + snap_rails(Z_BOARD, zt_ - TRAY_T + 0.3, l - 6)
    for s in (-1, 1):
        m = m - cyl(0, s * HANG_Y, zt_ - 10, zt_ + 1, HOLE_D)
    return m


def lid_screw_xy():
    return [(LID_R * math.cos(a), LID_R * math.sin(a)) for a in (math.radians(60 + 120 * i) for i in range(3))]


def base_spider():
    """Hub + three spokes on the box lid, hollow legs up to the bottom ring's bosses. Stack screws go up from
    counterbores in its underside; three M3 screws come up from inside the box lid into nut traps in the hub. The hub's
    big centre hole clears the lid's cable gland. Prints hub-down, legs up."""
    z_seat = (zt(R_P, 0) - S + 6) - BASE_SCREW_L
    z0 = z_seat - CB_D
    z1 = z0 + BASE_T
    m = cyl(0, 0, z0, z1, 2 * HUB_R)
    for x, y in post_xy():
        a = math.degrees(math.atan2(y, x))
        m = m + box(0, R_P + 4, -5, 5, z0, z1).rotate((0, 0, a)) + cyl(x, y, z0, z1, 10) \
              + cyl(x, y, z1 - 0.5, boss_bottom(), POST_D + 1)
    for x, y in post_xy():
        m = m - cyl(x, y, z0 - 1, z0 + CB_D, HEAD_D) - cyl(x, y, z0 - 1, boss_bottom() + 1, HOLE_D)
    for x, y in lid_screw_xy():
        nut = Manifold.cylinder(NUT_H + 0.4, NUT_AF / math.sqrt(3), NUT_AF / math.sqrt(3), 6).translate((x, y, z0 - 0.01))
        m = m - nut - cyl(x, y, z0 - 1, z1 + 1, HOLE_D)
    return m - cyl(0, 0, z0 - 1, z1 + 1, GLAND_CLR), z0


def board(z_b, w=BOARD_W, l=BOARD_L, x=0.0, y=0.0):  # for the pictures only
    return box(x - w / 2, x + w / 2, y - l / 2, y + l / 2, z_b, z_b + BOARD_T)


def shield():
    """Tower in use orientation, base spider at the bottom: dict of name -> (manifold, colour)."""
    parts = {"hat": (hat(), "#e8e8e8")}
    for k in range(1, N_RINGS + 1):
        parts[f"ring{k}"] = (ring(k, last=(k == N_RINGS)), "#e8e8e8")
    parts["tray"] = (tray(), "#e07b39")
    parts["base"] = (base_spider()[0], "#5b8bd6")
    parts["board"] = (board(Z_BOARD), "#2e8b57")
    zl = light_board_z()
    lb, disc = Manifold(), Manifold()
    for name, w, l, off, xc in light_layout():
        lb = lb + board(zl, w, l, xc)
        disc = disc + cyl(xc + off[0], off[1], POD_TOP - DISC_T, POD_TOP + 0.3, DISC_D)
    parts["light"] = (lb, "#7b3fb5")
    parts["ptfe"] = (disc, "#fffef0")
    return parts


def hood():
    """Drip roof, board snapped underneath facing down, tab with two cable-tie slots and two M3 holes."""
    zA = HOOD_R * TAN
    roof = revolve([(0, zA - T), (HOOD_R - 1.6, (1.6) * TAN - T), (HOOD_R - 1.6, -HOOD_SKIRT), (HOOD_R, -HOOD_SKIRT),
                    (HOOD_R, 0), (0, zA)])
    inside = revolve([(0, -HOOD_SKIRT), (HOOD_R - 1, -HOOD_SKIRT), (HOOD_R - 1, 0), (0, zA)])
    z_b = -HOOD_SKIRT + 0.8                          # board's sensor face 0.8 mm above the skirt's drip edge
    rails = snap_rails(z_b, zA, BOARD_L - 8) ^ inside
    x0 = HOOD_R - 1
    arm = box(x0, x0 + 14, -5, 5, -HOOD_SKIRT, -1)
    tab = box(x0 + 14, x0 + 17, -11, 11, -HOOD_SKIRT, 26)
    for z in (5, 17):
        tab = tab - box(x0 + 13, x0 + 18, -5, 5, z, z + 3.2)
    for y in HOOD_HOLES_Y:
        tab = tab - Manifold.cylinder(10, HOLE_D / 2, HOLE_D / 2, 32).rotate((0, 90, 0)).translate(
            (x0 + 12, y, HOOD_HOLE_Z))
    return {"hood": (roof + rails + arm + tab, "#e8e8e8"), "board": (board(z_b), "#2e8b57")}, z_b


HOOD_TAB_X = HOOD_R - 1 + 17           # the tab's outer face, hood coordinates


def flip(m):                           # upside down, back onto z = 0
    m = m.rotate((180, 0, 0))
    return m.translate((0, 0, -m.bounding_box()[2]))


def to_bed(m):
    return m.translate((0, 0, -m.bounding_box()[2]))


def save_stl(m, path):
    import trimesh
    mesh = m.to_mesh()
    trimesh.Trimesh(vertices=np.array(mesh.vert_properties)[:, :3], faces=np.array(mesh.tri_verts)).export(path)


def print_parts():
    sp = shield()
    hd, _ = hood()
    return {"shield_hat_pod": flip(sp["hat"][0]), "shield_ring_middle": flip(sp["ring1"][0]),
            "shield_ring_bottom": flip(sp[f"ring{N_RINGS}"][0]), "shield_tray": flip(sp["tray"][0]),
            "shield_base": to_bed(sp["base"][0]), "fern_hood": to_bed(hd["hood"][0])}


if __name__ == "__main__":
    for name, m in print_parts().items():
        save_stl(m, f"{sys.argv[1]}/{name}.stl")
        b = m.bounding_box()
        print(f"{name:20s} {b[3]-b[0]:5.1f} x {b[4]-b[1]:5.1f} x {b[5]-b[2]:5.1f} mm  {m.volume()/1000:5.1f} cm3  "
              f"{'ok' if m.status().name == 'NoError' else m.status()}")
