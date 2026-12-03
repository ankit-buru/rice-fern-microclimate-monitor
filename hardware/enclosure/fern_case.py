"""Logger box + lid + deck, and the full station assembly. python fern_case.py <outdir> writes the box STLs."""
import math
import sys

from manifold3d import Manifold

sys.path.insert(0, __file__.rsplit("/", 1)[0])
import fern_parts as fp
from fern_parts import box, cyl

IL, IW = 88.0, 60.0                    # interior length (x) and width (y)
WALL, FLOOR, BODY_H, LID_T = 3.0, 3.0, 47.0, 3.0
PCB_L, PCB_W, PCB_X = 63.5, 46.0, 6.0  # logger board, its centre x (connector edge toward -x)
DECK_Z, DECK_T, STANDOFF = 25.0, 2.5, 5.0
HOLDER = (78.0, 40.0, 21.0)            # 2 x 18650 holder (check yours)
GLAND_D = 12.2                         # M12 cable gland / vent thread
END_GLAND = (20.0, 38.0)               # (y, z) of the fern-cable gland in the +x end wall
HOOD_Z = 31.0                          # z of the hood's two M3 bolts through the +x end wall
OX, OY = IL / 2 + WALL, IW / 2 + WALL
BOSS = [(sx * (IL / 2 - 3), sy * (IW / 2 - 3)) for sx in (-1, 1) for sy in (-1, 1)]


def body():
    m = box(-OX, OX, -OY, OY, 0, BODY_H) - box(-IL / 2, IL / 2, -IW / 2, IW / 2, FLOOR, BODY_H + 1)
    for x, y in BOSS:
        m = m + cyl(x, y, FLOOR - 0.1, BODY_H, 8)
        m = m - cyl(x, y, BODY_H - 8, BODY_H + 1, 4.0)                 # M3 heat-set insert
    for s in (-1, 1):                                                   # deck ledges on the long walls
        m = m + box(-35, 35, s * IW / 2 - (3 if s > 0 else 0), s * IW / 2 + (0 if s > 0 else 3), DECK_Z - 3, DECK_Z)
    for sx in (-1, 1):                                                  # strap tabs, both long sides
        for sy in (-1, 1):
            tab = box(sx * 25 - 16, sx * 25 + 16, min(sy * OY, sy * (OY + 10)), max(sy * OY, sy * (OY + 10)), 0, 4)
            slot = box(sx * 25 - 13, sx * 25 + 13, min(sy * (OY + 3), sy * (OY + 7)), max(sy * (OY + 3), sy * (OY + 7)),
                       -1, 5)
            m = m + tab - slot
    xg = Manifold.cylinder(10, GLAND_D / 2, GLAND_D / 2, 48).rotate((0, 90, 0))
    m = m - xg.translate((OX - 5, END_GLAND[0], END_GLAND[1]))         # fern cable gland, +x end
    m = m - xg.translate((-OX - 5, 0, END_GLAND[1]))                   # vent membrane plug, -x end
    for y in fp.HOOD_HOLES_Y:
        m = m - Manifold.cylinder(10, fp.HOLE_D / 2, fp.HOLE_D / 2, 32).rotate((0, 90, 0)).translate((OX - 5, y, HOOD_Z))
    return m


def lid():
    z0 = BODY_H
    m = box(-OX, OX, -OY, OY, z0, z0 + LID_T)
    skirt = box(-IL / 2 + 0.4, IL / 2 - 0.4, -IW / 2 + 0.4, IW / 2 - 0.4, z0 - 3, z0) \
        - box(-IL / 2 + 1.9, IL / 2 - 1.9, -IW / 2 + 1.9, IW / 2 - 1.9, z0 - 4, z0 + 1)
    for x, y in BOSS:
        skirt = skirt - cyl(x, y, z0 - 4, z0 + 1, 9.5)
    m = m + skirt
    for x, y in BOSS:
        m = m - cyl(x, y, z0 - 1, z0 + LID_T + 1, 3.4)
    m = m - cyl(0, 0, z0 - 4, z0 + LID_T + 1, GLAND_D)
    for x, y in fp.lid_screw_xy():
        m = m - cyl(x, y, z0 - 4, z0 + LID_T + 1, 3.4)
    return m


def pcb_holes():
    return [(PCB_X + sx * (PCB_L / 2 - 2.5), sy * (PCB_W / 2 - 2.5)) for sx in (-1, 1) for sy in (-1, 1)]


def deck():
    m = box(-IL / 2 + 0.5, IL / 2 - 0.5, -IW / 2 + 0.5, IW / 2 - 0.5, DECK_Z, DECK_Z + DECK_T)
    for x, y in BOSS:
        m = m - cyl(x, y, DECK_Z - 1, DECK_Z + DECK_T + 1, 9.5)
    m = m - box(-IL / 2 + 2, -IL / 2 + 12, -12, 12, DECK_Z - 1, DECK_Z + DECK_T + 1)   # battery + cable pass-through
    for x, y in pcb_holes():
        m = m + cyl(x, y, DECK_Z + DECK_T - 0.1, DECK_Z + DECK_T + STANDOFF, 5.0)
        m = m - cyl(x, y, DECK_Z, DECK_Z + DECK_T + STANDOFF + 1, 1.8)              # M2 self-tap
    return m


