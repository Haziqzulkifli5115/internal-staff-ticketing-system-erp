"use client";

import { useEffect, useRef, useState } from "react";
import { api, downloadFile, fetchFile } from "@/lib/api";
import { Doc } from "@/lib/types";
import { IconClose } from "./icons";
import { ErrorBox, SensitivityBadge, Spinner } from "./ui";

interface Preview { kind: "pdf" | "docx" | "txt" | "md" | "other"; text: string | null; truncated: boolean }

const KIND_LABEL: Record<string, string> = { pdf: "PDF", docx: "Word document", txt: "Text file", md: "Text file" };

export default function DocumentPreview({ doc, onClose }: { doc: Doc; onClose: () => void }) {
  const [preview, setPreview] = useState<Preview | null>(null);
  const [pdfUrl, setPdfUrl] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);
  const closeRef = useRef<HTMLButtonElement>(null);
  const fileName = doc.file_name ?? "document";

  useEffect(() => {
    let url: string | null = null;
    let gone = false;
    api<Preview>(`/documents/${doc.id}/preview`)
      .then(async (p) => {
        if (p.kind === "pdf") {
          const blob = await fetchFile(`/documents/${doc.id}/file`);
          url = URL.createObjectURL(new Blob([blob], { type: "application/pdf" }));
          if (gone) URL.revokeObjectURL(url);
          else setPdfUrl(url);
        }
        if (!gone) setPreview(p);
      })
      .catch((err) => { if (!gone) setError(err); });
    return () => {
      gone = true;
      if (url) URL.revokeObjectURL(url);
    };
  }, [doc.id]);

  useEffect(() => {
    closeRef.current?.focus();
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    document.addEventListener("keydown", esc);
    const overflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      document.removeEventListener("keydown", esc);
      document.body.style.overflow = overflow;
    };
  }, [onClose]);

  return (
    <div className="modal-backdrop" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="modal preview" role="dialog" aria-modal="true" aria-labelledby="preview-title">
        <header className="preview-head">
          <div className="preview-name">
            <h3 id="preview-title">{doc.title}</h3>
            <div className="preview-meta">
              <span className="code">{fileName}</span>
              {preview && KIND_LABEL[preview.kind] && <span>{KIND_LABEL[preview.kind]}</span>}
              <SensitivityBadge level={doc.sensitivity} />
            </div>
          </div>
          <button className="button" onClick={() => downloadFile(`/documents/${doc.id}/file`, fileName).catch(setError)}>
            Download
          </button>
          <button ref={closeRef} className="icon-button" onClick={onClose} aria-label="Close preview"><IconClose /></button>
        </header>
        <div className="preview-body">
          <ErrorBox error={error} />
          {!preview && !error && <Spinner label="Opening the document" />}
          {preview?.kind === "pdf" && pdfUrl && <iframe className="preview-pdf" src={pdfUrl} title={`Preview of ${doc.title}`} />}
          {preview?.text != null && (
            <>
              {preview.kind === "docx" && (
                <p className="hint">Showing the text of this Word file. Download it to see the original layout.</p>
              )}
              <div className="preview-text">{preview.text || "This document has no readable text."}</div>
              {preview.truncated && <p className="hint">The preview stops here. Download the file to read the rest.</p>}
            </>
          )}
          {preview?.kind === "other" && <p>This file type cannot be previewed. Download it to open it.</p>}
        </div>
      </div>
    </div>
  );
}
