import { useEffect, useRef, useState } from "react";
import { useI18n } from "../../../shared/i18n";
import { usePrefersStill } from "../../../shared/ui/motion";
import { fromSvg, SVG_BOUNDS, toSvg } from "../geo/omanSvg";
import { apply, invert, tiltMatrix, type Matrix } from "../projection";

/** A dropped pin or the visitor's own position ("locate me"). */
export interface MapPin {
  lat: number;
  lon: number;
  source: "pin" | "me";
}

/*
 * The map's camera: what part of the tilted map is shown (pan / zoom), and every way a visitor moves it — drag,
 * Ctrl/⌘ + wheel or pinch, double-click, the keyboard (+ − arrows 0) and "locate me". TwinMap draws; this moves.
 * "Locate me" asks the browser for the position, which stays in this page — never sent anywhere.
 */

/** The tilt: rotate, then squash (2.5D "tilted table"). */
export const M: Matrix = tiltMatrix(true, -10, 0.72);
const INV = invert(M);
export const B = SVG_BOUNDS;
/** The view that shows the whole tilted country (plus a margin). */
const BASE = (() => {
  const pts = [[B.minX, B.minY], [B.maxX, B.minY], [B.minX, B.maxY], [B.maxX, B.maxY]].map(([x, y]) => apply(M, x, y));
  const pad = 14;
  const minX = Math.min(...pts.map((p) => p[0])) - pad;
  const minY = Math.min(...pts.map((p) => p[1])) - pad - 30;
  return { minX, minY, w: Math.max(...pts.map((p) => p[0])) - minX + pad, h: Math.max(...pts.map((p) => p[1])) - minY + pad };
})();
export const MAX_Z = 26;
/** Level of detail: 0 country (zoom < 2.5) · 1 region (< 7) · 2 city. */
export const lodFor = (z: number) => (z >= 7 ? 2 : z >= 2.5 ? 1 : 0);

export interface View { cx: number; cy: number; z: number }
export const HOME: View = { cx: BASE.minX + BASE.w / 2, cy: BASE.minY + BASE.h / 2, z: 1 };

function clampView(v: View): View {
  const z = Math.min(MAX_Z, Math.max(1, v.z));
  const w = BASE.w / z;
  const h = BASE.h / z;
  return {
    z,
    cx: Math.min(BASE.minX + BASE.w - w / 2, Math.max(BASE.minX + w / 2, v.cx)),
    cy: Math.min(BASE.minY + BASE.h - h / 2, Math.max(BASE.minY + h / 2, v.cy)),
  };
}

/** Fit a plane-space box (x0, y0, x1, y1) to the view, with a 25 % margin. */
export function fitBox([x0, y0, x1, y1]: [number, number, number, number]): View {
  const pts = [[x0, y0], [x1, y0], [x0, y1], [x1, y1]].map(([x, y]) => apply(M, x, y));
  const xs = pts.map((p) => p[0]);
  const ys = pts.map((p) => p[1]);
  const z = Math.min(BASE.w / ((Math.max(...xs) - Math.min(...xs)) * 1.25), BASE.h / ((Math.max(...ys) - Math.min(...ys)) * 1.25));
  return { cx: (Math.min(...xs) + Math.max(...xs)) / 2, cy: (Math.min(...ys) + Math.max(...ys)) / 2, z };
}

