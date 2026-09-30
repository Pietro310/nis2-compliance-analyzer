import { Link } from "react-router-dom";

export function NotFoundPage() {
  return (
    <div className="page">
      <section className="empty-state">
        <p>Questa pagina non esiste (forse il link è vecchio o incompleto).</p>
        <Link to="/" className="button button--primary">Torna alla pagina iniziale</Link>
      </section>
    </div>
  );
}
