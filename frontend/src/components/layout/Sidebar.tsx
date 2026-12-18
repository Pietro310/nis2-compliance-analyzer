import { NavLink, useLocation } from "react-router-dom";
import { useFeatures } from "../../hooks/useFeatures";
import { Icon } from "../common/Icon";
import { ThemeToggle } from "../common/ThemeToggle";

interface NavItem {
  label: string;
  to: string;
  icon: string;
  hint: string; // shown as tooltip: what you find there
}

const GROUPS: { title?: string; items: NavItem[] }[] = [
  { items: [{ label: "Inizio", to: "/", icon: "home", hint: "Panoramica e prossimi passi" }] },
  {
    title: "Analizza",
    items: [
      { label: "Nuova analisi", to: "/analyses/new", icon: "plus", hint: "Carica un documento aziendale e verificane la conformità NIS2" },
      { label: "Le mie analisi", to: "/analyses", icon: "list", hint: "Analisi in corso e concluse" },
      { label: "Report", to: "/history", icon: "report", hint: "Analisi concluse e relativi report da scaricare" },
    ],
  },
  {
    title: "Configurazione",
    items: [
      { label: "Normativa", to: "/kb", icon: "book", hint: "Le fonti ufficiali (leggi, determinazioni ACN, linee guida) su cui si basa il controllo" },
      { label: "Requisiti NIS2", to: "/requirements", icon: "check", hint: "L'elenco dei requisiti da verificare, ricavato dalla normativa" },
    ],
  },
];

export function Sidebar() {
  const features = useFeatures();
  const { pathname } = useLocation();
  const groups = features.debug_rag
    ? [...GROUPS, { title: "Strumenti tecnici", items: [{ label: "Debug ricerca", to: "/debug/rag", icon: "bug", hint: "Per sviluppatori: cosa trova il motore di ricerca nella normativa" }] }]
    : GROUPS;
  // "Le mie analisi" covers the list and each analysis, not the "Nuova analisi" form.
  const active = (to: string, isActive: boolean) => (to === "/analyses" ? isActive && pathname !== "/analyses/new" : isActive);
  return (
    <aside className="sidebar">
      <div className="sidebar__brand">
        <img src="/brand/globsit-logo-dark.png" alt="Globsit" className="sidebar__logo-img" />
        <span className="sidebar__product">Analisi conformità NIS2</span>
      </div>
      <nav className="sidebar__nav" aria-label="Navigazione principale">
        {groups.map((g, i) => (
          <div key={g.title ?? i} className="sidebar__group">
            {g.title && <div className="sidebar__group-title">{g.title}</div>}
            {g.items.map((item) => (
              <NavLink key={item.to} to={item.to} end={item.to === "/"} title={item.hint}
                className={({ isActive }) => `nav-item${active(item.to, isActive) ? " nav-item--active" : ""}`}>
                <span className="nav-item__label"><Icon name={item.icon} />{item.label}</span>
              </NavLink>
            ))}
          </div>
        ))}
      </nav>
      <div className="sidebar__footer">
        <ThemeToggle />
        <p><Icon name="shield" size={14} /> Tutto resta su questo computer: nessun documento viene inviato a servizi esterni.</p>
      </div>
    </aside>
  );
}
