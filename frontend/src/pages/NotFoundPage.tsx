import { Link } from "react-router-dom";

export function NotFoundPage() {
  return (
    <div className="page">
      <h1>Pagina non trovata</h1>
      <p><Link to="/">Torna alla dashboard</Link></p>
    </div>
  );
}
