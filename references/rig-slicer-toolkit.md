# Generic Config-Driven Live2D Rig Slicer (`scripts/rig_slicer/`)

Bundled inside this skill at `scripts/rig_slicer/`:
- [`asuka_slicer.py`](../scripts/rig_slicer/asuka_slicer.py) — CLI entrypoint & 5-stage declarative Live2D slicer (emits `rig.json` schema 2, cropped `parts/*.png`, `avatar.png`, and `verify_composite.png`).
- [`asuka_lib.py`](../scripts/rig_slicer/asuka_lib.py) — Character-agnostic OpenCV/NumPy helpers (flat/gradient backdrop keying + despill + pocket hole removal, NCC & multi-channel mask alignment, HSV presets, morphological & connected-component ops).
- [`config.example.json`](../scripts/rig_slicer/config.example.json) — Complete working reference config covering sheets, parts, AIUEO mouths, and full-face expression overlays.

**Prefer this generic config-driven slicer over writing one-off Python/Node slicing scripts for every new character.** Author a single `rig_config.json` per character and run:

```bash
python <SKILL_DIR>/scripts/rig_slicer/asuka_slicer.py path/to/rig_config.json --debug path/to/debug_dir
```

Dependencies: Python 3.10+, `numpy`, `opencv-python` (`cv2`), `Pillow`.

---

## 5-Stage Pipeline

1. **`sheets`**: Loads raw sheets from `rawDir`.
   - Native-alpha RGBA PNGs are preserved as-is (only stray specks `< minArea` are dropped) unless `key.force: true`.
   - Opaque sheets are keyed via smooth border-sampled backdrop estimation (`lo`, `hi`, `despill: true`, plus `holes` / `holeMinArea` for enclosed hair pockets).
   - Every non-reference sheet is automatically aligned and warped onto the `reference` (`master`) canvas using:
     - `mode: "fixed"` — identity / explicit `sx, sy, tx, ty`
     - `mode: "ncc"` — grayscale normalized cross-correlation over `srcBox` / `searchBox` across `scales: [lo, hi, step]` (ideal for `body_clean` and head-crop mouth/expression sheets)
     - `mode: "mask"` — multi-channel HSV/alpha weight-map search with positive targets and negative `penalize` classes (ideal for `face_clean`, `hair_front`, `hair_back`, and accessories with scale drift)
2. **`parts`**: Declaratively slices each part from an aligned sheet (`from`), in order so later parts can subtract earlier parts (`op: "part"`).
   - **Select ops**: `box`, `polygon`, `color` (presets: `red`, `hair`, `skin`, `dark`, `white`, `blue`, or explicit `{h, s, v}` ranges), `part` (`set` / `and` / `or` / `sub` with optional `dilate` / `erode`), `growInto` (cleanly pads torso edges inward into subtracted limbs without leaving outer limb outlines), `close`, `open`, `dilate`, `erode`, `fillHoles`, `components` (`minArea`, `largest`, `near`), `feather`.
   - **Post ops**:
     - `stretchUp`: stretches a horizontal neck band upward (`x`, `fromY`, `band`, `rows`) to prevent head-neck detachment on large tilts.
     - `inpaint`: OpenCV Telea inpainting of highlight pixels inside irises (`class`, `r`, `dilate`).
     - `flatFill`: fills sclera cleanly with median/explicit white behind the iris.
     - `localKey`: keys facial micro-features (`nose`, `mouth_*`) against the local border skin tone.
     - `erodeAlpha`: tightens outer alpha fringe by `r` pixels.
3. **`mouths`**: Aligns head-crop AIUEO mouth sheets (`mouth_closed`, `mouth_vowel_A/I/U/E/O`), crops `box`, and keys each against local skin tone (`localKey`).
4. **`expressions`**: Aligns head-crop expression sheets (`expr_happy`, `expr_shy`, `expr_smug`, `expr_surprised`, etc.), clips to `faceMaskPart` (`face_base`), removes hair/accessory occluders (`remove`), optionally keeps glow pixels, and emits `hideOnExpr` metadata.
5. **`outputs`**: Runs **`fix_edges`** (alpha bleeding into transparent pixels + edge-color replacement + `fringe` removal of detached outer specks + optional per-part `halo` removal & `aa` re-antialiasing for mint-green keyed silhouettes + optional `trim`, configurable globally or per part via `"edgeFix": {"edgeColor": true, "trim": 0, "solid": 230, "fringe": true, "halo": false, "aa": false}` or `"edgeFix": false`), then writes padded `parts/*.png` (`PAD = 3`), schema-2 `rig.json`, `avatar.png` (cropped from `avatarBox`), `verify_composite.png`, and (with `--debug`) alignment overlay images + `parts_contact.png`.

---

## Battle-Tested Hygiene Rules

- **Always run `components` (`largest: 1` or `minArea >= 500`) on `hair_back` / `hair_back_core`** so detached floating hair wisps never hover over rear accessories (like guitar bags or capes).
- **Never leave rear-accessory pixels on `body_inner`**: If a character wears a backpack, guitar bag, or cape behind them (`zIndex < hair_back`), exclude those dark pixels from `body_inner` (`zIndex > hair_back`), otherwise a sharp rectangular corner will stamp in front of the back hair.
- **Inspect `--debug` alignment overlays and `verify_composite.png`** via `read_file` before deploying.
- **Multi-character Studio integration**: Point `outDir` directly at `<studio>/public/characters/<id>`, set `srcBase: "./characters/<id>"`, add `<studio>/src/characters/<id>/pack.json`, and run `cf deploy`.
