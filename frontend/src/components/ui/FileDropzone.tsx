import { useCallback, useState } from "react"
import { useDropzone, type FileRejection } from "react-dropzone"

const MAX_SIZE = 5 * 1024 * 1024 // matches the backend's 5MB cap

// Mirrors backend/app/services/nlp/resume_parser.py's SUPPORTED_EXTENSIONS
const ACCEPT = {
  "application/pdf": [".pdf"],
  "application/vnd.openxmlformats-officedocument.wordprocessingml.document": [".docx"],
  "text/plain": [".txt"],
}

interface FileDropzoneProps {
  onFile: (file: File) => void
  label: string
  hint?: string
  disabled?: boolean
}

/**
 * The upload zone.
 *
 * This is the only thing on the overview page before anything has been
 * run, so it is built as the page's main object rather than as a
 * placeholder: a raised surface, a target that reacts, and a stated
 * size and format so nobody has to guess and be rejected.
 *
 * The earlier version was a thin dashed rectangle of dim small text,
 * which read as somewhere content had failed to load rather than the
 * one thing to do.
 */
export default function FileDropzone({
  onFile,
  label,
  hint,
  disabled,
}: FileDropzoneProps) {
  const [rejection, setRejection] = useState<string | null>(null)

  const onDrop = useCallback(
    (accepted: File[], rejected: FileRejection[]) => {
      if (rejected.length > 0) {
        const err = rejected[0].errors[0]
        setRejection(
          err?.code === "file-too-large"
            ? "That file is over the 5 MB limit."
            : "Unsupported file type — use PDF, DOCX, or TXT.",
        )
        return
      }
      setRejection(null)
      if (accepted[0]) onFile(accepted[0])
    },
    [onFile],
  )

  const { getRootProps, getInputProps, isDragActive } = useDropzone({
    onDrop,
    accept: ACCEPT,
    maxSize: MAX_SIZE,
    multiple: false,
    disabled,
  })

  return (
    <div>
      <div
        {...getRootProps()}
        className={`group relative overflow-hidden rounded-xl border bg-stone-raised
                    px-6 py-11 text-center transition-all
                    ${
                      isDragActive
                        ? "border-brass shadow-[0_0_0_4px_rgb(var(--amber-rgb)/0.35)]"
                        : "border-stone-line hover:border-brass/60 hover:shadow-[0_2px_18px_-6px_rgb(var(--brown-rgb)/0.25)]"
                    }
                    ${disabled ? "cursor-not-allowed opacity-50" : "cursor-pointer"}`}
      >
        <input {...getInputProps()} />

        {/* A warm wash from the top, so the surface has somewhere for
            the eye to rest instead of reading as a blank rectangle. */}
        <div
          aria-hidden="true"
          className="pointer-events-none absolute inset-x-0 top-0 h-28
                     bg-[radial-gradient(60%_100%_at_50%_0%,rgb(var(--amber-rgb)/0.3),transparent_75%)]"
        />
        <div
          aria-hidden="true"
          className="pointer-events-none absolute inset-x-0 top-0 h-[3px] bg-orange/70"
        />

        <div className="relative">
          <div
            aria-hidden="true"
            className="mx-auto mb-4 flex h-14 w-14 items-center justify-center
                       rounded-full bg-amber text-brown transition-transform
                       group-hover:-translate-y-0.5"
          >
            <svg width="26" height="26" viewBox="0 0 24 24" fill="none">
              <path
                d="M12 16V4m0 0L7.5 8.5M12 4l4.5 4.5"
                stroke="currentColor"
                strokeWidth="2"
                strokeLinecap="round"
                strokeLinejoin="round"
              />
              <path
                d="M4 15v2.5A2.5 2.5 0 0 0 6.5 20h11a2.5 2.5 0 0 0 2.5-2.5V15"
                stroke="currentColor"
                strokeWidth="2"
                strokeLinecap="round"
              />
            </svg>
          </div>

          <p className="h-card text-text">{label}</p>
          <p className="mt-1.5 font-body text-[0.9rem] text-text-dim">
            Drag a file here, or{" "}
            <span className="font-semibold text-brass underline underline-offset-2">
              browse
            </span>
          </p>
          {hint && (
            <p className="prose-serif mx-auto mt-3 max-w-md text-[0.95rem] text-text-dim">
              {hint}
            </p>
          )}
          <p className="mt-4 font-body text-[0.72rem] uppercase tracking-[0.14em] text-text-dim">
            PDF, DOCX or TXT · up to 5 MB
          </p>
        </div>
      </div>
      {rejection && (
        <p className="mt-2 font-body text-[0.82rem] text-warn">{rejection}</p>
      )}
    </div>
  )
}