export function useMapView({ onPin }: { onPin: (pin: MapPin | null) => void }) {
  const { t } = useI18n();
  const still = usePrefersStill();
  const svg = useRef<SVGSVGElement>(null);
  const [view, setViewRaw] = useState<View>(HOME);
  const [note, setNote] = useState<string | null>(null);
  const [locating, setLocating] = useState(false);
  const anim = useRef<number | null>(null);
  const [widthPx, setWidthPx] = useState(800);
  const drag = useRef<{ x: number; y: number; cx: number; cy: number; moved: boolean } | null>(null);
  const c = t.twin.ctl;

  const setView = (v: View) => setViewRaw(clampView(v));
  /** Fly to a view (eased; instant under reduced motion). */
  function fly(to: View) {
    if (anim.current) cancelAnimationFrame(anim.current);
    const target = clampView(to);
    if (still) return setViewRaw(target);
    const from = view;
    const t0 = performance.now();
    const step = (now: number) => {
      const k = Math.min(1, (now - t0) / 450);
      const e = 1 - (1 - k) ** 3;
      setViewRaw(clampView({ cx: from.cx + (target.cx - from.cx) * e, cy: from.cy + (target.cy - from.cy) * e, z: from.z * (target.z / from.z) ** e }));
      if (k < 1) anim.current = requestAnimationFrame(step);
    };
    anim.current = requestAnimationFrame(step);
  }
  const flyToPlane = (px: number, py: number, z: number) => {
    const [x, y] = apply(M, px, py);
    fly({ cx: x, cy: y, z });
  };

  // Track the map's on-screen width so marks and tags are sized in real pixels at every zoom (external: layout).
  useEffect(() => {
    const el = svg.current;
    if (!el) return;
    const ro = new ResizeObserver(([entry]) => setWidthPx(Math.max(200, entry.contentRect.width)));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  useEffect(() => () => { if (anim.current) cancelAnimationFrame(anim.current); }, []);
  // a hint or error note fades after 4 s (a timer is an external system)
  useEffect(() => {
    if (!note) return;
    const timer = setTimeout(() => setNote(null), 4000);
    return () => clearTimeout(timer);
  }, [note]);

  const vb = { w: BASE.w / view.z, h: BASE.h / view.z, minX: view.cx - BASE.w / view.z / 2, minY: view.cy - BASE.h / view.z / 2 };
  /** one screen pixel in view units: marks and tags keep their size at every zoom */
  const u = vb.w / widthPx;

  const toView = (clientX: number, clientY: number) => {
    const r = svg.current!.getBoundingClientRect();
    return [vb.minX + ((clientX - r.left) / r.width) * vb.w, vb.minY + ((clientY - r.top) / r.height) * vb.h] as const;
  };
  function zoomAt(factor: number, sx?: number, sy?: number) {
    const fx = sx ?? view.cx;
    const fy = sy ?? view.cy;
    // keep the point under the cursor fixed
    setView({ z: view.z * factor, cx: fx - (fx - view.cx) / factor, cy: fy - (fy - view.cy) / factor });
  }

  /** Pointer, wheel and keyboard handlers for the <svg>. */
  const handlers = {
    onWheel(e: React.WheelEvent) {
      if (!e.ctrlKey && !e.metaKey) {
        setNote(c.wheelHint);
        return; // plain scrolling keeps scrolling the page
      }
      e.preventDefault();
      const [x, y] = toView(e.clientX, e.clientY);
      zoomAt(Math.exp(-e.deltaY * 0.0025), x, y);
    },
    onPointerDown(e: React.PointerEvent) {
      if ((e.target as Element).closest("[data-mark]")) return;
      drag.current = { x: e.clientX, y: e.clientY, cx: view.cx, cy: view.cy, moved: false };
      (e.currentTarget as Element).setPointerCapture(e.pointerId);
    },
    onPointerMove(e: React.PointerEvent) {
      const d = drag.current;
      if (!d) return;
      const r = svg.current!.getBoundingClientRect();
      const dx = ((e.clientX - d.x) / r.width) * vb.w;
      const dy = ((e.clientY - d.y) / r.height) * vb.h;
      if (Math.abs(e.clientX - d.x) + Math.abs(e.clientY - d.y) > 4) d.moved = true;
      if (d.moved) setView({ z: view.z, cx: d.cx - dx, cy: d.cy - dy });
    },
    onPointerUp(e: React.PointerEvent) {
      const d = drag.current;
      drag.current = null;
      if (!d || d.moved) return;
      // a click on the map (not a mark): drop / move the pin there
      const [x, y] = toView(e.clientX, e.clientY);
      const [px, py] = apply(INV, x, y);
      if (px < B.minX || py < B.minY || px > B.maxX || py > B.maxY) return;
      const [lat, lon] = fromSvg(px, py);
      onPin({ lat, lon, source: "pin" });
    },
    onPointerCancel() {
      drag.current = null;
    },
    onDoubleClick(e: React.MouseEvent) {
      const [x, y] = toView(e.clientX, e.clientY);
      zoomAt(2, x, y);
    },
    onKeyDown(e: React.KeyboardEvent) {
      const step = vb.w * 0.12;
      const moves: Record<string, () => void> = {
        "+": () => zoomAt(1.6), "=": () => zoomAt(1.6), "-": () => zoomAt(1 / 1.6), "0": () => fly(HOME),
        ArrowLeft: () => setView({ ...view, cx: view.cx - step }), ArrowRight: () => setView({ ...view, cx: view.cx + step }),
        ArrowUp: () => setView({ ...view, cy: view.cy - step }), ArrowDown: () => setView({ ...view, cy: view.cy + step }),
      };
      if (e.target === e.currentTarget && moves[e.key]) {
        e.preventDefault();
        moves[e.key]();
      }
    },
  };

  function locate() {
    if (!("geolocation" in navigator)) return setNote(c.locateUnavailable);
    setLocating(true);
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        setLocating(false);
        const { latitude: lat, longitude: lon } = pos.coords;
        const [px, py] = toSvg(lat, lon);
        if (px < B.minX || px > B.maxX || py < B.minY || py > B.maxY) return setNote(c.outside);
        onPin({ lat, lon, source: "me" });
        flyToPlane(px, py, 14);
      },
      (err) => {
        setLocating(false);
        setNote(err.code === err.PERMISSION_DENIED ? c.denied : c.locateUnavailable);
      },
      { enableHighAccuracy: false, timeout: 10_000, maximumAge: 300_000 },
    );
  }

  return { svg, view, vb, u, lod: lodFor(view.z), note, locating, handlers, fly, flyToPlane, zoomAt, locate };
}
