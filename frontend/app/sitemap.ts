import type { MetadataRoute } from "next"
import { SITE_URL } from "@/lib/seo"

// Bump when a page's content changes meaningfully; Google ignores lastmod
// values that change on every request.
const CONTENT_UPDATED = new Date("2026-12-02")

export default function sitemap(): MetadataRoute.Sitemap {
  const pages: Array<{ path: string; priority: number; changeFrequency: "weekly" | "monthly" | "yearly" }> = [
    { path: "", priority: 1, changeFrequency: "weekly" },
    { path: "/try", priority: 0.9, changeFrequency: "weekly" },
    { path: "/resume-templates", priority: 0.8, changeFrequency: "monthly" },
    { path: "/tailor-resume-to-job-description", priority: 0.8, changeFrequency: "monthly" },
    { path: "/agent", priority: 0.7, changeFrequency: "monthly" },
    { path: "/privacy", priority: 0.3, changeFrequency: "yearly" },
  ]
  return pages.map(({ path, priority, changeFrequency }) => ({
    url: `${SITE_URL}${path}`,
    lastModified: CONTENT_UPDATED,
    changeFrequency,
    priority,
  }))
}
