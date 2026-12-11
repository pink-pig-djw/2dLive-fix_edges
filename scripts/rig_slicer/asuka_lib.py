"""asuka_rig_slicer helpers: flat-backdrop keying, scale/translate alignment, colour masks, compositing.

Character-agnostic. All images are float32 numpy arrays (RGB or straight-alpha RGBA, 0..255).
"""
from __future__ import annotations

import numpy as np
import cv2
from PIL import Image


# ----------------------------------------------------------------------------- io
def load_rgb(path) -> np.ndarray:
    return np.array(Image.open(path).convert("RGB")).astype(np.float32)


def save_rgba(arr: np.ndarray, path) -> None:
    Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), "RGBA").save(path, optimize=True)


def to_gray(rgb: np.ndarray) -> np.ndarray:
    return cv2.cvtColor(np.clip(rgb[..., :3], 0, 255).astype(np.uint8), cv2.COLOR_RGB2GRAY).astype(np.float32)


# ----------------------------------------------------------------------------- colour masks
def hsv(rgb: np.ndarray) -> np.ndarray:
    """H in degrees [0,360), S and V in [0,1]."""
    u8 = np.clip(rgb[..., :3], 0, 255).astype(np.uint8)
    h = cv2.cvtColor(u8, cv2.COLOR_RGB2HSV_FULL).astype(np.float32)
    h[..., 0] *= 360.0 / 256.0
    h[..., 1:] /= 255.0
    return h


def hsv_range(rgb, h=None, s=None, v=None) -> np.ndarray:
    """Boolean mask of pixels inside an HSV box. Hue ranges may wrap (e.g. [340, 15])."""
    x = hsv(rgb)
    m = np.ones(x.shape[:2], bool)
    if h is not None:
        lo, hi = h
        m &= ((x[..., 0] >= lo) & (x[..., 0] <= hi)) if lo <= hi else ((x[..., 0] >= lo) | (x[..., 0] <= hi))
    if s is not None:
        m &= (x[..., 1] >= s[0]) & (x[..., 1] <= s[1])
    if v is not None:
        m &= (x[..., 2] >= v[0]) & (x[..., 2] <= v[1])
    return m


# Presets usable by name in configs; every one can be replaced by an explicit HSV box.
PRESETS = {
    "red":   dict(h=[345, 12], s=[0.55, 1], v=[0.3, 1]),
    "hair":  dict(h=[8, 42], s=[0.5, 1], v=[0.42, 1]),     # saturated orange; override per character
    "skin":  dict(h=[5, 40], s=[0.06, 0.42], v=[0.72, 1]),
    "dark":  dict(v=[0, 0.3]),
    "white": dict(s=[0, 0.12], v=[0.85, 1]),
    "blue":  dict(h=[190, 250], s=[0.3, 1], v=[0.2, 1]),
}


def color_mask(rgb, spec) -> np.ndarray:
    """spec: preset name, dict with h/s/v ranges, dict {"preset": name, ...overrides}, or a list of
    any of those (union)."""
    if isinstance(spec, list):
        out = np.zeros(rgb.shape[:2], bool)
        for sp in spec:
            out |= color_mask(rgb, sp)
        return out
    if isinstance(spec, str):
        return hsv_range(rgb, **PRESETS[spec])
    spec = dict(spec)
    base = dict(PRESETS.get(spec.pop("preset", ""), {}))
    base.update({k: spec[k] for k in ("h", "s", "v") if k in spec})
    return hsv_range(rgb, **base)


# ----------------------------------------------------------------------------- background keying
def _edge_connected(mask: np.ndarray) -> np.ndarray:
    n, lab = cv2.connectedComponents(mask.astype(np.uint8), connectivity=4)
    edge = set(np.unique(np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1]]))) - {0}
    return np.isin(lab, list(edge))