def tube(a, b, d=3.0):
    return Manifold.batch_hull([Manifold.sphere(d / 2, 12).translate(a), Manifold.sphere(d / 2, 12).translate(b)])


def path(pts, d=3.0):
    m = Manifold()
    for a, b in zip(pts, pts[1:]):
        m = m + tube(a, b, d)
    return m


def station():
    """Everything in place: dict name -> (manifold, colour). Box base at z = 0."""
    parts = {}
    lid_top = BODY_H + LID_T
    _, z0 = fp.base_spider()
    dz = lid_top - z0
    for n, (m, c) in fp.shield().items():
        parts[n] = (m.translate((0, 0, dz)), c)
    hd, hzb = fp.hood()
    hdz = HOOD_Z - fp.HOOD_HOLE_Z
    hx = OX + fp.HOOD_TAB_X
    for n, (m, c) in hd.items():
        parts["hood_" + n] = (m.rotate((0, 0, 180)).translate((hx, 0, hdz)), c)
    parts["body"] = (body(), "#dcdfe3")
    parts["lid"] = (lid(), "#dcdfe3")
    parts["deck"] = (deck(), "#e07b39")
    pz = DECK_Z + DECK_T + STANDOFF
    pcb = box(PCB_X - PCB_L / 2, PCB_X + PCB_L / 2, -PCB_W / 2, PCB_W / 2, pz, pz + 1.6)
    modem = box(PCB_X + 5, PCB_X + 22.6, -8, 7.7, pz + 1.6, pz + 4)
    parts["pcb"] = (pcb, "#2e8b57")
    parts["modem"] = (modem, "#9aa0a6")
    hl, hw, hh = HOLDER
    holder = box(-hl / 2, hl / 2, -hw / 2, hw / 2, FLOOR, FLOOR + 6)
    cells = Manifold()
    for y in (-10, 10):
        cells = cells + Manifold.cylinder(65, 9.25, 9.25, 32).rotate((0, 90, 0)).translate((-32.5, y, FLOOR + 1 + 9.25))
    parts["holder"] = (holder, "#3a3a3a")
    parts["cells"] = (cells, "#4f7fbf")
    glands = cyl(0, 0, lid_top, lid_top + 14, 15) + cyl(0, 0, BODY_H - 5, BODY_H, 17)
    g2 = Manifold.cylinder(13, 7.5, 7.5, 32).rotate((0, 90, 0)).translate((OX, END_GLAND[0], END_GLAND[1]))
    vent = Manifold.cylinder(5, 7, 7, 32).rotate((0, -90, 0)).translate((-OX, 0, END_GLAND[1]))
    parts["glands"] = (glands + g2 + vent, "#303030")
    zb = fp.Z_BOARD + dz
    zl = fp.light_board_z() + dz
    up = path([(PCB_X - PCB_L / 2 + 2, 15, pz + 3), (-20, 5, pz + 8), (0, 0, BODY_H - 4), (0, 0, lid_top + 25),
               (6, -fp.BOARD_L / 2 - 3, zb - 6), (6, -fp.BOARD_L / 2 - 2, zb + 0.8)])
    up2 = path([(-6, fp.BOARD_L / 2 + 2, zb + 0.8), (-8, 16, zb + 12), (-8, 11, zl + 0.8)])
    # fern cable: PCB -> end-wall gland -> drip loop -> hood board
    hb = (hx - fp.HOOD_TAB_X, 0, hzb + hdz)
    fern = path([(PCB_X - PCB_L / 2 + 2, -15, pz + 3), (20, 10, pz + 6), (OX - 2, END_GLAND[0], END_GLAND[1]),
                 (OX + 14, END_GLAND[0], END_GLAND[1]), (OX + 20, END_GLAND[0] + 4, END_GLAND[1] - 25),
                 (OX + 28, END_GLAND[0] - 2, END_GLAND[1] - 30), (hb[0] + 2, 14, hb[2] + 8),
                 (hb[0], fp.BOARD_L / 2 + 1, hb[2] + 0.8)])
    parts["cables"] = (up + up2, "#d33c3c")
    parts["cable_fern"] = (fern, "#d33c3c")
    return parts


def print_parts():
    return {"box_body": fp.to_bed(body()), "box_lid": fp.flip(lid()), "box_deck": fp.to_bed(deck())}


if __name__ == "__main__":
    for name, m in print_parts().items():
        fp.save_stl(m, f"{sys.argv[1]}/{name}.stl")
        b = m.bounding_box()
        print(f"{name:20s} {b[3]-b[0]:5.1f} x {b[4]-b[1]:5.1f} x {b[5]-b[2]:5.1f} mm  {m.volume()/1000:5.1f} cm3  "
              f"{'ok' if m.status().name == 'NoError' else m.status()}")
