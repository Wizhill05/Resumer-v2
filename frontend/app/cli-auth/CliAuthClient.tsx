"use client"

import { useEffect, useState, type FormEvent } from "react"
import Link from "next/link"
import { useRouter } from "next/navigation"
import { useMutation, useQuery } from "@tanstack/react-query"
import {
  AlertTriangle,
  CheckCircle2,
  Clock,
  Laptop,
  Loader2,
  ShieldCheck,
  Terminal,
  XCircle,
} from "lucide-react"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"

interface DeviceInspectResponse {
  user_code: string
  client_name: string
  device_name: string | null
  platform: string | null
  cli_version: string | null
  status: "pending" | "approved" | "denied" | "expired" | "consumed" | string
  created_at: string
  expires_at: string
}

class CliAuthApiError extends Error {
  status: number
  code: string
  currentStatus?: string

  constructor(status: number, code: string, message: string, currentStatus?: string) {
    super(message)
    this.status = status
    this.code = code
    this.currentStatus = currentStatus
  }
}

export function normalizeCliUserCode(raw: string): string {
  const cleaned = raw.toUpperCase().replace(/[^A-Z0-9]/g, "")
  if (cleaned.length === 8) {
    return `${cleaned.slice(0, 4)}-${cleaned.slice(4)}`
  }
  return cleaned
}

function formatPlatform(platform: string | null): string {
  if (!platform) return "Unknown OS"
  const p = platform.toLowerCase()
  if (p === "darwin") return "macOS (darwin)"
  if (p === "linux") return "Linux"
  if (p === "win32" || p === "windows") return "Windows"
  return platform
}

function formatCountdown(seconds: number): string {
  if (seconds <= 0) return "Expired"
  const mins = Math.floor(seconds / 60)
  const secs = seconds % 60
  if (mins > 0) return `${mins}m ${String(secs).padStart(2, "0")}s`
  return `${secs}s`
}

async function parseErrorDetail(res: Response): Promise<{
  code: string
  message: string
  currentStatus?: string
}> {
  try {
    const body = (await res.json()) as {
      detail?: { code?: string; message?: string; status?: string } | string
      code?: string
      message?: string
      error?: string
    }
    const detail = body.detail
    if (detail && typeof detail === "object") {
      return {
        code: detail.code || `http_${res.status}`,
        message: detail.message || `Request failed (${res.status}).`,
        currentStatus: detail.status,
      }
    }
    if (typeof detail === "string") {
      return { code: `http_${res.status}`, message: detail }
    }
    return {
      code: body.code || `http_${res.status}`,
      message: body.message || body.error || `Request failed (${res.status}).`,
    }
  } catch {
    return { code: `http_${res.status}`, message: `Request failed (${res.status}).` }
  }
}

async function inspectDeviceCode(code: string): Promise<DeviceInspectResponse> {
  const res = await fetch(`/api/backend/cli-auth/device/${encodeURIComponent(code)}`, {
    cache: "no-store",
  })
  if (!res.ok) {
    const err = await parseErrorDetail(res)
    throw new CliAuthApiError(res.status, err.code, err.message, err.currentStatus)
  }
  return (await res.json()) as DeviceInspectResponse
}

async function submitDeviceDecision(params: {
  user_code: string
  decision: "approve" | "deny"
}): Promise<{ status: "approved" | "denied" }> {
  const res = await fetch("/api/backend/cli-auth/approve", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(params),
  })
  if (!res.ok) {
    const err = await parseErrorDetail(res)
    throw new CliAuthApiError(res.status, err.code, err.message, err.currentStatus)
  }
  return (await res.json()) as { status: "approved" | "denied" }
}

