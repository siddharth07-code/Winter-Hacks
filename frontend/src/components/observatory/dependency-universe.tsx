"use client";

import dynamic from "next/dynamic";
import { useQuery } from "@tanstack/react-query";
import { useDeferredValue, useMemo, useRef, useState, useSyncExternalStore } from "react";
import { ArrowDownRight, ArrowLeft, ArrowRight, ChevronRight, Crosshair, Expand, Focus, List, Minimize, Search } from "lucide-react";
import { api, type Assessment, type Graph } from "@/lib/api";
import { scanReportOptions } from "@/lib/jobs";
import { assetMap, clusterItem, repositoryAtlas, scopedMap, scopedRelationships, type Level, type Route } from "./atlas-model";
import { assessmentContexts, explorationOrder, indexGraph, kindLabels, nodeRisk, projectGraph, structuralImpact, visibleNetwork, type NodeKind } from "./graph-data";
import { Inspector, RelationshipProvenance } from "./inspector";

const GraphPlane = dynamic(() => import("../graph-preview").then((module) => module.GraphPlane), {
  ssr: false, loading: () => <p className="atlas-empty" role="status">Opening dependency map…</p>,
});

const AtlasSpace = dynamic(() => import("./atlas-space").then((module) => module.AtlasSpace), {
  ssr: false, loading: () => <p className="atlas-empty" role="status">Opening 3D map…</p>,
});

const screen = "(max-width: 660px)";
function subscribe(callback: () => void) {
  const query = window.matchMedia(screen);
  query.addEventListener("change", callback);
  return () => query.removeEventListener("change", callback);
}

function PageControls({ page, count, onPage, label }: { page: number; count: number; onPage: (page: number) => void; label: string }) {
  if (count <= 1) return null;
  return <nav className="atlas-pages" aria-label={label}>
    <button type="button" className="icon-button" aria-label="Previous page" disabled={page === 0} onClick={() => onPage(page - 1)}><ArrowLeft size={14} /></button>
    <span className="mono">{page + 1} / {count}</span>
    <button type="button" className="icon-button" aria-label="Next page" disabled={page >= count - 1} onClick={() => onPage(page + 1)}><ArrowRight size={14} /></button>
  </nav>;
}

