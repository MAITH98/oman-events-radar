import { useEffect, useRef } from "react";
import { MUSCAT } from "../../../shared/geo/basemap";
import { AREAS } from "../geo/areas";
import { OMAN_SVG_REGIONS, toSvg } from "../geo/omanSvg";
import { MUSCAT_WILAYATS } from "../geo/regions";
import { useI18n } from "../../../shared/i18n";
import { Button } from "../../../shared/ui/Button";
import { CONFIRMED_STATUSES } from "../../events/statuses";
import type { RadarEvent } from "../../events/types";
import { placeName, type PlaceGroup } from "../places";
import { apply } from "../projection";
import { MapControls } from "./MapControls";
import { fitBox, HOME, M, MAX_Z, useMapView, type MapPin } from "./useMapView";

export type Layer = "venues" | "events";
export type { MapPin };

interface Props {
  layer: Layer;
  groups: PlaceGroup[];
  selectedKey: string | null;
  selectedEventId: string | null;
  pin: MapPin | null;
  /** "Go to" request: a governorate id (OMxx) or a city key; `n` changes on every request so the same place can be chosen twice. */
  area: { key: string; n: number } | null;
  onSelect: (key: string) => void;
  onSelectEvent: (id: string, placeKey: string) => void;
  onPin: (pin: MapPin | null) => void;
}

/*
 * 2.5D map of Oman: governorate lines on a soft land fill, events and venues as orange dots. Country and governorate shapes:
 * simplemaps.com SVG (calibrated to latitude / longitude, see geo/omanSvg.ts); Muscat wilayats, coast and roads at
 * city level: OpenStreetMap, converted into the same SVG coordinates.
 * Level of detail follows the zoom:
 *   L0 country  (zoom < 2.5)  governorates; nearby venues grouped into one dot with a count
 *   L1 region   (zoom < 7)    groups split as they spread apart
 *   L2 city     (zoom ≥ 7)    + Muscat wilayat lines, coast and main roads, every venue named
 * Grouping uses a ~24 px screen grid, so dots separate naturally as you zoom in.
 * Controls: + / − / fit Oman / locate me, and a "go to" governorate / city picker (the `area` prop); drag to pan; Ctrl/⌘ + wheel or pinch to zoom; double-click to
 * zoom in; keyboard (when the map has focus): + − arrows 0. A click on empty map drops a pin (the list then sorts
 * by distance from it). The camera and every way it moves live in useMapView; the round buttons in MapControls.
 */

// ---- static geometry, built once ----
const ringPath = (rings: [number, number][][]) =>
  rings.map((r) => r.map(([lon, lat], i) => `${i ? "L" : "M"}${toSvg(lat, lon).map((v) => v.toFixed(2)).join(" ")}`).join("") + "Z").join("");
const GOV_PATH = OMAN_SVG_REGIONS.map((g) => g.d).join(" ");
const WIL_PATH = MUSCAT_WILAYATS.map((g) => ringPath(g.rings)).join("");
// The Muscat street basemap lives in its own small plane; over 0.2° the projection is linear, so one scale + offset.
const MB = MUSCAT.bounds;
const [mx0, my0] = toSvg(MB.lat1, MB.lon0);
const [mx1, my1] = toSvg(MB.lat0, MB.lon1);
const MUSCAT_ON_SVG = [(mx1 - mx0) / MUSCAT.width, 0, 0, (my1 - my0) / MUSCAT.height, mx0, my0].join(" ");

