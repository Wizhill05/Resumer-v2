"use client"

import { useState, type FormEvent } from "react"
import Link from "next/link"
import { useSession } from "next-auth/react"
import { Check, Copy, KeyRound, Loader2 } from "lucide-react"
import { LoginModal } from "@/components/LoginModal"
import { copyText } from "@/lib/copy-text"

interface AccessTokenSectionProps {
  mcpUrl: string
}

interface CreatedToken {
  id: string
  name: string | null
  token: string
}

type SetupTab = "agent" | "claude" | "codex" | "json"

const TABS: { id: SetupTab; label: string }[] = [
  { id: "agent", label: "Ask your agent" },
  { id: "claude", label: "Claude Code" },
  { id: "codex", label: "Codex" },
  { id: "json", label: "Other clients" },
]

function setupText(tab: SetupTab, mcpUrl: string, token: string): string {
  switch (tab) {
    case "agent":
      return `Add the Résumer MCP server to your MCP config. URL: ${mcpUrl} (streamable HTTP). Send this header on every request: "Authorization: Bearer ${token}". Don't use a browser sign-in. Reload the server, then call check_readiness and follow its guidance.`
    case "claude":
      return `claude mcp add --transport http resumer ${mcpUrl} --header "Authorization: Bearer ${token}"`
    case "codex":
      return `# ~/.codex/config.toml\n[mcp_servers.resumer]\nurl = "${mcpUrl}"\nhttp_headers = { Authorization = "Bearer ${token}" }`
    case "json":
      return JSON.stringify(
        { mcpServers: { resumer: { url: mcpUrl, headers: { Authorization: `Bearer ${token}` } } } },
        null,
        2,
      )
  }
}

const SETUP_HINT: Record<SetupTab, string> = {
  agent: "Paste this into the agent. It adds the server itself, without a browser sign-in.",
  claude: "Run this on the machine where Claude Code runs, then restart Claude Code.",
  codex: "Add this to Codex's config on the machine where Codex runs, then restart Codex.",
  json: "For Cursor, OpenCode and other MCP clients that take a URL with headers.",
}

async function createToken(name: string): Promise<CreatedToken> {
  const res = await fetch("/api/backend/cli-auth/tokens", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(name.trim() ? { name: name.trim() } : {}),
  })
  if (!res.ok) {
    const body = (await res.json().catch(() => null)) as { detail?: { message?: string } } | null
    const message =
      body?.detail?.message ??
      (res.status === 401 ? "Your session expired. Sign in again." : `Couldn't create a token (${res.status}).`)
    throw new Error(message)
  }
  return (await res.json()) as CreatedToken
}

function CopyBlock({ text, label }: { text: string; label: string }) {
  const [status, setStatus] = useState<"idle" | "copied" | "error">("idle")

  const onCopy = async () => {
    setStatus((await copyText(text)) ? "copied" : "error")
    window.setTimeout(() => setStatus("idle"), 2000)
  }

  return (
    <div className="relative">
      <pre className="max-h-64 overflow-auto whitespace-pre-wrap [overflow-wrap:anywhere] border border-zinc-300 bg-white/60 py-3 pl-3 pr-24 font-mono text-[13px] leading-relaxed dark:border-zinc-700 dark:bg-zinc-800/60">
        {text}
      </pre>
      <button
        type="button"
        onClick={onCopy}
        aria-label={label}
        className="absolute right-2 top-2 inline-flex h-8 cursor-pointer items-center gap-1.5 border border-zinc-300 bg-[#fbfbf3] px-2.5 text-xs font-semibold transition-colors hover:border-[#ff4e26] hover:text-[#ff4e26] dark:border-zinc-600 dark:bg-zinc-900"
      >
        {status === "copied" ? <Check size={13} aria-hidden="true" /> : <Copy size={13} aria-hidden="true" />}
        <span aria-live="polite">{status === "copied" ? "Copied" : status === "error" ? "Select it" : "Copy"}</span>
      </button>
    </div>
  )
}

