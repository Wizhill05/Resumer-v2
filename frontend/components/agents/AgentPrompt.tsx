"use client"

import { useState } from "react"
import { Check } from "lucide-react"
import { copyText } from "./CopyButton"
import { AGENT_PROMPT, INSTALL_COMMAND } from "./agents-data"

const COMMAND = `${INSTALL_COMMAND} --yes`

/** Keeps the shell command on one line so it never breaks at its hyphen. */
function renderPrompt() {
  const i = AGENT_PROMPT.indexOf(COMMAND)
  if (i < 0) return AGENT_PROMPT
  return (
    <>
      {AGENT_PROMPT.slice(0, i)}
      <span className="whitespace-nowrap">{COMMAND}</span>
      {AGENT_PROMPT.slice(i + COMMAND.length)}
    </>
  )
}

type Mode = "prompt" | "command"

const MODES: Record<Mode, { label: string; value: string; aria: string; hint: string; done: string }> = {
  prompt: {
    label: "Prompt",
    value: AGENT_PROMPT,
    aria: "Copy the setup prompt for your agent",
    hint: "Click to copy, then paste it into your agent.",
    done: "Copied. Paste it into your agent.",
  },
  command: {
    label: "Command",
    value: INSTALL_COMMAND,
    aria: "Copy the install command",
    hint: "Click to copy, then run it in your terminal.",
    done: "Copied. Run it in your terminal.",
  },
}

/** Click-to-copy setup prompt (or install command), styled like the /mcp page's prompt. */
export function AgentPrompt({ className = "", style }: { className?: string; style?: React.CSSProperties }) {
  const [mode, setMode] = useState<Mode>("prompt")
  const [status, setStatus] = useState<"idle" | "copied" | "error">("idle")
  const current = MODES[mode]

  const handleCopy = async () => {
    const ok = await copyText(current.value)
    setStatus(ok ? "copied" : "error")
    if (ok) window.setTimeout(() => setStatus("idle"), 2200)
  }

  const switchTo = (next: Mode) => {
    setMode(next)
    setStatus("idle")
  }

  return (
    <div className={className} style={style}>
      <div role="radiogroup" aria-label="What to copy" className="ag-mode">
        {(Object.keys(MODES) as Mode[]).map((m) => (
          <button
            key={m}
            type="button"
            role="radio"
            aria-checked={mode === m}
            onClick={() => switchTo(m)}
            className="ag-mode-option"
          >
            {MODES[m].label}
          </button>
        ))}
      </div>
      <div className="agent-prompt-stage ag-prompt-stage">
        <div className="agent-rectangles" aria-hidden="true">
          <span />
          <span />
          <span />
        </div>
        <button
          type="button"
          onClick={handleCopy}
          aria-label={current.aria}
          aria-describedby="ag-prompt-status"
          className="agent-prompt ag-prompt"
          data-copied={status === "copied"}
          data-mode={mode}
        >
          {mode === "prompt" ? (
            <span className="agent-prompt-text">
              <span aria-hidden="true">“</span>
              {renderPrompt()}
              <span aria-hidden="true">”</span>
            </span>
          ) : (
            <span className="agent-prompt-text ag-command-text">
              <span aria-hidden="true" className="select-none opacity-50">$ </span>
              {INSTALL_COMMAND}
            </span>
          )}
        </button>
      </div>
      <p id="ag-prompt-status" role="status" aria-live="polite" className="agent-copy-status ag-prompt-status">
        {status === "copied" && <Check size={15} aria-hidden="true" />}
        {status === "copied"
          ? current.done
          : status === "error"
            ? "Copy was blocked. Select the text above instead."
            : current.hint}
      </p>
    </div>
  )
}
