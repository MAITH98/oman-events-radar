/**
 * Soft logo-palette glow behind the hero: teal depth, a mint light from the top corner and a faint amber
 * radar warmth in dark; flat in light (no glows). The gradient is the `--hero-backdrop` token in app.css, defined
 * per theme, so it follows the theme before hydration too. Plain CSS: no WebGL, no GPU cost, never covers the text,
 * nothing moves. (React Bits Aurora was tried and dropped: its WebGL canvas painted an opaque wash over the hero.)
 */
export function HeroBackdrop() {
  return (
    <div aria-hidden="true" className="pointer-events-none absolute inset-0 -z-10 overflow-hidden rounded-[inherit] bg-surface">
      <div className="absolute inset-0" style={{ background: "var(--hero-backdrop)" }} />
    </div>
  );
}
