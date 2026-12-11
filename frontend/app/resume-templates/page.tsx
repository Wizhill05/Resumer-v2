import type { Metadata } from "next"
import Image from "next/image"
import Link from "next/link"
import { Check } from "lucide-react"
import { SessionNav } from "@/components/SessionNav"
import { Footer } from "@/components/Footer"
import { PageHero } from "@/components/PageHero"
import { TryCta } from "@/components/seo/TryCta"
import { ORGANIZATION_NODE, SITE_NAME, SITE_URL, jsonLd, pageMetadata } from "@/lib/seo"

const PATH = "/resume-templates"

export const metadata: Metadata = pageMetadata({
  title: "Free ATS-Friendly Resume Templates (One-Page PDF)",
  description:
    "Two free, single-column resume templates that applicant tracking systems read correctly. See real one-page samples, then build yours online as a PDF.",
  path: PATH,
})

const TEMPLATES = [
  {
    id: "personal-classic",
    name: "Personal Classic",
    image: "/images/templates/personal-classic-sample.webp",
    summary:
      "A serif layout in Computer Modern, the typeface of LaTeX résumés, with your name and title on the left and an icon contact row on the right.",
    bestFor: "Students, new grads and engineers who want the familiar academic look.",
    cta: "Build a resume with Personal Classic",
    details: [
      "Single column with ruled section headings",
      "Education and skills near the top by default",
      "Email, phone, LinkedIn and GitHub in the header, plus project links",
      "Used by guest mode, no account needed",
    ],
  },
  {
    id: "professional-sans",
    name: "Professional Sans",
    image: "/images/templates/professional-sans-sample.webp",
    summary:
      "A clean Arial layout with a centered contact header and wider margins. Experience comes first, so a long work history leads the page.",
    bestFor: "Experienced candidates whose work history should lead the page.",
    cta: "Start free, then sign in to switch to it",
    details: [
      "Single column, A4, Arial throughout",
      "Experience first, then projects, skills and education",
      "Role and company on separate lines for quick scanning",
      "Available after you sign in",
    ],
  },
] as const

const ATS_RULES = [
  { title: "One column", body: "Parsers read top to bottom. Sidebars and tables can scramble the order of your experience." },
  { title: "Real, selectable text", body: "Every word in the PDF is text, not an image, so the system can search it." },
  { title: "Standard headings", body: "Summary, Experience, Projects, Skills and Education, named the way an ATS expects." },
  { title: "No graphics to misread", body: "No skill bars, charts, photos or text boxes. Plain bullets and consistent dates." },
  { title: "One page", body: "Font size and spacing adjust so the strongest material fits on a single page." },
  { title: "Embedded fonts", body: "The PDF looks the same on the recruiter's screen as it does on yours." },
]

const structuredData = {
  "@context": "https://schema.org",
  "@graph": [
    ORGANIZATION_NODE,
    {
      "@type": "CollectionPage",
      "@id": `${SITE_URL}${PATH}#page`,
      url: `${SITE_URL}${PATH}`,
      name: "Free ATS-friendly resume templates",
      isPartOf: { "@id": `${SITE_URL}/#website` },
      mainEntity: {
        "@type": "ItemList",
        itemListElement: TEMPLATES.map((t, i) => ({
          "@type": "ListItem",
          position: i + 1,
          item: {
            "@type": "CreativeWork",
            url: `${SITE_URL}${PATH}#${t.id}`,
            name: `${t.name} resume template`,
            description: t.summary,
            image: `${SITE_URL}${t.image}`,
            isAccessibleForFree: true,
            creator: { "@id": `${SITE_URL}/#organization` },
          },
        })),
      },
    },
    {
      "@type": "BreadcrumbList",
      itemListElement: [
        { "@type": "ListItem", position: 1, name: SITE_NAME, item: SITE_URL },
        { "@type": "ListItem", position: 2, name: "Resume templates", item: `${SITE_URL}${PATH}` },
      ],
    },
  ],
}

