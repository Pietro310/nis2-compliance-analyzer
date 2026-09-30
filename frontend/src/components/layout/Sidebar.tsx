import { NavLink, useLocation } from "react-router-dom";
import { useFeatures } from "../../hooks/useFeatures";

interface NavItem {
  label: string;
  to?: string; // undefined = not implemented yet (rendered disabled, not clickable)
  phase?: number;
}

const NAV: NavItem[] = [
  { label: "Dashboard", to: "/" },
  { label: "Knowledge Base", to: "/kb" },
  { label: "Catalogo requisiti", to: "/requirements" },
  { label: "Nuova analisi", to: "/analyses/new" },
  { label: "Analisi", to: "/analyses" },
  { label: "Storico analisi", to: "/history" },
  { label: "Impostazioni", phase: 12 },
];

export function Sidebar() {
  const features = useFeatures();
  const { pathname } = useLocation();
  // "Analisi" covers the list and each analysis, not the "Nuova analisi" form.
  const isActive = (to: string, active: boolean) => (to === "/analyses" ? active && pathname !== "/analyses/new" : active);
  const nav = features.debug_rag ? [...NAV, { label: "Debug RAG", to: "/debug/rag" }] : NAV;
  return (
    <aside className="sidebar">
      <div className="sidebar__brand">
        <span className="sidebar__logo">NIS2</span>
        <span className="sidebar__title">Compliance Analysis</span>
      </div>
      <nav className="sidebar__nav" aria-label="Navigazione principale">
        {nav.map((item) =>
          item.to ? (
            <NavLink key={item.label} to={item.to} end={item.to === "/"}
              className={({ isActive: active }) => `nav-item${isActive(item.to!, active) ? " nav-item--active" : ""}`}>
              {item.label}
            </NavLink>
          ) : (
            <span key={item.label} className="nav-item nav-item--disabled" aria-disabled="true"
              title={`Disponibile dalla fase ${item.phase} dello sviluppo`}>
              {item.label}
              <span className="nav-item__tag">fase {item.phase}</span>
            </span>
          ),
        )}
      </nav>
      <div className="sidebar__footer">
        Elaborazione locale: nessun documento viene inviato a servizi esterni.
      </div>
    </aside>
  );
}
