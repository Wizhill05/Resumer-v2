import Link from "next/link"
import { Plus } from "lucide-react"
import { AGENTS_SITE_URL } from "@/lib/seo"

interface Faq {
  q: string
  /** Plain-text answer, also used for the FAQPage structured data. */
  a: string
  /** Optional link appended to the visible answer. */
  link?: { href: string; label: string }
}

export const HOME_FAQS: Faq[] = [
  {
    q: "How do I create a resume with Résumer?",
    a: "Open the free builder, import an old résumé PDF or type in your experience, education and projects, then paste the job description you are applying for. Résumer picks your most relevant work, rewrites it in the job's own language and gives you a one-page PDF to download.",
    link: { href: "/try", label: "Start building your resume" },
  },
  {
    q: "Is Résumer free? Do I need an account?",
    a: "It's free, and you don't need an account. Guest mode lets you create 5 résumés a day. Signing in with Google or GitHub keeps your profile and résumé history, so you don't retype your background for the next application.",
  },
  {
    q: "What is an ATS-friendly resume?",
    a: "Most companies run applications through an applicant tracking system (ATS) that splits your résumé into fields and searches it for keywords. An ATS-friendly résumé uses a single-column layout, standard section headings, real selectable text and the keywords from the job post. Every PDF Résumer exports follows those rules.",
  },
  {
    q: "Can it tailor my resume to a specific job description?",
    a: "That's the main thing it does. Paste the job post and Résumer chooses which experience and projects to show, rewrites your bullet points with the job's keywords and quantified results, and fits everything on one page. It works only from the background you give it.",
    link: { href: "/tailor-resume-to-job-description", label: "How to tailor a resume to a job description" },
  },
  {
    q: "Which resume templates can I use?",
    a: "Two single-column, ATS-safe layouts: Personal Classic, a serif design with an icon contact row, and Professional Sans, a compact Arial design with a centered header. Guest mode uses Personal Classic; sign in to switch templates and reorder sections. Both fit on one page.",
    link: { href: "/resume-templates", label: "See both resume templates" },
  },
  {
    q: "Can my AI agent build résumés for me?",
    a: "Yes. Run uvx agent-resumer setup once to install the local stdio MCP server and bundled skills for Claude Code, Codex, Cursor, OpenCode, or Antigravity. Your agent writes drafts using its own model with zero quota, while Résumer enforces 1-page ATS layout and optional cloud sync.",
    link: { href: AGENTS_SITE_URL, label: "Set up your agent" },
  },
  {
    q: "What happens to my data?",
    a: "Guest drafts stay in your browser. Guest inputs and PDFs are deleted automatically about 7 days after they are created unless you sign in and keep them. Résumer does not sell personal data.",
    link: { href: "/privacy", label: "Read the privacy policy" },
  },
]

export function FaqSection() {
  return (
    <section aria-labelledby="faq-heading" className="relative px-5 py-20 sm:py-28">
      <div className="landing-reveal mx-auto max-w-3xl">
        <p className="font-mono text-[11px] font-medium uppercase tracking-[0.18em] text-[var(--fluid-ink-soft)]">
          Questions
        </p>
        <h2
          id="faq-heading"
          className="mt-3 text-balance text-2xl font-black tracking-tight text-[var(--fluid-ink)] sm:text-3xl"
        >
          Creating a resume with Résumer
        </h2>

        <div className="mt-10 border-t border-black/10 dark:border-white/10">
          {HOME_FAQS.map((faq) => (
            <details
              key={faq.q}
              className="group border-b border-black/10 dark:border-white/10"
            >
              <summary className="flex cursor-pointer list-none items-center justify-between gap-6 py-5 text-left text-base font-bold tracking-tight text-[var(--fluid-ink)] transition-colors hover:text-[var(--fluid-ink-soft)] focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-[var(--fluid-ink)] sm:text-lg [&::-webkit-details-marker]:hidden">
                <span>{faq.q}</span>
                <Plus
                  size={18}
                  strokeWidth={1.5}
                  aria-hidden="true"
                  className="shrink-0 text-[var(--fluid-ink-soft)] transition-transform duration-300 group-open:rotate-45"
                />
              </summary>
              <div className="pb-6 pr-10 text-sm leading-relaxed text-[var(--fluid-ink-soft)] sm:text-base">
                <p>{faq.a}</p>
                {faq.link && (
                  faq.link.href.startsWith("http") ? (
                    <a
                      href={faq.link.href}
                      className="mt-3 inline-block font-semibold text-[var(--fluid-ink)] underline underline-offset-4 hover:text-[#ff4e26]"
                    >
                      {faq.link.label}
                    </a>
                  ) : (
                    <Link
                      href={faq.link.href}
                      className="mt-3 inline-block font-semibold text-[var(--fluid-ink)] underline underline-offset-4 hover:text-[#ff4e26]"
                    >
                      {faq.link.label}
                    </Link>
                  )
                )}
              </div>
            </details>
          ))}
        </div>
      </div>
    </section>
  )
}
