import type { Metadata } from "next"
import { pageMetadata } from "@/lib/seo"
import Link from "next/link"
import { redirect } from "next/navigation"
import { TryClient } from "./TryClient"
import { LoginModal } from "@/components/LoginModal"
import { AuthErrorBanner } from "@/components/AuthErrorBanner"
import { auth } from "@/lib/auth"
import { FluidField } from "@/components/landing/FluidField"

export const metadata: Metadata = pageMetadata({
  title: "Free Resume Builder, No Sign-Up: Create an ATS Resume PDF",
  description:
    "Build a tailored, ATS-friendly resume in your browser. Import an old résumé PDF or type your experience, paste the job description, and download a one-page PDF. 5 free résumés a day.",
  path: "/try",
})

export default async function TryPage() {
  const session = await auth()
  if (session) redirect("/dashboard")

  return (
    <main className="app-surface flex h-screen h-[100dvh] max-h-[100dvh] flex-col overflow-hidden">
      {/* App nav */}
      <header className="relative flex shrink-0 items-center justify-between overflow-hidden border-b border-line px-4 py-2.5 md:px-6">
        <FluidField variant="banner" sheen={false} />
        <div className="relative flex min-w-0 items-center gap-2.5 md:gap-3">
          <Link href="/" className="resumer-mark text-base font-black tracking-tight text-[var(--fluid-ink)] md:text-lg">
            R<span className="normal-case">é</span>sumer
          </Link>
          <span aria-hidden="true" className="h-3.5 w-px bg-[var(--fluid-ink)]/20 dark:bg-white/25" />
          <h1 className="truncate text-xs font-semibold text-[var(--fluid-ink-soft)] md:text-sm dark:text-[#fff2ef]/80">
            Free resume builder
          </h1>
        </div>
        <div className="relative flex items-center gap-3">
          <span className="hidden text-xs text-[var(--fluid-ink-soft)] sm:block dark:text-[#fff2ef]/80">
            Sign in to save your data and résumé history
          </span>
          <LoginModal callbackUrl="/dashboard?importGuestDraft=1" returnTo="/try" />
        </div>
      </header>

      <AuthErrorBanner inline />

      {/* Full-height two-panel builder */}
      <div className="min-h-0 flex-1 overflow-hidden">
        <TryClient />
      </div>
    </main>
  )
}
