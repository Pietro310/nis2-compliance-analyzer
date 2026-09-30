import type { ReactNode } from "react";

export function Field({ label, hint, children, wide }: { label: string; hint?: ReactNode; children: ReactNode;
  wide?: boolean }) {
  return (
    <label className={`field${wide ? " field--wide" : ""}`}>
      <span className="field__label">{label}</span>
      {children}
      {hint && <span className="field__hint">{hint}</span>}
    </label>
  );
}
