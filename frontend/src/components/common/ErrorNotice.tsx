import type { ApiError } from "../../services/apiClient";

export function ErrorNotice({ error, title }: { error: ApiError; title?: string }) {
  return (
    <section className="notice notice--danger" role="alert">
      {title && <h2 className="notice__title">{title}</h2>}
      <p>{error.message}</p>
      {error.fieldErrors.length > 0 && (
        <ul>
          {error.fieldErrors.map((e) => <li key={e.field + e.message}><code>{e.field}</code>: {e.message}</li>)}
        </ul>
      )}
      <p className="mono muted">
        codice: {error.code}{error.requestId ? ` · request_id: ${error.requestId}` : ""}
      </p>
    </section>
  );
}
