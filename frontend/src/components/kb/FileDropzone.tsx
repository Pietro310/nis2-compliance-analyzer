import { useRef, useState } from "react";
import { formatBytes } from "../../utils/format";

const ACCEPT = ".pdf,.docx,.xlsx,.txt,.md";

export function FileDropzone({ file, onFile }: { file: File | null; onFile: (f: File | null) => void }) {
  const input = useRef<HTMLInputElement>(null);
  const [over, setOver] = useState(false);
  return (
    <div
      className={`dropzone${over ? " dropzone--over" : ""}`}
      onDragOver={(e) => { e.preventDefault(); setOver(true); }}
      onDragLeave={() => setOver(false)}
      onDrop={(e) => {
        e.preventDefault();
        setOver(false);
        const f = e.dataTransfer.files[0];
        if (f) onFile(f);
      }}
      onClick={() => input.current?.click()}
      role="button"
      tabIndex={0}
      onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") input.current?.click(); }}
    >
      <input ref={input} type="file" accept={ACCEPT} hidden
        onChange={(e) => onFile(e.target.files?.[0] ?? null)} />
      {file ? (
        <div>
          <strong>{file.name}</strong>
          <div className="muted">{formatBytes(file.size)} · clic per cambiare file</div>
        </div>
      ) : (
        <div>
          <strong>Trascina qui il file</strong> oppure fai clic per selezionarlo
          <div className="muted">PDF, DOCX, XLSX, TXT, MD · il formato viene verificato sul contenuto</div>
        </div>
      )}
    </div>
  );
}