export function TwinMap({ layer, groups, selectedKey, selectedEventId, pin, area, onSelect, onSelectEvent, onPin }: Props) {
  const { t, lang } = useI18n();
  const { svg, view, vb, u, lod, note, locating, handlers, fly, flyToPlane, zoomAt, locate } = useMapView({ onPin });
  const cell = 24 * u; // grouping grid (plane units ≈ view units): ~24 px on screen at every zoom

  // ---- markers, snapped to the current grid ----
  const snap = (lat: number, lon: number) => {
    const [x, y] = toSvg(lat, lon);
    return [Math.floor(x / cell), Math.floor(y / cell)] as const;
  };
  const center = (gx: number, gy: number) => [gx * cell + cell / 2, gy * cell + cell / 2] as const;
  const SPIRAL = [[0, 0], [1, 0], [0, 1], [-1, 0], [0, -1], [1, 1], [-1, 1], [-1, -1], [1, -1], [2, 0], [0, 2], [-2, 0], [0, -2], [2, 1], [1, 2], [-1, 2], [-2, 1], [-2, -1], [-1, -2], [1, -2], [2, -1], [2, 2], [-2, 2], [-2, -2], [2, -2]];

  // venues: aggregate venues that share a cell at this level of detail
  const venueCells = new Map<string, { gx: number; gy: number; groups: PlaceGroup[]; events: number }>();
  for (const g of groups) {
    const [gx, gy] = snap(g.place.lat, g.place.lon);
    const k = `${gx}:${gy}`;
    const c = venueCells.get(k) ?? { gx, gy, groups: [], events: 0 };
    c.groups.push(g);
    c.events += g.events.length;
    venueCells.set(k, c);
  }
  // events: one dot each, fanned into neighbouring cells around their venue
  const taken = new Set<string>();
  const eventDots: { e: RadarEvent; g: PlaceGroup; gx: number; gy: number }[] = [];
  if (layer === "events") {
    for (const g of groups) {
      const [bx, by] = snap(g.place.lat, g.place.lon);
      let i = 0;
      for (const e of g.events) {
        let gx = bx, gy = by;
        for (; i < SPIRAL.length * 4; i++) {
          const ring = Math.floor(i / SPIRAL.length);
          const [dx, dy] = SPIRAL[i % SPIRAL.length];
          gx = bx + dx * (ring + 1) - (ring ? 0 : dx) ; gy = by + dy * (ring + 1) - (ring ? 0 : dy);
          if (!taken.has(`${gx}:${gy}`)) break;
        }
        taken.add(`${gx}:${gy}`);
        eventDots.push({ e, g, gx, gy });
      }
    }
  }

  // "Go to": fit a governorate's outline to the view, or fly to a city at city level.
  useEffect(() => {
    if (!area) return;
    const gov = OMAN_SVG_REGIONS.find((r) => r.id === area.key);
    if (gov) {
      fly(fitBox(gov.bbox));
      return;
    }
    const city = AREAS.flatMap((g) => g.cities).find((ct) => ct.key === area.key);
    if (city) flyToPlane(...toSvg(city.lat, city.lon), 12);
  }, [area?.n]); // eslint-disable-line react-hooks/exhaustive-deps -- react to each request only

  // Bring the chosen venue / event into view (and separate it from its neighbours) when it is off screen or grouped.
  const selGroup = groups.find((g) => g.place.key === selectedKey) ?? null;
  // the map opens on all of Oman; it only moves when the choice changes (safe under React's double-run of effects)
  const lastChoice = useRef(`${selectedKey}|${selectedEventId}`);
  useEffect(() => {
    const choice = `${selectedKey}|${selectedEventId}`;
    if (choice === lastChoice.current) return;
    lastChoice.current = choice;
    if (!selGroup) return;
    const [px, py] = toSvg(selGroup.place.lat, selGroup.place.lon);
    const [x, y] = apply(M, px, py);
    const visible = x > vb.minX && x < vb.minX + vb.w && y > vb.minY && y < vb.minY + vb.h;
    const grouped = (venueCells.get(snap(selGroup.place.lat, selGroup.place.lon).join(":"))?.groups.length ?? 1) > 1;
    if (!visible || grouped) flyToPlane(px, py, Math.max(view.z, selGroup.place.scope === "muscat" ? 12 : 4));
  }, [selectedKey, selectedEventId]); // eslint-disable-line react-hooks/exhaustive-deps -- react to the choice only

  // ---- labels (screen space): orange count block + light name block; placed so they never overlap ----
  const placed: { x: number; y: number; w: number; h: number }[] = [];
  const tag = (x: number, y: number, label: string, badge: string, strong: boolean) => {
    const h = 26 * u;
    const bw = Math.max(26, badge.length * 9 + 14) * u;
    const lw = (label.length * 7.6 + 18) * u;
    const w = bw + lw;
    // first free spot: right, left, above-right, below-right, above-left, below-left of the mark
    let spot: { x: number; y: number } | null = null;
    for (const [dx, dy] of [[1, 0], [-1, 0], [1, -1.25], [1, 1.25], [-1, -1.25], [-1, 1.25]]) {
      const rx = dx > 0 ? x + 10 * u : x - 10 * u - w;
      const ry = y - h / 2 + dy * h;
      const inView = rx >= vb.minX && rx + w <= vb.minX + vb.w && ry >= vb.minY && ry + h <= vb.minY + vb.h;
      if (inView && !placed.some((p) => rx < p.x + p.w + 4 * u && rx + w + 4 * u > p.x && ry < p.y + p.h + 3 * u && ry + h + 3 * u > p.y)) {
        spot = { x: rx, y: ry };
        break;
      }
    }
    if (!spot) return null; // no room: the mark stays, its name is in the list and on hover
    placed.push({ x: spot.x, y: spot.y, w, h });
    const { x: rx, y: ry } = spot;
    return (
      <g pointerEvents="none" aria-hidden="true">
        <rect x={rx} y={ry} width={bw} height={h} fill="var(--map-event)" />
        <text x={rx + bw / 2} y={ry + h / 2 + 4.6 * u} textAnchor="middle" fontSize={13 * u} fontWeight={700} fill="#1a0a00" fontFamily="var(--font-sans)">{badge}</text>
        <rect x={rx + bw} y={ry} width={lw} height={h} fill="var(--map-tag-bg)" stroke={strong ? "var(--map-event)" : "none"} strokeWidth={1.4 * u} />
        <text x={rx + bw + 9 * u} y={ry + h / 2 + 4.6 * u} fontSize={13 * u} fontWeight={600} fill="var(--map-tag-ink)" fontFamily="var(--font-sans)">{label}</text>
      </g>
    );
  };
  const short = (g: PlaceGroup) => (g.place.key === "ocec" ? "OCEC" : placeName(g.place, lang));
  const pinXY = pin ? apply(M, ...toSvg(pin.lat, pin.lon)) : null;
  const c = t.twin.ctl;

  return (
    <div className="relative">
      <svg
        ref={svg}
        viewBox={`${vb.minX} ${vb.minY} ${vb.w} ${vb.h}`}
        className="block aspect-[4/5] w-full sm:aspect-[16/10] cursor-grab touch-pan-y select-none rounded-xl bg-[var(--map-sea)] outline-none active:cursor-grabbing focus-visible:ring-2 focus-visible:ring-[var(--color-accent)]"
        direction="ltr" // geography is never mirrored; Arabic labels still shape correctly
        tabIndex={0}
        role="application"
        aria-roledescription={c.roleDescription}
        aria-label={t.twin.mapAria(t.twin.oman, layer === "venues" ? t.twin.layerVenues : t.twin.layerEvents, layer === "venues" ? groups.length : eventDots.length)}
        aria-describedby="map-keys"
        {...handlers}
        preserveAspectRatio="xMidYMid meet"
      >
        {/* ---- ground: land, governorate lines, and (city level) wilayats, coast + roads ---- */}
        <g transform={`matrix(${M.join(" ")})`} aria-hidden="true" pointerEvents="none">
          <path d={GOV_PATH} fill="var(--map-land)" stroke="none" />
          <path d={GOV_PATH} fill="none" stroke="var(--map-border)" strokeWidth={lod === 2 ? 1.4 : 1} vectorEffect="non-scaling-stroke" strokeLinejoin="round" />
          {lod === 2 && (
            <>
              <path d={WIL_PATH} fill="none" stroke="var(--map-border)" strokeOpacity="0.6" strokeDasharray="3 3" strokeWidth={1} vectorEffect="non-scaling-stroke" />
              <g transform={`matrix(${MUSCAT_ON_SVG})`}>
                <path d={MUSCAT.roadsMajor} fill="none" stroke="var(--map-border)" strokeOpacity="0.35" strokeWidth={1} vectorEffect="non-scaling-stroke" />
                <path d={MUSCAT.coast} fill="none" stroke="var(--map-border)" strokeWidth={1.6} vectorEffect="non-scaling-stroke" />
              </g>
            </>
          )}

        </g>

        {/* ---- dots (screen space: round and the same size at every zoom) ---- */}
        <g aria-hidden="true" pointerEvents="none">
          {layer === "venues"
            ? [...venueCells.values()].map((vc) => {
                const [x, y] = apply(M, ...center(vc.gx, vc.gy));
                const sel = vc.groups.some((g) => g.place.key === selectedKey);
                const review = vc.groups.every((g) => g.confirmed === 0);
                const r = (vc.groups.length > 1 ? 9 : 7) * u;
                return (
                  <g key={`d${vc.gx}:${vc.gy}`}>
                    {sel && <circle cx={x} cy={y} r={r + 6 * u} fill="var(--map-event)" fillOpacity="0.18" />}
                    <circle cx={x} cy={y} r={r} fill={review ? "var(--map-tag-bg)" : "var(--map-event)"} stroke={sel ? "var(--map-tag-ink)" : review ? "var(--map-event)" : "var(--map-tag-bg)"} strokeWidth={(sel ? 2.5 : 1.8) * u} />
                  </g>
                );
              })
            : eventDots.map((d) => {
                const [x, y] = apply(M, ...center(d.gx, d.gy));
                const sel = d.e.id === selectedEventId;
                const review = !CONFIRMED_STATUSES.has(d.e.status);
                return (
                  <g key={`d${d.e.id}`}>
                    {sel && <circle cx={x} cy={y} r={12 * u} fill="var(--map-event)" fillOpacity="0.2" />}
                    <circle cx={x} cy={y} r={(sel ? 6.5 : 5) * u} fill={review ? "var(--map-tag-bg)" : "var(--map-event)"} stroke={sel ? "var(--map-tag-ink)" : review ? "var(--map-event)" : "var(--map-tag-bg)"} strokeWidth={(sel ? 2.2 : 1.4) * u} />
                  </g>
                );
              })}
        </g>

        {/* ---- hit areas + accessible buttons (screen space, so they stay finger-sized at every zoom) ---- */}
        {layer === "venues"
          ? [...venueCells.values()].map((vc) => {
              const [x, y] = apply(M, ...center(vc.gx, vc.gy));
              const one = vc.groups.length === 1 ? vc.groups[0] : null;
              const label = one ? t.twin.markerAria(placeName(one.place, lang), one.events.length) : c.cluster(vc.groups.length, vc.events);
              const act = () => (one ? onSelect(one.place.key) : flyToPlane(...center(vc.gx, vc.gy), Math.min(MAX_Z, view.z * 3)));
              return (
                <circle key={`h${vc.gx}:${vc.gy}`} data-mark="" cx={x} cy={y} r={22 * u} fill="transparent" role="button" tabIndex={0} aria-label={label}
                  aria-pressed={one ? one.place.key === selectedKey : undefined} className="cursor-pointer outline-none focus-visible:[stroke:var(--color-accent)] focus-visible:[stroke-width:2px]"
                  onClick={act} onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); act(); } }}>
                  <title>{label}</title>
                </circle>
              );
            })
          : eventDots.map((d) => {
              const [x, y] = apply(M, ...center(d.gx, d.gy));
              const act = () => onSelectEvent(d.e.id, d.g.place.key);
              return (
                <circle key={`h${d.e.id}`} data-mark="" cx={x} cy={y} r={12 * u} fill="transparent" role="button" tabIndex={0} aria-label={d.e.title}
                  aria-pressed={d.e.id === selectedEventId} className="cursor-pointer outline-none focus-visible:[stroke:var(--color-accent)] focus-visible:[stroke-width:2px]"
                  onClick={act} onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); act(); } }}>
                  <title>{d.e.title}</title>
                </circle>
              );
            })}

        {/* ---- tags (decorative; lists and the picture panel name everything) ---- */}
        <g className="hidden sm:block">
          {layer === "venues" &&
            [...venueCells.values()]
              .filter((vc) => vc.groups.some((g) => g.place.key === selectedKey) || (lod === 2 && vc.groups.length === 1) || (lod < 2 && vc.groups.length > 1))
              .sort((a, b) => Number(b.groups.some((g) => g.place.key === selectedKey)) - Number(a.groups.some((g) => g.place.key === selectedKey)) || b.events - a.events)
              .map((vc) => {
                const [x, y] = apply(M, ...center(vc.gx, vc.gy));
                const one = vc.groups.length === 1 ? vc.groups[0] : null;
                return <g key={`t${vc.gx}:${vc.gy}`}>{tag(x, y, one ? short(one) : c.clusterShort(vc.groups.length), String(vc.events), vc.groups.some((g) => g.place.key === selectedKey))}</g>;
              })}
          {layer === "events" && eventDots.filter((d) => d.e.id === selectedEventId).map((d) => {
            const [x, y] = apply(M, ...center(d.gx, d.gy));
            return <g key="sel">{tag(x, y, d.e.title.length > 32 ? `${d.e.title.slice(0, 31)}…` : d.e.title, "●", true)}</g>;
          })}
        </g>

        {/* ---- the dropped pin / your location ---- */}
        {pinXY && (
          <g aria-hidden="true" pointerEvents="none">
            {pin!.source === "me" && <circle cx={pinXY[0]} cy={pinXY[1]} r={16 * u} fill="var(--map-pin)" fillOpacity="0.18" />}
            <path d={`M${pinXY[0]} ${pinXY[1]} l${-7 * u} ${-12 * u} a${9 * u} ${9 * u} 0 1 1 ${14 * u} 0 z`} fill="var(--map-pin)" stroke="var(--map-tag-bg)" strokeWidth={1.6 * u} />
            <circle cx={pinXY[0]} cy={pinXY[1] - 16.5 * u} r={3.2 * u} fill="var(--map-tag-bg)" />
          </g>
        )}
      </svg>

      <MapControls onZoomIn={() => zoomAt(1.6)} onZoomOut={() => zoomAt(1 / 1.6)} onFit={() => fly(HOME)} onLocate={locate}
        canZoomIn={view.z < MAX_Z} canZoomOut={view.z > 1} locating={locating} />

      {/* bottom row: pin action + level-of-detail / zoom readout (the list floats on the other edge) */}
      <div className="absolute bottom-2 end-2 flex flex-wrap items-center justify-end gap-2 sm:bottom-3 sm:end-3">
        {pin && (
          <Button onClick={() => onPin(null)}>
            <span aria-hidden="true" className="h-2.5 w-2.5 rounded-full bg-[var(--map-pin)] ring-1 ring-[var(--map-border)]" />
            {pin.source === "me" ? c.clearMe : c.clearPin}
          </Button>
        )}
        <span className="neu-raised pointer-events-none rounded-full px-3 py-1 text-xs tabular-nums text-muted" aria-live="polite">{c.lod[lod]} · {view.z.toFixed(1)}×</span>
      </div>
      <p aria-live="polite" className={`pointer-events-none absolute inset-x-0 top-16 mx-auto sm:top-3 w-fit max-w-[90%] rounded-full bg-[var(--map-tag-ink)] px-4 py-2 text-center text-xs text-[var(--map-tag-bg)] transition-opacity ${note ? "opacity-95" : "opacity-0"}`}>
        {note ?? ""}
      </p>
      <p id="map-keys" className="sr-only">{c.keys}</p>
    </div>
  );
}