export function CliAuthClient({
  initialCode,
  userEmail,
}: {
  initialCode: string
  userEmail: string
}) {
  const router = useRouter()
  const [submittedCode, setSubmittedCode] = useState<string>(() =>
    initialCode ? normalizeCliUserCode(initialCode) : "",
  )
  const [manualInput, setManualInput] = useState<string>(() =>
    initialCode ? normalizeCliUserCode(initialCode) : "",
  )
  const [inputError, setInputError] = useState<string | null>(null)
  const [decisionState, setDecisionState] = useState<
    | null
    | { kind: "approved"; device: DeviceInspectResponse }
    | { kind: "denied"; device: DeviceInspectResponse }
    | { kind: "expired" }
    | { kind: "already_decided"; currentStatus?: string }
  >(null)
  const [nowMs, setNowMs] = useState<number>(() => Date.now())

  const deviceQuery = useQuery({
    queryKey: ["cli-auth-device", submittedCode],
    queryFn: () => inspectDeviceCode(submittedCode),
    enabled: submittedCode.length > 0,
    retry: false,
    refetchOnWindowFocus: false,
  })

  const device = deviceQuery.data

  useEffect(() => {
    if (!device || device.status !== "pending") return
    const id = setInterval(() => {
      setNowMs(Date.now())
    }, 1000)
    return () => clearInterval(id)
  }, [device])

  const decisionMutation = useMutation({
    mutationFn: submitDeviceDecision,
    onSuccess: (res) => {
      if (!device) return
      setDecisionState({ kind: res.status, device })
    },
    onError: (err) => {
      if (err instanceof CliAuthApiError) {
        if (err.code === "expired" || err.status === 410) {
          setDecisionState({ kind: "expired" })
          return
        }
        if (err.code === "already_decided" || err.status === 409) {
          setDecisionState({ kind: "already_decided", currentStatus: err.currentStatus })
          return
        }
      }
    },
  })

  const handleManualSubmit = (e: FormEvent) => {
    e.preventDefault()
    const normalized = normalizeCliUserCode(manualInput)
    const strippedLen = normalized.replace(/-/g, "").length
    if (strippedLen !== 8) {
      setInputError("Enter the 8-character code shown in your terminal (e.g. BCDF-GHJK).")
      return
    }
    setInputError(null)
    setDecisionState(null)
    decisionMutation.reset()
    setManualInput(normalized)
    setSubmittedCode(normalized)
    router.replace(`/cli-auth?code=${encodeURIComponent(normalized)}`, { scroll: false })
  }

  const handleResetCode = () => {
    setSubmittedCode("")
    setDecisionState(null)
    setInputError(null)
    decisionMutation.reset()
    router.replace("/cli-auth", { scroll: false })
  }

  // Compute live expiry seconds for pending codes
  const expiresAtMs = device ? Date.parse(device.expires_at) : NaN
  const remainingSeconds = Number.isFinite(expiresAtMs)
    ? Math.max(0, Math.ceil((expiresAtMs - nowMs) / 1000))
    : null
  const isLocallyExpired =
    device?.status === "pending" && remainingSeconds !== null && remainingSeconds <= 0

  // 1. Approved confirmation
  if (decisionState?.kind === "approved") {
    return (
      <section className="soft-card p-6 sm:p-8" aria-live="polite">
        <div className="flex items-start gap-3.5">
          <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-ok/15 text-ok">
            <CheckCircle2 size={22} aria-hidden="true" />
          </span>
          <div>
            <h2 className="text-xl font-bold text-ink">
              Device connected — you can return to your terminal
            </h2>
            <p className="mt-1.5 text-sm leading-relaxed text-ink-muted">
              Authorized <strong className="text-ink">{decisionState.device.device_name || decisionState.device.client_name}</strong> ({formatPlatform(decisionState.device.platform)}) for <strong className="text-ink">{userEmail}</strong>.
            </p>
            <p className="mt-2 text-xs text-ink-muted">
              Your CLI will finish signing in automatically in a few seconds. You can safely close this window or manage connected tokens anytime.
            </p>
            <div className="mt-5 flex flex-wrap gap-3">
              <Link
                href="/account"
                className="inline-flex h-10 items-center rounded-md bg-ink px-4 text-sm font-semibold text-paper transition-colors hover:bg-ink/85"
              >
                Manage connected devices
              </Link>
              <Link
                href="/dashboard"
                className="inline-flex h-10 items-center rounded-md border border-line-strong px-4 text-sm font-semibold text-ink transition-colors hover:border-ink/40"
              >
                Open dashboard
              </Link>
            </div>
          </div>
        </div>
      </section>
    )
  }

  // 2. Denied confirmation
  if (decisionState?.kind === "denied") {
    return (
      <section className="soft-card p-6 sm:p-8" aria-live="polite">
        <div className="flex items-start gap-3.5">
          <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-red-500/10 text-red-600 dark:text-red-400">
            <XCircle size={22} aria-hidden="true" />
          </span>
          <div>
            <h2 className="text-xl font-bold text-ink">Login request denied</h2>
            <p className="mt-1.5 text-sm leading-relaxed text-ink-muted">
              Denied access for <strong className="text-ink">{decisionState.device.device_name || decisionState.device.client_name}</strong>. No token was created.
            </p>
            <div className="mt-5 flex flex-wrap gap-3">
              <Button variant="outline" onClick={handleResetCode}>
                Enter another code
              </Button>
              <Link
                href="/account"
                className="inline-flex h-9 items-center rounded-md px-3 text-sm font-semibold text-ink-muted hover:text-ink"
              >
                Go to account
              </Link>
            </div>
          </div>
        </div>
      </section>
    )
  }

  // 3. No code entered yet OR unknown code (404)
  const queryErr = deviceQuery.error instanceof CliAuthApiError ? deviceQuery.error : null
  const showManualForm = !submittedCode || (queryErr && queryErr.code === "unknown_code")

  if (showManualForm) {
    return (
      <section className="soft-card p-6 sm:p-8">
        <div className="flex items-center gap-2 text-xs font-mono font-bold uppercase tracking-wider text-ember">
          <Terminal size={14} aria-hidden="true" />
          <span>Device Verification</span>
        </div>
        <h2 className="mt-2 text-xl font-bold text-ink">Enter your terminal code</h2>
        <p className="mt-1.5 text-sm text-ink-muted">
          Run <code className="rounded bg-app px-1.5 py-0.5 font-mono text-xs text-ink">resumer login</code> in your terminal and enter the 8-character code displayed.
        </p>

        {queryErr?.code === "unknown_code" && (
          <div
            role="alert"
            className="mt-4 flex items-start gap-2.5 rounded-md border border-red-300 bg-red-50 px-3.5 py-3 text-sm text-red-900 dark:border-red-900/60 dark:bg-red-950/40 dark:text-red-200"
          >
            <AlertTriangle size={16} className="mt-0.5 shrink-0" aria-hidden="true" />
            <div>
              <p className="font-semibold">Code <span className="font-mono">{submittedCode}</span> was not found.</p>
              <p className="mt-0.5 text-xs opacity-90">Check the characters in your terminal and try again.</p>
            </div>
          </div>
        )}

        <form onSubmit={handleManualSubmit} className="mt-5 space-y-4">
          <div>
            <label htmlFor="cli-user-code" className="block text-xs font-semibold uppercase tracking-wider text-ink-muted">
              Device code
            </label>
            <Input
              id="cli-user-code"
              value={manualInput}
              onChange={(e) => {
                setManualInput(e.target.value.toUpperCase())
                if (inputError) setInputError(null)
              }}
              placeholder="BCDF-GHJK"
              autoComplete="off"
              autoCapitalize="characters"
              spellCheck={false}
              maxLength={12}
              className="mt-1.5 h-12 font-mono text-lg font-bold tracking-[0.2em] uppercase"
            />
            {inputError && (
              <p role="alert" className="mt-1.5 text-xs font-semibold text-red-600 dark:text-red-400">
                {inputError}
              </p>
            )}
          </div>

          <div className="flex items-center justify-between gap-3">
            <span className="text-xs text-ink-muted">
              Signed in as <strong className="text-ink">{userEmail}</strong>
            </span>
            <Button type="submit" className="cursor-pointer bg-ember text-white hover:bg-brand-orange-hover">
              Verify code
            </Button>
          </div>
        </form>
      </section>
    )
  }

  // 4. Loading state
  if (deviceQuery.isPending) {
    return (
      <section className="soft-card flex items-center justify-center gap-3 p-10 text-sm font-semibold text-ink-muted">
        <Loader2 size={18} className="animate-spin text-ember" aria-hidden="true" />
        <span>Looking up code <code className="font-mono text-ink">{submittedCode}</code>…</span>
      </section>
    )
  }

  // 5. Rate limited / Auth / Server error on lookup
  if (deviceQuery.isError) {
    const isRateLimited = queryErr?.code === "rate_limited" || queryErr?.status === 429
    const isAuthIssue = queryErr?.status === 401 || queryErr?.status === 403

    return (
      <section className="soft-card p-6 sm:p-8" role="alert">
        <div className="flex items-start gap-3">
          <AlertTriangle size={20} className="mt-0.5 shrink-0 text-amber-600 dark:text-amber-400" aria-hidden="true" />
          <div>
            <h2 className="text-lg font-bold text-ink">
              {isRateLimited
                ? "Too many code lookups"
                : isAuthIssue
                  ? "Web session required"
                  : "Couldn't verify login code"}
            </h2>
            <p className="mt-1 text-sm text-ink-muted">
              {isRateLimited
                ? "Too many invalid code lookups from your account. Wait a while and try again."
                : isAuthIssue
                  ? "Your browser session needs to be refreshed before approving a CLI device."
                  : queryErr?.message || "Could not reach the backend service."}
            </p>
            <div className="mt-4 flex flex-wrap gap-2.5">
              {isAuthIssue ? (
                <Button onClick={() => window.location.reload()}>Refresh page</Button>
              ) : (
                <Button onClick={() => void deviceQuery.refetch()} variant="outline">
                  Try again
                </Button>
              )}
              <Button onClick={handleResetCode} variant="ghost">
                Enter another code
              </Button>
            </div>
          </div>
        </div>
      </section>
    )
  }

  if (!device) return null

  // 6. Expired (from GET status, live countdown, or 410 from POST)
  if (decisionState?.kind === "expired" || device.status === "expired" || isLocallyExpired) {
    return (
      <section className="soft-card p-6 sm:p-8" aria-live="polite">
        <div className="flex items-start gap-3.5">
          <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-amber-500/15 text-amber-600 dark:text-amber-400">
            <Clock size={20} aria-hidden="true" />
          </span>
          <div>
            <h2 className="text-xl font-bold text-ink">This login code has expired</h2>
            <p className="mt-1.5 text-sm leading-relaxed text-ink-muted">
              Code <code className="font-mono font-bold text-ink">{device.user_code}</code> is no longer valid. Run <code className="rounded bg-app px-1.5 py-0.5 font-mono text-xs text-ink">resumer login</code> in your terminal to generate a fresh code.
            </p>
            <div className="mt-5">
              <Button variant="outline" onClick={handleResetCode}>
                Enter a new code
              </Button>
            </div>
          </div>
        </div>
      </section>
    )
  }

  // 7. Already decided (approved / consumed / denied / 409)
  if (decisionState?.kind === "already_decided" || device.status !== "pending") {
    const resolvedStatus =
      decisionState?.kind === "already_decided"
        ? decisionState.currentStatus || device.status
        : device.status
    return (
      <section className="soft-card p-6 sm:p-8" aria-live="polite">
        <div className="flex items-start gap-3.5">
          <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-ink/10 text-ink">
            <ShieldCheck size={20} aria-hidden="true" />
          </span>
          <div>
            <h2 className="text-xl font-bold text-ink">Already decided</h2>
            <p className="mt-1.5 text-sm leading-relaxed text-ink-muted">
              Login request <code className="font-mono font-bold text-ink">{device.user_code}</code> has already been handled (status: <strong className="text-ink">{resolvedStatus}</strong>).
            </p>
            <div className="mt-5 flex flex-wrap gap-3">
              <Button variant="outline" onClick={handleResetCode}>
                Enter another code
              </Button>
              <Link
                href="/account"
                className="inline-flex h-9 items-center rounded-md px-3 text-sm font-semibold text-ink-muted hover:text-ink"
              >
                Connected devices
              </Link>
            </div>
          </div>
        </div>
      </section>
    )
  }

  // 8. Pending approval screen
  const approveErr =
    decisionMutation.error instanceof CliAuthApiError
      ? decisionMutation.error
      : decisionMutation.error
        ? new CliAuthApiError(500, "unknown", "Could not submit your decision. Please try again.")
        : null

  return (
    <section className="soft-card overflow-hidden">
      <div className="border-b border-line bg-app/60 px-6 py-5 sm:px-8">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <span className="inline-flex items-center gap-1.5 font-mono text-xs font-bold uppercase tracking-wider text-ember">
            <Laptop size={14} aria-hidden="true" />
            <span>Confirm CLI Login</span>
          </span>
          {remainingSeconds !== null && (
            <span className="inline-flex items-center gap-1.5 rounded border border-line bg-paper px-2.5 py-1 font-mono text-xs font-semibold text-ink-muted">
              <Clock size={12} aria-hidden="true" />
              <span>Expires in {formatCountdown(remainingSeconds)}</span>
            </span>
          )}
        </div>

        <div className="mt-4 flex flex-col items-center justify-center rounded-md border border-line-strong bg-paper py-5 text-center">
          <span className="text-[11px] font-semibold uppercase tracking-widest text-ink-muted">
            Verification code
          </span>
          <span className="mt-1 font-mono text-3xl font-black tracking-[0.22em] text-ink sm:text-4xl">
            {device.user_code}
          </span>
        </div>
      </div>

      <div className="p-6 sm:p-8">
        <p className="text-sm leading-relaxed text-ink-muted">
          Verify this code matches what is shown in your terminal before approving access for <strong className="text-ink">{userEmail}</strong>.
        </p>

        <dl className="mt-5 grid grid-cols-1 gap-3 rounded-md border border-line bg-app/60 p-4 text-sm sm:grid-cols-2">
          <div>
            <dt className="text-xs font-semibold text-ink-muted">Device name</dt>
            <dd className="mt-0.5 font-semibold text-ink">
              {device.device_name || "Unnamed device"}
            </dd>
          </div>
          <div>
            <dt className="text-xs font-semibold text-ink-muted">Platform</dt>
            <dd className="mt-0.5 font-semibold text-ink">
              {formatPlatform(device.platform)}
            </dd>
          </div>
          <div>
            <dt className="text-xs font-semibold text-ink-muted">Client</dt>
            <dd className="mt-0.5 font-mono text-xs font-semibold text-ink">
              {device.client_name}
            </dd>
          </div>
          <div>
            <dt className="text-xs font-semibold text-ink-muted">CLI version</dt>
            <dd className="mt-0.5 font-mono text-xs font-semibold text-ink">
              {device.cli_version ? `v${device.cli_version}` : "Unknown"}
            </dd>
          </div>
        </dl>

        {approveErr && (
          <div
            role="alert"
            className="mt-4 rounded-md border border-red-300 bg-red-50 px-3.5 py-2.5 text-xs font-semibold text-red-900 dark:border-red-900/60 dark:bg-red-950/40 dark:text-red-200"
          >
            {approveErr.message}
          </div>
        )}

        <div className="mt-6 flex flex-col-reverse gap-3 sm:flex-row sm:items-center sm:justify-between">
          <button
            type="button"
            onClick={handleResetCode}
            disabled={decisionMutation.isPending}
            className="cursor-pointer text-xs font-semibold text-ink-muted underline underline-offset-4 hover:text-ink disabled:opacity-50"
          >
            Use a different code
          </button>

          <div className="flex flex-col gap-2.5 sm:flex-row">
            <Button
              type="button"
              variant="outline"
              disabled={decisionMutation.isPending}
              onClick={() =>
                decisionMutation.mutate({ user_code: device.user_code, decision: "deny" })
              }
              className="h-10 cursor-pointer px-5 font-semibold"
            >
              {decisionMutation.isPending &&
              decisionMutation.variables?.decision === "deny" ? (
                <>
                  <Loader2 size={14} className="animate-spin" aria-hidden="true" />
                  Denying…
                </>
              ) : (
                "Deny"
              )}
            </Button>

            <Button
              type="button"
              disabled={decisionMutation.isPending}
              onClick={() =>
                decisionMutation.mutate({ user_code: device.user_code, decision: "approve" })
              }
              className="h-10 cursor-pointer bg-ember px-6 font-semibold text-white hover:bg-brand-orange-hover"
            >
              {decisionMutation.isPending &&
              decisionMutation.variables?.decision === "approve" ? (
                <>
                  <Loader2 size={14} className="animate-spin" aria-hidden="true" />
                  Approving…
                </>
              ) : (
                "Approve device"
              )}
            </Button>
          </div>
        </div>
      </div>
    </section>
  )
}
