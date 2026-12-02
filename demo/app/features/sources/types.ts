/** The kinds of source the radar reads. Lives here (not in events/api) so events and home can both use the source
 * components without depending on each other. */
export type SourceKind = "venue" | "organiser" | "site" | "news" | "aggregator" | "team";
