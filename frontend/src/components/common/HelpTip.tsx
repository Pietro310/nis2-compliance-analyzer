import { useId, useState, type ReactNode } from "react";

/** Small "?" that explains, in plain words, the page or box it sits next to.
 *  Opens on hover and on keyboard focus (Tab); Esc closes it. */
export function HelpTip({ children, label = "Cos'è questa sezione?" }: { children: ReactNode; label?: string }) {
  const id = useId();
  const [open, setOpen] = useState(false);
  return (
    <span className="helptip" onMouseEnter={() => setOpen(true)} onMouseLeave={() => setOpen(false)}>
      <button type="button" className="helptip__button" aria-label={label} aria-describedby={open ? id : undefined}
        onFocus={() => setOpen(true)} onBlur={() => setOpen(false)} onClick={() => setOpen((o) => !o)}
        onKeyDown={(e) => { if (e.key === "Escape") setOpen(false); }}>?</button>
      {open && <span role="tooltip" id={id} className="helptip__bubble">{children}</span>}
    </span>
  );
}
