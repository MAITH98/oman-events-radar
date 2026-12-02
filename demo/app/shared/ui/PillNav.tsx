import { motion } from "motion/react";
import { Link, useLocation } from "react-router";
import { MenuButton, menuItemClass } from "./MenuButton";
import { usePrefersStill } from "./motion";

export interface NavItem {
  to: string;
  label: string;
  /** Other path prefixes that belong to this item (e.g. detail pages). */
  also?: string[];
}

function isActive(pathname: string, item: NavItem) {
  const under = (p: string) => pathname === p || pathname.startsWith(`${p}/`);
  return item.to === "/" ? pathname === "/" : under(item.to) || (item.also ?? []).some(under);
}

/**
 * Main navigation.
 * ≥ sm: a pill with a sliding highlight under the current page (reference: segmented pill tabs).
 * < sm: a full-width menu button that opens the same links as a vertical list (no sideways rows on phones).
 */
export function PillNav({ items, label, other }: { items: NavItem[]; label: string; /** phone button text on pages not in the menu (news, search, credits) */ other: string }) {
  const { pathname } = useLocation();
  const still = usePrefersStill();
  const current = items.find((i) => isActive(pathname, i));

  return (
    <nav aria-label={label}>
      {/* phones */}
      <MenuButton label={current?.label ?? other} className="sm:hidden">
        <ul>
          {items.map((i) => (
            <li key={i.to}>
              <Link to={i.to} aria-current={isActive(pathname, i) ? "page" : undefined} className={menuItemClass(isActive(pathname, i))}>
                {i.label}
              </Link>
            </li>
          ))}
        </ul>
      </MenuButton>

      {/* tablets and up */}
      <ul className="neu-inset hidden items-center gap-1 rounded-full p-1 sm:flex">
        {items.map((i) => {
          const on = isActive(pathname, i);
          return (
            <li key={i.to}>
              <Link
                to={i.to}
                aria-current={on ? "page" : undefined}
                className={`relative flex min-h-11 items-center rounded-full px-4 text-sm font-medium ${on ? "text-brand-ink" : "text-muted hover:text-ink"}`}
              >
                {on && (
                  <motion.span
                    layoutId={still ? undefined : "main-nav-pill"}
                    transition={{ type: "spring", stiffness: 500, damping: 42 }}
                    className="btn-primary absolute inset-0 rounded-full"
                    aria-hidden="true"
                  />
                )}
                <span className="relative">{i.label}</span>
              </Link>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}
