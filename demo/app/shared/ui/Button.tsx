import { Link, type LinkProps } from "react-router";

/*
 * The one button. Every action control on the site is one of three looks:
 *   primary   · pill — the filled action (btn-primary), at most one per view: Search, Send, Official page …
 *   secondary · pill — a raised control (neu-raised): calendar links, Share, Credits, the List toggle …
 *   secondary · icon — a 44 × 44 round control: zoom, month arrows, theme, profiles, dismiss ✕ …
 * Decision (one shape, one weight): every button is a pill (rounded-full) with semibold text when primary and
 * medium when secondary — also form submits next to a field, which read as the field's action, so no second
 * radius exists. Targets are ≥ 44 px (min-h-11 / h-11 w-11).
 *
 * Renders a react-router <Link> with `to`, an <a> with `href` (`external` opens a new tab with a safe rel),
 * otherwise a <button type="button">. Layout extras (margins, width, justify-*) come in through `className`;
 * do not hand-roll these class strings elsewhere.
 */
export type ButtonVariant = "primary" | "secondary";
export type ButtonShape = "pill" | "icon";

interface Look {
  variant?: ButtonVariant;
  shape?: ButtonShape;
  className?: string;
}
type AsButton = Look & React.ComponentProps<"button"> & { to?: never; href?: never };
type AsLink = Look & Omit<LinkProps, "className">;
type AsAnchor = Look & React.ComponentProps<"a"> & { href: string; to?: never; external?: boolean };
export type ButtonProps = AsButton | AsLink | AsAnchor;

const LOOK: Record<ButtonVariant, string> = {
  primary: "btn-primary font-semibold",
  secondary: "neu-raised font-medium text-ink hover:text-brand active:shadow-[var(--neu-inset)]",
};
const SHAPE: Record<ButtonShape, Record<ButtonVariant, string>> = {
  pill: { primary: "min-h-11 gap-2 rounded-full px-5", secondary: "min-h-11 gap-2 rounded-full px-4" },
  icon: { primary: "h-11 w-11 shrink-0 justify-center rounded-full", secondary: "h-11 w-11 shrink-0 justify-center rounded-full" },
};

/** The class string of a button look, for the rare element that must stay something else (e.g. a <summary>). */
export function buttonClass(variant: ButtonVariant = "secondary", shape: ButtonShape = "pill", extra = "") {
  return `inline-flex items-center text-sm transition disabled:cursor-not-allowed disabled:opacity-60 ${SHAPE[shape][variant]} ${LOOK[variant]} ${extra}`;
}

export function Button(props: ButtonProps) {
  const { variant = "secondary", shape = "pill", className = "", ...rest } = props;
  const cls = buttonClass(variant, shape, className);
  if ("to" in rest && rest.to !== undefined) {
    return <Link {...(rest as Omit<LinkProps, "className">)} className={cls} />;
  }
  if ("href" in rest && rest.href !== undefined) {
    const { external, ...a } = rest as Omit<AsAnchor, keyof Look>;
    return (
      <a
        {...a}
        target={external ? "_blank" : a.target}
        // a new tab must never get a handle on this page; callers may add more (e.g. rel="me …")
        rel={a.rel ?? (external ? "noopener noreferrer" : undefined)}
        className={cls}
      />
    );
  }
  const b = rest as Omit<AsButton, keyof Look>;
  return <button {...b} type={b.type ?? "button"} className={cls} />;
}
