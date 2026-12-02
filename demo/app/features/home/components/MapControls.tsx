import { useI18n } from "../../../shared/i18n";
import { Button } from "../../../shared/ui/Button";

/** The map's round controls: zoom in / out, show all of Oman, locate me. A row on phones (the map is short there), a column from sm up. */
export function MapControls({ onZoomIn, onZoomOut, onFit, onLocate, canZoomIn, canZoomOut, locating }: {
  onZoomIn: () => void;
  onZoomOut: () => void;
  onFit: () => void;
  onLocate: () => void;
  canZoomIn: boolean;
  canZoomOut: boolean;
  locating: boolean;
}) {
  const c = useI18n().t.twin.ctl;
  return (
    <div className="absolute end-2 top-2 flex gap-1.5 sm:end-3 sm:top-3 sm:flex-col sm:gap-2">
      <Button shape="icon" onClick={onZoomIn} aria-label={c.zoomIn} title={c.zoomIn} disabled={!canZoomIn}>
        <svg aria-hidden="true" viewBox="0 0 20 20" className="h-4 w-4"><path d="M10 4v12M4 10h12" stroke="currentColor" strokeWidth="2" strokeLinecap="round" /></svg>
      </Button>
      <Button shape="icon" onClick={onZoomOut} aria-label={c.zoomOut} title={c.zoomOut} disabled={!canZoomOut}>
        <svg aria-hidden="true" viewBox="0 0 20 20" className="h-4 w-4"><path d="M4 10h12" stroke="currentColor" strokeWidth="2" strokeLinecap="round" /></svg>
      </Button>
      <Button shape="icon" onClick={onFit} aria-label={c.fit} title={c.fit}>
        <svg aria-hidden="true" viewBox="0 0 20 20" className="h-4 w-4" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round"><path d="M3.5 7.5v-4h4M16.5 7.5v-4h-4M3.5 12.5v4h4M16.5 12.5v4h-4" /></svg>
      </Button>
      <Button shape="icon" onClick={onLocate} aria-label={c.locate} title={c.locate} aria-busy={locating}>
        <svg aria-hidden="true" viewBox="0 0 20 20" className={`h-4 w-4 ${locating ? "animate-pulse" : ""}`} fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round"><circle cx="10" cy="10" r="5" /><circle cx="10" cy="10" r="1.6" fill="currentColor" /><path d="M10 1.5v3M10 15.5v3M1.5 10h3M15.5 10h3" /></svg>
      </Button>
    </div>
  );
}
