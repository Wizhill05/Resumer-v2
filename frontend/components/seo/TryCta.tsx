import Link from "next/link"
import { ArrowUpRight } from "lucide-react"
import { FluidField } from "@/components/landing/FluidField"

interface TryCtaProps {
  title: string
  body: string
  label?: string
}

/** Closing call to action for content pages: a soft gradient panel linking to /try. */
export function TryCta({ title, body, label = "Create a resume free" }: TryCtaProps) {
  return (
    <section className="relative overflow-hidden rounded-[6px] border border-line">
      <FluidField variant="banner" sheen={false} />
      <div className="relative flex flex-col items-start gap-5 p-6 sm:flex-row sm:items-center sm:justify-between sm:gap-8 sm:p-8">
        <div className="max-w-xl">
          <h2 className="text-balance text-xl font-black tracking-tight text-[var(--fluid-ink)] sm:text-2xl">
            {title}
          </h2>
          <p className="mt-2 text-sm leading-relaxed text-[var(--fluid-ink-soft)] sm:text-base dark:text-[#fff2ef]/85">
            {body}
          </p>
        </div>
        <Link
          href="/try"
          className="group inline-flex shrink-0 items-center gap-2 rounded-[4px] border border-[#e03d16] bg-gradient-to-b from-[#ff6a45] to-[#ff4e26] px-4 py-2.5 text-sm font-semibold text-white shadow-[0_1px_2px_rgb(35_10_4/14%)] transition-colors hover:from-[#ff5a33] hover:to-[#ec4520] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--fluid-ink)]"
        >
          {label}
          <ArrowUpRight size={15} aria-hidden="true" className="transition-transform group-hover:-translate-y-0.5 group-hover:translate-x-0.5" />
        </Link>
      </div>
    </section>
  )
}
