# Self-Contained Packaging, Visual QA, Demo Video & Cloudflare Deployment

## 1. Zero-CDN Self-Contained Build Configuration
Ensure the built `dist/` folder works on any static host or subpath with zero external network calls:
1. **`config/vite.config.ts`**: Set `base: './'` so all JS, CSS, PNG, JSON, and WASM paths resolve relatively.
2. **Fonts**: Use system UI / CJK font stack in `src/index.css` (`-apple-system, BlinkMacSystemFont, "PingFang SC", "Noto Sans SC", ...`) — remove any Google Fonts `<link>` tags.
3. **MediaPipe**: Keep `public/mediapipe/` (`face_landmarker.task` + WASM files) bundled inside `public/` so Vite copies them verbatim into `dist/mediapipe/`.
4. **Rig Manifest**: Every `src` in `public/model/rig.json` must be relative (`./model/parts/<id>.png`).

## 2. Playwright Visual QA Protocol
Never ship without inspecting rendered WebGL screenshots on both desktop and mobile viewports.

Launch Playwright Chromium with hardware/ANGLE WebGL flags:
```js
const browser = await chromium.launch({
  headless: true,
  args: ['--use-gl=angle', '--use-angle=metal', '--enable-webgl', '--ignore-gpu-blocklist'],
});
```

### Mandatory Verification Matrix
1. **Desktop `1440×900` (`deviceScaleFactor: 1`)**:
   - Neutral idle pose (verify full framing, crisp chrome, zero logo/clutter)
   - Expression presets (`开心`, `俏皮眨眼`, `星芒惊喜`, `鼓腮害羞`) + AIUEO vowels
   - Combined head/body tilt (`AngleX ±18°, AngleY ±12°, BodyAngleZ ±10°`) — verify zero head-neck detachment and zero diagonal eye shearing
2. **Mobile `390×844` (`deviceScaleFactor: 2, isMobile: true, hasTouch: true`)**:
   - Home view (character full body + floating mode pill + 5-tab dock)
   - `表情` sheet open (verify ahoge & cat ears stay clear of the top bar; face sits centered above the sheet)
   - Dark mode + `面捕` sheet idle (verify zero empty PiP card overlapping the character)
   - Active mock tracking in Privacy Mode (verify compact top-right landmarks PiP + `30 FPS` + `YAW/PITCH/ROLL` telemetry)
3. **Hard Pass Criteria**:
   - `pageerror === 0`, `console.error === 0`, failed network requests (`status >= 400`) === `0`.
   - Inspect every captured screenshot via `read_file` before declaring success.

## 3. Optional Showcase Video Recording (`window.__studioDemo`)
Expose an inert demo bridge in `App.tsx` (`window.__studioDemo.setMockTracking / setRenderView / setCursorTarget`) that stays completely inactive unless called by a recording script:
- Use smooth, natural angle bounds (`|AngleX| <= 20°`, `|AngleY| <= 14°`) to avoid uncanny poses.
- Demonstrate cursor follow, expressions + AIUEO lip-sync, physics hair/skirt sway, wireframe mesh, dark mode, and privacy-mode mock landmarks tracking with clean minimal subtitle callouts.
- Capture via Playwright `recordVideo` (or frame sequence) and transcode to H.264 MP4 (`yuv420p`, `faststart`) using `ffmpeg`.

## 4. Static Archive & Cloudflare Workers Static Assets Deployment

### A. Build & Clean Static Archive
```bash
npm run build
find dist -name '.DS_Store' -delete
rm -f <project-name>-static.zip
(cd dist && zip -qr ../<project-name>-static.zip .)
```

### B. `config/wrangler.jsonc` Template (Workers Static Assets — Not Legacy Pages)
Always use **Cloudflare Workers Static Assets** with current `compatibility_date` and observability enabled:
```jsonc
{
  "$schema": "../node_modules/wrangler/config-schema.json",
  "name": "<worker-name>",
  "compatibility_date": "2026-12-09",
  "assets": {
    "directory": "../dist",
    "not_found_handling": "single-page-application"
  },
  "observability": {
    "enabled": true,
    "traces": {
      "enabled": true
    }
  }
}
```

### C. Dry-Run, Deploy & Live Smoke Test
1. Verify auth (`npx -y wrangler whoami`; if unauthenticated, ask user to run `npx wrangler login`).
2. Dry-run and deploy:
   ```bash
   npx -y wrangler deploy --config config/wrangler.jsonc --dry-run
   npm run deploy
   ```
3. Smoke-test live endpoints (in `zsh`, **never** name a loop variable `path` because it shadows `$PATH`!):
   ```bash
   for p in "" "model/rig.json" "model/parts/face_base.png" "mediapipe/face_landmarker.task"; do
     code=$(curl -s -o /dev/null -w "%{http_code}" "https://<worker-url>/${p}")
     echo "/${p} -> HTTP ${code}"
   done
   ```
4. Confirm every critical asset returns `HTTP 200` and the live HTML references the latest Vite asset hash.
