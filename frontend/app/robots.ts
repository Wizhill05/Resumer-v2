import type { MetadataRoute } from "next"
import { CRAWL_BLOCKED_PREFIXES, SITE_URL } from "@/lib/seo"

export default function robots(): MetadataRoute.Robots {
  return {
    rules: {
      userAgent: "*",
      allow: "/",
      // A bare prefix also blocks "/prefix/..." and "/prefix?...".
      disallow: [...CRAWL_BLOCKED_PREFIXES],
    },
    sitemap: `${SITE_URL}/sitemap.xml`,
  }
}
