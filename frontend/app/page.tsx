import { auth } from "@/lib/auth"
import { redirect } from "next/navigation"
import { AuthErrorBanner } from "@/components/AuthErrorBanner"
import { HeroSection } from "@/components/landing/HeroSection"
import { StoryOverture } from "@/components/landing/StoryOverture"
import { StoryJourney } from "@/components/landing/StoryJourney"
import { StoryTransformation } from "@/components/landing/StoryTransformation"
import { AgentSection } from "@/components/landing/AgentSection"
import { StoryClosing } from "@/components/landing/StoryClosing"
import { Footer } from "@/components/Footer"
import { FaqSection, HOME_FAQS } from "@/components/landing/FaqSection"
import type { Metadata } from "next"
import { HOME_DESCRIPTION, HOME_TITLE, SITE_NAME, SITE_URL, jsonLd, pageMetadata } from "@/lib/seo"

export const metadata: Metadata = pageMetadata({
  title: `${HOME_TITLE} | ${SITE_NAME}`,
  absoluteTitle: true,
  description: HOME_DESCRIPTION,
  path: "/",
})

const structuredData = {
  "@context": "https://schema.org",
  "@graph": [
    {
      "@type": "Organization",
      "@id": `${SITE_URL}/#organization`,
      name: SITE_NAME,
      alternateName: ["Resumer", "resumer.buzz"],
      url: SITE_URL,
      logo: `${SITE_URL}/resumer-icon-512.png`,
      sameAs: ["https://github.com/Wizhill05/Resumer-v2"],
    },
    {
      "@type": "WebSite",
      "@id": `${SITE_URL}/#website`,
      name: SITE_NAME,
      alternateName: "Resumer",
      url: SITE_URL,
      publisher: { "@id": `${SITE_URL}/#organization` },
      inLanguage: "en",
    },
    {
      "@type": "WebApplication",
      "@id": `${SITE_URL}/#app`,
      name: `${SITE_NAME} AI Resume Builder`,
      url: SITE_URL,
      description: HOME_DESCRIPTION,
      applicationCategory: "BusinessApplication",
      operatingSystem: "Any (web browser)",
      browserRequirements: "Requires JavaScript",
      offers: { "@type": "Offer", price: "0", priceCurrency: "USD" },
      featureList: [
        "Tailors your resume to a job description",
        "ATS-friendly one-page PDF export",
        "Import an existing resume PDF",
        "Free guest mode with no sign-up",
        "MCP server for AI coding agents",
      ],
      publisher: { "@id": `${SITE_URL}/#organization` },
    },
    {
      "@type": "FAQPage",
      "@id": `${SITE_URL}/#faq`,
      mainEntity: HOME_FAQS.map((faq) => ({
        "@type": "Question",
        name: faq.q,
        acceptedAnswer: { "@type": "Answer", text: faq.a },
      })),
    },
  ],
}

export default async function Home() {
  const session = await auth()

  if (session) {
    redirect("/dashboard")
  }

  return (
    <main className="relative flex min-h-screen flex-1 flex-col overflow-x-clip bg-white text-[var(--fluid-ink)] dark:bg-[#18181b]">
      <script type="application/ld+json" dangerouslySetInnerHTML={jsonLd(structuredData)} />
      <AuthErrorBanner />
      <HeroSection />
      <div id="how-it-works" className="scroll-mt-16">
        <StoryOverture />
      </div>
      <section className="relative overflow-hidden px-5 py-20 sm:py-28 lg:py-32">
        <div className="mx-auto max-w-6xl">
          <div className="grid grid-cols-1 items-start gap-16 lg:grid-cols-2 lg:gap-14 xl:gap-20">
            <StoryJourney />
            <StoryTransformation />
          </div>
        </div>
      </section>
      <AgentSection />
      <FaqSection />
      <StoryClosing />
      <Footer variant="landing" />
    </main>
  )
}
