#!/usr/bin/env python
"""asuka_rig_slicer — config-driven layer slicer for the Live2D Studio (rig.json schema 2).

    python asuka-live2d-studio/scripts/asuka_rig_slicer/asuka_slicer.py path/to/config.json [--debug DIR]

Pipeline
  1. sheets      : load every raw sheet, key the flat backdrop, align it to the reference sheet
                   (fixed / masked-NCC / weight-map search) and warp it onto the reference canvas.
  2. parts       : cut parts out of aligned sheets with mask ops (polygons, boxes, HSV classes,
                   other parts, morphology, components) then post ops (stretch, inpaint, local key...).
  3. mouths      : align head-crop sheets, cut the mouth box, key it against the local skin tone.
  4. expressions : align head-crop sheets, clip to the face-base silhouette, remove hair/other
                   occluders, optionally keep glow pixels.
  5. outputs     : parts/*.png (cropped, 3px pad), rig.json, avatar.png, verify composite.

Every coordinate in the config is in reference-canvas pixels unless the key says "src".
See README.md and config.example.json.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from asuka_lib import (align_mask_search, align_ncc, bbox, color_mask, components, disk, drop_specks, fill_holes, fix_edges,  # noqa: E402
                        key_backdrop, load_rgb, over, poly_mask, save_rgba, to_gray, warp, _frange)

PAD = 3
DEFAULT_HIDE_ON_EXPR = ["eye_", "brow_", "nose", "blush", "mouth_"]


# ============================================================================ helpers
def _cls(rgb, spec, alpha=None):
    """HSV class mask; the special classes 'alpha' and 'backdrop' use the sheet alpha."""
    if isinstance(spec, list):
        out = np.zeros(rgb.shape[:2], bool)
        for sp in spec:
            out |= _cls(rgb, sp, alpha)
        return out
    if spec == "alpha":
        return alpha > 127
    if spec == "backdrop":
        return alpha < 76
    return color_mask(rgb, spec)


def _box_mask(shape, box):
    m = np.zeros(shape[:2], bool)
    x0, y0, x1, y1 = [int(round(v)) for v in box]
    m[max(0, y0):max(0, y1), max(0, x0):max(0, x1)] = True
    return m


def _combine(M, X, mode):
    if mode == "set":
        return X.copy()
    if mode == "and":
        return M & X
    if mode == "or":
        return M | X
    if mode == "sub":
        return M & ~X
    raise ValueError(f"unknown mask mode {mode}")


def _ramp(d, lo, hi):
    return np.clip((d - lo) / max(1e-6, hi - lo), 0, 1)


# ============================================================================ builder
class Builder:
    def __init__(self, cfg_path: Path, debug: Path | None):
        self.cfg_path = cfg_path
        self.cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
        root = cfg_path.parent
        self.raw = (root / self.cfg["rawDir"]).resolve()
        self.out = (root / self.cfg["outDir"]).resolve()
        self.verify_path = (root / self.cfg["verify"]).resolve() if self.cfg.get("verify") else None
        self.debug = debug
        self.sheets: dict[str, dict] = {}
        self.parts: list[dict] = []
        self.part_mask: dict[str, np.ndarray] = {}
        self.align_log: dict[str, dict] = {}
        self.key_defaults = self.cfg.get("key", {})

    # ------------------------------------------------------------------ sheets
    def load_sheet(self, spec):
        """Native-alpha PNGs are used as-is (specks dropped); opaque sheets get the backdrop keyed."""
        im = Image.open(self.raw / spec["file"])
        rgb = np.array(im.convert("RGB")).astype(np.float32)
        if im.mode in ("RGBA", "LA", "PA") or "transparency" in im.info:
            alpha = np.array(im.convert("RGBA"))[..., 3].astype(np.float32)
            if (alpha < 250).mean() > 0.01 and not spec.get("key", {}).get("force"):
                k = dict(self.key_defaults)
                k.update(spec.get("key", {}))
                rgba = drop_specks(np.dstack([rgb, alpha]), k.get("minArea", 60))
                return rgb, rgba
        return rgb, self.key(rgb, spec)

    def key(self, rgb, spec):
        k = dict(self.key_defaults)
        k.update(spec.get("key", {}))
        if k.get("off"):
            return np.dstack([rgb, np.full(rgb.shape[:2], 255, np.float32)])
        return key_backdrop(rgb, lo=k.get("lo", 7), hi=k.get("hi", 46), min_area=k.get("minArea", 60),
                            despill=k.get("despill", True), holes=k.get("holes", 0.0),
                            hole_min_area=k.get("holeMinArea", 25))

    def load_sheets(self):
        ref_name = self.cfg.get("reference", "master")
        specs = self.cfg["sheets"]
        if ref_name not in specs:
            raise SystemExit(f"reference sheet '{ref_name}' missing from sheets")
        order = [ref_name] + [n for n in specs if n != ref_name]
        for name in order:
            spec = specs[name]
            rgb, rgba = self.load_sheet(spec)
            if name == ref_name:
                self.W, self.H = rgb.shape[1], rgb.shape[0]
                if "canvas" in self.cfg and list(self.cfg["canvas"]) != [self.W, self.H]:
                    raise SystemExit(f"canvas {self.cfg['canvas']} != reference size {(self.W, self.H)}")
                self.ref = {"rgb": rgb, "rgba": rgba, "gray": to_gray(rgb)}
                tr = (1.0, 1.0, 0.0, 0.0, 1.0)
            else:
                tr = self.solve_alignment(name, rgb, rgba, spec.get("align", {"mode": "fixed"}))
            sx, sy, tx, ty, score = tr
            self.align_log[name] = {"sx": round(sx, 4), "sy": round(sy, 4), "tx": round(tx, 2), "ty": round(ty, 2),
                                    "score": round(float(score), 4)}
            print(f"[align] {name:<14} sx={sx:.4f} sy={sy:.4f} tx={tx:+.2f} ty={ty:+.2f} score={score:.4f}")
            canvas = warp(rgba, sx, sy, tx, ty, (self.W, self.H)) if name != ref_name else rgba
            rgb_c = warp(rgb, sx, sy, tx, ty, (self.W, self.H)) if name != ref_name else rgb
            self.sheets[name] = {"rgba": canvas, "rgb": rgb_c}
            if self.debug and name != ref_name:
                self.debug_overlay(name, canvas)

    def solve_alignment(self, name, rgb, rgba, a):
        mode = a.get("mode", "fixed")
        if mode == "fixed":
            s = a.get("s", 1.0)
            tr = (a.get("sx", s), a.get("sy", s), a.get("tx", 0.0), a.get("ty", 0.0), 1.0)
        elif mode == "ncc":
            tr = self._align_ncc(rgb, rgba, a)
            if a.get("refine"):
                st = a.get("scales", [0.9, 1.1, 0.005])[2]
                tr = self._align_ncc(rgb, rgba, dict(a, scales=[tr[0] - 2 * st, tr[0] + 2 * st, st / 5]))
        elif mode == "mask":
            tr = self._align_mask(rgb, rgba, a)
            if a.get("refine"):
                # second pass at full resolution around the coarse optimum
                st = a.get("scales", [0.9, 1.1, 0.01])[2]
                b = dict(a, downsample=1, scales=[tr[0] - 2 * st, tr[0] + 2 * st, st / 5])
                if "scalesY" in a:
                    sty = a["scalesY"][2]
                    b["scalesY"] = [tr[1] - 2 * sty, tr[1] + 2 * sty, sty / 5]
                tr = self._align_mask(rgb, rgba, b)
        elif mode == "points":
            # least-squares fit of x' = sx*x + tx (and y) from [[srcX, srcY, canvasX, canvasY], ...]
            P = np.array(a["pairs"], np.float64)
            if a.get("uniform", True):
                A = np.zeros((2 * len(P), 3)); bvec = np.zeros(2 * len(P))
                A[0::2, 0], A[0::2, 1], bvec[0::2] = P[:, 0], 1, P[:, 2]
                A[1::2, 0], A[1::2, 2], bvec[1::2] = P[:, 1], 1, P[:, 3]
                (s_, tx_, ty_), res, *_ = np.linalg.lstsq(A, bvec, rcond=None)
                tr = (s_, s_, tx_, ty_, float(res[0]) if len(res) else 0.0)
            else:
                (sx_, tx_), *_ = np.linalg.lstsq(np.c_[P[:, 0], np.ones(len(P))], P[:, 2], rcond=None)
                (sy_, ty_), *_ = np.linalg.lstsq(np.c_[P[:, 1], np.ones(len(P))], P[:, 3], rcond=None)
                tr = (sx_, sy_, tx_, ty_, 0.0)
        else:
            raise SystemExit(f"{name}: unknown align mode {mode}")
        sx, sy, tx, ty, sc = tr
        return sx, sy, tx + a.get("dx", 0.0), ty + a.get("dy", 0.0), sc

    def _align_ncc(self, rgb, rgba, a):
        m = np.zeros(rgb.shape[:2], np.float32)
        m[_box_mask(rgb.shape, a["srcBox"])] = 1
        m *= (rgba[..., 3] > 200) if a.get("useAlpha", True) else 1
        if "srcClass" in a:
            m *= color_mask(rgb, a["srcClass"])
        sc, s, tx, ty = align_ncc(to_gray(rgb), m, self.ref["gray"], _frange(a.get("scales", [0.9, 1.1, 0.005])),
                                  a["searchBox"])
        return s, s, tx, ty, sc

    def _align_mask(self, rgb, rgba, a):
        ref_rgb, ref_a = self.ref["rgb"], self.ref["rgba"][..., 3]
        ds = a.get("downsample", 1)
        srcs, wts = [], []
        for ch in a["channels"]:
            sm = _cls(rgb, ch.get("src", "alpha"), rgba[..., 3]) & (rgba[..., 3] > 127)
            if "srcExclude" in ch:
                sm &= ~_cls(rgb, ch["srcExclude"], rgba[..., 3])
            if "srcBox" in ch:
                sm &= _box_mask(rgb.shape, ch["srcBox"])
            tgt = _cls(ref_rgb, ch["target"], ref_a) & (ref_a > 127)
            if "targetBox" in ch:
                tgt &= _box_mask(ref_rgb.shape, ch["targetBox"])
            wmap = np.where(tgt, ch.get("pos", 1.0), 0.0).astype(np.float32)
            for pen in ch.get("penalize", []):
                pm = _cls(ref_rgb, pen["class"], ref_a)
                if pen["class"] != "backdrop":
                    pm &= ref_a > 127
                if "box" in pen:
                    pm &= _box_mask(ref_rgb.shape, pen["box"])
                wmap = np.where(pm & ~tgt, pen.get("w", -1.0), wmap)
            srcs.append(sm.astype(np.float32))
            wts.append(wmap)
        if ds > 1:
            srcs = [cv2.resize(s, None, fx=1 / ds, fy=1 / ds, interpolation=cv2.INTER_AREA) for s in srcs]
            wts = [cv2.resize(w, None, fx=1 / ds, fy=1 / ds, interpolation=cv2.INTER_AREA) for w in wts]
        scx = _frange(a.get("scales", [0.9, 1.1, 0.01]))
        scy = _frange(a["scalesY"]) if "scalesY" in a else None
        sc, sx, sy, tx, ty = align_mask_search(srcs, wts, scx, scy)
        return sx, sy, tx * ds, ty * ds, sc

    # ------------------------------------------------------------------ parts
    def build_parts(self):
        for spec in self.cfg.get("parts", []):
            sheet = self.sheets[spec["from"]]
            rgba = sheet["rgba"].copy()
            rgb = rgba[..., :3]
            M = rgba[..., 3] > 0
            feather_r = 0.0
            for op in spec.get("select", []):
                kind = op["op"]
                mode = op.get("mode", "and")
                if kind == "polygon":
                    M = _combine(M, poly_mask(op["points"], M.shape), mode)
                elif kind == "box":
                    M = _combine(M, _box_mask(M.shape, op["rect"]), mode)
                elif kind == "ellipse":
                    E = np.zeros(M.shape, np.uint8)
                    cv2.ellipse(E, (int(op["center"][0]), int(op["center"][1])),
                                (int(op["axes"][0]), int(op["axes"][1])), 0, 0, 360, 1, -1)
                    M = _combine(M, E > 0, mode)
                elif kind == "color":
                    X = color_mask(rgb, op["class"]) & (rgba[..., 3] > 0)
                    if op.get("dilate"):
                        X = cv2.dilate(X.astype(np.uint8), disk(op["dilate"])) > 0
                    M = _combine(M, X, mode)
                elif kind == "part":
                    X = self.part_mask[op["id"]] > 0.5
                    if op.get("dilate"):
                        X = cv2.dilate(X.astype(np.uint8), disk(op["dilate"])) > 0
                    if op.get("erode"):
                        X = cv2.erode(X.astype(np.uint8), disk(op["erode"])) > 0
                    if "box" in op:
                        X = X & _box_mask(X.shape, op["box"])
                    M = _combine(M, X, mode)
                elif kind == "growInto":
                    # grow the current selection r px into another part's area (an underlap so the seam
                    # never opens when that part moves), without re-adding the part's outer outline
                    X = self.part_mask[op["id"]] > 0.5
                    grow = cv2.dilate(M.astype(np.uint8), disk(op.get("r", 6))) > 0
                    M = M | (X & grow & (rgba[..., 3] > 0))
                elif kind in ("close", "open", "dilate", "erode"):
                    f = {"close": lambda m, k: cv2.morphologyEx(m, cv2.MORPH_CLOSE, k),
                         "open": lambda m, k: cv2.morphologyEx(m, cv2.MORPH_OPEN, k),
                         "dilate": cv2.dilate, "erode": cv2.erode}[kind]
                    M = f(M.astype(np.uint8), disk(op.get("r", 1))) > 0
                elif kind == "fillHoles":
                    M = fill_holes(M)
                elif kind == "components":
                    near = op.get("near")
                    M = components(M, op.get("minArea", 0), op.get("largest"), op.get("minTop"), op.get("maxTop"), near)
                elif kind == "feather":
                    feather_r = float(op.get("r", 1.0))
                else:
                    raise SystemExit(f"{spec['id']}: unknown select op {kind}")
            Mf = M.astype(np.float32)
            if feather_r > 0:
                Mf = cv2.GaussianBlur(Mf, (0, 0), feather_r) * (cv2.dilate(M.astype(np.uint8), disk(2 * feather_r)) > 0)
            rgba[..., 3] = rgba[..., 3] * Mf
            for op in spec.get("post", []):
                rgba = self.post_op(spec["id"], rgba, op)
            self.add_part(spec, rgba)

    def post_op(self, pid, rgba, op):
        kind = op["op"]
        if kind == "stretchUp":
            # stretch a horizontal band upward (e.g. lengthen a neck so head tilts never show a gap)
            x0, x1 = op["x"]
            y, band, rows = op["fromY"], op.get("band", 12), op["rows"]
            src = rgba[y:y + band, x0:x1]
            pm = np.dstack([src[..., :3] * src[..., 3:4] / 255, src[..., 3:4]])
            st = cv2.resize(pm, (x1 - x0, band + rows), interpolation=cv2.INTER_LINEAR)
            a = np.maximum(st[..., 3:4], 1e-4)
            st = np.dstack([st[..., :3] * 255 / a, st[..., 3:4]])
            dst = rgba[y - rows:y + band, x0:x1]
            rgba[y - rows:y + band, x0:x1] = over(dst, st) if op.get("over", True) else st
        elif kind == "inpaint":
            m = (color_mask(rgba[..., :3], op["class"]) & (rgba[..., 3] > 0)).astype(np.uint8)
            if op.get("dilate"):
                m = cv2.dilate(m, disk(op["dilate"]))
            rgb8 = np.clip(rgba[..., :3], 0, 255).astype(np.uint8)
            rgba[..., :3] = cv2.inpaint(rgb8, m, op.get("r", 3), cv2.INPAINT_TELEA).astype(np.float32)
            if op.get("fillAlpha", True):
                rgba[..., 3] = np.where(m > 0, 255, rgba[..., 3])
        elif kind == "flatFill":
            on = rgba[..., 3] > 127
            if op.get("color", "median") == "median":
                sample = on & color_mask(rgba[..., :3], op["class"]) if "class" in op else on
                col = np.median(rgba[..., :3][sample], 0) if sample.any() else np.array([255, 255, 255])
            else:
                col = np.array(op["color"], np.float32)
            rgba[..., :3] = np.where(rgba[..., 3:4] > 0, col, rgba[..., :3])
        elif kind == "localKey":
            rgba = self.local_key(rgba, op)
        elif kind == "matchColor":
            # shift this part's colours so the median of `class` inside it matches the median of the same
            # class in a reference sheet region (e.g. make a separately drawn face match the master skin)
            ref = self.sheets[op.get("sheet", "master")]["rgba"]
            rm = color_mask(ref[..., :3], op["class"]) & (ref[..., 3] > 200)
            if "refBox" in op:
                rm &= _box_mask(rm.shape, op["refBox"])
            pm = color_mask(rgba[..., :3], op["class"]) & (rgba[..., 3] > 200)
            if rm.sum() > 20 and pm.sum() > 20:
                delta = np.median(ref[..., :3][rm], 0) - np.median(rgba[..., :3][pm], 0)
                w = float(op.get("strength", 1.0))
                rgba[..., :3] = np.clip(rgba[..., :3] + w * delta, 0, 255)
                print(f"[color] {pid}: shift {np.round(w * delta, 1).tolist()}")
        elif kind == "erodeAlpha":
            a = rgba[..., 3]
            rgba[..., 3] = np.minimum(a, cv2.erode(a, disk(op.get("r", 1))))
        else:
            raise SystemExit(f"{pid}: unknown post op {kind}")
        return rgba

    @staticmethod
    def local_key(rgba, op, box=None):
        """Key a feature against the surrounding skin tone: alpha from colour distance to the median
        of the box border, colour un-mixed against it, interior of solid shapes filled."""
        a0 = rgba[..., 3] / 255.0
        bb = box or bbox(rgba[..., 3])
        if bb is None:
            return rgba
        x0, y0, x1, y1 = bb
        sub = rgba[y0:y1, x0:x1]
        ring = np.concatenate([sub[:2].reshape(-1, 4), sub[-2:].reshape(-1, 4), sub[:, :2].reshape(-1, 4),
                               sub[:, -2:].reshape(-1, 4)])
        ring = ring[ring[:, 3] > 127]
        ref = np.array(op["ref"], np.float32) if "ref" in op else (np.median(ring[:, :3], 0) if len(ring) else
                                                                    np.array([255, 230, 210], np.float32))
        d = np.linalg.norm(rgba[..., :3] - ref, axis=-1)
        a = _ramp(d, op.get("lo", 8), op.get("hi", 45)) * (a0 > 0.01)   # transparent pixels never count
        solid = a > 0.5
        if op.get("fillHoles", True):
            filled = fill_holes(cv2.morphologyEx(solid.astype(np.uint8), cv2.MORPH_CLOSE, disk(op.get("close", 1))))
            a = np.where(filled, 1.0, a)
            solid = filled | solid
        keep = components(solid, op.get("minArea", 4), op.get("largest"), near=op.get("near"))
        keep = cv2.dilate(keep.astype(np.uint8), disk(2)) > 0
        a = a * keep * a0
        aa = np.maximum(a, 1e-3)[..., None]
        col = np.where(a[..., None] > 0.02, (rgba[..., :3] - (1 - a[..., None]) * ref) / aa, rgba[..., :3])
        out = rgba.copy()
        out[..., :3] = np.clip(col, 0, 255)
        out[..., 3] = a * 255
        return out

    def add_part(self, spec, rgba, **extra):
        pid = spec["id"]
        if pid in self.part_mask:
            raise SystemExit(f"duplicate part id {pid}")
        bb = bbox(rgba[..., 3])
        if bb is None:
            print(f"[warn] part {pid} is empty — skipped")
            return
        self.part_mask[pid] = rgba[..., 3] / 255.0
        x0, y0, x1, y1 = bb
        x0, y0 = max(0, x0 - PAD), max(0, y0 - PAD)
        x1, y1 = min(self.W, x1 + PAD), min(self.H, y1 + PAD)
        pv = spec.get("pivot", {"auto": "center"})
        if isinstance(pv, dict):
            cx = (x0 + x1) / 2
            pv = {"top": [cx, y0 + PAD + 4], "center": [cx, (y0 + y1) / 2], "bottom": [cx, y1 - PAD - 4]}[pv["auto"]]
        part = {
            "id": pid, "name": spec.get("name", pid), "nameZh": spec.get("nameZh", spec.get("name", pid)),
            "group": spec.get("group", "body"), "z": float(spec["z"]), "pivot": [float(pv[0]), float(pv[1])],
            "mesh": spec.get("mesh", [8, 8]), "opacity": float(spec.get("opacity", 1.0)),
            "default": bool(spec.get("default", True)), "clipBy": spec.get("clipBy"),
            "edgeFix": spec.get("edgeFix"),
            "box": (x0, y0, x1, y1), "rgba": rgba,
        }
        part.update(extra)
        self.parts.append(part)
        print(f"[part]  {pid:<22} z={part['z']:<6} bounds=({x0},{y0},{x1 - x0}x{y1 - y0})"
              f"{'' if part['default'] else '  (hidden by default)'}")

    # ------------------------------------------------------------------ head-crop sets
    def _load_crop_sheet(self, file, align):
        rgb = load_rgb(self.raw / file)
        rgba = np.dstack([rgb, np.full(rgb.shape[:2], 255, np.float32)])
        sx, sy, tx, ty, sc = self.solve_alignment(file, rgb, rgba, align)
        self.align_log[file] = {"sx": round(sx, 4), "sy": round(sy, 4), "tx": round(tx, 2), "ty": round(ty, 2),
                                "score": round(float(sc), 4)}
        print(f"[align] {file:<26} s={sx:.4f} tx={tx:+.2f} ty={ty:+.2f} score={sc:.4f}")
        out = warp(rgba, sx, sy, tx, ty, (self.W, self.H))
        if self.debug:
            self.debug_overlay(Path(file).stem, out)
        return out

    def build_mouths(self):
        mc = self.cfg.get("mouths")
        if not mc:
            return
        box = mc["box"]
        cx, cy = mc.get("center", [(box[0] + box[2]) / 2, (box[1] + box[3]) / 2])
        for i, it in enumerate(mc["items"]):
            al = dict(mc["align"])
            al.update(it.get("align", {}))
            sheet = self._load_crop_sheet(it["file"], al)
            sub = np.zeros_like(sheet)
            x0, y0, x1, y1 = [int(v) for v in box]
            sub[y0:y1, x0:x1] = sheet[y0:y1, x0:x1]
            key = {"lo": mc.get("keyLo", 8), "hi": mc.get("keyHi", 45), "near": [cx, cy, mc.get("nearR", 30)],
                   "close": mc.get("close", 2), "minArea": 3}
            key.update(it.get("key", {}))
            rgba = self.local_key(sub, key, box=(x0, y0, x1, y1))
            if mc.get("feather"):
                rgba[..., 3] = cv2.GaussianBlur(rgba[..., 3], (0, 0), mc["feather"])
            spec = {"id": it["id"], "name": it.get("name", it["id"]), "nameZh": it.get("nameZh", it["id"]),
                    "group": "face", "z": it.get("z", mc.get("zBase", 40) + i * 0.1),
                    "pivot": it.get("pivot", [cx, cy]), "mesh": mc.get("mesh", [6, 4]),
                    "default": it.get("default", False)}
            self.add_part(spec, rgba)

    def build_expressions(self):
        ec = self.cfg.get("expressions")
        if not ec:
            return
        face = self.part_mask[ec["faceMaskPart"]] > 0.5
        face_in = cv2.erode(face.astype(np.uint8), disk(ec.get("erode", 3))) > 0
        zone = cv2.dilate(face.astype(np.uint8), disk(ec.get("zoneDilate", 6))) > 0
        for i, it in enumerate(ec["items"]):
            al = dict(ec["align"])
            al.update(it.get("align", {}))
            sheet = self._load_crop_sheet(it["file"], al)
            rgb = sheet[..., :3]
            M = face_in & (sheet[..., 3] > 127)
            for rem in ec.get("remove", []) + it.get("remove", []):
                X = color_mask(rgb, rem["class"]) & zone
                X = components(X, rem.get("minArea", 0))
                if rem.get("dilate"):
                    X = cv2.dilate(X.astype(np.uint8), disk(rem["dilate"])) > 0
                M &= ~X
            if ec.get("fillHoles", True):
                # a colour removal must never punch holes inside the face (open mouths, red blush...)
                M = fill_holes(M.astype(np.uint8)) & face_in & (sheet[..., 3] > 127)
            Mf = M.astype(np.float32)
            if ec.get("feather", 1.2) > 0:
                Mf = cv2.GaussianBlur(Mf, (0, 0), ec.get("feather", 1.2)) * M
            for keep in it.get("keep", []):
                region = cv2.dilate((face | (self.part_mask.get(keep.get("around", ""), 0) > 0.5)).astype(np.uint8),
                                    disk(keep.get("dilate", 20))) > 0
                K = color_mask(rgb, keep["class"]) & region & (sheet[..., 3] > 127)
                if "box" in keep:
                    K &= _box_mask(K.shape, keep["box"])
                K = components(K, keep.get("minArea", 0))
                Kf = cv2.GaussianBlur(K.astype(np.float32), (0, 0), keep.get("feather", 1.5))
                Mf = np.maximum(Mf, Kf)
            rgba = sheet.copy()
            rgba[..., 3] = 255 * Mf
            for op in ec.get("post", []) + it.get("post", []):
                rgba = self.post_op(it["id"], rgba, op)
            fb = bbox(face.astype(np.float32) * 255)
            spec = {"id": it["id"], "name": it.get("name", it["id"]), "nameZh": it.get("nameZh", it["id"]),
                    "group": "face", "z": it.get("z", ec.get("zBase", 15.5) + i * 0.05),
                    "pivot": it.get("pivot", ec.get("pivot", [(fb[0] + fb[2]) / 2, (fb[1] + fb[3]) / 2])),
                    "mesh": ec.get("mesh", [12, 10]), "default": False}
            self.add_part(spec, rgba)

    # ------------------------------------------------------------------ outputs
    def composite(self, show: set[str] | None = None, hide_prefix=(), bg=None):
        canvas = np.zeros((self.H, self.W, 4), np.float32)
        if bg is not None:
            canvas[..., :3] = bg
            canvas[..., 3] = 255
        for p in sorted(self.parts, key=lambda p: p["z"]):
            vis = p["default"] or (show is not None and p["id"] in show)
            if show is not None and p["id"] not in show and any(p["id"].startswith(h) for h in hide_prefix):
                vis = False
            if not vis:
                continue
            src = p["rgba"].copy()
            if p["clipBy"]:
                src[..., 3] *= self.part_mask.get(p["clipBy"], 1.0)
            src[..., 3] *= p["opacity"]
            canvas = over(canvas, src)
        return canvas

    def write(self):
        parts_dir = self.out / "parts"
        parts_dir.mkdir(parents=True, exist_ok=True)
        for old in parts_dir.glob("*.png"):
            old.unlink()
        ids = {p["id"] for p in self.parts}
        src_base = self.cfg["srcBase"].rstrip("/")
        entries = []
        for p in sorted(self.parts, key=lambda p: p["z"]):
            if p["clipBy"] and p["clipBy"] not in ids:
                raise SystemExit(f"{p['id']}: clipBy '{p['clipBy']}' is not a part")
            x0, y0, x1, y1 = p["box"]
            ef = dict(self.cfg.get("edgeFix", {}))
            if p.get("edgeFix") is False or ef.get("off"):
                ef = None
            elif isinstance(p.get("edgeFix"), dict):
                ef.update(p["edgeFix"])
            if ef is not None:
                p["rgba"][y0:y1, x0:x1] = fix_edges(p["rgba"][y0:y1, x0:x1], edge_color=ef.get("edgeColor", True),
                                                    trim=int(ef.get("trim", 0)), solid=ef.get("solid", 230),
                                                    fringe=ef.get("fringe", 0), halo=ef.get("halo", 0),
                                                    aa=ef.get("aa", 0.0))
            save_rgba(p["rgba"][y0:y1, x0:x1], parts_dir / f"{p['id']}.png")
            e = {"id": p["id"], "name": p["name"], "nameZh": p["nameZh"], "group": p["group"], "zIndex": p["z"],
                 "pivot": [round(p["pivot"][0], 2), round(p["pivot"][1], 2)],
                 "meshCols": int(p["mesh"][0]), "meshRows": int(p["mesh"][1]),
                 "src": f"{src_base}/parts/{p['id']}.png",
                 "bounds": {"x": x0, "y": y0, "w": x1 - x0, "h": y1 - y0},
                 "visible": True, "opacity": p["opacity"], "defaultVisible": p["default"]}
            if p["clipBy"]:
                e["clipBy"] = p["clipBy"]
            entries.append(e)
        lm = self.cfg.get("landmarks", {})
        rr = lambda v: [round(float(v[0]), 2), round(float(v[1]), 2)]  # noqa: E731
        rig = {"schema": 2, "modelName": self.cfg.get("modelName", "Live2D Studio"),
               "version": self.cfg.get("version", "1.0.0"), "canvasWidth": self.W, "canvasHeight": self.H}
        for k in ("headPivot", "neckPivot", "eyeLCenter", "eyeRCenter", "mouthCenter"):
            if k in lm:
                rig[k] = rr(lm[k])
        rig["source"] = {"builder": "asuka-live2d-studio/scripts/asuka_rig_slicer/asuka_slicer.py", "config": self.cfg_path.name,
                         "alignment": self.align_log}
        rig["parts"] = entries
        (self.out / "rig.json").write_text(json.dumps(rig, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"[out]   {self.out / 'rig.json'}  ({len(entries)} parts)")

        base = self.composite()
        if "avatarBox" in self.cfg:
            x0, y0, x1, y1 = self.cfg["avatarBox"]
            av = Image.fromarray(np.clip(base[y0:y1, x0:x1], 0, 255).astype(np.uint8), "RGBA")
            av.resize((256, 256), Image.LANCZOS).save(self.out / "avatar.png", optimize=True)
            print(f"[out]   {self.out / 'avatar.png'}")
        if self.verify_path:
            self.write_verify()

    def write_verify(self):
        bgc = np.array(self.cfg.get("verifyBg", [236, 236, 240]), np.float32)
        hide = tuple(self.cfg.get("hideOnExpression", DEFAULT_HIDE_ON_EXPR))
        ref = self.ref["rgb"]
        comp = self.composite(bg=bgc)[..., :3]
        diff = np.abs(comp - ref).mean(-1)
        heat = cv2.applyColorMap(np.clip(diff * 3, 0, 255).astype(np.uint8), cv2.COLORMAP_INFERNO)[..., ::-1]
        top = np.concatenate([ref, comp, heat.astype(np.float32)], 1)
        top = cv2.resize(top, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
        labels = [("reference", 0), ("composite", self.W // 2), ("|diff|", self.W)]
        tiles = []
        box = self.cfg.get("avatarBox", [0, 0, self.W, self.H])
        x0, y0, x1, y1 = box
        variants = [("default", None)]
        variants += [(p["id"], {p["id"]}) for p in sorted(self.parts, key=lambda p: p["z"])
                     if not p["default"] and (p["id"].startswith("face_expr_") or p["id"].startswith("mouth_"))]
        for name, show in variants:
            hp = hide if name.startswith("face_expr_") else (("mouth_",) if name.startswith("mouth_") else ())
            c = self.composite(show=show, hide_prefix=hp, bg=bgc)[y0:y1, x0:x1, :3]
            t = cv2.resize(c, (220, int(220 * (y1 - y0) / (x1 - x0))), interpolation=cv2.INTER_AREA)
            t = np.ascontiguousarray(np.clip(t, 0, 255).astype(np.uint8))
            cv2.putText(t, name, (4, 14), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (0, 0, 0), 2, cv2.LINE_AA)
            cv2.putText(t, name, (4, 14), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (255, 255, 255), 1, cv2.LINE_AA)
            tiles.append(t)
        per_row = max(1, top.shape[1] // 220)
        th = tiles[0].shape[0]
        rows = (len(tiles) + per_row - 1) // per_row
        grid = np.full((rows * th, top.shape[1], 3), 255, np.uint8)
        for i, t in enumerate(tiles):
            r, c = divmod(i, per_row)
            grid[r * th:(r + 1) * th, c * 220:(c + 1) * 220] = t
        top8 = np.ascontiguousarray(np.clip(top, 0, 255).astype(np.uint8))
        for txt, x in labels:
            cv2.putText(top8, txt, (x + 6, 20), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 0), 2, cv2.LINE_AA)
            cv2.putText(top8, txt, (x + 6, 20), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 1, cv2.LINE_AA)
        sheet = np.concatenate([top8, grid], 0)
        self.verify_path.parent.mkdir(parents=True, exist_ok=True)
        Image.fromarray(sheet).save(self.verify_path, optimize=True)
        print(f"[out]   {self.verify_path}  (mean |diff| = {diff.mean():.2f})")

    # ------------------------------------------------------------------ debug
    def debug_overlay(self, name, layer):
        self.debug.mkdir(parents=True, exist_ok=True)
        a = layer[..., 3:4] / 255 * 0.55
        o = self.ref["rgb"] * (1 - a) + layer[..., :3] * a
        o = np.ascontiguousarray(np.clip(o, 0, 255).astype(np.uint8))
        cnt, _ = cv2.findContours((layer[..., 3] > 127).astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
        cv2.drawContours(o, cnt, -1, (0, 255, 255), 1)
        Image.fromarray(o).save(self.debug / f"align_{name}.png")

    def debug_parts(self):
        self.debug.mkdir(parents=True, exist_ok=True)
        tiles = []
        for p in sorted(self.parts, key=lambda p: p["z"]):
            x0, y0, x1, y1 = p["box"]
            crop = p["rgba"][y0:y1, x0:x1]
            sc = min(160 / crop.shape[1], 160 / crop.shape[0], 4)
            crop = cv2.resize(crop, (max(1, int(crop.shape[1] * sc)), max(1, int(crop.shape[0] * sc))),
                              interpolation=cv2.INTER_NEAREST if sc > 1 else cv2.INTER_AREA)
            tile = np.zeros((180, 170, 3), np.float32)
            yy, xx = np.mgrid[:180, :170]
            tile[:] = np.where((((yy // 8) + (xx // 8)) % 2 == 0)[..., None], 205, 245)
            a = crop[..., 3:4] / 255
            h, w = crop.shape[:2]
            tile[18:18 + h, 5:5 + w] = tile[18:18 + h, 5:5 + w] * (1 - a) + crop[..., :3] * a
            t8 = np.ascontiguousarray(tile.astype(np.uint8))
            cv2.putText(t8, p["id"][:24], (3, 12), cv2.FONT_HERSHEY_SIMPLEX, 0.35, (0, 0, 0), 1, cv2.LINE_AA)
            tiles.append(t8)
        per = 8
        rows = (len(tiles) + per - 1) // per
        sheet = np.full((rows * 180, per * 170, 3), 255, np.uint8)
        for i, t in enumerate(tiles):
            r, c = divmod(i, per)
            sheet[r * 180:(r + 1) * 180, c * 170:(c + 1) * 170] = t
        Image.fromarray(sheet).save(self.debug / "parts_contact.png")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("config", type=Path)
    ap.add_argument("--debug", type=Path, help="write alignment overlays and a parts contact sheet here")
    args = ap.parse_args(argv)
    b = Builder(args.config.resolve(), args.debug.resolve() if args.debug else None)
    b.load_sheets()
    b.build_parts()
    b.build_mouths()
    b.build_expressions()
    b.write()
    if b.debug:
        b.debug_parts()


if __name__ == "__main__":
    main()
