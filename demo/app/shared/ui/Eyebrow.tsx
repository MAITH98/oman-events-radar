/**
 * The one small-caps label: above a title (hero, page and section headers), over a group (calendar months), on top
 * of a card (the automation's parts). 12 px, medium, uppercase, muted, 0.2em tracking — none in Arabic, where
 * letter spacing breaks the joins. `as` keeps the right semantics (a heading when it names a section, a plain
 * label otherwise); `className` is for layout only (margins, flex).
 */
export function Eyebrow({ children, className = "", as: Tag = "p", id }: {
  children: React.ReactNode;
  className?: string;
  as?: "p" | "span" | "div" | "h2" | "h3";
  id?: string;
}) {
  return (
    <Tag id={id} className={`text-xs font-medium uppercase tracking-[0.2em] text-muted rtl:tracking-normal ${className}`}>
      {children}
    </Tag>
  );
}
