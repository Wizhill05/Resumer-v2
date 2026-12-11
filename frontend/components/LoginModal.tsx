"use client"

import { useState, useEffect, useSyncExternalStore } from "react"
import { createPortal } from "react-dom"
import { signInGithub, signInGoogle } from "@/app/actions"
import { authErrorMessage } from "@/lib/auth-errors"
import { Button } from "@/components/ui/button"
import { EmailAuthForm } from "@/components/EmailAuthForm"
import { X } from "lucide-react"

function readAuthError(): string | null {
  try {
    const params = new URLSearchParams(window.location.search)
    return authErrorMessage(params.get("auth_error"), params.get("provider"))
  } catch {
    return null
  }
}

function useAuthError(): string | null {
  return useSyncExternalStore(() => () => {}, readAuthError, () => null)
}

export function LoginModal({
  triggerClassName,
  callbackUrl = "/dashboard",
  returnTo,
  openFromQuery = false,
  children,
}: {
  triggerClassName?: string
  callbackUrl?: string
  /** Page to come back to if sign-in fails or is cancelled. Defaults to the homepage. */
  returnTo?: string
  /** Open on load when the URL has ?login=1 (agents.resumer.buzz links here to sign in). */
  openFromQuery?: boolean
  /** Custom trigger; when provided, triggerClassName styles the button. */
  children?: React.ReactNode
}) {
  const [open, setOpen] = useState(false)
  const [showEmail, setShowEmail] = useState(false)
  const authError = useAuthError()

  const handleClose = () => {
    setOpen(false)
    setShowEmail(false)
  }

  useEffect(() => {
    if (!openFromQuery) return
    const url = new URL(window.location.href)
    if (url.searchParams.get("login") !== "1") return
    url.searchParams.delete("login")
    window.history.replaceState(window.history.state, "", url.pathname + url.search + url.hash)
    // eslint-disable-next-line react-hooks/set-state-in-effect -- one-off open from the URL
    setOpen(true)
  }, [openFromQuery])

  // Close on Escape key
  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setOpen(false)
        setShowEmail(false)
      }
    }
    window.addEventListener("keydown", handler)
    return () => window.removeEventListener("keydown", handler)
  }, [])

  // Lock body scroll when open
  useEffect(() => {
    document.body.style.overflow = open ? "hidden" : ""
    return () => { document.body.style.overflow = "" }
  }, [open])

  return (
    <>
      {children ? (
        <button
          type="button"
          onClick={() => setOpen(true)}
          className={triggerClassName}
        >
          {children}
        </button>
      ) : (
        <Button
          variant="default"
          size="sm"
          onClick={() => setOpen(true)}
          className={triggerClassName}
        >
          Sign in
        </Button>
      )}

      {open && typeof document !== "undefined" && createPortal(
        <div
          className="fixed inset-0 z-50 flex items-center justify-center px-4"
          role="dialog"
          aria-modal="true"
          aria-label="Login"
        >
          {/* Backdrop */}
          <div
            className="absolute inset-0 bg-[rgb(35_10_4/38%)] dark:bg-black/60"
            onClick={handleClose}
          />

          {/* Modal */}
          <div className="relative z-10 flex max-h-[calc(100dvh-2rem)] w-full max-w-lg flex-col border border-line-strong bg-paper shadow-soft rounded-md">
            {/* Close: lives outside the scroll area so it is always reachable */}
            <button
              onClick={handleClose}
              className="absolute top-3 right-3 z-10 p-1 hover:bg-ink/5 rounded transition-colors cursor-pointer"
              aria-label="Close"
            >
              <X size={18} />
            </button>

            <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain p-6 sm:p-8 md:p-10">

            {/* Header */}
            <div className="mb-8">
              <div className="resumer-mark px-3 py-1 text-lg font-bold mb-4">
                <span className="text-xl font-bold tracking-tight">R<span className="normal-case">é</span>sumer</span>
              </div>
              <h2 className="text-3xl font-bold leading-tight tracking-[-0.03em] md:text-4xl dark:text-white">
                Sign in to continue
              </h2>
              <p className="mt-2 text-base font-semibold text-ink-muted">
                Choose a provider to get started
              </p>
              {authError && (
                <p role="alert" className="mt-3 text-sm font-semibold text-red-600 dark:text-red-400">
                  {authError}
                </p>
              )}
            </div>

            {/* Login options */}
            {!showEmail ? (
              <>
                <div className="flex flex-col gap-3">
                  <form action={signInGithub}>
                    <input type="hidden" name="callbackUrl" value={callbackUrl} />
                    {returnTo && <input type="hidden" name="returnTo" value={returnTo} />}
                    <button
                      type="submit"
                      className="flex min-h-14 w-full items-center gap-3 border border-line-strong bg-paper px-5 py-4 text-left text-base font-bold dark:text-ink transition-colors hover:bg-ink/5 dark:hover:bg-ink/10 active:bg-ink/5 dark:active:bg-ink/10 cursor-pointer rounded-md"
                    >
                      {/* GitHub icon */}
                      <svg width="20" height="20" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
                        <path d="M12 2C6.477 2 2 6.484 2 12.017c0 4.425 2.865 8.18 6.839 9.504.5.092.682-.217.682-.483 0-.237-.008-.868-.013-1.703-2.782.605-3.369-1.343-3.369-1.343-.454-1.158-1.11-1.466-1.11-1.466-.908-.62.069-.608.069-.608 1.003.07 1.531 1.032 1.531 1.032.892 1.53 2.341 1.088 2.91.832.092-.647.35-1.088.636-1.338-2.22-.253-4.555-1.113-4.555-4.951 0-1.093.39-1.988 1.029-2.688-.103-.253-.446-1.272.098-2.65 0 0 .84-.27 2.75 1.026A9.564 9.564 0 0112 6.844c.85.004 1.705.115 2.504.337 1.909-1.296 2.747-1.027 2.747-1.027.546 1.379.202 2.398.1 2.651.64.7 1.028 1.595 1.028 2.688 0 3.848-2.339 4.695-4.566 4.943.359.309.678.92.678 1.855 0 1.338-.012 2.419-.012 2.747 0 .268.18.58.688.482A10.019 10.019 0 0022 12.017C22 6.484 17.522 2 12 2z" />
                      </svg>
                      Continue with GitHub
                    </button>
                  </form>

                  <form action={signInGoogle}>
                    <input type="hidden" name="callbackUrl" value={callbackUrl} />
                    {returnTo && <input type="hidden" name="returnTo" value={returnTo} />}
                    <button
                      type="submit"
                      className="flex min-h-14 w-full items-center gap-3 border border-line-strong bg-paper px-5 py-4 text-left text-base font-bold dark:text-ink transition-colors hover:bg-ink/5 dark:hover:bg-ink/10 active:bg-ink/5 dark:active:bg-ink/10 cursor-pointer rounded-md"
                    >
                      {/* Google icon */}
                      <svg width="20" height="20" viewBox="0 0 24 24" aria-hidden="true">
                        <path d="M22.56 12.25c0-.78-.07-1.53-.2-2.25H12v4.26h5.92c-.26 1.37-1.04 2.53-2.21 3.31v2.77h3.57c2.08-1.92 3.28-4.74 3.28-8.09z" fill="#4285F4"/>
                        <path d="M12 23c2.97 0 5.46-.98 7.28-2.66l-3.57-2.77c-.98.66-2.23 1.06-3.71 1.06-2.86 0-5.29-1.93-6.16-4.53H2.18v2.84C3.99 20.53 7.7 23 12 23z" fill="#34A853"/>
                        <path d="M5.84 14.09c-.22-.66-.35-1.36-.35-2.09s.13-1.43.35-2.09V7.07H2.18C1.43 8.55 1 10.22 1 12s.43 3.45 1.18 4.93l2.85-2.22.81-.62z" fill="#FBBC05"/>
                        <path d="M12 5.38c1.62 0 3.06.56 4.21 1.64l3.15-3.15C17.45 2.09 14.97 1 12 1 7.7 1 3.99 3.47 2.18 7.07l3.66 2.84c.87-2.6 3.3-4.53 6.16-4.53z" fill="#EA4335"/>
                      </svg>
                      Continue with Google
                    </button>
                  </form>
                </div>

                <div className="mt-4 text-center">
                  <button
                    type="button"
                    onClick={() => setShowEmail(true)}
                    className="text-xs font-bold text-ink-muted hover:text-ink underline underline-offset-4 transition-colors cursor-pointer"
                  >
                    Use email instead
                  </button>
                </div>
              </>
            ) : (
              <EmailAuthForm
                callbackUrl={callbackUrl}
                onBack={() => setShowEmail(false)}
              />
            )}

            <p className="mt-6 text-center text-sm font-semibold text-ink-faint">
              Free beta. 5 generations per day.
            </p>
            </div>
          </div>
        </div>,
        document.body
      )}
    </>
  )
}