def estimate_bg(rgb: np.ndarray, tol=24.0) -> np.ndarray:
    """Smooth estimate of a flat/gradient backdrop, sampled from edge-connected backdrop pixels."""
    h, w = rgb.shape[:2]
    border = np.concatenate([rgb[:6].reshape(-1, 3), rgb[-6:].reshape(-1, 3),
                             rgb[:, :6].reshape(-1, 3), rgb[:, -6:].reshape(-1, 3)])
    med = np.median(border, 0)
    cand = _edge_connected(np.linalg.norm(rgb - med, axis=-1) < tol).astype(np.float32)
    sig = max(h, w) / 30.0
    num = cv2.GaussianBlur(rgb * cand[..., None], (0, 0), sig)
    den = cv2.GaussianBlur(cand, (0, 0), sig)[..., None]
    bg = np.where(den > 1e-3, num / np.maximum(den, 1e-3), med)
    num2 = cv2.GaussianBlur(rgb * cand[..., None], (0, 0), sig * 4)
    den2 = cv2.GaussianBlur(cand, (0, 0), sig * 4)[..., None]
    bg2 = np.where(den2 > 1e-4, num2 / np.maximum(den2, 1e-4), med)
    wgt = np.clip(den / 0.25, 0, 1)
    return bg * wgt + bg2 * (1 - wgt)


def key_backdrop(rgb: np.ndarray, lo=7.0, hi=46.0, min_area=60, despill=True, holes=0.0,
                 hole_min_area=25) -> np.ndarray:
    """Remove a flat backdrop -> straight RGBA. Pale interior pixels (white collars, highlights)
    survive because only backdrop-like pixels connected to the canvas edge are keyed.
    holes > 0 also keys enclosed backdrop pockets (gaps between curls): interior components whose
    pixels are within `holes` of the backdrop colour and at least hole_min_area big."""
    bg = estimate_bg(rgb)
    d = np.linalg.norm(rgb - bg, axis=-1)
    a = np.clip((d - lo) / (hi - lo), 0, 1)
    region = _edge_connected(d < hi)
    if holes > 0:
        core = components(d < holes, min_area=hole_min_area)
        grow = cv2.dilate(core.astype(np.uint8), disk(3)) > 0
        region |= grow & (d < hi)
    a = np.where(region, a, 1.0)
    aa = np.maximum(a, 1e-3)[..., None]
    col = np.where(a[..., None] > 0.02, (rgb - (1 - a[..., None]) * bg) / aa, rgb)
    out = np.dstack([np.clip(col, 0, 255), a * 255]).astype(np.float32)
    out = drop_specks(out, min_area)
    if despill:
        out = despill_edges(out, bg_rgb=np.median(bg.reshape(-1, 3), 0))
    return out


def drop_specks(rgba: np.ndarray, min_area=60, thresh=0.08) -> np.ndarray:
    m = (rgba[..., 3] / 255.0 > thresh).astype(np.uint8)
    n, lab, st, _ = cv2.connectedComponentsWithStats(m, connectivity=8)
    keep = np.zeros(n, bool)
    keep[1:] = st[1:, 4] >= min_area
    out = rgba.copy()
    out[..., 3] *= keep[lab]
    return out


def despill_edges(rgba: np.ndarray, bg_rgb, band=3) -> np.ndarray:
    """Near the alpha edge, clamp the backdrop's dominant channel so tinted fringes disappear,
    and drop faint haze that is still backdrop-coloured."""
    a = rgba[..., 3]
    inner = cv2.erode((a > 250).astype(np.uint8), np.ones((2 * band + 1, 2 * band + 1), np.uint8))
    edge = (a > 0) & (inner == 0)
    ch = int(np.argmax(bg_rgb))                     # e.g. G for a mint backdrop
    others = [c for c in range(3) if c != ch]
    cap = np.maximum(rgba[..., others[0]], rgba[..., others[1]])
    out = rgba.copy()
    out[..., ch] = np.where(edge & (rgba[..., ch] > cap), cap, rgba[..., ch])
    tint = (rgba[..., ch] > cap + 4)
    out[..., 3] = np.where(edge & (a < 60) & tint, 0, a)
    return out


