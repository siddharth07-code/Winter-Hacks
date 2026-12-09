export type Point = [number, number, number];
export type Stage = "core" | "discover" | "assess" | "evolve" | "explore";

export const tau = Math.PI * 2;

export const graph: Point[] = [
  [-3.28, .58, -.1], [-2.42, 1.63, -.45], [-2.29, -.66, .52], [-1.82, -1.6, -.2],
  [-.83, 1.1, .05], [-.68, -.36, .82], [-.24, -1.8, -.35],
  [.92, 1.73, -.37], [1.02, .48, .7], [1.17, -1.08, .11],
  [2.38, 1.05, -.08], [2.65, -.25, .03], [3.35, -1.21, -.36],
];

// The third coordinate is an illustrative risk propagation order, starting at node 5.
export const links = [
  [0, 1, 0], [0, 2, 0], [0, 3, 0], [1, 4, 0], [1, 5, 0], [2, 4, 0], [2, 5, 0], [3, 6, 0],
  [4, 7, 0], [4, 8, 0], [5, 8, 1], [5, 9, 1], [6, 9, 0],
  [7, 10, 0], [8, 10, 2], [8, 11, 2], [9, 11, 2], [9, 12, 3], [11, 12, 3],
];

export const nodeRisk = [0, 0, 0, 0, 0, 4, 0, 0, 1, 1, 2, 2, 3];

export function lattice(u: number, v: number, w: number): Point {
  return [u * .82 + v * .38 - w * .27, u * .17 - v * .31 + w * .65, v * .53 + w * .19];
}

export function between(a: Point, b: Point, t: number): Point {
  return [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t];
}

export const latticeLinks: [Point, Point][] = [];
for (let u = -2; u <= 2; u++) {
  for (let v = -2; v <= 2; v++) {
    for (let w = -1; w <= 1; w++) {
      const origin = lattice(u, v, w);
      if (u < 2) latticeLinks.push([origin, lattice(u + 1, v, w)]);
      if (v < 2) latticeLinks.push([origin, lattice(u, v + 1, w)]);
      if (w < 1) latticeLinks.push([origin, lattice(u, v, w + 1)]);
    }
  }
}
