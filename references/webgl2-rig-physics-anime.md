# Zero-SDK WebGL2 2.5D Rigging, Physics3 & Anime Conventions

## 1. Core Math (`src/engine/bezierWarp.ts`)
Avoid closed-source Live2D Cubism SDK lock-in by implementing pure TypeScript + WebGL2 ArtMesh deformation:
- **4×4 Cubic Bézier Surface FFD**: Evaluates Bernstein polynomials `B_i(u) * B_j(v)` over a 16-control-point lattice for organic cheek puff (`ParamCheek`), jaw expansion, and back-hair S-waves.
- **1D Cubic Bézier Path Deformer**: Shapes `lashes_upper`, `brow_L/R`, and `mouth_lip_open` smoothly along 4 control points (`Y`, `Angle`, `Form`).
- **MultiPendulumChain**: Coupled damped spring-pendulum ODE chain where each child link inherits parent angular velocity/acceleration with configurable `{ length, reaction, damping, stiffness, scale }`.

## 2. Hardware Stencil Masking (`src/engine/webglRenderer.ts`)
Initialize WebGL2 with `{ alpha: true, antialias: true, stencil: true, premultipliedAlpha: true }`:
1. **Eye Masking**: Write `eye_L_sclera` / `eye_R_sclera` alpha (`> 0.08`) into Stencil Buffer (`ref = 1` / `ref = 2`), then render `iris`, `highlight_sub`, `highlight_main`, and `starry` with `STENCIL_TEST` (`gl.EQUAL`).
2. **Mouth Masking**: Write `mouth_cavity` into Stencil Buffer (`ref = 3`), then render `mouth_tongue` and `mouth_teeth` clipped strictly inside the cavity.
3. **Neck Shadow Masking**: Write `body_inner` into Stencil Buffer (`ref = 4`), then render `neck_shadow` so the jaw shadow never spills outside the neck silhouette.

## 3. Battle-Tested Distortion Pitfalls & Fixes

### Pitfall A: Head-Neck Detachment on Large `BodyAngleZ` / `AngleX`
**Symptom**: Rotating the body or leaning the head causes the chin/head to slide sideways off the neck cylinder.
**Root Cause**: Transforming `body_inner` and `head` with separate pivot equations so the head pivot no longer lands on the deformed neck top.
**Fix (Unified `Body → Neck → Head` Forward Kinematics)**:
1. Give `body_inner` a high vertical mesh density (`16×36`) so the neck band has 8–10 vertical subdivisions.
2. Compute torso deformation via a shared helper `evalBodyPoint(x, y, params)` used by **both** `body_inner` vertices and the neck base origin.
3. Compute a 3-tier smooth neck bend (`applyNeckDeform`) from `neckPivot` up to `headPivot`, blending `0% → 45% → 100%` of head `AngleX / AngleY / AngleZ`.
4. Evaluate `liveHeadPivot = applyNeckDeform(evalBodyPoint(headPivot))` every frame, and anchor **all** head/face/hair parts strictly to `liveHeadPivot`.
5. Offset `neck_shadow` dynamically with `AngleX` and `AngleY` (clipped to `body_inner` Stencil).

### Pitfall B: Uncanny Diagonal Eye Warping on Combined `AngleX + AngleY`
**Symptom**: Looking sideways and up/down simultaneously shears the eyes into slanted parallelograms.
**Root Cause**: Applying a linear vertical shear term (`tiltShearY`) proportional to `AngleX * AngleY` across eye vertices, combined with asymmetric lower-lid smile lift.
**Fix**:
1. **Remove linear `tiltShearY`** from `applyHeadTransform` — keep eye plane rotation strictly tied to `AngleZ` roll plus symmetric 2.5D horizontal foreshortening (`cos(yaw)` scale) and gentle vertical perspective arc.
2. Synchronize lower-lid smile lift (`-4.2px` upward curve on `lashes_lower` and `sclera` bottom edge) so happy expressions look natural at all angles.
3. Clamp demo/showcase head poses to natural human ranges (`|AngleX| <= 20°`, `|AngleY| <= 15°`, `|AngleZ| <= 12°`).

## 4. Authentic Anime Rendering Conventions (二次元视觉协调)
Real anime & commercial VTuber models intentionally break strict 3D occlusion to keep expressions readable through bangs:
1. **透眉 (Translucent Brows Over Bangs)**: After drawing `hair_bangs`, draw a second pass of `brow_L` and `brow_R` on top of bangs at **`alpha = 0.68`** so raised/furrowed brows always read cleanly.
2. **透眼 (Translucent Upper Lashes Over Bangs)**: Draw a subtle second pass of `eye_L_lashes_upper` and `eye_R_lashes_upper` over `hair_bangs` at **`alpha = 0.28`** so eye contours stay crisp behind hair strands.
3. **Dynamic Bangs Cast Shadow (`u_mode == 3`)**: Immediately after `face_base` (and before eyes/brows), render `hair_bangs` in a tinted multiply/shadow shader mode (`u_mode == 3`, soft cool-indigo tint, low opacity, offset downward/sideways by `AngleX / AngleY`) clipped onto `face_base` to cast realistic forehead shadows.

## 5. Physics3 Coupled Pendulum Tuning (`src/engine/physics.ts`)
Run 10 independent `MultiPendulumChain` instances updated with clamped `dt = clamp(dtRaw, 0.001, 0.05)`:
- `hairFrontChain` (1-link bangs), `hairSideChain` (2-link mid+tip cascade), `hairBackChain` (2-link fluffy S-wave)
- `ahogeChain` (low damping `3.6`, high reaction `1.45` for springy bounce)
- `catEarChain` (stiff metallic spring `stiffness: 88`)
- `eyeJellyXChain` / `eyeJellyYChain` (driven by gaze velocity + head acceleration; drives glossy iris highlights)
- `lashWiggleChain` (high-frequency `stiffness: 120` outer lash micro-wiggle on blink)
- `skirtChain` (heavy cloth `length: 1.45, stiffness: 32`) & `ribbonChain` (2-link whip `damping: 3.1`)
- Plus organic auto-blink timer (`2.2–5.0s` randomized interval) and chest breathing (`sin(t)`).
