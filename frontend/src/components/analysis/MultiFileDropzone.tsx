import { useRef, useState } from "react";

const ACCEPT = ".pdf,.docx,.xlsx,.txt,.md";

/** Drop or pick one or more files; the parent uploads and validates each one. */
export function MultiFileDropzone({ onFiles, disabled, maxSizeMb }: {
  onFiles: (files: File[]) => void; disabled?: boolean; maxSizeMb: number;
}) {
  const input = useRef<HTMLInputElement>(null);
  const [over, setOver] = useState(false);
  const pick = (list: FileList | null) => {
    if (list && list.length) onFiles(Array.from(list));
  };
  return (
    <div
      className={`dropzone${over ? " dropzone--over" : ""}`}
      aria-disabled={disabled}
      onDragOver={(e) => { e.preventDefault(); if (!disabled) setOver(true); }}
      onDragLeave={() => setOver(false)}
      onDrop={(e) => {
        e.preventDefault();
        setOver(false);
        if (!disabled) pick(e.dataTransfer.files);
      }}
      onClick={() => !disabled && input.current?.click()}
      role="button"
      tabIndex={0}
      onKeyDown={(e) => { if (!disabled && (e.key === "Enter" || e.key === " ")) input.current?.click(); }}
    >
      <input ref={input} type="file" accept={ACCEPT} multiple hidden
        onChange={(e) => { pick(e.target.files); e.target.value = ""; }} />
      <div>
        <strong>Trascina qui i documenti aziendali</strong> oppure fai clic per selezionarli
        <div className="muted">PDF, DOCX, XLSX, TXT, MD · max {maxSizeMb} MB per file · il formato viene verificato
          sul contenuto; file cifrati o con macro vengono rifiutati</div>
      </div>
    </div>
  );
}
