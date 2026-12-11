"use client"

import { useState } from "react"
import { Check, Copy } from "lucide-react"

export async function copyText(value: string): Promise<boolean> {
  if (window.isSecureContext && navigator.clipboard?.writeText) {
    try {
      await navigator.clipboard.writeText(value)
      return true
    } catch {
      // Fall through to the selection method (plain-HTTP previews, denied permission).
    }
  }
  const textarea = document.createElement("textarea")
  textarea.value = value
  textarea.readOnly = true
  textarea.style.cssText = "position:fixed;top:0;left:0;width:1px;height:1px;opacity:0;font-size:16px"
  document.body.appendChild(textarea)
  try {
    textarea.focus({ preventScroll: true })
    textarea.select()
    textarea.setSelectionRange(0, textarea.value.length)
    return document.execCommand("copy")
  } catch {
    return false
  } finally {
    textarea.remove()
  }
}

interface CopyButtonProps {
  value: string
  label: string
  className?: string
  /** Show the label text next to the icon. */
  showLabel?: boolean
}

export function CopyButton({ value, label, className = "", showLabel = false }: CopyButtonProps) {
  const [status, setStatus] = useState<"idle" | "copied" | "error">("idle")

  const handleCopy = async () => {
    const ok = await copyText(value)
    setStatus(ok ? "copied" : "error")
    window.setTimeout(() => setStatus("idle"), 1800)
  }

  const text = status === "copied" ? "Copied" : status === "error" ? "Copy failed" : "Copy"

  return (
    <button
      type="button"
      onClick={handleCopy}
      aria-label={status === "idle" ? label : text}
      data-state={status}
      className={`ag-copy inline-flex shrink-0 items-center justify-center gap-1.5 font-sans text-xs font-semibold transition-[color,background-color,border-color,transform] active:scale-95 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ember ${className}`}
    >
      {status === "copied" ? <Check size={14} aria-hidden="true" /> : <Copy size={14} aria-hidden="true" />}
      {showLabel && <span>{text}</span>}
      <span className="sr-only" aria-live="polite">
        {status === "copied" ? "Copied to clipboard" : status === "error" ? "Copy failed" : ""}
      </span>
    </button>
  )
}
