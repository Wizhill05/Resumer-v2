import type { Metadata } from "next"
import { auth } from "@/lib/auth"
import { Nav } from "@/components/Nav"
import { Footer } from "@/components/Footer"
import { PageHero } from "@/components/PageHero"
import { CliAuthClient, normalizeCliUserCode } from "./CliAuthClient"
import { CliAuthSignInCard } from "./CliAuthSignInCard"

export const metadata: Metadata = {
  title: "Connect CLI Device",
  robots: { index: false, follow: false },
  referrer: "no-referrer",
}

export default async function CliAuthPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>
}) {
  const params = await searchParams
  const rawCode = typeof params.code === "string" ? params.code.trim() : ""
  const initialCode = rawCode ? normalizeCliUserCode(rawCode) : ""
  const callbackUrl = initialCode
    ? `/cli-auth?code=${encodeURIComponent(initialCode)}`
    : "/cli-auth"

  const session = await auth()
  if (!session?.user?.email) {
    return <CliAuthSignInCard callbackUrl={callbackUrl} initialCode={initialCode} />
  }

  return (
    <main className="app-surface flex flex-1 flex-col">
      <Nav signedIn />
      <PageHero
        narrow
        title="Connect CLI device"
        subtitle="Authorize the resumer CLI on your machine to sync profiles, résumés, and cloud builds."
      />
      <div className="page-wrap flex-1">
        <div className="mx-auto max-w-xl">
          <CliAuthClient initialCode={initialCode} userEmail={session.user.email} />
        </div>
      </div>
      <Footer />
    </main>
  )
}
