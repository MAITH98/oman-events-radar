// The one list of which event statuses the site uses. Kept free of imports so react-router.config.ts (the
// pre-render list) can load it at build time too.

/**
 * The site is a public event guide: visitors see these statuses only. Leads still to verify, items for review,
 * forecasts of next editions and removed listings stay in the radar's data files and API for the team.
 */
export const PUBLIC_STATUSES: ReadonlySet<string> = new Set(["Upcoming", "Ongoing", "Rescheduled", "Cancelled", "Occasion", "Past"]);

/** Confirmed and not finished: what the map, the charts and the "live" numbers count. */
export const CONFIRMED_STATUSES: ReadonlySet<string> = new Set(["Upcoming", "Ongoing", "Rescheduled"]);
