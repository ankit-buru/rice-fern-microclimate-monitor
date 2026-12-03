# Enclosure: logger box, radiation shield, light pod, fern hood

A parametric CAD model of the field station, in Python with [manifold3d](https://github.com/elalish/manifold).
Everything is in millimetres and prints without supports in the orientation `print_parts()` returns.
`report/fern_station.html` is the illustrated design report. Open it in a browser; its images are in `report/img/`.

**Status:** this is a proposal only. Nothing has been printed or fitted yet.

**Board sizes are from memory:** SHT45 25.4 × 17.8, AS7331 25.4 × 25.4, VEML7700 25.4 × 17.8, logger 63.5 × 46. Measure
the real boards before printing, including where each light chip sits on its board (`LIGHT_BOARDS` in
`fern_parts.py`).

## Assembly, bottom to top

1. **Logger box** (`fern_case.py`):
   - a sealed printed box with strap tabs for a limb or stake;
   - inside, the logger PCB on a deck above a 2 × 18650 holder;
   - an M12 cable gland in the middle of the lid, and an M12 gland plus a vent in the end wall.
2. **Base spider:** its hub screws to the lid from inside, and three hollow legs hold the shield about 25 mm above
   the lid.
3. **Radiation shield** (Gill type):
   - four 45° rings and a hat, spaced by posts printed onto each plate;
   - three M3 × 70 screws run up through the spider legs and every post into the hat;
   - the humidity board (AHT20) snaps face-down into a tray hung from the hat, mid-stack. It goes on Qwiic J3.
4. **Light pod:** the flat top of the hat. The AS7331 (UV) and VEML7700 (light) boards sit under two PTFE diffuser
   discs at the highest point, so nothing shades them.
   - A window in the box lid was considered instead. It loses 4–21% of the diffuse sky, depending on how far it sits
     from the tower axis, so the pod is on top.
5. **Fern hood:** a 44 mm drip roof bolted to the box's end wall, or cable-tied to the limb. It shelters the second
   humidity board (planned as an SHT45) on Qwiic J11.
   - **The firmware has no driver for a second humidity sensor yet.** See `docs/HANDOFF.md`.

The station is 143 mm tall.

## Build

These need Python 3 with `manifold3d`, `numpy`, `trimesh` and `matplotlib`. With [uv](https://docs.astral.sh/uv/)
you don't need a virtual environment:

```bash
uv run --with manifold3d --with numpy --with trimesh python fern_parts.py stl      # shield, spider, hood STLs
uv run --with manifold3d --with numpy --with trimesh python fern_case.py stl       # box, lid, deck STLs
uv run --with manifold3d --with numpy --with trimesh --with matplotlib python render_report.py report/img
```

`stl/` holds the current outputs. The two scripts regenerate them byte-for-byte, so after changing a parameter,
rerun them and commit the new STLs with the source.

## Files

- `fern_parts.py`: the shield (`hat`, `ring`, `tray`, `base_spider`), the light pod and the fern hood, plus the shared
  helpers `box`, `cyl`, `flip`, `to_bed` and `save_stl`. The parameters are at the top, with notes.
- `fern_case.py`: the box, lid and deck, and `station()`, the full assembly with stand-in PCB, cells, glands and
  cables, used for the renders.
- `render.py`: a small matplotlib renderer (`draw()`) for manifold3d solids, with back-face culling and optional mesh
  refinement. Matplotlib sorts faces by depth only roughly, so `REFINE` splits large faces to avoid overlap
  artifacts.
- `render_report.py`: writes the report images.
