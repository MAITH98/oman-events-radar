import { useI18n } from "../../../shared/i18n";
import type { EventStatus } from "../types";

// Only the public statuses a visitor must notice before going (the others never reach the site: see PUBLIC_STATUSES).
const FLAGGED: EventStatus[] = ["Cancelled", "Rescheduled"];

export function Badge({ children, className = "bg-low-bg text-low" }: { children: React.ReactNode; className?: string }) {
  // min-w-0 + inner truncate: in a single-line row a long label shortens with … instead of wrapping
  return (
    <span className={`inline-flex min-w-0 max-w-full items-center rounded-full px-2.5 py-0.5 text-xs font-medium ${className}`}>
      <span className="truncate">{children}</span>
    </span>
  );
}

export function CategoryBadge({ category }: { category: string }) {
  const { t } = useI18n();
  return <Badge>{t.category[category] ?? category}</Badge>;
}

/** Shown only for a cancelled or moved event; normal upcoming events need no badge. */
export function StatusBadge({ status }: { status: EventStatus }) {
  const { t } = useI18n();
  if (!FLAGGED.includes(status)) return null;
  return <Badge className="bg-alert-bg text-alert">{t.status[status] ?? status}</Badge>;
}
