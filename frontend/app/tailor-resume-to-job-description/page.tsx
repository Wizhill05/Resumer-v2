import type { Metadata } from "next"
import Link from "next/link"
import { SessionNav } from "@/components/SessionNav"
import { Footer } from "@/components/Footer"
import { PageHero } from "@/components/PageHero"
import { TryCta } from "@/components/seo/TryCta"
import { AGENTS_SITE_URL, ORGANIZATION_NODE, SITE_NAME, SITE_URL, jsonLd, pageMetadata } from "@/lib/seo"

const PATH = "/tailor-resume-to-job-description"
const TITLE = "How to Tailor Your Resume to a Job Description"
const DESCRIPTION =
  "Tailor your resume to a job description in 7 steps: pull out the keywords, rewrite your bullets, check ATS formatting. Or let Résumer do it for free."
const PUBLISHED = "2026-12-02"
const UPDATED = "2026-12-02"

export const metadata: Metadata = pageMetadata({ title: TITLE, description: DESCRIPTION, path: PATH, type: "article" })

const SECTIONS = [
  { id: "what-it-means", label: "What it means to tailor a resume" },
  { id: "step-by-step", label: "Step by step" },
  { id: "keywords", label: "Pulling keywords from a job description" },
  { id: "what-not-to-do", label: "What not to do" },
  { id: "ats-checklist", label: "ATS formatting checklist" },
  { id: "automatically", label: "Tailor it automatically" },
  { id: "faq", label: "FAQ" },
]

const FAQS = [
  {
    q: "Should I tailor my resume for every job?",
    a: "For jobs you want, yes. Keep a master resume, then adjust the summary, skills and top bullets to each posting. If you are sending many near-identical applications for the same role, one well-tailored version can cover them.",
  },
  {
    q: "How many keywords should a resume have?",
    a: "There is no target number. Include each hard skill and tool the posting names that you have really used, once in your skills section and ideally again in a bullet that shows it in action. Repeating a term more than that adds nothing.",
  },
  {
    q: "Is it OK to use AI to tailor a resume?",
    a: "Yes, as long as every fact on the page is yours. You are the one answering questions about it in the interview. Give any tool your real background, check each bullet and number before you send it, and cut anything you can't explain.",
  },
  {
    q: "Should I match the job post's exact spelling?",
    a: "Yes. Write \"PostgreSQL\" if the posting does, not \"Postgres\". If a tool has a full name and an abbreviation, write both once, such as \"Amazon Web Services (AWS)\".",
  },
  {
    q: "Can I apply if I don't meet every requirement?",
    a: "Often, yes. Postings are wish lists. If you meet most of the core requirements, apply and put your closest real experience forward. Don't list a skill you don't have to fill a gap.",
  },
]

const structuredData = {
  "@context": "https://schema.org",
  "@graph": [
    ORGANIZATION_NODE,
    {
      "@type": "Article",
      "@id": `${SITE_URL}${PATH}#article`,
      headline: TITLE,
      description: DESCRIPTION,
      url: `${SITE_URL}${PATH}`,
      mainEntityOfPage: `${SITE_URL}${PATH}`,
      datePublished: PUBLISHED,
      dateModified: UPDATED,
      image: `${SITE_URL}/opengraph-image`,
      inLanguage: "en",
      author: { "@id": `${SITE_URL}/#organization` },
      publisher: { "@id": `${SITE_URL}/#organization` },
      isPartOf: { "@id": `${SITE_URL}/#website` },
    },
    {
      "@type": "BreadcrumbList",
      itemListElement: [
        { "@type": "ListItem", position: 1, name: SITE_NAME, item: SITE_URL },
        { "@type": "ListItem", position: 2, name: "Tailor your resume to a job description", item: `${SITE_URL}${PATH}` },
      ],
    },
  ],
}