export default function ResumeTemplatesPage() {
  return (
    <main className="app-surface flex min-h-screen flex-col">
      <script type="application/ld+json" dangerouslySetInnerHTML={jsonLd(structuredData)} />
      <SessionNav />
      <PageHero
        title="Free ATS-friendly resume templates"
        subtitle="Two single-column templates that applicant tracking systems read correctly. The samples below are real one-page PDFs, made with a fictional candidate."
      />

      <div className="page-wrap flex-1">
        <div className="grid gap-10 md:grid-cols-2 md:gap-8 lg:gap-12">
          {TEMPLATES.map((t) => (
            <article key={t.id} id={t.id} className="flex scroll-mt-20 flex-col">
              <figure className="soft-card overflow-hidden p-2 sm:p-3">
                <Image
                  src={t.image}
                  alt={`${t.name} resume template: a one-page sample resume for a fictional AI infrastructure engineer`}
                  width={1000}
                  height={1414}
                  sizes="(min-width: 768px) 50vw, 100vw"
                  className="h-auto w-full rounded-[3px] border border-line bg-white"
                />
              </figure>
              <div className="mt-6 flex flex-1 flex-col">
                <h2 className="text-2xl font-black tracking-tight text-ink">{t.name}</h2>
                <p className="mt-2 leading-relaxed text-ink-soft">{t.summary}</p>
                <p className="mt-3 text-sm text-ink-muted">
                  <span className="font-semibold text-ink">Best for:</span> {t.bestFor}
                </p>
                <ul className="mt-4 space-y-2 text-sm text-ink-soft">
                  {t.details.map((d) => (
                    <li key={d} className="flex gap-2.5">
                      <Check size={16} strokeWidth={2} aria-hidden="true" className="mt-0.5 shrink-0 text-ember" />
                      <span>{d}</span>
                    </li>
                  ))}
                </ul>
                <div className="mt-6">
                  <Link
                    href="/try"
                    className="inline-flex items-center rounded-[4px] border border-line-strong bg-paper/70 px-3.5 py-2 text-sm font-semibold text-ink transition-colors hover:border-ink/30 hover:bg-paper"
                  >
                    {t.cta}
                  </Link>
                </div>
              </div>
            </article>
          ))}
        </div>

        <section aria-labelledby="ats-heading" className="mt-20 sm:mt-28">
          <p className="font-mono text-[11px] font-medium uppercase tracking-[0.18em] text-ink-muted">
            Why they pass
          </p>
          <h2 id="ats-heading" className="mt-3 text-balance text-2xl font-black tracking-tight text-ink sm:text-3xl">
            What makes a resume template ATS-friendly
          </h2>
          <p className="mt-3 max-w-2xl leading-relaxed text-ink-soft">
            Applicant tracking systems turn your PDF into plain fields before a recruiter searches them.
            Both templates follow the same rules, so nothing gets lost in that step.
          </p>
          <div className="mt-10 grid gap-x-10 gap-y-8 sm:grid-cols-2 lg:grid-cols-3">
            {ATS_RULES.map((rule, i) => (
              <div key={rule.title} className="flex gap-4">
                <span aria-hidden="true" className="w-7 shrink-0 font-light text-2xl leading-none text-ink/35">
                  {String(i + 1).padStart(2, "0")}
                </span>
                <div>
                  <h3 className="font-bold tracking-tight text-ink">{rule.title}</h3>
                  <p className="mt-1 text-sm leading-relaxed text-ink-soft">{rule.body}</p>
                </div>
              </div>
            ))}
          </div>
        </section>

        <section aria-labelledby="use-heading" className="mt-20 max-w-3xl sm:mt-28">
          <h2 id="use-heading" className="text-balance text-2xl font-black tracking-tight text-ink sm:text-3xl">
            How to fill in a template
          </h2>
          <div className="seo-prose mt-5">
            <ol>
              <li>
                <strong>Add your background once.</strong> Import up to five old résumé PDFs or type in your
                experience, projects and education.
              </li>
              <li>
                <strong>Paste the job description.</strong> Résumer chooses your most relevant work and rewrites the
                bullet points in the posting’s own words.{" "}
                <Link href="/tailor-resume-to-job-description">How tailoring works</Link>.
              </li>
              <li>
                <strong>Download the PDF.</strong> The layout adjusts font size and spacing so everything fits on
                one page.
              </li>
            </ol>
          </div>
        </section>

        <div className="mt-16 mb-6 sm:mt-20">
          <TryCta
            title="Fill in a template now"
            body="Guest mode is free with no sign-up: 5 résumés a day, each one tailored to the job you paste."
          />
        </div>
      </div>
      <Footer />
    </main>
  )
}
