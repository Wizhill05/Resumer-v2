"use client"

import { useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { AlertTriangle, ExternalLink, KeyRound, Laptop, Loader2, Terminal, Trash2 } from "lucide-react"
import { AGENTS_SITE_URL } from "@/lib/seo"

export interface CliTokenItem {
  id: string
  name: string | null
  client_name: string
  platform: string | null
  token_prefix: string
  created_at: string
  last_used_at: string | null
}

const QUERY_KEY = ["cli-tokens"]
// Matches ACCESS_TOKEN_CLIENT_NAME in backend/src/api/cli_auth.py: tokens made on /mcp.
const ACCESS_TOKEN_CLIENT = "access-token"

function formatPlatform(platform: string | null): string {
  if (!platform) return "CLI"
  const p = platform.toLowerCase()
  if (p === "darwin") return "macOS"
  if (p === "linux") return "Linux"
  if (p === "win32" || p === "windows") return "Windows"
  return platform
}

function formatDate(iso: string | null): string {
  if (!iso) return "Never used"
  const parsed = Date.parse(iso)
  if (!Number.isFinite(parsed)) return "Unknown"
  return new Intl.DateTimeFormat(undefined, {
    month: "short",
    day: "numeric",
    year: "numeric",
  }).format(new Date(parsed))
}

async function fetchCliTokens(): Promise<CliTokenItem[]> {
  const res = await fetch("/api/backend/cli-auth/tokens", { cache: "no-store" })
  if (!res.ok) throw new Error(`Failed to load CLI devices (${res.status})`)
  return (await res.json()) as CliTokenItem[]
}

async function revokeCliToken(id: string): Promise<void> {
  const res = await fetch(`/api/backend/cli-auth/tokens/${encodeURIComponent(id)}`, {
    method: "DELETE",
  })
  // 204 = revoked; 404 = already revoked/gone, both leave the token inactive.
  if (!res.ok && res.status !== 404) {
    throw new Error(`Failed to revoke token (${res.status})`)
  }
}

export function ConnectedDevicesCard() {
  const queryClient = useQueryClient()
  const [confirmingId, setConfirmingId] = useState<string | null>(null)

  const { data: tokens, isPending, isError, refetch } = useQuery({
    queryKey: QUERY_KEY,
    queryFn: fetchCliTokens,
  })

  const revokeMutation = useMutation({
    mutationFn: revokeCliToken,
    onMutate: async (id: string) => {
      await queryClient.cancelQueries({ queryKey: QUERY_KEY })
      const previous = queryClient.getQueryData<CliTokenItem[]>(QUERY_KEY)
      if (previous) {
        queryClient.setQueryData<CliTokenItem[]>(
          QUERY_KEY,
          previous.filter((item) => item.id !== id),
        )
      }
      return { previous }
    },
    onError: (_err, _id, context) => {
      if (context?.previous) {
        queryClient.setQueryData(QUERY_KEY, context.previous)
      }
    },
    onSettled: () => {
      setConfirmingId(null)
      void queryClient.invalidateQueries({ queryKey: QUERY_KEY })
    },
  })

  return (
    <section className="soft-card mt-5 p-6 md:p-7" aria-labelledby="connected-devices-heading">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
        <div>
          <h2 id="connected-devices-heading" className="flex items-center gap-2 text-sm font-semibold text-ink-muted">
            <Terminal size={15} aria-hidden="true" className="text-ember" />
            <span>CLI devices &amp; access tokens</span>
          </h2>
          <p className="mt-1.5 max-w-xl text-sm text-ink-soft">
            Machines authorized via <code className="rounded bg-app px-1.5 py-0.5 font-mono text-xs text-ink">resumer login</code>, and access tokens created on the{" "}
            <a href="/mcp#access-token" className="font-semibold text-ink underline underline-offset-4 hover:text-ember">MCP page</a> for agents on other machines.
          </p>
        </div>

        <a
          href={AGENTS_SITE_URL}
          target="_blank"
          rel="noopener noreferrer"
          className="inline-flex h-9 shrink-0 items-center gap-1.5 self-start rounded-md border border-line-strong bg-paper px-3 text-xs font-semibold text-ink transition-colors hover:border-ember/50 hover:text-ember"
        >
          <span>CLI &amp; agent setup</span>
          <ExternalLink size={12} aria-hidden="true" />
        </a>
      </div>

      {isPending ? (
        <p className="mt-5 flex items-center gap-2 text-sm text-ink-muted">
          <Loader2 size={14} className="animate-spin text-ember" aria-hidden="true" />
          <span>Loading connected devices…</span>
        </p>
      ) : isError ? (
        <div className="mt-5 flex items-center justify-between gap-3 rounded-md border border-line bg-app/70 px-4 py-3 text-sm">
          <span className="flex items-center gap-2 text-ink-muted">
            <AlertTriangle size={15} className="text-amber-600 dark:text-amber-400" aria-hidden="true" />
            Couldn&apos;t load connected CLI devices.
          </span>
          <button
            type="button"
            onClick={() => void refetch()}
            className="cursor-pointer font-semibold text-ember underline underline-offset-4"
          >
            Try again
          </button>
        </div>
      ) : !tokens || tokens.length === 0 ? (
        <div className="mt-5 rounded-md border border-dashed border-line-strong bg-app/50 px-4 py-5 text-sm text-ink-muted">
          No CLI devices connected yet. Run{" "}
          <code className="rounded bg-paper px-1.5 py-0.5 font-mono text-xs font-semibold text-ink">
            resumer login
          </code>{" "}
          in your terminal to link a machine.
        </div>
      ) : (
        <ul className="mt-5 divide-y divide-line overflow-hidden rounded-md border border-line bg-app/40">
          {tokens.map((token) => {
            const isAccessToken = token.client_name === ACCESS_TOKEN_CLIENT
            const isConfirming = confirmingId === token.id
            const isRevokingThis =
              revokeMutation.isPending && revokeMutation.variables === token.id

            return (
              <li
                key={token.id}
                className="flex flex-col gap-3 px-4 py-3.5 sm:flex-row sm:items-center sm:justify-between"
              >
                <div className="flex min-w-0 items-start gap-3">
                  <span className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-md border border-line bg-paper text-ink-soft">
                    {isAccessToken ? <KeyRound size={15} aria-hidden="true" /> : <Laptop size={15} aria-hidden="true" />}
                  </span>
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="truncate text-sm font-bold text-ink">
                        {token.name || token.client_name || "CLI Device"}
                      </span>
                      <span className="rounded border border-line bg-paper px-1.5 py-0.5 font-mono text-[11px] font-semibold text-ink-soft">
                        {isAccessToken ? "Access token" : formatPlatform(token.platform)}
                      </span>
                      <code className="rounded border border-line bg-paper px-1.5 py-0.5 font-mono text-[11px] text-ink-muted">
                        {token.token_prefix}…
                      </code>
                    </div>
                    <p className="mt-1 text-xs text-ink-muted">
                      {isAccessToken ? "Created" : "Connected"} {formatDate(token.created_at)}
                      <span className="mx-1.5 text-ink-faint" aria-hidden="true">·</span>
                      Last used: {formatDate(token.last_used_at)}
                    </p>
                  </div>
                </div>

                <div className="flex shrink-0 items-center gap-2 self-end sm:self-auto">
                  {isConfirming ? (
                    <>
                      <button
                        type="button"
                        disabled={isRevokingThis}
                        onClick={() => revokeMutation.mutate(token.id)}
                        className="inline-flex h-8 cursor-pointer items-center gap-1.5 rounded-md bg-red-600 px-3 text-xs font-semibold text-white transition-colors hover:bg-red-700 disabled:opacity-60"
                      >
                        {isRevokingThis ? (
                          <Loader2 size={12} className="animate-spin" aria-hidden="true" />
                        ) : (
                          <Trash2 size={12} aria-hidden="true" />
                        )}
                        <span>{isRevokingThis ? "Revoking…" : "Confirm revoke"}</span>
                      </button>
                      <button
                        type="button"
                        disabled={isRevokingThis}
                        onClick={() => setConfirmingId(null)}
                        className="inline-flex h-8 cursor-pointer items-center rounded-md border border-line-strong bg-paper px-2.5 text-xs font-semibold text-ink-muted hover:text-ink"
                      >
                        Cancel
                      </button>
                    </>
                  ) : (
                    <button
                      type="button"
                      disabled={revokeMutation.isPending}
                      onClick={() => setConfirmingId(token.id)}
                      className="inline-flex h-8 cursor-pointer items-center gap-1.5 rounded-md border border-line-strong bg-paper px-3 text-xs font-semibold text-ink transition-colors hover:border-red-500/50 hover:text-red-600 disabled:opacity-60"
                    >
                      <Trash2 size={12} aria-hidden="true" />
                      <span>Revoke</span>
                    </button>
                  )}
                </div>
              </li>
            )
          })}
        </ul>
      )}

      {revokeMutation.isError && (
        <p role="alert" className="mt-3 text-xs font-semibold text-red-600 dark:text-red-400">
          Couldn&apos;t revoke this device token. Please try again.
        </p>
      )}
    </section>
  )
}
