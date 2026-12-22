import { useEffect, useRef, useState } from "react";

export type SkyName = "dawn" | "day" | "dusk" | "night";

/** India has one time zone, so every kitchen on Twiggy is under the same hour. */
export function hourInIndia(): number {
  return Number(new Intl.DateTimeFormat("en-GB", { hour: "2-digit", hourCycle: "h23", timeZone: "Asia/Kolkata" }).format(new Date()));
}
function skyNow(): SkyName {
  const forced = new URLSearchParams(location.search).get("sky"); // ?sky=dusk, to look at another hour
  if (forced === "dawn" || forced === "day" || forced === "dusk" || forced === "night") return forced;
  const h = hourInIndia();
  return h < 5 || h >= 19 ? "night" : h < 8 ? "dawn" : h < 17 ? "day" : "dusk";
}

export function useSky(): SkyName {
  const [sky, setSky] = useState(skyNow);
  useEffect(() => { document.documentElement.dataset.sky = sky; }, [sky]);
  useEffect(() => { const t = setInterval(() => setSky(skyNow()), 60_000); return () => clearInterval(t); }, []);
  return sky;
}

const CLOUD: Record<SkyName, [number, number, number, number]> = { dawn: [255, 246, 240, 0.85], day: [255, 255, 255, 0.95], dusk: [255, 196, 168, 0.5], night: [150, 150, 215, 0.2] };

/** Soft clouds from fractal noise, painted once at low resolution and stretched, so they cost nothing while drifting. */
export function Sky({ sky }: { sky: SkyName }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const c = canvas.current!, W = (c.width = 360), H = (c.height = 200), g = c.getContext("2d")!, img = g.createImageData(W, H);
    const seed = Array.from({ length: 4096 }, (_, i) => { const x = Math.sin(i * 127.1 + 311.7) * 43758.5453; return x - Math.floor(x); });
    const at = (x: number, y: number) => seed[((x & 63) + (y & 63) * 64) & 4095];
    const noise = (x: number, y: number) => {
      const i = Math.floor(x), j = Math.floor(y), s = (t: number) => t * t * (3 - 2 * t), u = s(x - i), v = s(y - j);
      return (at(i, j) * (1 - u) + at(i + 1, j) * u) * (1 - v) + (at(i, j + 1) * (1 - u) + at(i + 1, j + 1) * u) * v;
    };
    const [r, gr, b, strength] = CLOUD[sky];
    for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) {
      let n = 0, amp = 0.5, fx = x / 58, fy = y / 26;
      for (let o = 0; o < 5; o++) { n += noise(fx + o * 7, fy + o * 13) * amp; fx *= 2.03; fy *= 2.03; amp *= 0.5; }
      const low = Math.min(1, Math.max(0, (y / H - 0.22) / 0.5)); // clear above, cloudy towards the horizon
      const a = Math.min(1, Math.max(0, (n - 0.44) / 0.3)) * low * strength;
      img.data.set([r, gr, b, a * 255], (y * W + x) * 4);
    }
    g.putImageData(img, 0, 0);
  }, [sky]);
  return (
    <div className="sky" aria-hidden="true">
      {sky === "night" && <svg className="stars" preserveAspectRatio="xMidYMin slice" viewBox="0 0 1200 500">
        {Array.from({ length: 110 }, (_, i) => <circle key={i} cx={(i * 383.7) % 1200} cy={((i * i * 17.3) % 430)} r={i % 9 === 0 ? 1.5 : 0.8} opacity={0.25 + ((i * 37) % 60) / 100} />)}
      </svg>}
      <canvas ref={canvas} />
    </div>
  );
}
