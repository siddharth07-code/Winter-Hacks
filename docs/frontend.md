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

Open `http://localhost:6001/` to match the configured authentication origin. The frontend uses `http://127.0.0.1:8000` for the API by
default. Configure both processes with the repository root `.env`. If the API
runs on another port, set `NEXT_PUBLIC_QYPHRA_API_URL` there and restart
development or rebuild production. Keep the frontend origin in
`QYPHRA_API_CORS_ORIGINS`.

### Cognito sign-in

The root `.env` supplies `COGNITO_REGION`, `COGNITO_USER_POOL_ID`,
`COGNITO_APP_CLIENT_ID` and `NEXT_PUBLIC_COGNITO_REDIRECT_URI`. The last value
selects the exact trusted origin, including the port, with path `/`.
Hosted UI domains, callback grants and OAuth scopes aren't used for password login.

Verify the public client has no secret and allows `ALLOW_USER_PASSWORD_AUTH`.
The pool must accept email as the sign-in identifier, allow self-service sign-up,
support email verification and recovery, and require no additional attributes.
Enable token revocation for remote sign-out. Additional challenges (including
MFA and temporary passwords) fail closed. Do not disable required security
controls to bypass a challenge. Remembered-device flows aren't implemented.

The Next.js server receives passwords and codes transiently via same-origin
JSON POSTs, calls Cognito's regional API and verifies both signed tokens.
Use HTTPS outside localhost. Disable body, cookie and authorization logging
throughout the request path. Rate-limit authentication and email delivery
before public exposure. The browser retains HttpOnly session cookies (Secure
on HTTPS) and holds a short-lived access token in memory for FastAPI requests.
Session restoration uses GetTokensFromRefreshToken. Sign-out clears local
cookies and private state and attempts remote refresh-token revocation.
Already issued access tokens may remain valid until expiry.

## Routes and data

- `/` introduces Qyphra and links to the workspace.
- `/login` handles sign-in, registration, confirmation and password recovery.
  Legacy `/gateway` links redirect here. Authenticated users continue to their workspace.
- `/workspace` lists recent scan IDs in the current browser session and
  opens existing scans by UUID. **New scan** in the sidebar opens intake.
- `/workspace/new` shows live API limits, uploads one ZIP, and displays
  transfer progress. The default compressed ZIP limit is 100 MiB. See the
  [API configuration guide](api.md) for extraction limits and overrides.
- `/workspace/sample` is the read-only sample audit linked from the landing
  page. It shows bundled public findings in the same Findings layout and
  opens the obsolete TLS guidance first. Opening the sample needs no API
  server, upload, or local corpus.
- `/workspace/scans/{id}` polls the API while a scan is queued or running and
  lists available reports. It provides a CycloneDX download when available.
- `/workspace/scans/{id}/findings` lists and filters source findings.
  Select a finding to look up its recommendation,
  review reason, and citations in the API server's local standards corpus.
  A lookup failure leaves the findings available and can be retried in place.
  Desktop keeps the selected finding's details in a sticky, scrollable pane.
  Mobile opens the same content in a dialog. Source paths with common test
  or fixture conventions are labeled and remain in the results and counts.
  The Source evidence disclosure highlights the redacted structure when present.
- `/workspace/scans/{id}/assessment` shows urgency, risk, and recommendations.
- `/workspace/scans/{id}/dependencies` opens the Dependency Explorer,
  with a dependency map, keyboard-accessible list, and source evidence.
- `/workspace/scans/{id}/migration` shows actionable assessments in
  dependency order, including certificates without a module mapping.
  Monitor and insufficient-evidence assessments have separate sections.
  Expand **Structural context** for prerequisites, consumers, and import
  evidence. **Complete structural ordering** includes every analyzed module.

The browser stores up to five recent scan IDs in session storage. A definitive
`scan_not_found` response removes the ID from history and remembers it for the
session, up to 32 unavailable IDs. A bookmarked unavailable scan still shows
the expired state. The API can evict jobs or lose them on restart, so save
CBOM files you want to retain.

Status polls every 1.2 seconds for queued or running scans. Terminal
statuses can be reused for five minutes on navigation. Completed report
payloads are reused by scan ID and discarded five minutes after their
last observer leaves. Browser reload starts with a fresh report cache.
Cached results can remain visible after an eviction or restart until a
reload, stale status check on navigation, or uncached report request.
Focus and reconnect can recover active status, while report errors offer
an explicit retry. Graph views fetch assessment details for risk
annotations, and raw findings load when a selected source record needs
them. CBOM downloads and standards guidance load on demand. Guidance
is eligible for refresh on a later selection after one minute.

#### Browser request audit

The same desktop Chromium script exercised a completed synthetic scan,
seven report-tab changes, visibility and reconnect events, and 2.7 seconds
of idle workspace history. It counted browser GET attempts to scan status,
findings, assessment, and graph. The test excludes the upload, standalone
health calls, and backend fixture setup.

| Scenario | Before | After | Reduction |
| --- | ---: | ---: | ---: |
| Completed scan status | 20 | 1 | 95.0% |
| Findings | 9 | 1 | 88.9% |
| Assessment | 9 | 1 | 88.9% |
| Graph | 7 | 1 | 85.7% |
| Completed scan total | 45 | 4 | 91.1% |
| Visits to a missing scan ID | 9 | 1 | 88.9% |

The tab sequence used 38 requests before and four after. Focus and reconnect
added four requests before, and opening idle history plus its focus and
reconnect events added three. Both phases added zero requests after the change.
Development remounts previously aborted some requests in flight and started
replacements. Reports now share the same in-flight GET per scan and artifact.

### Regenerating the sample audit

Run from the repository root with the cached standards corpus and a current
index. To build an index for an existing cache, run
`uv run --locked qyphra corpus index`.

```bash
uv run --locked python frontend/scripts/generate-sample-audit.py
```

The script archives the synthetic repository in
`frontend/fixtures/sample-audit`, scans it through the API worker, and runs
the guidance engine on the worker's redacted findings. It writes
`frontend/src/app/workspace/sample/audit-data.ts`. The fixture is outside
the served frontend assets. The generated bundle contains only the public
findings and their guidance. Use `--corpus PATH` for a separate cached
index. The findings timestamp records when the sample was regenerated.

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
