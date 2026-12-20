import { CanvasTexture, LinearFilter, Vector4 } from "three";

const atlasColumns = 4;
const atlasRows = 4;
const fragments = [
  "0x7F", "3ae", "⊕", "f9", "a83e", "7C", "∑", "0xB",
  "d5a", "λ", "92F", "e31", "8b", "∫", "f0a", "01D",
];

function texture(canvas: HTMLCanvasElement) {
  const map = new CanvasTexture(canvas);
  map.generateMipmaps = false;
  map.minFilter = map.magFilter = LinearFilter;
  return map;
}

export function createFragmentAtlas() {
  const canvas = document.createElement("canvas");
  const cellWidth = 72;
  const cellHeight = 44;
  canvas.width = cellWidth * atlasColumns;
  canvas.height = cellHeight * atlasRows;
  const ink = canvas.getContext("2d");
  if (ink) {
    ink.font = '500 24px "IBM Plex Mono", monospace';
    ink.textAlign = "center";
    ink.textBaseline = "middle";
    ink.fillStyle = "white";
    fragments.forEach((fragment, i) => {
      ink.fillText(fragment, (i % atlasColumns + .5) * cellWidth, (Math.floor(i / atlasColumns) + .53) * cellHeight);
    });
  }
  return texture(canvas);
}

export function sampleWordmark(
  element: HTMLElement, viewport: DOMRect, positions: Float32Array, categories: ArrayLike<number>,
) {
  const text = element.textContent?.trim();
  const box = element.getBoundingClientRect();
  if (!text || box.width < 1 || box.height < 1 || !viewport.width || !viewport.height) return null;

  const style = window.getComputedStyle(element);
  const copy = element.closest("[data-copy]");
  const transform = copy ? window.getComputedStyle(copy).transform : "none";
  const movement = transform === "none" ? 0 : new DOMMatrixReadOnly(transform).m42;
  const padding = Math.max(4, Number.parseFloat(style.fontSize) * .09);
  const logicalWidth = box.width + padding * 2;
  const logicalHeight = box.height + padding * 2;
  // Cap mask resolution so getImageData and texture upload stay fast on large hero displays.
  const resolution = Math.min(1.15, 760 / logicalWidth);
  const canvas = document.createElement("canvas");
  canvas.width = Math.max(1, Math.ceil(logicalWidth * resolution));
  canvas.height = Math.max(1, Math.ceil(logicalHeight * resolution));
  const ink = canvas.getContext("2d", { willReadFrequently: true });
  if (!ink) return null;

  ink.scale(resolution, resolution);
  ink.font = `${style.fontStyle} ${style.fontWeight} ${style.fontSize} ${style.fontFamily}`;
  ink.letterSpacing = style.letterSpacing === "normal" ? "0px" : style.letterSpacing;
  ink.textAlign = "center";
  const measure = ink.measureText(text);
  const baseline = (logicalHeight + measure.fontBoundingBoxAscent - measure.fontBoundingBoxDescent) * .5;
  ink.fillStyle = "white";
  ink.fillText(text, logicalWidth * .5, baseline, box.width + padding);

  const { width, height } = canvas;
  const pixels = ink.getImageData(0, 0, width, height).data;
  const samples: number[] = [];
  for (let y = 1; y < height; y += 3) {
    for (let x = 1 + (y % 2); x < width; x += 3) {
      if (pixels[(y * width + x) * 4 + 3] > 155) samples.push(x / width, 1 - y / height);
    }
  }
  if (!samples.length) return null;
  const sampleCount = samples.length / 2;
  const stride = viewport.width < 760 ? 4 : 5;
  positions.fill(0);
  for (let i = 0; i < positions.length; i += 3 * stride) {
    if (categories[i + 2] !== 0) continue;
    const n = Math.floor(((i / (3 * stride)) * .61803398875 % 1) * sampleCount) * 2;
    positions[i] = samples[n];
    positions[i + 1] = samples[n + 1];
    positions[i + 2] = 1;
  }

  const x = (box.left + box.width / 2 - viewport.left) / viewport.width;
  const y = (box.top + box.height / 2 - viewport.top - movement) / viewport.height;
  return {
    map: texture(canvas),
    rect: new Vector4(x * 2 - 1, 1 - y * 2, logicalWidth * 2 / viewport.width, logicalHeight * 2 / viewport.height),
  };
}
