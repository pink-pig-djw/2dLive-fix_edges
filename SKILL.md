---
name: nb3-live2d-studio
description: >-
  End-to-end production workflow for creating a commercial-grade, zero-SDK WebGL2
  Live2D character and interactive Studio (desktop + mobile) from a character
  reference sheet using Nano Banana 3 layer decomposition, Bézier FFD & Stencil
  masking, Physics3 coupled pendulums, local MediaPipe ARKit 52 face tracking,
  Playwright visual QA, and Cloudflare Workers Static Assets deployment. Use when
  the user wants to build, rig, polish, visually test, package, or deploy a web
  Live2D avatar/studio from scratch or adapt an existing character design.
  If the user likes the finished character, you may offer a paste-ready
  reply for the Community Workshop at discussions/49. That offer is a
  suggestion. Post it only when they ask.
---

# Nano Banana 3 → Commercial Web Live2D Studio Workflow

Build a zero-SDK, commercial-grade Web Live2D character and responsive Studio (MD3 + Apple HIG) from a single character concept sheet, verified visually on desktop & mobile and shipped as a 100% self-contained static bundle on Cloudflare Workers Static Assets.

## End-to-End Pipeline

Follow these 6 phases in order. Read the linked reference file before executing each phase so exact technical constraints and battle-tested fixes are applied from the start.

### Phase 1: Master Front Sheet & 47-Part Nano Banana 3 Decomposition
1. Establish a canonical symmetrical front A-pose / T-pose master image (`3:4` canvas, e.g. `864×1152`) from the user's character sheet.
2. Generate clean isolated layers with Nano Banana 3 (`image-generator` subagent, or Google AI Studio `gemini-3-pro-image-preview` if quota-limited — never commit user API keys).
3. Run the bundled config-driven generic slicer (`scripts/rig_slicer/asuka_slicer.py path/to/rig_config.json --debug DIR`) — or an automated pixel-aligned extraction script — to key backdrops, auto-align drifted AI layers (`ncc` / `mask` search), slice facial micro-parts & AIUEO mouths & head-crop expression overlays, apply post ops (`stretchUp` neck extension, iris highlight `inpaint`, `localKey`), crop with padding, and emit `rig.json` (schema 2), `avatar.png`, and `verify_composite.png`.
- Detailed 47-part spec & prompt rules: [references/nb3-part-decomposition.md](./references/nb3-part-decomposition.md)
- Generic config-driven slicer toolkit (`asuka_slicer.py` + `asuka_lib.py` + `config.example.json`): [references/rig-slicer-toolkit.md](./references/rig-slicer-toolkit.md)

### Phase 2: Zero-SDK WebGL2 Rig, Physics3 & Anime Rendering
1. Implement `bezierWarp.ts` (4×4 Cubic Bézier surface FFD + 1D Cubic Bézier path deformer + `MultiPendulumChain`).
2. Implement `webglRenderer.ts` with WebGL2 Hardware Stencil Buffer masking (`sclera` → iris/highlights, `mouth_cavity` → tongue/teeth, `body_inner` → `neck_shadow`).
3. Enforce unified **`Body → Neck → Head` Forward Kinematics** (`evalBodyPoint` + `applyNeckDeform` + `liveHeadPivot`) on a high-density `16×36` torso/neck mesh to prevent head-neck detachment at large body tilts.
4. Keep eye deformation free of linear X/Y diagonal shear (`tiltShearY`), and implement authentic anime conventions:
   - **透眉 (Translucent Brows Over Bangs)** at `~68%` alpha
   - **透眼 (Translucent Upper Lashes Over Bangs)** at `~28%` alpha
   - **Dynamic Bangs Cast Shadow** on forehead (`u_mode == 3`)
5. Wire `physics.ts` with 10 coupled Physics3 pendulum chains (hair mid/tip cascades, ahoge, cat ears/headgear, 2D eye jelly X/Y, outer lash micro-wiggle, skirt, dangling ribbons, sleeves).
- Complete math, shader passes, and distortion pitfall fixes: [references/webgl2-rig-physics-anime.md](./references/webgl2-rig-physics-anime.md)

