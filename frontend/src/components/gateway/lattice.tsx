"use client";

import { useEffect, useRef } from "react";
import gsap from "gsap";

type Point = [number, number];
const gold = "#ffb75b", jade = "#64ffc0";

// Cross-sections of the three folded surfaces in the artwork's design space.
// Each station carries the centre height, projected width and horizontal shear.
const surfaces = [
  [[-180,770,85], [180,390,25], [165,338,-12], [300,375,36], [465,300,54],
    [560,251,-24], [660,140,-95], [765,22,-84], [900,65,55], [1010,6,15], [1230,-120,90]],
  [[-220,125,126], [20,260,-75], [240,375,14], [352,392,-19], [460,458,64],
    [553,496,14], [700,580,-24], [815,664,15], [957,677,-53], [1180,543,-75]],
  [[120,1100,106], [421,955,-94], [575,875,-29], [680,838,24], [821,774,136],
    [928,716,146], [1027,619,39], [1140,530,-76], [1260,445,52]],
];

function wave(stations: number[][], u: number, v: number, time: number): Point {
  const s = u * (stations.length - 1);
  const i = Math.min(Math.floor(s), stations.length - 2);
  const t = s - i;
  const sample = (axis: number) => {
    const a = stations[Math.max(i - 1, 0)][axis], b = stations[i][axis];
    const c = stations[i + 1][axis], d = stations[Math.min(i + 2, stations.length - 1)][axis];
    return b + .5 * t * (c-a + t * (2*a-5*b+4*c-d + t * (3*(b-c)+d-a)));
  };
  const phase = u * 17 + time * .28;
  return [sample(0) + v * 30 * Math.sin(phase),
    sample(1) + v * sample(2) + Math.sin(phase + v) * 11 + 15*v*v*Math.cos(phase)];
}

// Reuse the same two soft light kernels across all lattice intersections.
function kernel(color: string) {
  const tile = document.createElement("canvas");
  tile.width = tile.height = 64;
  const ctx = tile.getContext("2d")!;
  const gradient = ctx.createRadialGradient(32,32,0,32,32,32);
  gradient.addColorStop(0,color);
  gradient.addColorStop(.25,color+"66");
  gradient.addColorStop(1,color+"00");
  ctx.fillStyle = gradient;
  ctx.fillRect(0,0,64,64);
  return tile;
}