export function AccessTokenSection({ mcpUrl }: AccessTokenSectionProps) {
  const { status: sessionStatus } = useSession()
  const [name, setName] = useState("")
  const [pending, setPending] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [created, setCreated] = useState<CreatedToken | null>(null)
  const [tab, setTab] = useState<SetupTab>("agent")

  const onSubmit = async (event: FormEvent) => {
    event.preventDefault()
    setPending(true)
    setError(null)
    try {
      setCreated(await createToken(name))
      setTab("agent")
    } catch (err) {
      setError(err instanceof Error ? err.message : "Couldn't create a token.")
    } finally {
      setPending(false)
    }
  }

  return (
    <section
      id="access-token"
      aria-labelledby="access-token-heading"
      className="scroll-mt-24 border-t border-zinc-200 py-8 dark:border-zinc-800"
    >
      <h2 id="access-token-heading" className="text-sm font-bold">
        Agent on a server or another computer?
      </h2>
      <p className="mt-2 max-w-2xl text-sm leading-relaxed text-zinc-600 dark:text-zinc-400">
        Coding agents such as Claude Code and Codex finish signing in by sending your browser to{" "}
        <code className="font-mono text-[13px]">localhost</code> on the machine they run on. If that machine is a
        server, a VM or a cloud sandbox, the sign-in never reaches it. Create an access token instead and give it to
        the agent. It connects straight away, with no browser step.
      </p>

      {created ? (
        <div className="mt-5 max-w-3xl">
          <div className="flex items-start gap-2 border border-amber-300 bg-amber-50/70 px-3 py-2.5 text-sm text-amber-900 dark:border-amber-500/40 dark:bg-amber-500/10 dark:text-amber-200">
            <KeyRound size={15} aria-hidden="true" className="mt-0.5 shrink-0" />
            <p>
              This is the only time the token is shown. It gives full access to your Résumer account, so keep it
              private. You can revoke it any time on your{" "}
              <Link href="/account" className="font-bold underline underline-offset-4">account page</Link>.
            </p>
          </div>

          <div role="tablist" aria-label="Setup instructions" className="mt-5 flex flex-wrap gap-1.5">
            {TABS.map((item) => (
              <button
                key={item.id}
                type="button"
                role="tab"
                id={`token-tab-${item.id}`}
                aria-selected={tab === item.id}
                aria-controls="token-tab-panel"
                onClick={() => setTab(item.id)}
                className={`h-8 cursor-pointer border px-3 text-xs font-semibold transition-colors ${
                  tab === item.id
                    ? "border-zinc-900 bg-zinc-900 text-white dark:border-zinc-100 dark:bg-zinc-100 dark:text-zinc-900"
                    : "border-zinc-300 hover:border-zinc-500 dark:border-zinc-700 dark:hover:border-zinc-500"
                }`}
              >
                {item.label}
              </button>
            ))}
          </div>
          <div id="token-tab-panel" role="tabpanel" aria-labelledby={`token-tab-${tab}`} className="mt-3">
            <p className="mb-2 text-sm text-zinc-600 dark:text-zinc-400">{SETUP_HINT[tab]}</p>
            <CopyBlock text={setupText(tab, mcpUrl, created.token)} label="Copy setup instructions" />
          </div>

          <details className="mt-4 text-sm">
            <summary className="cursor-pointer font-semibold text-zinc-600 hover:text-zinc-900 dark:text-zinc-400 dark:hover:text-zinc-100">
              Just the token
            </summary>
            <div className="mt-2">
              <CopyBlock text={created.token} label="Copy access token" />
            </div>
          </details>

          <button
            type="button"
            onClick={() => {
              setCreated(null)
              setName("")
            }}
            className="mt-5 cursor-pointer text-sm font-bold underline underline-offset-4 hover:text-[#ff4e26]"
          >
            Create another token
          </button>
        </div>
      ) : sessionStatus === "unauthenticated" ? (
        <div className="mt-5">
          <LoginModal
            callbackUrl="/mcp#access-token"
            returnTo="/mcp"
            triggerClassName="inline-flex h-10 cursor-pointer items-center gap-2 bg-zinc-900 px-4 text-sm font-semibold text-white transition-colors hover:bg-[#ff4e26] dark:bg-zinc-100 dark:text-zinc-900 dark:hover:bg-[#ff4e26] dark:hover:text-white"
          >
            <KeyRound size={15} aria-hidden="true" />
            <span>Sign in to create a token</span>
          </LoginModal>
        </div>
      ) : (
        <form onSubmit={onSubmit} className="mt-5 flex max-w-xl flex-col gap-2 sm:flex-row">
          <label htmlFor="access-token-name" className="sr-only">
            Token label (optional)
          </label>
          <input
            id="access-token-name"
            type="text"
            value={name}
            maxLength={80}
            onChange={(event) => setName(event.target.value)}
            placeholder="Label, e.g. Claude Code on my VPS (optional)"
            className="h-10 min-w-0 flex-1 border border-zinc-300 bg-white/60 px-3 text-sm outline-none placeholder:text-zinc-400 focus:border-zinc-900 dark:border-zinc-700 dark:bg-zinc-800/60 dark:focus:border-zinc-300"
          />
          <button
            type="submit"
            disabled={pending}
            className="inline-flex h-10 shrink-0 cursor-pointer items-center justify-center gap-2 bg-zinc-900 px-4 text-sm font-semibold text-white transition-colors hover:bg-[#ff4e26] disabled:cursor-wait disabled:opacity-60 dark:bg-zinc-100 dark:text-zinc-900 dark:hover:bg-[#ff4e26] dark:hover:text-white"
          >
            {pending ? <Loader2 size={15} className="animate-spin" aria-hidden="true" /> : <KeyRound size={15} aria-hidden="true" />}
            <span>{pending ? "Creating…" : "Create access token"}</span>
          </button>
        </form>
      )}

      {error && (
        <p role="alert" className="mt-3 text-sm font-semibold text-red-600 dark:text-red-400">
          {error}
        </p>
      )}
    </section>
  )
}