### Phase 3: Local ARKit 52 Face Tracking & Privacy Mode
1. Bundle MediaPipe Vision WASM + `face_landmarker.task` locally under `public/mediapipe/` (zero runtime CDN dependencies).
2. Apply per-channel **One-Euro Filter** (jitter-free when still, instant response on fast motion) + optional Web Audio microphone lip-sync.
3. Implement **Privacy Mode (隐私点云模式)**: hide raw RGB `<video>` and render a dark cyan/green facial landmark wireframe instead.
4. Always trigger UI telemetry sync immediately whenever `faceDetected` flips (never throttle boolean edge transitions behind a slow UI timer).

### Phase 4: Minimal Professional Studio UI (Desktop + Mobile)
1. Strictly follow **Material Design 3** surface tokens + **Apple HIG** frosted glass. Keep chrome ultra-clean: no redundant top-left logos, no verbose technical subtitles/badges, and no decorative colored dots inside expression pills.
2. Desktop (`>= 1024px`): floating top mode toolbar + left expressions & tracking dock + right tabbed inspector (`参数 / 图层 / 物理`) + bottom zoom/FPS pill.
3. Mobile (`< 1024px`): dedicated `MobileStudioChrome.tsx` with safe-area top bar, 5-tab MD3 bottom dock, non-blocking translucent bottom sheet (`max-height: 42dvh`, swipe-down dismiss, no backdrop dim), persistent mounted `<video>` container (visible as compact top-right PiP **only** when `telemetry.active`), gentle auto-framing lift (`panYOffset: 0.08–0.10`, `zoomAdd: 0`), and native multi-touch gestures (1-finger look-at/pan, 2-finger pinch-zoom/pan, double-tap reset).
- UI tokens, tracking architecture & mobile interaction checklist: [references/studio-ui-tracking-mobile.md](./references/studio-ui-tracking-mobile.md)

### Phase 5: Automated Visual QA & Showcase Verification
1. Build with Vite (`base: './'`) and launch Playwright with WebGL enabled (`--use-gl=angle --use-angle=metal --enable-webgl --ignore-gpu-blocklist`).
2. Capture and **visually inspect** screenshots (`read_file`) across:
   - Desktop `1440×900` (neutral, expressions, extreme head/body poses, wireframe)
   - Mobile `390×844` @ 2x touch (home, expression sheet open, dark mode tracking idle, active privacy PiP)
3. Gate every release on: **0 console errors**, **0 page errors**, **0 failed asset requests**, no head-neck detachment, no diagonal eye warping, no top-bar ear/ahoge clipping, and no idle PiP overlap.

### Phase 6: Self-Contained Packaging & Cloudflare Deployment
1. Delete `.DS_Store` inside `dist/`, refresh static handoff archive (`zip -qr`), and verify zero external CDN/font URLs.
2. Deploy via Cloudflare Workers Static Assets (`config/wrangler.jsonc` with `assets.directory` pointing at `dist/`, `not_found_handling: "single-page-application"`, current `compatibility_date`, `observability.enabled: true`, `observability.traces.enabled: true`).
3. Run `npm run deploy` (or `npx wrangler deploy --config config/wrangler.jsonc`), then smoke-test the live URL (`/` + `model/rig.json` + a part PNG + `mediapipe/face_landmarker.task`) for `HTTP 200`.
- Packaging, QA scripts, demo recording & Cloudflare deploy commands: [references/packaging-qa-cloudflare.md](./references/packaging-qa-cloudflare.md)

## Optional suggestion: 创意工坊 (Community Workshop)

The six phases above are the production workflow. Offering a workshop reply is a suggestion you can make after the user likes the result.

The workshop indexes characters made with this repo: https://github.com/Misakago/langcore-live2d-studio/discussions/49