# ----------------------------------------------------------------------------- edge / halo fix
def bleed_from_solid(rgba: np.ndarray, solid=230, max_steps=24) -> np.ndarray:
    """Return an RGB image where every non-solid pixel carries the colour of the nearest solid
    pixels (iterative 3x3 diffusion outward from alpha >= solid)."""
    known = (rgba[..., 3] >= solid).astype(np.float32)
    if known.sum() == 0:
        known = (rgba[..., 3] > 0).astype(np.float32)
    col = rgba[..., :3] * known[..., None]
    k = np.ones((3, 3), np.float32)
    for _ in range(max_steps):
        unknown = known == 0
        if not unknown.any():
            break
        s = cv2.filter2D(col, -1, k, borderType=cv2.BORDER_CONSTANT)
        n = cv2.filter2D(known, -1, k, borderType=cv2.BORDER_CONSTANT)
        grow = unknown & (n > 0)
        if not grow.any():
            break
        col[grow] = s[grow] / n[grow][:, None]
        known[grow] = 1
    rest = known == 0
    if rest.any():
        on = rgba[..., 3] > 0
        col[rest] = np.median(rgba[..., :3][on], 0) if on.any() else 0
    return col


def fix_edges(rgba: np.ndarray, edge_color=True, trim=0, solid=230, fringe=0, halo=0, aa=0.0) -> np.ndarray:
    """Remove light/tinted halos that appear when straight-alpha textures are filtered on the GPU.
    - every alpha=0 pixel gets the colour of the nearest solid pixel (alpha bleeding), so bilinear
      sampling never mixes in white/black/backdrop colour;
    - edge_color: semi-transparent pixels also take the solid neighbour colour (kills backdrop
      residue in the anti-aliased rim; the alpha itself is kept);
    - fringe: remove faint (<50% alpha) pixels farther than N px from solid ones (keying debris);
    - halo: drop semi-transparent rim pixels brighter than the inner solid colour by more than N levels;
    - aa: Gaussian sigma for softening a hard, staircase outline (keyed sheets with no AA left);
    - trim: shrink alpha by N px (min filter) before the above, for layers with a hard light rim."""
    out = rgba.copy()
    if fringe > 0:
        # drop the ragged see-through fringe that keying leaves outside a light halo around line art:
        # faint pixels (alpha < 50%) farther than `fringe` px from any near-solid pixel
        core = (out[..., 3] >= 0.9 * 255).astype(np.uint8)
        # intentionally soft layers (blush, glow, tiny highlights) are mostly faint: leave them alone
        if core.sum() >= 0.6 * out[..., 3].sum() / 255 and core.sum() >= 50:
            near = cv2.dilate(core, disk(int(fringe))) > 0
            out[..., 3] = np.where((out[..., 3] < 128) & ~near, 0, out[..., 3])
    if trim > 0:
        out[..., 3] = cv2.erode(out[..., 3], np.ones((2 * trim + 1, 2 * trim + 1), np.uint8))
    if aa > 0:
        # anti-alias a hard (0/255 staircase) silhouette: blur alpha only in a thin band at the outline
        a0 = out[..., 3]
        inner = cv2.erode((a0 >= 250).astype(np.uint8), disk(1)) > 0
        soft = cv2.GaussianBlur(a0, (0, 0), aa)
        out[..., 3] = np.where(inner, a0, np.minimum(np.maximum(soft, a0 * 0.6), 255))
    bled = bleed_from_solid(out, solid)
    if halo > 0:
        # a light rim drawn outside the line art (common in generated sheets) survives keying as
        # half-transparent near-white pixels; drop rim pixels much brighter than the solid colour inside
        semi = (out[..., 3] > 0) & (out[..., 3] < solid)
        lum = out[..., :3].mean(-1)
        out[..., 3] = np.where(semi & (lum - bled.mean(-1) > halo), 0, out[..., 3])
    a = out[..., 3]
    replace = (a == 0) | ((a < solid) if edge_color else np.zeros_like(a, bool))
    out[..., :3] = np.where(replace[..., None], bled, out[..., :3])
    return out


