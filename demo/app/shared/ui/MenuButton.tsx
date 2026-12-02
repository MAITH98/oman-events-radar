import { useEffect, useId, useRef, useState } from "react";
import { useLocation } from "react-router";
import { Button } from "./Button";

/**
 * The phone dropdown that replaces a row of options (user rule: no sideways rows on phones). A full-width button
 * naming the current choice, with a chevron; it opens the options as a vertical list in a card below it.
 * Esc and a press outside close it (Esc returns focus to the button); choosing a link closes it (navigation).
 * The button carries aria-expanded / aria-controls; callers mark the current option (aria-current).
 * Every target is ≥ 44 px. Hide it from `sm` up with `className="sm:hidden"` and show the row there instead.
 */
export function MenuButton({ label, children, className = "" }: {
  /** what the button says: the current choice */
  label: React.ReactNode;
  /** the options (a list of links, optionally inside its own <nav>) */
  children: React.ReactNode;
  className?: string;
}) {
  const { pathname } = useLocation();
  const [open, setOpen] = useState(false);
  const listId = useId();
  const wrap = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);

  // close on navigation (a chosen link)
  useEffect(() => setOpen(false), [pathname]);

  // Esc and outside presses close the list: a subscription to document events while it is open
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setOpen(false);
        button.current?.focus();
      }
    };
    const onDown = (e: PointerEvent) => {
      if (wrap.current && !wrap.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("keydown", onKey);
    document.addEventListener("pointerdown", onDown);
    return () => {
      document.removeEventListener("keydown", onKey);
      document.removeEventListener("pointerdown", onDown);
    };
  }, [open]);

  return (
    <div ref={wrap} className={`relative ${className}`}>
      <Button ref={button} aria-expanded={open} aria-controls={listId} onClick={() => setOpen((o) => !o)} className="w-full justify-between">
        <span className="min-w-0 truncate">{label}</span>
        <svg aria-hidden="true" viewBox="0 0 20 20" className={`h-4 w-4 shrink-0 transition ${open ? "rotate-180" : ""}`}>
          <path d="M5 7l5 6 5-6" fill="none" stroke="currentColor" strokeWidth="2" />
        </svg>
      </Button>
      {open && (
        <div id={listId} className="hud-panel absolute inset-x-0 top-full z-30 mt-2 rounded-2xl p-1.5">
          {children}
        </div>
      )}
    </div>
  );
}

/** One option inside a MenuButton list (and the docs sidebar): a full-width 44 px row; the current one is marked. */
export function menuItemClass(current: boolean) {
  return `flex min-h-11 w-full items-center rounded-xl px-3 text-sm ${current ? "bg-raised font-semibold text-ink" : "text-muted hover:bg-raised hover:text-ink"}`;
}
