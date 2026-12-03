import sys
import matplotlib; matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
sys.path.insert(0, __file__.rsplit("/", 1)[0])
import fern_parts as fp, fern_case as fc
import render
from render import draw
render.REFINE = 5.0

out = sys.argv[1]
st = fc.station()
half = fp.box(-300, 300, 0, 300, -300, 300)


def fig1(parts, name, w=7, h=7, zoom=1.25, **kw):
    fig = plt.figure(figsize=(w, h))
    ax = fig.add_subplot(1, 1, 1, projection="3d")
    draw(ax, parts, **kw)
    ax.set_box_aspect((1, 1, 1), zoom=zoom)
    fig.savefig(f"{out}/{name}.png", dpi=120, bbox_inches="tight", pad_inches=0.05)
    plt.close(fig)


fig1(st, "station", elev=20, azim=-55, zoom=1.35)
fig1(st, "section", cut=half, elev=4, azim=-90, zoom=1.4)
# exploded
_, z0 = fp.base_spider()
dz = fc.BODY_H + fc.LID_T - z0
off = {"hat": 70, "light": 70, "ptfe": 95, "tray": 25, "board": 15, "ring1": 40, "ring2": 30, "ring3": 20,
       "ring4": 10, "base": 0, "lid": -15, "glands": -15, "deck": -45, "pcb": -38, "modem": -38,
       "holder": -75, "cells": -75, "body": -110}
side = {"tray": (85, 0), "board": (85, 0), "light": (0, 0), "hood_hood": (40, 0), "hood_board": (40, 0)}
ex = {}
for n, (m, c) in st.items():
    if n.startswith("cable"):
        continue
    sx, sy = side.get(n, (0, 0))
    ex[n] = (m.translate((sx, sy, off.get(n, -110 if n.startswith("hood") else 0))), c)
fig1(ex, "exploded", w=7, h=9, elev=12, azim=-55, zoom=1.35)
# light pod close-ups
_, z0_ = fp.base_spider()
dz_ = fc.BODY_H + fc.LID_T - z0_
hollow = fp.cyl(0, 0, -300, fp.POD_TOP - fp.T - 0.01 + dz_, 2 * (fp.POD_R - fp.POD_WALL) - 0.2)
pod = {"hat": (st["hat"][0] - hollow, st["hat"][1]), "ptfe": st["ptfe"]}
fig1(pod, "pod_top", elev=40, azim=-60, zoom=1.5)
podcut = fp.box(-300, 300, 0.01, 300, -300, 300)
fig1({n: st[n] for n in ("hat", "light", "ptfe", "tray", "board", "ring1", "ring2")}, "pod_section", cut=podcut,
     elev=6, azim=-90, zoom=1.6)
# box interior, lid off
inner = {n: st[n] for n in ("body", "deck", "pcb", "modem", "holder", "cells", "glands", "cables", "cable_fern",
                            "hood_hood", "hood_board")}
lidcut = fp.box(-300, 300, -300, 300, -10, fc.BODY_H + 0.1)
fig1(inner, "box_open", cut=lidcut, elev=48, azim=-60, zoom=1.35)
# fern hood on the end wall, from below
endv = {n: st[n] for n in ("body", "lid", "hood_hood", "hood_board", "glands", "cable_fern")}
fig1(endv, "hood_mount", elev=8, azim=25, zoom=1.5)
# print sheet
pp = {**fp.print_parts(), **fc.print_parts()}
labels = {"shield_hat_pod": "hat + light pod ×1", "shield_ring_middle": "middle ring ×3",
          "shield_ring_bottom": "bottom ring ×1", "shield_tray": "humidity tray ×1", "shield_base": "base spider ×1",
          "fern_hood": "fern hood ×1", "box_body": "box ×1", "box_lid": "lid ×1", "box_deck": "deck ×1"}
fig = plt.figure(figsize=(12, 12))
for i, (n, m) in enumerate(pp.items()):
    col = "#e07b39" if n in ("shield_tray", "box_deck") else "#5b8bd6" if n == "shield_base" else "#e8e8e8"
    ax = fig.add_subplot(3, 3, i + 1, projection="3d")
    draw(ax, {n: (m, col)}, elev=32, azim=-60, title=labels[n])
    ax.set_box_aspect((1, 1, 1), zoom=1.2)
fig.subplots_adjust(wspace=0, hspace=0.05)
fig.savefig(f"{out}/prints.png", dpi=100, bbox_inches="tight", pad_inches=0.05)
hd, _ = fp.hood()
fig1(hd, "hood_below", elev=-32, azim=-130, zoom=1.5)