function paint(c: CanvasRenderingContext2D, time: number, lights: Record<string, HTMLCanvasElement>) {
  c.globalCompositeOperation = "source-over";
  c.fillStyle = "#070a08";
  c.fillRect(0,0,1080,944);
  c.globalCompositeOperation = "lighter";
  function light([x,y]: Point, r: number, color: string, strength: number) {
    c.globalAlpha = strength;
    c.drawImage(lights[color],x-r,y-r,2*r,2*r);
    c.globalAlpha = 1;
  }
  function dot(p: Point, r: number, color = gold) {
    light(p,r*2,color,.95);
    if (r > 1.65) light(p,r*6,color,.26);
  }
  function line(points: Point[], alpha: number, width = 1, color = gold) {
    c.lineWidth = width;
    c.strokeStyle = color;
    c.globalAlpha = alpha;
    c.beginPath();
    for (const [x,y] of points) c.lineTo(x,y);
    c.stroke();
    c.globalAlpha = 1;
  }
  for (const [x,y,r] of [[762,390,205],[744,365,269],[755,374,490]]) {
    c.beginPath();
    c.arc(x,y,r,0,Math.PI*2);
    c.strokeStyle = "#efab522b";
    c.lineWidth = .8;
    c.stroke();
    for (let i=0;i<39;i++) {
      const a = i*2.4 + time*9/r;
      dot([x+r*Math.cos(a),y+r*Math.sin(a)],i%13===0 ? 3.6 : .76);
    }
  }
  // Sparse isometric grid behind the crystal.
  for (let i=-5;i<=5;i++) {
    const x = 735 + i*48;
    line([[x,32],[x,570]],.09,.8);
    for (const sign of [-1,1]) {
      line([[450,374+i*46-sign*138],[1020,374+i*46+sign*138]],.09,.7);
      for (let j=-4;j<=4;j++) dot([x,374+i*23*sign+j*46], .65 + .4*Math.sin(i*6+j+time));
    }
  }
  for (const [x,y,size,phase] of [[381,222,1,0],[956,372,.52,2],[489,540,.8,4]]) {
    c.save();
    c.translate(x,y+Math.sin(time*.5+phase)*6);
    c.transform(size,-.42*size,0,size,0,0);
    c.fillStyle="#15231e73";
    c.fillRect(-47,-41,94,82);
    line([[-47,41],[-47,-41],[47,-41],[47,41],[-47,41]],.76);
    light([-47,-41],8,gold,.5);
    c.fillStyle="#f4bf71";
    c.font="26px monospace";
    c.textAlign="center";
    c.fillText("{ }",0,9);
    c.restore();
  }
  surfaces.forEach((stations,k) => {
    const at = (u:number,v:number) => wave(stations,u,v,time + k*2);
    for (let row=0;row<=10;row++) {
      const v = row/5-1;
      const color = (k===2 && row<4) ? jade : gold;
      const points = Array.from({length:121},(_,j)=>at(j/120,v));
      const focus = 1-Math.abs(v);
      line(points,.08+.68*focus**3,.72+focus*.48,color);
      if (row===5 || (row===2 && k===2)) {
        line(points,.045,11,color);
        line(points,.14,3,color);
      }
      for (let j=1;j<39;j++) {
        const u = j/39;
        const p = at(u,v);
        if (row<10) line([p,at(u,v+.2)],.11+.23*focus,.74,color);
        const intensity = Math.sin(j*79+row*37+k*13)**12;
        dot(p,.66+focus*.59+intensity*(k===2?5:3),color);
      }
      if (row%2===0) {
        const p = at((time*(.016+.001*row)+row*.317+k*.21)%1,v);
        dot(p,4,color);
        light(p,39,color,.22);
      }
    }
  });

  // Orthographic projection keeps corresponding edges of both cubes parallel.
  const angle = Math.PI/4 + .17*Math.sin(time*.27);
  const project = (x:number,y:number,z:number): Point => [
    764 + x*Math.cos(angle)-z*Math.sin(angle),
    392 + (x*Math.sin(angle)+z*Math.cos(angle))*.51-y*.75,
  ];
  for (const r of [88,36]) {
    const inner = r===36;
    light([764,392],inner ? 76 : 162,inner ? gold : jade,inner ? .42 : .05);
    for (const side of [-1,1]) {
      const corners = [[-r,-r],[r,-r],[r,r],[-r,r]].map(([x,z])=>project(x,r*side,z));
      line([...corners,corners[0]],inner ? .97 : .76,1.1);
      c.fillStyle=inner ? "#ffae4026" : "#628a7510";
      c.fill();
      corners.forEach((p,i)=>{
        dot(p,inner?3.3:2.3);
        if (side===1) line([p,project(i===1||i===2?r:-r,-r,i>=2?r:-r)],.86);
      });
      for (const t of [-.5,0,.5]) {
        line([project(r*t,r*side,-r),project(r*t,r*side,r)],.24,.7);
        line([project(-r,r*side,r*t),project(r,r*side,r*t)],.24,.7);
        if (side < 0) continue;
        line([project(r,-r,r*t),project(r,r,r*t)],.22,.7);
        line([project(r*t,-r,r),project(r*t,r,r)],.22,.7);
      }
    }
  }
  light([764,392],44,gold,.72+.13*Math.sin(time*1.5));
  dot([764,392],9);
  c.globalCompositeOperation="source-over";
  const shade=c.createRadialGradient(165,790,90,165,790,402);
  shade.addColorStop(0,"#070907");
  shade.addColorStop(1,"#07090700");
  c.fillStyle=shade;
  c.fillRect(0,0,1080,944);
}

export function Lattice() {
  const ref = useRef<HTMLCanvasElement>(null);
  useEffect(()=>{
    const canvas=ref.current!;
    const ctx=canvas.getContext("2d",{alpha:false});
    if (!ctx) return;
    const motion=matchMedia("(prefers-reduced-motion: reduce)");
    let visible=true;
    const lights = { [gold]:kernel(gold), [jade]:kernel(jade) };
    let elapsed = 0;
    let previous = 0;
    const draw = () => paint(ctx,elapsed / 1000,lights);
    const tick = (_: number, delta: number) => {
      elapsed += Math.min(delta, 50);
      if (elapsed - previous < 32) return;
      previous = elapsed;
      draw();
    };
    function sync() {
      gsap.ticker.remove(tick);
      if (!motion.matches && !document.hidden && visible) gsap.ticker.add(tick);
    }
    const resize=new ResizeObserver(()=>{
      const {clientWidth:w,clientHeight:h}=canvas;
      if (!w || !h) return;
      const dpr=Math.min(devicePixelRatio,1.6,Math.sqrt(2200000/(w*h)));
      canvas.width=Math.floor(w*dpr);
      canvas.height=Math.floor(h*dpr);
      ctx.setTransform(canvas.width/1080,0,0,canvas.height/944,0,0);
      draw();
    });
    const observer=new IntersectionObserver(([entry])=>{visible=entry.isIntersecting;sync()});
    resize.observe(canvas);
    observer.observe(canvas);
    document.addEventListener("visibilitychange",sync);
    motion.addEventListener("change",sync);
    sync();
    return ()=>{
      gsap.ticker.remove(tick);
      observer.disconnect();
      resize.disconnect();
      document.removeEventListener("visibilitychange",sync);
      motion.removeEventListener("change",sync);
    };
  },[]);
  return <canvas ref={ref} aria-hidden="true" />;
}
