import type { MetadataRoute } from "next"
import { CRAWL_BLOCKED_PREFIXES, SITE_URL } from "@/lib/seo"

export default function robots(): MetadataRoute.Robots {
  return {
    rules: {
      userAgent: "*",
      allow: "/",
      disallow: CRAWL_BLOCKED_PREFIXES.map((prefix) => `${prefix}/`).concat(
        // Also match the bare path (e.g. "/dashboard" without a trailing slash).
        CRAWL_BLOCKED_PREFIXES.map((prefix) => `${prefix}$`),
      ),
    },
    sitemap: `${SITE_URL}/sitemap.xml`,
    host: SITE_URL,
  }
}