# ----------------------------------------------------------------------------- geometry
def warp(img: np.ndarray, sx, sy, tx, ty, size, interp=cv2.INTER_CUBIC) -> np.ndarray:
    """Map source -> canvas with x' = sx*x + tx, y' = sy*y + ty. RGBA is warped premultiplied."""
    kw = dict(flags=interp, borderMode=cv2.BORDER_CONSTANT, borderValue=0)
    pre = 1.0
    if max(sx, sy) < 0.7:
        # strong downscale: area-average first so 1px line art stays a continuous thin line instead of
        # breaking into dots (warpAffine only samples a few source pixels per output pixel)
        pre = min(1.0, max(sx, sy) * 1.5)
    if img.ndim == 3 and img.shape[2] == 4:
        a = img[..., 3:4] / 255.0
        pm = np.dstack([img[..., :3] * a, img[..., 3:4]]).astype(np.float32)
    else:
        pm = img.astype(np.float32)
    if pre < 1.0:
        h, w0 = pm.shape[:2]
        nw, nh = max(1, round(w0 * pre)), max(1, round(h * pre))
        pm = cv2.resize(pm, (nw, nh), interpolation=cv2.INTER_AREA)
        sx, sy = sx * w0 / nw, sy * h / nh
    M = np.float32([[sx, 0, tx], [0, sy, ty]])
    if img.ndim == 3 and img.shape[2] == 4:
        w = cv2.warpAffine(pm, M, size, **kw)
        w[..., 3] = np.clip(w[..., 3], 0, 255)
        aa = np.maximum(w[..., 3:4] / 255.0, 1e-4)
        w[..., :3] = np.clip(w[..., :3] / aa, 0, 255) * (w[..., 3:4] > 0.5)
        return w
    return cv2.warpAffine(pm, M, size, **kw)


def _frange(r):
    lo, hi, st = r
    return np.arange(lo, hi + st * 0.5, st)


def align_mask_search(src_masks, weight_maps, scales_x, scales_y=None, pad=160):
    """Find (sx, sy, tx, ty) maximising sum_i <warp(src_mask_i), weight_map_i>.
    Every translation is scored at once with cross-correlation; scales are brute-forced.
    src masks share the source frame; weight maps share the canvas frame."""
    ys, xs = np.nonzero(np.sum([m > 0.05 for m in src_masks], 0))
    x0, x1, y0, y1 = xs.min(), xs.max() + 1, ys.min(), ys.max() + 1
    crops = [m[y0:y1, x0:x1].astype(np.float32) for m in src_masks]
    wps = [cv2.copyMakeBorder(w.astype(np.float32), pad, pad, pad, pad, cv2.BORDER_CONSTANT, value=0)
           for w in weight_maps]
    best = (-np.inf, 1.0, 1.0, 0.0, 0.0)
    scales_y = scales_x if scales_y is None else scales_y
    pairs = [(s, s) for s in scales_x] if scales_y is scales_x else [(a, b) for a in scales_x for b in scales_y]
    for sx, sy in pairs:
        size = (max(1, int(round((x1 - x0) * sx))), max(1, int(round((y1 - y0) * sy))))
        total = None
        for c, wp in zip(crops, wps):
            t = cv2.resize(c, size, interpolation=cv2.INTER_AREA)
            if t.shape[0] > wp.shape[0] or t.shape[1] > wp.shape[1]:
                total = None
                break
            r = cv2.matchTemplate(wp, t, cv2.TM_CCORR)
            total = r if total is None else total + r
        if total is None:
            continue
        _, mv, _, ml = cv2.minMaxLoc(total)
        if mv > best[0]:
            best = (mv, float(sx), float(sy), ml[0] - pad - sx * x0, ml[1] - pad - sy * y0)
    return best


