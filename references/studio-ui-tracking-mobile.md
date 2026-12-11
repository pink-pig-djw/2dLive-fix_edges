# Live2D Studio UI (MD3 + Apple HIG), Local Tracking & Mobile Adaptation

## 1. Visual Design System & Minimalism Rules
Combine **Material Design 3** semantic surface/tonal elevation tokens with **Apple HIG** translucent frosted glass (`backdrop-filter: blur(24px) saturate(180%)`):
- Support full Light & Dark modes via CSS custom properties (`--md-sys-color-surface*`, `--md-sys-color-primary*`, `--hig-glass-bg`, `--hig-glass-border`, `--hig-shadow-md`).
- **Keep Studio Chrome Ultra-Clean**:
  - Do **not** add an unnecessary icon/logo block to the top-left title (plain typography `语核酱 Studio` only).
  - Do **not** add marketing/tech-stack subtitles, pill badges (`商用级 · 47 拆件`, `VBridger`, `5 层蒙版口腔`), or redundant status clutter.
  - Do **not** add decorative colored dots inside expression preset buttons.

## 2. Local MediaPipe ARKit 52 Face Tracking (`src/engine/faceTracker.ts`)
1. **100% Local Assets**: Copy `@mediapipe/tasks-vision` WASM runtime (`vision_wasm_internal.js`, `vision_wasm_internal.wasm`, `vision_wasm_nosimd_internal.*`) and `face_landmarker.task` into `public/mediapipe/`. Point `FilesetResolver.forVisionTasks('./mediapipe')` and `modelAssetPath: './mediapipe/face_landmarker.task'`.
2. **One-Euro Adaptive Filter**: Filter every ARKit 52 blendshape & Euler head angle (`AngleX`, `AngleY`, `AngleZ`) with a per-channel One-Euro Filter (`minCutoff`, `beta`, `dCutoff`) scaled by the user's smoothing slider — eliminates idle micro-jitter while keeping fast head turns snappy.
3. **Neutral Calibration**: Support one-tap neutral offset calibration (`calibrationOffset`) so users at any seating angle can zero their neutral pose.
4. **Privacy Mode (隐私点云模式)**:
   - Toggle `privacyMode` to set `<video>` opacity to `0` and paint a dark radial-gradient canvas (`#162238 → #0a101c`) with crisp green/cyan facial landmark contours (face oval, brows, eyes, irises, lips).
   - Protects user privacy during screen-sharing, live demos, or public streams while preserving real-time tracking feedback.
5. **Critical Telemetry Sync Bug to Avoid**:
   - In the `requestAnimationFrame` loop, throttle high-frequency parameter state updates (~15 Hz / `uiSyncAccum >= 0.066`), **but** immediately sync `setTelemetry(latestTelemetry)` whenever `latestTelemetry.faceDetected !== lastDetectedState`.
   - Never gate boolean `faceDetected` flips inside a frame-skip branch, or the badge will stay stuck on `"未检测到人脸"` while tracking is visibly running!

## 3. Dual-Chrome Responsive Architecture (`< 1024px` vs `>= 1024px`)

### Desktop Layout (`>= 1024px`)
- Floating top bar: clean title on left, segmented tracking mode switcher (`光标跟随 / 演示 / 面捕 / 手动`) in center, utility actions (`线框 / 背景 / 快照 / 主题`) on right.
- Floating left column: Expression presets (2-col grid) + AIUEO vowel pills + Webcam/Privacy tracking card.
- Floating right inspector: Tabbed `参数 / 图层 / 物理` panel with double-click slider reset.
- Bottom floating capsule: Zoom controls, recenter, live FPS indicator.

### Mobile Layout (`< 1024px` — `src/components/MobileStudioChrome.tsx`)
Design specifically for one-handed thumb reach and full-screen character visibility:
1. **Viewport & Touch Baseline** (`index.html` + `src/index.css`):
   - `<meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no, viewport-fit=cover" />`
   - Use `height: 100dvh`, `overscroll-behavior: none`, `-webkit-tap-highlight-color: transparent`, and `touch-none` on the WebGL canvas.
   - Under `@media (pointer: coarse)`, expand custom range sliders (`height: 30px`, `20px` thumb) for effortless touch dragging.
2. **Compact Safe-Area Top Glass Bar**:
   - Title + live FPS pill on left; 4 compact circular icon buttons (`线框 / 背景 / 快照 / 主题`) on right.
3. **Floating Mode Switcher Pill (When Sheet Closed)**:
   - Compact `跟随 | 演示 | 面捕 | 手动` segmented control + quick reset-view button floating just above the bottom dock; hides gracefully when a sheet opens.
4. **Non-Blocking Bottom Sheet + 5-Tab MD3 Dock**:
   - Dock tabs: `表情 | 面捕 | 参数 | 图层 | 物理` (with green active dot on `面捕` when tracking is running).
   - Sheet: translucent frosted glass, `max-height: 42dvh`, **no dark backdrop dim** (character remains live and touch-interactive above), grab handle supporting **swipe-down to dismiss**, horizontal category filter chips for `参数` and `图层`.
5. **Smart Auto-Framing Lift (`sheetAutoOffsetRef` in `App.tsx`)**:
   - When a mobile sheet opens, smoothly interpolate `panY` upward so the face sits centered above the sheet — keep the lift **conservative** (`targetPanYOffset = 0.10` for `expr`/`params`, `0.08` for others, `targetZoomAdd = 0`) so tall head accessories (ahoge, cat ears) never clip behind the top bar!
6. **Persistent `<video>` PiP Rule**:
   - Keep the `<video>` + landmarks `<canvas>` container **always mounted** in `MobileStudioChrome` so switching sheets never kills the camera stream.
   - Set `const showPiP = telemetry.active;` — when idle, collapse the wrapper to `1×1px opacity: 0 pointer-events: none` so no empty `"未开启"` card overlaps the character's ears. When active, expand to a neat top-right PiP (`116×72px` when tracking sheet is open, `96×60px` otherwise).
7. **Native Multi-Touch Canvas Gestures (`App.tsx`)**:
   - **1-finger drag**: drives `cursorTargetRef` look-at in `cursor` mode; pans canvas in all other modes.
   - **2-finger pinch & drag**: real-time pinch-to-zoom (`clamp(0.45, 2.6)`) + simultaneous pan.
   - **Double-tap** (`< 280ms`, `< 24px` drift): smooth view reset to default framing.
   - Guard desktop `pointermove` listener with `if (e.pointerType === 'touch') return;` so synthetic touch pointer events never conflict with custom touch handlers.
