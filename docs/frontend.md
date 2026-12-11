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
- `/workspace` lists recent scan IDs in the current browser session and
  opens existing scans by UUID. **New scan** in the sidebar opens intake.
- `/workspace/new` shows live API limits, uploads one ZIP, and displays
  transfer progress. The default compressed ZIP limit is 100 MiB. See the
  [API configuration guide](api.md) for extraction limits and overrides.
- `/workspace/scans/{id}` polls the API while a scan is queued or running and
  lists available reports. It provides a CycloneDX download when available.
- `/workspace/scans/{id}/findings` lists and filters source findings.
- `/workspace/scans/{id}/assessment` shows urgency, risk, and recommendations.
- `/workspace/scans/{id}/dependencies` opens the Dependency Explorer,
  with a dependency map, keyboard-accessible list, and source evidence.
- `/workspace/scans/{id}/migration` shows actionable assessments in
  dependency order, including certificates without a module mapping.
  Monitor and insufficient-evidence assessments have separate sections.
  Expand **Structural context** for prerequisites, consumers, and import
  evidence. **Complete structural ordering** includes every analyzed module.

The browser stores up to five recent scan IDs in session storage. It loads
statuses and reports directly from the local API. Partial jobs retain their
available reports. The API can evict jobs or lose them on restart, so save
CBOM files you want to retain.

### Exploring the Dependency Explorer

- **Repository** groups local nodes by top-level path and groups external
  libraries, unresolved imports, and cryptographic assets by type.
  Each directed route counts the actual edges crossing that pair of groups.
  Click a route to inspect the import or other evidence behind it.
- **Module** opens a group and displays up to seven entries per page.
  **Show files** adds source relationships for the visible modules.
  Connected nodes use the adjacent lane. Search can reach any returned node,
  including dependencies outside the current map.
- **Asset** traces incoming and outgoing links by direction. Page through
  neighbors, or use **Isolate neighbourhood** to remove links between
  neighboring nodes. Source evidence, actual migration urgency, and
  structural blast radius remain available in the evidence inspector.
  Runtime impact stays unknown.

The map uses fixed semantic lanes. Arrows retain API direction and dashed
routes contain at least one inferred or unresolved edge. Dense map windows
show 18 priority routes, ranked by selection and source edge count. **List
view** includes every route between nodes in the window. **All source
relationships** lists every API edge. Zoom, pan, open fullscreen, or use
**Fit map** to restore framing. The list is the default on narrow screens.

Use **3D** to explore the individual nodes in the force-directed network.
Repository paths anchor nearby communities. Luminous points represent
individual entities. Fine directional lines show actual relationships in
the current window, with champagne highlighting the selected neighborhood.
Large repositories page at 360 nodes on desktop and 160 on compact
screens, with selected nodes or evidence endpoints retained.
Drag to orbit, scroll or pinch to zoom, and right-drag or two-finger drag
to pan. The spatial view needs WebGL 2. Reduced motion uses immediate framing.
Both views share selection, direction filters, and evidence.

References informed the design. Cosmograph groups and labels data by
meaningful fields. Maltego and yWorks place investigative links in structured
layouts. ELK demonstrates fixed node sizes and explicit directed layout
inputs. Holten reduces clutter by routing relationships through known
hierarchy. The 2D map uses the hierarchy to aggregate exact pairs, with
directional curves for display. [Cosmograph clustering](https://next.cosmograph.app/docs-lib/features/clustering/) ·
[Maltego layouts](https://docs.maltego.com/support/solutions/articles/15000059535-visualizing-results-with-layouts) ·
[yWorks demos](https://www.yworks.com/products/yfiles/demos.html) ·
[ELK](https://github.com/kieler/elkjs) · [Holten 2006](https://doi.org/10.1109/TVCG.2006.147).

Kumu's focus controls informed directional filtering and one-hop isolation.
Linear informed the compact rail and contextual scan tabs. Sigma informed
limiting active render work. GSAP coordinates glyph entry and framing and
honors reduced motion. The implementation uses the existing React Flow and
GSAP packages, without a background simulation or another dependency.
[Kumu focus](https://docs.kumu.io/guides/focus) · [Linear](https://linear.app/) ·
[Sigma](https://sigmajs.org/) · [GSAP Showcase](https://gsap.com/showcase/).

The landing page is a fullscreen experience on `/`. Use the wheel, trackpad,
swipes, or arrow keys to move between scenes. Gestures change scenes while
the document stays fixed. A reversible GSAP timeline coordinates the camera,
particle morphs, and HTML typography without recreating the Three.js scene.
Full scene changes take about 3–4 seconds. Additional gestures in the same
direction can quicken the current move without queuing a scene. A reverse
gesture redirects the active transition from its current position and speed.
The event horizon uses original GPU-driven orbital motion, inward trajectories,
and a radial lensing approximation. The camera dive and radial particle stretch
lead into the dependency network. Cursor distortion remains active throughout.
The opening wordmark is sampled from the rendered heading and assembled from
the same GPU particles used by the later scenes. Its lettering and orbital
fragments follow the cursor field, settle back, and retrace their paths when
the transition reverses. The HTML heading remains available to assistive
technology and supplies the static wordmark when motion or WebGL is unavailable.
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
