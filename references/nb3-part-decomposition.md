# Nano Banana 3 Character & 47-Part Live2D Decomposition

## 1. Master Reference Sheet Rules
Before splitting any layer, generate or lock a single canonical **front neutral master image** (`864×1152` / `3:4` aspect ratio):
- Symmetrical front-facing A-pose or relaxed standing pose (arms slightly away from torso so sleeves never fuse into the jacket/skirt).
- Neutral calm expression: wide open eyes looking straight ahead, gentle closed smile, even flat-lit anime cel shading with clean dark-indigo/charcoal lineart.
- Solid, high-contrast flat background (pure white `#FFFFFF` or chroma key `#00FF00` depending on character palette — avoid white background if character wears white outerwear; use neutral light grey or chroma green with edge de-fringing).

## 2. Commercial 47-Part Hierarchy (`zIndex 0..46`)

Use this exact layering hierarchy when rigging an anime character (adapt character-specific accessories such as cat ears, straps, ribbons, or pouches as needed):

| zIndex | Part ID | Group | Mesh (`cols×rows`) | Purpose & Rigging Role |
|---:|---|---|---|---|
| 0 | `back_hair` | `hair` | `16×14` | Back hair silhouette; 3-step coupled S-wave pendulum |
| 1 | `ribbon_R` | `accessory` | `6×12` | Rear dangling ribbon; 3-step whip pendulum |
| 2–3 | `arm_R`, `arm_L` | `body` | `10×14` | Independent shoulder-pivoted arms/sleeves tucked behind torso |
| 4 | `body_inner` | `body` | `16×36` | High-density torso, neck & legs (36 rows ensures smooth 3-tier neck bend) |
| 5 | `neck_shadow` | `body` | `6×4` | Dynamic jaw shadow clipped onto `body_inner` via Stencil |
| 6 | `skirt_pleated` | `body` | `16×14` | Independent cloth skirt with heavy pendulum sway & flare |
| 7 | `jacket_torso` | `body` | `14×12` | Outer jacket/vest with chest breathing & depth parallax |
| 8–10 | `strap_R`, `strap_L`, `hip_pouch_ribbon_L` | `accessory` | `4×12`–`10×16` | Dangling straps, bags, tags with secondary inertia |
| 11–12 | `cat_ear_R`, `cat_ear_L` | `accessory` | `6×6` | Headgear/cat ears with metallic spring + optional neon shader glow |
| 13–14 | `ear_R`, `ear_L` | `head` | `4×4` | Independent ears with **negative X parallax** (tuck behind cheeks on yaw) |
| 15 | `face_base` | `head` | `14×14` | Clean earless, featureless face base (4×4 Bézier cheek puff + jaw) |
| 16 | `nose` | `face` | `2×2` | Independent nose tip with **highest positive X parallax (`+1.24`)** |
| 17–18 | `eye_R_sclera`, `eye_L_sclera` | `face` | `8×4` | **Stencil Mask** for iris & highlights |
| 19–20 | `eye_R_iris`, `eye_L_iris` | `face` | `6×6` | Iris bound to gaze X/Y + liquid Eye Jelly physics |
| 21–24 | `eye_*_highlight_sub`, `eye_*_highlight_main` | `face` | `4×4` | Dual glossy highlights with low-damping jelly bounce |
| 25–26 | `eye_R_starry`, `eye_L_starry` | `face` | `4×4` | Toggleable starry-eye overlay for excited/wow expressions |
| 27–28 | `eye_R_lashes_lower`, `eye_L_lashes_lower` | `face` | `6×2` | Lower lashes lifting smoothly (`-4.2px`) on smile/squint |
| 29–30 | `eye_R_lashes_upper`, `eye_L_lashes_upper` | `face` | `8×4` | Upper lashes (1D Bézier path deform + outer wing wiggle + `透眼` pass) |
| 31–32 | `eye_R_crease`, `eye_L_crease` | `face` | `6×2` | Double eyelid crease folding on blink |
| 33–34 | `eye_R_closed`, `eye_L_closed` | `face` | `8×4` | Curved happy/closed eye lineart cross-faded at `eyeOpen < 0.2` |
| 35 | `mouth_cavity` | `face` | `8×6` | **Stencil Mask** for mouth interior |
| 36–37 | `mouth_tongue`, `mouth_teeth` | `face` | `6×4`, `6×2` | Tongue & upper teeth clipped inside `mouth_cavity` |
| 38–40 | `mouth_lip_open`, `mouth_pout`, `mouth_closed` | `face` | `8×6`–`8×4` | Open A/I/E lips, dedicated O/U `mouth_pout`, and closed smile line |
| 41–42 | `brow_R`, `brow_L` | `face` | `8×2` | 3-control-point Bézier brows (Y, Angle, Form + `透眉` over-bangs pass) |
| 43–44 | `hair_side_R`, `hair_side_L` | `hair` | `10×14` | Independent framing side locks (3-step pendulum) |
| 45 | `hair_bangs` | `hair` | `14×12` | Front bangs + crown hair (2-step pendulum + forehead cast shadow) |
| 46 | `ahoge` | `hair` | `6×6` | Independent high-bounce ahoge spring |

## 3. Nano Banana 3 Generation Strategy
1. **Pixel-Locked Inpainting / Isolation**: Always pass the canonical front master image as the visual reference when generating each component group (clean earless face, back hair, bangs, side locks, jacket, pleated skirt, inner body + extended neck, arms/sleeves, dangling accessories, AIUEO mouth kit).
2. **Inpaint Under-Layers Generously**:
   - `body_inner` neck must extend upward well into the jawline (`+24px` past chin line) so tilting the head never exposes a gap.
   - `face_base` must have clean skin behind bangs, eyes, brows, and mouth.
   - `back_hair` must fill behind the neck and shoulders continuously.
3. **Quota Fallback**: Prefer built-in `image-generator` subagent first. If quota-limited and the user provides a temporary Google AI Studio key, call `gemini-3-pro-image-preview` via a scratch script outside the repo, verify outputs, never commit the key, and remind the user to revoke it once finished.

## 4. Automated Rig Extraction (`scripts/process_rig.mjs`)
Write a deterministic Node + `pngjs` pipeline that:
1. Removes background matte via border flood-fill + chroma-spill suppression (protecting white clothing and skin highlights).
2. Aligns generated sub-sheets onto the canonical `864×1152` coordinate space using landmark/centroid alignment against the master image.
3. Extracts facial micro-layers cleanly (separating sclera, iris, dual highlights, upper/lower lashes, crease, closed lids, mouth cavity/teeth/tongue/lips).
4. Crops every part to its tight alpha bounding box with `pad = 8px` (prevents WebGL linear sampling edge bleed).
5. Emits `public/model/parts/<id>.png` and `public/model/rig.json` with exact `bounds`, normalized `pivot`, `meshCols`, `meshRows`, `zIndex`, and relative `./model/parts/<id>.png` paths.
6. Verify extracted parts by compositing them in `zIndex` order to a sanity PNG and inspecting with `read_file` before writing renderer code.
