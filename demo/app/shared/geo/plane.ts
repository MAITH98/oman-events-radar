/**
 * A flat map plane (equirectangular, as the generated basemap is drawn). Shared because both the brand logo
 * (shared/ui/brand) and the home map place points on the same Oman outline.
 */
export interface Bounds {
  lon0: number;
  lon1: number;
  lat0: number;
  lat1: number;
}

export interface Plane {
  width: number;
  height: number;
  bounds: Bounds;
}

/** Lat/lon to plane coordinates (matches the generated basemap). */
export function toPlane(plane: Plane, lat: number, lon: number): [number, number] {
  const { lon0, lon1, lat0, lat1 } = plane.bounds;
  return [((lon - lon0) / (lon1 - lon0)) * plane.width, ((lat1 - lat) / (lat1 - lat0)) * plane.height];
}