export default function TailorResumeGuidePage() {
  return (
    <main className="app-surface flex min-h-screen flex-col">
      <script type="application/ld+json" dangerouslySetInnerHTML={jsonLd(structuredData)} />
      <SessionNav />
      <PageHero
        narrow
        title={TITLE}
        subtitle="Tailoring a resume means telling the same career history in the words of one specific job post. Here is how to do it by hand, and how Résumer does it for you."
      />

      <div className="page-wrap max-w-4xl flex-1">
        <div className="mx-auto max-w-[44rem]">
          <p className="font-mono text-[11px] font-medium uppercase tracking-[0.18em] text-ink-muted">
            Guide · Updated <time dateTime={UPDATED}>December 2, 2026</time>
          </p>

          <nav aria-label="On this page" className="mt-6 border-y border-line py-5">
            <p className="text-sm font-bold text-ink">On this page</p>
            <ol className="mt-3 grid gap-x-8 gap-y-1.5 text-sm sm:grid-cols-2">
              {SECTIONS.map((s, i) => (
                <li key={s.id}>
                  <a href={`#${s.id}`} className="text-ink-soft transition-colors hover:text-ember">
                    <span aria-hidden="true" className="mr-2 font-mono text-xs text-ink-muted">
                      {String(i + 1).padStart(2, "0")}
                    </span>
                    {s.label}
                  </a>
                </li>
              ))}
            </ol>
          </nav>

          <article className="seo-prose mt-4">
            <p>
              You choose the experience that matches, name it the way the posting does, and cut what doesn’t
              help. This guide walks through the process by hand, shows how to pull keywords out of a job
              description, and covers what to avoid. It ends with how Résumer automates the same steps.
            </p>

            <h2 id="what-it-means">What it means to tailor a resume</h2>
            <p>
              A tailored resume is not a new resume. You keep one master document with everything you have done,
              then build a short version for each job you apply to.
            </p>
            <p>
              Two readers care about the match. Applicant tracking systems (ATS) let recruiters search and filter
              resumes by keyword, so a skill the posting names and your resume never mentions can keep you out of
              the results. A human reader gives the page a few seconds, so the first third of it needs to look like
              the job they posted. Tailoring serves both.
            </p>

            <h2 id="step-by-step">How to tailor your resume to a job description, step by step</h2>
            <ol>
              <li>
                <strong>Read the posting twice.</strong> The first pass is for the role. The second is with a
                highlighter. Mark every skill, tool and responsibility, and note which ones show up in more than one
                section.
              </li>
              <li>
                <strong>Extract keywords and requirements.</strong> Sort what you marked into hard skills, tools,
                certifications and title wording. Separate “required” from “nice to have.”
                The <a href="#keywords">next section</a> shows how.
              </li>
              <li>
                <strong>Map them to your experience.</strong> For each requirement, find the job, project or course
                where you did it, and write the match down. A requirement with no match is a gap: leave it off the
                resume rather than invent coverage.
              </li>
              <li>
                <strong>Rewrite your bullets.</strong> Restate the matching bullets in the posting’s wording,
                with the tool named and a result attached. Lead with what you did, not “responsible
                for.”
              </li>
              <li>
                <strong>Reorder sections and bullets.</strong> Put the most relevant job, project or skills group
                first. A strong side project can go above an unrelated job if the posting asks for what the project
                shows.
              </li>
              <li>
                <strong>Check the ATS formatting.</strong> Run the <a href="#ats-checklist">checklist</a> further
                down. A good match in a layout the parser can’t read is still a miss.
              </li>
              <li>
                <strong>Proofread against the posting.</strong> Read the job post one last time, then your resume.
                Check that tool names are spelled the way the posting spells them, dates are consistent, and every
                claim is one you could explain in an interview.
              </li>
            </ol>

            <h2 id="keywords">How to pull resume keywords from a job description</h2>
            <p>Look for five kinds of keyword:</p>
            <ul>
              <li>
                <strong>Hard skills.</strong> Things you can do, such as API design, data modeling or forecasting.
              </li>
              <li>
                <strong>Tools and technologies.</strong> Named software, languages and platforms.
              </li>
              <li>
                <strong>Certifications and degrees.</strong> Anything the posting names exactly.
              </li>
              <li>
                <strong>Job-title wording.</strong> If the post says “Backend Engineer” and your last
                title was “Software Developer,” keep your real title but use “backend” in
                your summary and bullets.
              </li>
              <li>
                <strong>Repeated phrases.</strong> A word that appears in the summary, the duties and the
                requirements is what the team cares about most.
              </li>
            </ul>
            <p>Here is a made-up excerpt:</p>
            <blockquote>
              <strong>Backend Engineer, Payments Platform.</strong> You will design REST APIs in Python using
              FastAPI, own PostgreSQL schemas and migrations, and keep p99 latency low as traffic grows. Experience
              with Redis, Docker and AWS is expected. You will be on call one week in six and agree on API
              contracts with the frontend team. AWS Certified Developer is a plus. 4+ years building production
              services.
            </blockquote>
            <p>Pulling it apart:</p>
            <ul>
              <li>
                <strong>Hard skills:</strong> REST API design, schema design, migrations, latency tuning, API
                contracts.
              </li>
              <li>
                <strong>Tools:</strong> Python, FastAPI, PostgreSQL, Redis, Docker, AWS.
              </li>
              <li>
                <strong>Certification:</strong> AWS Certified Developer, listed as a plus.
              </li>
              <li>
                <strong>Title wording:</strong> “backend engineer,” “payments.”
              </li>
              <li>
                <strong>Repeated or stressed phrases:</strong> “API” three times, “production
                services,” “latency,” “on call.”
              </li>
              <li>
                <strong>Requirement:</strong> 4+ years.
              </li>
            </ul>
            <p>
              Now take three weak bullets and rewrite them against that list. The numbers below are examples: use
              your own, and only what you really did.
            </p>
            <ul>
              <li>
                <strong>Before:</strong> “Worked on the company’s backend and fixed database
                problems.”
                <br />
                <strong>After:</strong> “Built REST APIs in FastAPI on PostgreSQL and rewrote slow queries,
                bringing p99 latency from 800 ms to 310 ms.”
              </li>
              <li>
                <strong>Before:</strong> “Helped move services to the cloud.”
                <br />
                <strong>After:</strong> “Containerized 6 services with Docker and deployed them to AWS,
                cutting release time from 2 hours to 15 minutes.”
              </li>
              <li>
                <strong>Before:</strong> “Used caching to speed things up.”
                <br />
                <strong>After:</strong> “Added Redis caching to the checkout API and wrote the schema
                migrations that supported it.”
              </li>
            </ul>
            <p>
              Each rewrite names the tool, says what changed and uses the posting’s own terms. None adds a
              skill the candidate lacks.
            </p>

            <h2 id="what-not-to-do">What not to do when tailoring a resume</h2>
            <ul>
              <li>
                <strong>Don’t stuff keywords.</strong> A skills block of 40 terms with no bullet proving any
                of them reads as padding. Name a tool once in skills and once in a bullet where you used it.
              </li>
              <li>
                <strong>Don’t hide white text.</strong> Invisible keywords are a known trick. Parsers and
                recruiters both catch it, and being flagged costs you more than the keywords gain.
              </li>
              <li>
                <strong>Don’t copy the posting verbatim.</strong> Whole sentences lifted from the job post say
                nothing about what you did. Borrow its terms, then describe your own work.
              </li>
              <li>
                <strong>Don’t claim skills you lack.</strong> The interview is where this fails. If you have
                only touched Redis once, say so or leave it out. Adjacent real experience, like Memcached, beats a
                stretch.
              </li>
            </ul>

            <h2 id="ats-checklist">ATS formatting checklist</h2>
            <p>Use this before every submission:</p>
            <ul>
              <li>One column. Tables and sidebars can scramble the order a parser reads your experience in.</li>
              <li>Real text, not an image. You should be able to select and copy words from the PDF.</li>
              <li>Standard section headings: Experience, Education, Projects, Skills.</li>
              <li>Plain bullets and a common font. No text boxes, charts or skill-level bars.</li>
              <li>Contact details in the body of the page, not in a header or footer.</li>
              <li>Dates in one consistent format throughout.</li>
              <li>
                One page if you have less than about ten years of experience, which keeps the strongest material
                where a skim will land.
              </li>
            </ul>
            <p>
              Both <Link href="/resume-templates">Résumer resume templates</Link> are built to pass every item on
              this list.
            </p>

            <h2 id="automatically">Tailor it automatically with Résumer</h2>
            <p>Everything above takes time for each application. Résumer does steps 2 to 5 for you.</p>
            <p>
              You give it your background, either by typing it in or by importing up to five old resume PDFs.
              Signed-in users can also import projects from their GitHub repositories. Then you paste the job
              description. Résumer picks your most relevant experience and projects, rewrites the bullets in the job
              post’s wording with quantified results, and fits everything onto one page.
            </p>
            <p>
              For example, “Responsible for writing backend services and maintaining databases for the
              platform team” becomes “Architected FastAPI microservices processing 45K req/s, cutting
              p99 latency by 38% with Redis caching.”
            </p>
            <p>
              The output is a single-column PDF with real, selectable text. Résumer works only from the background
              you give it, so read the result before you send it, as you would any draft.
            </p>
            <p>
              <Link href="/try">Guest mode</Link> needs no sign-up and gives you 5 resumes a day. Signing in with
              Google or GitHub saves your profile and resume history. If you use an AI coding agent such as Claude
              Code, Codex, Cursor, OpenCode, or Antigravity, it can run Résumer locally via the{" "}
              <a href={AGENTS_SITE_URL}>CLI and stdio MCP server</a>.
            </p>
          </article>

          <div className="mt-12">
            <TryCta
              title="Tailor your resume to a job in a few minutes"
              body="Paste your background and the job description. Get a one-page, ATS-friendly PDF. Free, no sign-up."
            />
          </div>

          <section aria-labelledby="faq" className="seo-prose mt-4">
            <h2 id="faq">Frequently asked questions</h2>
            {FAQS.map((f) => (
              <div key={f.q}>
                <h3>{f.q}</h3>
                <p>{f.a}</p>
              </div>
            ))}
          </section>
        </div>
      </div>
      <Footer />
    </main>
  )
}
