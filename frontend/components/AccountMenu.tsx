"use client"

import { useEffect, useRef, useState, useSyncExternalStore } from "react"
import Link from "next/link"
import { useSession } from "next-auth/react"
import {
  User,
  Shield,
  Settings,
  LogOut,
  ChevronDown,
  Copy,
  Check,
} from "lucide-react"
import { signOutAction } from "@/app/actions"
import { clearResumePdfCache } from "@/lib/resume-pdf-cache"
import { LoginModal } from "@/components/LoginModal"
import { useIsAdmin } from "@/components/useIsAdmin"
import { Button } from "@/components/ui/button"
import { isAgentsSubdomain, mainOriginForAgentsHost } from "@/lib/agents-routing"

const noSubscribe = () => () => {}

/**
 * On agents.resumer.buzz, OAuth can't start (its callbacks are registered for
 * resumer.buzz), so "Sign in" opens the main site's login instead. The session
 * cookie is shared, so the agents page shows the account once signed in.
 */
function useMainSiteLogin(): string | null {
  return useSyncExternalStore(
    noSubscribe,
    () =>
      isAgentsSubdomain(window.location.hostname)
        ? `${mainOriginForAgentsHost(window.location.host, window.location.protocol)}/?login=1`
        : null,
    () => null,
  )
}

function initials(name?: string | null, email?: string | null) {
  if (name?.trim()) {
    return name
      .trim()
      .split(/\s+/)
      .slice(0, 2)
      .map((p) => p[0]?.toUpperCase())
      .join("")
  }
  if (email?.trim()) return email.trim()[0]?.toUpperCase() ?? "?"
  return "?"
}

function providerLabel(provider?: string) {
  if (provider === "github") return "GitHub"
  if (provider === "google") return "Google"
  return provider ? provider[0].toUpperCase() + provider.slice(1) : "OAuth"
}

