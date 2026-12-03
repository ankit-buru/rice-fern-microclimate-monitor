"""Render the assemblies to PNG: python render.py <out.png>"""
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.colors as mc
import matplotlib.pyplot as plt
import numpy as np
from mpl_toolkits.mplot3d.art3d import Poly3DCollection

sys.path.insert(0, __file__.rsplit("/", 1)[0])
import fern_parts as fp

REFINE = 0
LIGHT = np.array([-0.4, -0.7, 0.8]); LIGHT /= np.linalg.norm(LIGHT)


def draw(ax, parts, cut=None, elev=18, azim=-65, title=""):
    lo, hi = np.full(3, 1e9), np.full(3, -1e9)
    tris, cols = [], []                                 # one collection: matplotlib depth-sorts faces within it only
    for name, (m, col) in parts.items():
        if cut is not None:
            m = m ^ cut
        if REFINE:
            m = m.refine_to_length(REFINE)          # small triangles: matplotlib sorts faces by centroid depth
        mesh = m.to_mesh()
        v = np.array(mesh.vert_properties)[:, :3]; f = np.array(mesh.tri_verts)
        if not len(f):
            continue
        tri = v[f]
        n = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
        n /= np.linalg.norm(n, axis=1, keepdims=True) + 1e-12
        e, az = np.radians(elev), np.radians(azim)
        cam = np.array([np.cos(e) * np.cos(az), np.cos(e) * np.sin(az), np.sin(e)])
        keep = n @ cam > -1e-6                          # back-face culling (solids are closed)
        tri, n = tri[keep], n[keep]
        shade = 0.35 + 0.65 * np.clip(n @ LIGHT, 0, 1)
        base = np.array(mc.to_rgb(col))
        fc = np.clip(base[None, :] * shade[:, None], 0, 1)
        tris.append(tri); cols.append(fc)
        lo, hi = np.minimum(lo, v.min(0)), np.maximum(hi, v.max(0))
    ax.add_collection3d(Poly3DCollection(np.concatenate(tris), facecolors=np.concatenate(cols),
                                         edgecolors=np.concatenate(cols), linewidths=0.25))
    c, r = (lo + hi) / 2, (hi - lo).max() / 2
    for i, s in enumerate("xyz"):
        getattr(ax, f"set_{s}lim")(c[i] - r, c[i] + r)
    ax.set_box_aspect((1, 1, 1)); ax.view_init(elev, azim); ax.set_axis_off()
    ax.set_title(title, fontsize=11)


if __name__ == "__main__":
    sp, zb = fp.shield()
    hd, hzb = fp.hood()
    half = fp.box(-200, 200, 0, 200, -200, 200)            # keep y > 0: the cut face looks at the camera
    fig = plt.figure(figsize=(13, 10))
    draw(fig.add_subplot(2, 2, 1, projection="3d"), sp, title="Radiation shield (76 mm across, 84 mm tall)")
    draw(fig.add_subplot(2, 2, 2, projection="3d"), sp, cut=half, elev=8, azim=-90,
         title="Shield cut in half: sensor board (green) in the core")
    draw(fig.add_subplot(2, 2, 3, projection="3d"), hd, elev=-28, azim=-55, title="Drip hood from below (44 mm roof)")
    draw(fig.add_subplot(2, 2, 4, projection="3d"), hd, cut=half, elev=8, azim=-90,
         title="Drip hood cut in half: board snapped under the roof")
    fig.tight_layout()
    fig.savefig(sys.argv[1], dpi=110)