export function DependencyUniverse({ graph, assessment, hasFindings, id }: {
  graph: Graph; assessment?: Assessment; hasFindings: boolean; id: string;
}) {
  const compact = useSyncExternalStore(subscribe, () => matchMedia(screen).matches, () => false);
  const [level, setLevel] = useState<Level>("repository");
  const [scope, setScope] = useState("");
  const [focus, setFocus] = useState("");
  const [route, setRoute] = useState<Route>();
  const [repoPage, setRepoPage] = useState(0);
  const [modulePage, setModulePage] = useState(0);
  const [assetPage, setAssetPage] = useState(0);
  const [searchPage, setSearchPage] = useState(0);
  const [evidencePage, setEvidencePage] = useState(0);
  const [showFiles, setShowFiles] = useState(false);
  const [isolated, setIsolated] = useState(false);
  const [direction, setDirection] = useState<"all" | "incoming" | "outgoing">("all");
  const [query, setQuery] = useState("");
  const [kind, setKind] = useState<NodeKind | "">("");
  const [view, setView] = useState<"map" | "space" | "list">();
  const [spaceOpened, setSpaceOpened] = useState(false);
  const [spaceUnavailable, setSpaceUnavailable] = useState(false);
  const [networkPage, setNetworkPage] = useState(0);
  const [open, setOpen] = useState(true);
  const [fullscreen, setFullscreen] = useState(false);
  const [reset, setReset] = useState(0);
  const panel = useRef<HTMLDialogElement>(null);
  const fullscreenButton = useRef<HTMLButtonElement>(null);
  const projection = useMemo(() => projectGraph(graph), [graph]);
  const atlas = useMemo(() => repositoryAtlas(projection), [projection]);
  const index = useMemo(() => indexGraph(projection, graph.impacts), [projection, graph.impacts]);
  const allEdges = useMemo(() => new Map(projection.edges.map((edge) => [edge.id, edge])), [projection]);
  const orderedNetwork = useMemo(() => spaceOpened ? explorationOrder(projection, index) : [], [projection, index, spaceOpened]);
  const contexts = useMemo(() => assessmentContexts(projection, assessment), [projection, assessment]);
  const stepsByModule = useMemo(() => new Map(graph.migration_order.flatMap((step) =>
    step.modules.map((module) => [module, step] as const))), [graph]);
  const needle = useDeferredValue(query.trim().toLowerCase());
  const searchable = useMemo(() => projection.nodes.map((node) => ({
    node, text: [node.data.label, node.data.path, node.data.algorithm, node.id].filter(Boolean).join(" ").toLowerCase(),
  })), [projection]);
  const kinds = useMemo(() => [...new Set(projection.nodes.map((node) => node.type))], [projection]);
  const matches = useMemo(() => (needle || kind) ? searchable
    .filter(({ node, text }) => (!kind || node.type === kind) && text.includes(needle)).map(({ node }) => node) : [],
    [needle, kind, searchable]);
  const focused = index.nodes.get(focus);
  const { data: findings } = useQuery({
    ...scanReportOptions(id, "findings", api.findings),
    enabled: hasFindings && open && !!focused?.data.finding_id,
  });
  const findingsById = useMemo(() => new Map(findings?.findings.map((value) => [value.finding_id, value])), [findings]);
  const impact = useMemo(() => focused ? structuralImpact(index, focused) : undefined, [index, focused]);
  const step = impact?.seed_modules.map((module) => stepsByModule.get(module)).find(Boolean);
  const matchingAssessments = contexts.get(focus) ?? [];
  const chosenCluster = atlas.clusters.get(scope);
  const defaultScope = atlas.sources[0] ?? atlas.dependencies[0];
  const moduleGroup = chosenCluster ?? defaultScope;
  const canShowFiles = moduleGroup?.members.some((node) => node.type === "internal_module") ?? false;
  const displayedMembers = useMemo(() => {
    const members = moduleGroup?.members ?? [];
    if (moduleGroup?.kind === "dependency") return members;
    const modules = members.filter((node) => node.type === "internal_module");
    const eligible = modules.length ? modules : members.filter((node) => node.type === "source_file");
    return eligible.length ? eligible : members;
  }, [moduleGroup]);
  const pageLimit = 7;
  const repositoryPages = Math.max(1, Math.ceil(atlas.sources.length / pageLimit));
  const modulePages = Math.max(1, Math.ceil(displayedMembers.length / pageLimit));
  const pageModule = Math.min(modulePage, modulePages - 1);

  const unfilteredFrames = useMemo(() => {
    if (level === "asset" && focused) return assetMap(focused, index.adjacent, index.nodes, direction, isolated, assetPage);
    if (level === "module") {
      const core = displayedMembers.slice(pageModule * pageLimit, (pageModule + 1) * pageLimit);
      return { ...scopedMap(core, focused, index.adjacent, index.nodes, showFiles), pages: modulePages };
    }
    const items = [...atlas.sources.slice(repoPage * pageLimit, (repoPage + 1) * pageLimit), ...atlas.dependencies].map(clusterItem);
    const ids = new Set(items.map((group) => group.id));
    return { items, routes: atlas.routes.filter((edge) => ids.has(edge.source) && ids.has(edge.target)), pages: repositoryPages };
  }, [level, focused, index, direction, isolated, assetPage, displayedMembers, pageModule, showFiles, modulePages, atlas, repoPage, repositoryPages]);
  const eligibleIds = useMemo(() => !kind ? undefined : new Set(projection.nodes
    .filter((node) => node.type === kind || node.id === focus).map((node) => node.id)), [kind, projection, focus]);
  const frames = useMemo(() => {
    if (!eligibleIds) return unfilteredFrames;
    const items = unfilteredFrames.items.filter((item) => eligibleIds.has(item.id)
      || atlas.clusters.get(item.id)?.members.some((node) => eligibleIds.has(node.id)));
    const ids = new Set(items.map((item) => item.id));
    const routes = unfilteredFrames.routes.flatMap((route) => {
      if (!ids.has(route.source) || !ids.has(route.target)) return [];
      const edges = route.edges.filter((edge) => eligibleIds.has(edge.source) && eligibleIds.has(edge.target));
      return edges.length ? [{ ...route, edges }] : [];
    });
    return { ...unfilteredFrames, items, routes };
  }, [atlas, eligibleIds, unfilteredFrames]);
  const marked = useMemo(() => new Map(frames.items.flatMap((entry) => {
    const tone = nodeRisk(contexts.get(entry.id));
    return tone ? [[entry.id, tone] as const] : [];
  })), [frames.items, contexts]);
  const lanes = useMemo(() => level === "asset" ? ["Incoming", "Selected asset", "Outgoing"]
    : level === "module" ? [moduleGroup?.label ?? "Repository", "Connected files & dependencies"]
    : ["Repository folders", "Assets & dependencies"], [level, moduleGroup?.label]);
  const cameraKey = [level, scope, level === "asset" ? focus : "", repoPage, pageModule, assetPage, isolated, direction, showFiles].join("|");
  const graphView = view ?? (compact ? "list" : "map");

  function select(id: string, asAsset = false) {
    if (atlas.clusters.has(id)) {
      setScope(id); setFocus(""); setLevel("module"); setModulePage(0); setShowFiles(false);
    } else if (index.nodes.has(id)) {
      if (asAsset || level !== "module") {
        if (id !== focus || level !== "asset") {
          setAssetPage(0); setDirection("all"); setIsolated(false);
        }
        setLevel("asset");
      }
      setFocus(id);
    }
    setRoute(undefined); setEvidencePage(0); setOpen(true);
  }

  function chooseLevel(next: Level) {
    if (next === level) return;
    if (next === "repository") {
      setLevel(next); setFocus(""); setRoute(undefined); setIsolated(false); setNetworkPage(0);
    } else if (next === "module") {
      const relevantScope = atlas.membership.get(focus);
      if (relevantScope || defaultScope) select(relevantScope || defaultScope!.id);
    } else {
      const asset = focused ?? projection.nodes.find((node) => node.type === "algorithm") ?? projection.nodes[0];
      if (asset) select(asset.id, true);
    }
  }

  function showRoute(id: string) {
    const hit = frames.routes.find((edge) => edge.id === id);
    if (hit) { setRoute(hit); setEvidencePage(0); setOpen(true); }
  }

  function toggleFullscreen() {
    const dialog = panel.current;
    if (!dialog) return;
    const next = !dialog.matches(":modal");
    dialog.close();
    if (next) dialog.showModal();
    else dialog.show();
    setFullscreen(next);
    fullscreenButton.current?.focus({ preventScroll: true });
  }

  const catalogue = needle || (kind && !focused && !route) ? matches : null;
  const showInspector = graphView !== "list" || Boolean(catalogue || route || focused);
  const mapRoutes = useMemo(() => {
    if (frames.routes.length <= 18) return frames.routes;
    const salient = (edge: Route) => Number(edge.id === route?.id || edge.source === focus || edge.target === focus);
    return [...frames.routes].sort((a, b) => salient(b) - salient(a) || b.edges.length - a.edges.length).slice(0, 18);
  }, [frames.routes, route?.id, focus]);
  const chosenEdge = route?.edges.length === 1 ? route.edges[0] : undefined;
  const spatialNodes = useMemo(() => {
    let candidates = orderedNetwork;
    if (level === "asset") {
      const ids = new Set(frames.items.map((node) => node.id));
      candidates = orderedNetwork.filter((node) => ids.has(node.id));
    } else if (isolated && focus) {
      const neighbors = new Set((index.adjacent.get(focus) ?? []).flatMap((edge) => [edge.source, edge.target]));
      neighbors.add(focus);
      candidates = orderedNetwork.filter((node) => neighbors.has(node.id));
    } else if (level === "module" && moduleGroup) {
      const ids = new Set(moduleGroup.members.filter((node) => showFiles || !canShowFiles || node.type !== "source_file")
        .map((node) => node.id));
      for (const edge of scopedRelationships(moduleGroup.members.filter((node) => ids.has(node.id)), index.adjacent, showFiles)) {
        ids.add(edge.source);
        ids.add(edge.target);
      }
      candidates = orderedNetwork.filter((node) => ids.has(node.id) && (showFiles || !canShowFiles || node.type !== "source_file"));
    }
    if (eligibleIds) candidates = candidates.filter((node) => eligibleIds.has(node.id));
    return candidates;
  }, [orderedNetwork, level, frames.items, isolated, focus, index, moduleGroup, showFiles, canShowFiles, eligibleIds]);
  const permitted = useMemo(() => level === "asset"
    ? new Set(frames.routes.flatMap((entry) => entry.edges.map((edge) => edge.id))) : undefined, [level, frames.routes]);
  const spatialWindow = useMemo(() => visibleNetwork(index, spatialNodes, focus, chosenEdge, networkPage,
    compact ? 160 : 360, permitted), [index, spatialNodes, focus, chosenEdge, networkPage, compact, permitted]);
  const edgeIds = useMemo(() => new Set(route?.edges.map((edge) => edge.id)), [route]);
  const highlightedMapRoute = mapRoutes.find((entry) => entry.id === route?.id
    || (chosenEdge && entry.edges.some((edge) => edge.id === chosenEdge.id)))?.id ?? "";
  const mapSelection = level === "repository" ? atlas.membership.get(focus) ?? focus : focus;
  const spaceData = useMemo(() => ({
    nodes: spatialWindow.nodes, edges: spatialWindow.edges, selection: focus,
    selectedEdges: edgeIds,
    risks: new Map(spatialWindow.nodes.flatMap((node) => {
      const tone = nodeRisk(contexts.get(node.id));
      return tone ? [[node.id, tone] as const] : [];
    })),
  }), [spatialWindow, focus, edgeIds, contexts]);
  const spaceKey = [level, scope, spatialWindow.currentPage, level === "asset" ? assetPage : "", isolated, direction, showFiles, kind].join("|");
  const selectSpatial = (node: string) => {
    if (level === "asset") select(node, true);
    else {
      setFocus(node); setRoute(undefined); setEvidencePage(0); setOpen(true);
    }
  };
  const showSpatialEdge = (id: string) => {
    const edge = allEdges.get(id);
    if (!edge) return;
    setRoute({ id, source: edge.source, target: edge.target, edges: [edge] });
    setEvidencePage(0);
    setOpen(true);
  };
  const drawn = graphView === "list" ? frames.routes : mapRoutes;
  const mapped = drawn.reduce((sum, edge) => sum + edge.edges.length, 0);
  const visiblePage = level === "repository" ? repoPage : level === "module" ? pageModule : Math.min(assetPage, frames.pages - 1);
  const setPage = (next: number) => {
    setRoute(undefined);
    if (level === "repository") setRepoPage(next);
    else if (level === "module") setModulePage(next);
    else setAssetPage(next);
  };

  return <section aria-label="Dependency Explorer" className="atlas">
    <dialog ref={panel} open className="atlas-panel" role={fullscreen ? "dialog" : "group"} aria-label="Dependency map"
      onCancel={(event) => { event.preventDefault(); toggleFullscreen(); }}>
      <div className="atlas-toolbar">
        <nav aria-label="Exploration level" className="atlas-levels">
          {(["repository", "module", "asset"] as const).map((entry, i) => <span key={entry}>
            {i > 0 && <ChevronRight size={13} aria-hidden="true" />}
            <button type="button" aria-current={entry === level ? "step" : undefined} onClick={() => chooseLevel(entry)}>{entry}</button>
          </span>)}
        </nav>
        <div className="atlas-search"><Search size={15} aria-hidden="true" />
          <input aria-label="Search graph nodes" type="search" placeholder="Find by name or path" value={query}
            onChange={(event) => { setQuery(event.target.value); setSearchPage(0); setOpen(true); }} />
        </div>
        <div className="atlas-controls">
          <div role="group" aria-label="Map dimension" className="atlas-dimensions">
            <button type="button" className="icon-button" aria-label="2D map view" title="2D directional map" aria-pressed={graphView === "map"} onClick={() => setView("map")}>2D</button>
            <button type="button" className="icon-button" aria-label="3D map view" title="3D spatial map" aria-pressed={graphView === "space"}
              disabled={spaceUnavailable} onClick={() => { setSpaceOpened(true); setView("space"); }}>3D</button>
          </div>
          <button type="button" className="icon-button" aria-label="List view" title="List view" aria-pressed={graphView === "list"} onClick={() => setView("list")}><List size={16} /></button>
          <button type="button" ref={fullscreenButton} className="icon-button" aria-label={fullscreen ? "Exit fullscreen" : "Fullscreen graph"}
            title={fullscreen ? "Exit fullscreen" : "Fullscreen graph"} onClick={toggleFullscreen}>{fullscreen ? <Minimize size={16} /> : <Expand size={16} />}</button>
        </div>
      </div>
      <div className="atlas-context">
        <h2>{level === "asset" ? focused?.data.label : level === "module" ? moduleGroup?.label : "Repository dependencies"}</h2>
        <div className="atlas-context-actions">
          {level === "module" && canShowFiles && <button className="atlas-filter" type="button" aria-pressed={showFiles}
            onClick={() => { setShowFiles(!showFiles); setModulePage(0); }}>{showFiles ? "Hide files" : "Show files"}</button>}
          {level === "module" && focused && <button className="atlas-filter" type="button" onClick={() => select(focused.id, true)}>Trace asset <ArrowDownRight size={14} /></button>}
          {level === "asset" && <>
            <select aria-label="Relationship direction" value={direction} onChange={(event) => {
              setDirection(event.target.value as typeof direction); setAssetPage(0); setRoute(undefined);
            }}><option value="all">All directions</option><option value="incoming">Incoming</option><option value="outgoing">Outgoing</option></select>
            <button className="atlas-filter" type="button" aria-pressed={isolated} onClick={() => setIsolated(!isolated)}>
              <Focus size={15} /> {isolated ? "Restore context" : "Isolate neighbourhood"}
            </button>
          </>}
          <select aria-label="Filter by node type" value={kind} onChange={(event) => {
            setKind(event.target.value as NodeKind | ""); setSearchPage(0); setRoute(undefined); setNetworkPage(0); setOpen(true);
          }}><option value="">All types</option>{kinds.map((key) => <option value={key} key={key}>{kindLabels[key]}</option>)}</select>
        </div>
      </div>
      {spaceUnavailable && <p className="atlas-space-notice" role="status">3D requires WebGL 2. The 2D map and evidence remain available.</p>}
      <div className="atlas-body" data-view={graphView} data-inspector={open} data-has-inspector={showInspector}>
        <div className="atlas-stage" role="region" aria-label="Dependency graph">
          {spaceOpened && !spaceUnavailable && <AtlasSpace data={spaceData} cameraKey={spaceKey} reset={reset}
            active={graphView === "space"} onSelect={selectSpatial} onRoute={showSpatialEdge}
            onUnavailable={() => { setSpaceUnavailable(true); setView("map"); }} />}
          {graphView === "space" ? <>
            <div className="atlas-space-tools">
              {focused && level !== "asset" && <button className="atlas-filter" type="button" aria-pressed={isolated} onClick={() => { setIsolated(!isolated); setNetworkPage(0); }}>
                <Focus size={15} /> {isolated ? "Restore context" : "Isolate neighbourhood"}
              </button>}
              <button className="icon-button" type="button" aria-label="Fit 3D map" title="Fit 3D map" onClick={() => setReset(reset + 1)}><Crosshair size={16} /></button>
            </div>
            <p className="atlas-space-instructions">Drag to orbit · Scroll or pinch to zoom · Right-drag or two-finger drag to pan</p>
          </> : graphView === "map" ? <>
            {frames.items.length ? <GraphPlane items={frames.items} routes={mapRoutes} lanes={lanes}
              selection={mapSelection} selectedRoute={highlightedMapRoute} risks={marked} onSelect={select} onRoute={showRoute} reset={reset} cameraKey={cameraKey} />
              : <p className="atlas-empty">No nodes in this view.</p>}
            <button className="atlas-fit icon-button" type="button" aria-label="Fit map" title="Fit map" onClick={() => setReset(reset + 1)}><Crosshair size={16} /></button>
          </> : <div className="atlas-list">
            {lanes.map((name, lane) => {
              const members = frames.items.filter((entry) => entry.lane === lane);
              return members.length ? <section key={name} aria-label={name}><h3>{name}</h3>
                <ul>{members.map((entry) => <li key={entry.id}><button type="button" className="atlas-row"
                  aria-pressed={entry.id === mapSelection} onClick={() => select(entry.id)}>
                  <span><strong>{entry.label}</strong><small>{entry.detail}</small></span><ChevronRight size={15} />
                </button></li>)}</ul></section> : null;
            })}
            {frames.routes.length > 0 && <section aria-label="Map relationships"><h3>Mapped relationships</h3><ul>
              {frames.routes.map((edge) => <li key={edge.id}><button type="button" className="atlas-row" onClick={() => showRoute(edge.id)}>
                <span>{frames.items.find((node) => node.id === edge.source)?.label} → {frames.items.find((node) => node.id === edge.target)?.label}</span>
                <small>{edge.edges.length}</small></button></li>)}
            </ul></section>}
          </div>}
        </div>
        {showInspector && (catalogue || route || !focused ?
          <aside className="universe-inspector atlas-inspector" aria-label={catalogue ? "Search results" : route ? "Relationship evidence" : "Map index"}>
            <button type="button" className="inspector-toggle" aria-expanded={open} onClick={() => setOpen(!open)}>
              {catalogue ? "Search results" : route ? "Relationship evidence" : "Map index"} <span>{open ? "−" : "+"}</span>
            </button>
            {open && <div className="inspector-body">
              {catalogue ? <>
                <p>{catalogue.length.toLocaleString()} matching nodes</p>
                <ul aria-label="Matching nodes">{catalogue.slice(searchPage * 8, (searchPage + 1) * 8).map((node) => <li key={node.id}>
                  <button type="button" className="atlas-row" onClick={() => {
                    if (graphView === "space") selectSpatial(node.id);
                    else select(node.id, true);
                    setQuery("");
                  }}>
                    <span><strong>{node.data.label}</strong><small>{kindLabels[node.type]}</small></span><ChevronRight size={15} />
                  </button>
                </li>)}</ul>
                <PageControls page={searchPage} count={Math.ceil(catalogue.length / 8)} onPage={setSearchPage} label="Search result pages" />
              </> : route ? <>
                <h3>{route.edges.length} source {route.edges.length === 1 ? "relationship" : "relationships"}</h3>
                <ul className="inspector-relationships">{route.edges.slice(evidencePage * 7, (evidencePage + 1) * 7).map((edge) =>
                  <li key={edge.id}>
                    <details><summary>{index.nodes.get(edge.source)?.data.label} → {index.nodes.get(edge.target)?.data.label}</summary>
                      <RelationshipProvenance edge={edge} />
                      <button className="instrument-link" type="button" onClick={() => select(edge.source, true)}>Trace source asset</button>
                    </details>
                  </li>)}</ul>
                <PageControls page={evidencePage} count={Math.ceil(route.edges.length / 7)} onPage={setEvidencePage} label="Relationship evidence pages" />
              </> : <ul aria-label="Map nodes">{frames.items.map((entry) => <li key={entry.id}>
                <button type="button" className="atlas-row" onClick={() => select(entry.id)}>
                  <span><strong>{entry.label}</strong><small>{entry.detail}</small></span><ChevronRight size={15} />
                </button>
              </li>)}</ul>}
            </div>}
          </aside> :
          <Inspector key={focused.id} node={focused} edges={index.adjacent.get(focused.id) ?? []} impact={impact}
            migration={step} findings={findingsById} assessments={matchingAssessments} nodes={index.nodes}
            base={`/workspace/scans/${id}`} open={open} toggle={() => setOpen(!open)} page={evidencePage}
            onPage={setEvidencePage} onSelect={(node) => select(node, true)} reveal={() => select(focused.id, true)} />)}
      </div>
      <div className="atlas-footer">
        <p role="status" hidden={graphView === "space"}>{frames.items.length} {level === "repository" ? frames.items.length === 1 ? "group" : "groups" : frames.items.length === 1 ? "node" : "nodes"} · {mapped.toLocaleString()} mapped {mapped === 1 ? "relationship" : "relationships"}</p>
        {graphView === "space" && <p role="status">{spatialWindow.nodes.length.toLocaleString()} individual nodes · {spatialNodes.length.toLocaleString()} matching · {spatialWindow.edges.length.toLocaleString()} relationships shown</p>}
        {mapRoutes.length < frames.routes.length && graphView === "map" && <button className="instrument-link" type="button" onClick={() => setView("list")}>View all {frames.routes.length} routes in this window</button>}
        {graphView === "space" && level !== "asset"
          ? <PageControls page={spatialWindow.currentPage} count={spatialWindow.pages} onPage={setNetworkPage} label="Network pages" />
          : <PageControls page={visiblePage} count={frames.pages} onPage={setPage} label="Map pages" />}
        <span>Static dependencies · Runtime impact unknown</span>
      </div>
    </dialog>
  </section>;
}
