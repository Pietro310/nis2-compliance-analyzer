import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { HelpTip } from "./HelpTip";

/** Page title with a plain-language subtitle and a "?" tip explaining what the page is for. */
export function PageHeader({ title, subtitle, help, back, actions }: {
  title: ReactNode; subtitle?: ReactNode; help: ReactNode; back?: { to: string; label: string }; actions?: ReactNode;
}) {
  return (
    <header className="page__header">
      <div>
        {back && <p className="breadcrumb"><Link to={back.to}>← {back.label}</Link></p>}
        <h1 className="page__title">{title} <HelpTip label="Cosa si fa in questa pagina?">{help}</HelpTip></h1>
        {subtitle && <p className="page__subtitle">{subtitle}</p>}
      </div>
      {actions && <div className="actions">{actions}</div>}
    </header>
  );
}

/** Title of a box (card) with its own tip. */
export function SectionTitle({ children, help, level = 2 }: { children: ReactNode; help?: ReactNode; level?: 2 | 3 }) {
  const H = level === 2 ? "h2" : "h3";
  return <H className="section-title">{children}{help && <> <HelpTip>{help}</HelpTip></>}</H>;
}
