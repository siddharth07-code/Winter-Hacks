import { graph, latticeLinks, links, nodeRisk, tau, type Point, type Stage } from "./core-geometry";
import styles from "./landing.module.css";

const project = ([x, y, z]: Point) => {
  const scale = 89 * (1 + z * .035);
  return [Math.round(400 + x * scale), Math.round(282 - y * scale)];
};
const outline = (points: Point[]) => points.map((point, i) => `${i ? "L" : "M"}${project(point).join(" ")}`).join("");
const horizonPaths = ["", "", ""];
for (let i = 0; i < 2800; i++) {
  const stream = i / 2800;
  const phase = i * tau * .381966;
  const sin = Math.sin(phase);
  const radius = 1.12 + (i % 5 === 0 ? 1.36 : 3.53) * stream ** 1.41;
  const x = radius * Math.cos(phase);
  const rear = Math.max(0, sin) ** 2;
  const front = Math.max(0, -sin) ** 2;
  const y = radius * sin * .49 + rear * (1.36 - .52 * stream) - front * (.43 - .15 * stream)
    + .26 * Math.sin(x * .77) * (1 - rear) + (.14 + stream * .35) * Math.sin(i * 2.4);
  const distance = x * x + y * y;
  if (distance < .036) continue;
  const curvature = Math.sqrt((distance + 1.74 * Math.exp(-.4 * distance)) / distance);
  const point = project([curvature * (.98 * x - .2 * y), curvature * (.2 * x + .98 * y), sin * radius * .32]);
  const highlight = distance < .93 && Math.abs(sin) > .42 && i % 3 === 0;
  horizonPaths[highlight ? 2 : i % 2] += `M${point.join(" ")}h.05`;
}

export function CorePoster({ stage }: { stage: Stage }) {
  return (
    <svg className={styles.poster} data-poster={stage} viewBox="0 0 800 565" aria-hidden="true" focusable="false">
      {(stage === "core" || stage === "explore") && (
        <g transform={stage === "explore" ? "translate(52 34) scale(.87 .88)" : undefined}>
          {horizonPaths.map((d, i) => <path key={i} d={d} className={i === 2 ? styles.posterGold : styles.posterCore} opacity={i === 0 ? .37 : .75} />)}
        </g>
      )}
      {(stage === "discover" || stage === "assess") && (
        <>
          {links.map(([a, b, risk]) =>
            <path key={`${a}-${b}`} d={outline([graph[a], graph[b]])} className={stage === "assess" && risk ? styles.posterRiskEdge : styles.posterEdge} />,
          )}
          {graph.map((point, i) => {
            const [cx, cy] = project(point);
            const risk = stage === "assess" ? nodeRisk[i] : 0;
            return <circle key={i} cx={cx} cy={cy} r={risk === 4 ? 8 : 4.5}
              fill={risk === 4 ? "var(--danger)" : risk ? "var(--warning)" : "var(--accent)"} />;
          })}
        </>
      )}
      {stage === "evolve" && latticeLinks.map(([a, b], i) =>
        <path key={i} d={outline([a, b])} className={styles.posterEdge} />)}
    </svg>
  );
}