def align_ncc(src_gray, src_mask, dst_gray, scales, search_box):
    """Masked normalised cross-correlation of a source patch inside dst search_box.
    Returns (score, s, tx, ty) mapping source -> canvas (uniform scale)."""
    ys, xs = np.nonzero(src_mask > 0.5)
    x0, x1, y0, y1 = xs.min(), xs.max() + 1, ys.min(), ys.max() + 1
    bx0, by0, bx1, by1 = [int(v) for v in search_box]
    region = dst_gray[by0:by1, bx0:bx1].astype(np.float32)
    best = (-2.0, 1.0, 0.0, 0.0)
    for s in scales:
        sz = (max(2, int(round((x1 - x0) * s))), max(2, int(round((y1 - y0) * s))))
        if sz[1] >= region.shape[0] or sz[0] >= region.shape[1]:
            continue
        t = cv2.resize(src_gray[y0:y1, x0:x1].astype(np.float32), sz, interpolation=cv2.INTER_AREA)
        m = cv2.resize(src_mask[y0:y1, x0:x1].astype(np.float32), sz, interpolation=cv2.INTER_AREA)
        r = np.nan_to_num(cv2.matchTemplate(region, t, cv2.TM_CCORR_NORMED, mask=m), nan=-2, posinf=-2, neginf=-2)
        _, mv, _, ml = cv2.minMaxLoc(r)
        if mv > best[0]:
            best = (float(mv), float(s), bx0 + ml[0] - s * x0, by0 + ml[1] - s * y0)
    return best


# ----------------------------------------------------------------------------- masks & compositing
def over(dst: np.ndarray, src: np.ndarray) -> np.ndarray:
    """Straight-alpha src over dst."""
    sa = src[..., 3:4] / 255.0
    da = dst[..., 3:4] / 255.0
    oa = sa + da * (1 - sa)
    oc = (src[..., :3] * sa + dst[..., :3] * da * (1 - sa)) / np.maximum(oa, 1e-6)
    return np.dstack([oc, oa * 255])


def disk(r: int) -> np.ndarray:
    r = max(1, int(r))
    return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))


def fill_holes(m: np.ndarray) -> np.ndarray:
    m = (m > 0).astype(np.uint8)
    ff = np.pad(m, 1).copy()
    cv2.floodFill(ff, np.zeros((ff.shape[0] + 2, ff.shape[1] + 2), np.uint8), (0, 0), 2)
    return ff[1:-1, 1:-1] != 2


def poly_mask(points, shape) -> np.ndarray:
    m = np.zeros(shape[:2], np.uint8)
    cv2.fillPoly(m, [np.int32(np.round(np.asarray(points, np.float32)))], 1)
    return m.astype(bool)


def components(mask, min_area=0, largest=None, min_top=None, max_top=None, near=None) -> np.ndarray:
    """Filter connected components of a boolean mask."""
    n, lab, st, cen = cv2.connectedComponentsWithStats(mask.astype(np.uint8), connectivity=8)
    idx = [i for i in range(1, n) if st[i, 4] >= min_area]
    if min_top is not None:
        idx = [i for i in idx if st[i, 1] >= min_top]
    if max_top is not None:
        idx = [i for i in idx if st[i, 1] <= max_top]
    if near is not None:
        cx, cy, rad = near
        idx = [i for i in idx if np.hypot(cen[i, 0] - cx, cen[i, 1] - cy) <= rad]
    if largest is not None:
        idx = sorted(idx, key=lambda i: -st[i, 4])[:largest]
    keep = np.zeros(n, bool)
    keep[idx] = True
    return keep[lab]


def bbox(alpha: np.ndarray, thresh=1.0):
    ys, xs = np.nonzero(alpha > thresh)
    if len(xs) == 0:
        return None
    return int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1