export function AccountMenu({ signedIn = false }: { signedIn?: boolean } = {}) {
  const { data: session, status } = useSession()
  const isAdmin = useIsAdmin()
  const mainSiteLogin = useMainSiteLogin()
  const [open, setOpen] = useState(false)
  const [copied, setCopied] = useState(false)
  const rootRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!open) return
    const onPointerDown = (e: PointerEvent) => {
      if (rootRef.current && !rootRef.current.contains(e.target as Node)) {
        setOpen(false)
      }
    }
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false)
    }
    document.addEventListener("pointerdown", onPointerDown)
    document.addEventListener("keydown", onKeyDown)
    return () => {
      document.removeEventListener("pointerdown", onPointerDown)
      document.removeEventListener("keydown", onKeyDown)
    }
  }, [open ])

  if (status === "loading") {
    return (
      <div
        className="h-8 w-8 animate-pulse rounded-full border border-line bg-ink/5"
        aria-label="Loading account"
      />
    )
  }

  if (!session?.user && signedIn) {
    // The server already knows this visitor is signed in; keep /account
    // reachable even when the client session fetch failed or came back empty.
    return (
      <Link
        href="/account"
        aria-label="Account"
        title="Account"
        className="ml-1 flex h-8 w-8 items-center justify-center rounded-full border border-line bg-paper text-ink-muted transition-colors hover:border-ink/40 hover:bg-ink/5 hover:text-ink"
      >
        <Settings size={15} aria-hidden="true" />
      </Link>
    )
  }

  if (!session?.user) {
    if (mainSiteLogin) {
      return (
        <Button variant="default" size="sm" className="ml-1" onClick={() => window.location.assign(mainSiteLogin)}>
          Sign in
        </Button>
      )
    }
    return <LoginModal triggerClassName="ml-1" callbackUrl="/dashboard" />
  }

  const user = session.user
  const provider =
    (session as { provider?: string }).provider ??
    (user as { provider?: string }).provider
  const email = user.email ?? ""
  const name = user.name ?? "Account"

  const copyEmail = async () => {
    if (!email) return
    try {
      await navigator.clipboard.writeText(email)
      setCopied(true)
      setTimeout(() => setCopied(false), 1500)
    } catch {}
  }

  const menuLinks = [
    { href: "/account", label: "Manage account", icon: Settings },
    { href: "/profile", label: "Résumé profile", icon: User },
    // Admin entry is conditional: the overlay nav already lists Admin,
    // the dropdown only shows it to admins to avoid dead ends.
    ...(isAdmin ? [{ href: "/admin", label: "Admin", icon: Shield }] : []),
  ]

  return (
    <div ref={rootRef} className="relative ml-1">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-label="Account menu"
        title={email || name}
        className="flex cursor-pointer items-center gap-1 rounded-full border border-line bg-paper p-0.5 pr-1 transition-colors hover:border-ink/40 hover:bg-ink/5 dark:hover:border-ember/50 dark:hover:bg-ink/[0.06]"
      >
        {user.image ? (
          // Plain img: OAuth hosts are not in next/image remotePatterns
          <img
            src={user.image}
            alt=""
            width={28}
            height={28}
            referrerPolicy="no-referrer"
            className="h-7 w-7 rounded-full object-cover"
          />
        ) : (
          <span
            aria-hidden="true"
            className="flex h-7 w-7 items-center justify-center rounded-full bg-[#ff4e26] text-[11px] font-bold text-white"
          >
            {initials(user.name, user.email)}
          </span>
        )}
        <ChevronDown
          size={14}
          className={`text-ink-muted transition-transform ${open ? "rotate-180" : ""}`}
        />
      </button>

      {open && (
        <div
          role="menu"
          aria-label="Account"
          className="absolute top-full right-0 z-50 mt-2 w-72 border border-line-strong bg-paper shadow-soft rounded-md"
        >
          {/* Identity header */}
          <div className="flex items-start gap-3 border-b border-line p-3.5">
            {user.image ? (
              <img
                src={user.image}
                alt=""
                width={40}
                height={40}
                referrerPolicy="no-referrer"
                className="h-10 w-10 shrink-0 rounded-full border border-line object-cover"
              />
            ) : (
              <span
                aria-hidden="true"
                className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-[#ff4e26] text-sm font-bold text-white"
              >
                {initials(user.name, user.email)}
              </span>
            )}
            <div className="min-w-0 flex-1">
              <p className="truncate text-sm font-bold text-ink">
                {name}
              </p>
              {email ? (
                <div className="mt-0.5 flex items-start gap-1">
                  <p
                    className="min-w-0 flex-1 text-xs font-semibold break-all text-ink-muted select-all"
                    title={email}
                  >
                    {email}
                  </p>
                  <button
                    type="button"
                    onClick={copyEmail}
                    aria-label="Copy email"
                    title="Copy email"
                    className="shrink-0 cursor-pointer p-0.5 text-ink-faint transition-colors hover:text-ink"
                  >
                    {copied ? <Check size={13} /> : <Copy size={13} />}
                  </button>
                </div>
              ) : null}
              <span className="mt-1.5 inline-block border border-line px-1.5 py-0.5 text-[10px] font-bold text-ink-muted rounded-md">
                {providerLabel(provider)}
              </span>
            </div>
          </div>

          {/* Links */}
          <div className="p-1.5">
            {menuLinks.map((link) => {
              const Icon = link.icon
              return (
                <Link
                  key={link.href + link.label}
                  href={link.href}
                  role="menuitem"
                  onClick={() => setOpen(false)}
                  className="flex items-center gap-2.5 px-2.5 py-2 text-sm font-bold text-ink transition-colors hover:bg-ink/5 hover:text-ink dark:hover:bg-ink/[0.06] dark:hover:text-white"
                >
                  <Icon size={15} className="text-ink-faint" />
                  {link.label}
                </Link>
              )
            })}
          </div>

          {/* Sign out */}
          <div className="border-t border-line p-1.5">
            <form action={signOutAction} onSubmit={() => { void clearResumePdfCache() }}>
              <button
                type="submit"
                role="menuitem"
                className="flex w-full cursor-pointer items-center gap-2.5 px-2.5 py-2 text-sm font-bold text-red-600 transition-colors hover:bg-red-50 dark:text-red-400 dark:hover:bg-red-950/30"
              >
                <LogOut size={15} />
                Sign out
              </button>
            </form>
          </div>
        </div>
      )}
    </div>
  )
}
