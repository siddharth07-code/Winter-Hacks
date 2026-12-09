# Qyphra scanning workspace

Start the API in one terminal from the repository root.

```bash
uv sync --locked --extra dev
uv run uvicorn ecdat.api:app --host 127.0.0.1 --port 8000 --workers 1 \
  --no-proxy-headers --limit-concurrency 32
```

Start the frontend in another terminal.

```bash
cd frontend
npm ci
npm run dev
```

Open `http://127.0.0.1:6001`. The frontend uses
`http://127.0.0.1:8000` by default. If the API address differs, copy
`.env.example` to `.env.local` and set `NEXT_PUBLIC_QYPHRA_API_URL` to the API
origin. Restart development or rebuild production after changing it. If the
frontend origin changes, include that exact loopback origin in
`QYPHRA_API_CORS_ORIGINS` when starting the API.

If port 8000 is occupied, start Uvicorn on a free loopback port such as
8001 and set `NEXT_PUBLIC_QYPHRA_API_URL=http://127.0.0.1:8001` in
`frontend/.env.local`. Restart the frontend after editing the file.

## Routes and data

- `/` introduces Qyphra and links to the workspace.
- `/workspace` lists scan IDs opened in this browser session and accepts an
  existing scan ID.
- `/workspace/new` shows live API limits, uploads one ZIP, and displays
  transfer progress. The default compressed ZIP limit is 100 MiB. See the
  [API configuration guide](api.md) for extraction limits and overrides.
- `/workspace/scans/{id}` polls the API while a scan is queued or running and
  lists available reports. It provides a CycloneDX download when available.
- `/workspace/scans/{id}/findings` lists and filters source findings.
- `/workspace/scans/{id}/assessment` shows urgency, risk, and recommendations.
- `/workspace/scans/{id}/dependencies` shows a bounded graph preview and a
  paginated list of all relationships.
- `/workspace/scans/{id}/migration` lists dependency-ordered steps and
  their prerequisites.

The browser stores up to five recent scan IDs in session storage. It loads
statuses and reports directly from the local API. Partial jobs retain their
available reports. The API can evict jobs or lose them on restart, so save
CBOM files you want to retain. The dependency preview uses at most 48 nodes
and 100 edges. Its layout is for navigation and carries no runtime meaning.

The landing page is a fullscreen experience on `/`. Use the wheel, trackpad,
swipes, or arrow keys to move between scenes. Gestures change scenes while
the document stays fixed. A reversible GSAP timeline coordinates the camera,
particle morphs, and HTML typography without recreating the Three.js scene.
The event horizon uses original GPU-driven orbital motion, inward trajectories,
and a radial lensing approximation. The camera dive and radial particle stretch
lead into the dependency network. Cursor distortion remains active throughout.
The renderer reduces activity between moves,
pauses offscreen and in hidden tabs, and caps device pixel ratio at 1.55× on
desktop and 1.25× on mobile. Reduced motion and unavailable WebGL 2 use static
SVG artwork. The artwork is conceptual. Open the workspace or start a scan
to see repository results.

## Verify locally

```bash
# From frontend/
npm run typecheck
npm run lint
npm run build
npx playwright install chromium
npm run test:smoke
```

The browser smoke tests start a Next.js server on loopback port 3300 and
the real FastAPI backend on loopback port 8300. The test API uses a 24 MiB
upload limit to verify that the form follows server overrides. The tests
exercise desktop and mobile ZIP uploads, partial and failed jobs, report
navigation, and CBOM download. To use installed Google Chrome, run
`QYPHRA_BROWSER_CHANNEL=chrome npm run test:smoke`.

The landing smoke tests also capture desktop and mobile screenshots in
`frontend/test-results/`. They exercise pointer interaction, touch, reduced
motion, WebGL fallback, adaptive quality, and the workspace handoff. Frame
samples record scene draws in headless Chrome, rather than GPU timings.
To record the desktop and mobile sequence, run
`npx playwright install ffmpeg` and use `QYPHRA_RECORD=1 npm run test:smoke`.

When the API contract changes, run `npm run api:generate` from
`frontend/`. It generates TypeScript from the FastAPI OpenAPI document
without starting a server. Include the generated `src/lib/api-schema.ts` in
the change. From the repository root, run backend regressions with
`uv run --locked python -m pytest`.