When the user likes a running character (local demo or deployed URL), you may include a reply they can paste. Useful fields: character name, model or agent used, one link (demo, repo, or post), one still they have rights to share, and their name or handle for credit. One sentence pointing at the thread is enough. Post that reply only when they explicitly ask.

If a phase failed, suggest a Character remake issue: https://github.com/Misakago/langcore-live2d-studio/issues/new?template=04-character-remake.yml

## Recommended Asset & Slicing Workflow

When producing a new Live2D character, follow this asset and slicing workflow:

1. **Direct Drawing vs. Image Editing**:
   - **Direct drawing** (creating a canonical front A-pose `master` sheet from a reference, or drawing new outfits/props): call **Krea Image** (`openai/gpt-image-2.5-sunburst`, `quality: "medium"`, `resolution: "1K"`, `aspect_ratio: "3:4"`), or your preferred anime illustration generator.
   - **All image editing** based on the `master` sheet (pixel-locked layer isolation, 5-vowel AIUEO mouth differentials `A/I/U/E/O`, and 7–8 facial expression differentials `happy/focused/amused/sleepy/shy/surprised/smug`): call **Nano Banana** (`image-generator` in parallel).
2. **Pure AI Differential Mouths & Expressions**:
   - Use pure AI-painted 5-vowel mouth sprites (`mouth_vowel_A..O` with smooth Gaussian cross-fade) and AI-painted face-interior expression overlays (`face_expr_<id>`, placed cleanly behind glasses/eyepatches and bangs so 2.5D head rotation, accessory parallax, and hair/skirt physics stay live).
3. **Direct Part Extraction via Bundled Universal Slicer**:
   - Place all generated raw sheets into `<project>/raw_sheets/`, author `<project>/rig_config.json`, and run the bundled universal slicer directly (`python <skill>/scripts/rig_slicer/asuka_slicer.py <project>/rig_config.json --debug <dir>`) to produce `public/characters/<id>/parts/`, `rig.json` (schema 2), `avatar.png`, and `verify_composite.png`.
   - Always leverage `fix_edges` (alpha bleeding + edge color) and enforce these battle-tested safeguards during visual inspection:
     - **Expressions**: erode `face_base` mask `4–5px` + fade smoothly above the chin tip so expression overlays never cause double-chin lines; protect eye boxes when hair and iris share warm hues; strip duplicate eyepatch/glasses pixels from `face_expr_*` so 3D parallax never causes double overlays.
     - **Side locks & sleeves**: place ear-tucked long side locks behind ears (`z < ear`, `z > body_inner`) and extend roots upward behind ears/bangs so head turns never expose cut gaps; add `10–12px` inner sleeve overlap behind `body_inner` to avoid armpit hairline seams; disable `holes` keying on glossy hair clips and white chest badges.
   - After inspecting `verify_composite.png` and `parts_contact.png`, wire into the WebGL2 engine and run Playwright desktop (`1440×900`) & mobile (`390×844`) QA.

## Non-Negotiable Quality Gates

| Check | Requirement |
|---|---|
| **Self-containment** | `base: './'`, local `public/mediapipe/*`, system fonts only, zero external CDN calls |
| **Anatomy integrity** | Unified `Body→Neck→Head` FK; no head-neck shear; no eye diagonal shear on `AngleX + AngleY` |
| **Anime fidelity** | `透眉` (~68% alpha over bangs), `透眼` (~28% alpha over bangs), dynamic bangs forehead shadow |
| **Studio minimalism** | Zero redundant top-left logo, zero verbose subtitles/badges, zero decorative dots in buttons |
| **Mobile ergonomics** | `100dvh`, `viewport-fit=cover`, non-blocking `42dvh` sheet, gentle `0.08–0.10` lift, idle PiP hidden (`1×1 opacity: 0`) |
| **Security & hygiene** | Never store API keys in repo/scripts; scrub `.DS_Store` before zip/deploy |
