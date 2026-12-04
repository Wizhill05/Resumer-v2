import { NextResponse, type NextRequest } from "next/server"
import {
  extractHostname,
  isAgentsSubdomain,
  isMainAppRoute,
  isProductionMainDomain,
  mainOriginForAgentsHost,
} from "@/lib/agents-routing"
import { AGENTS_SITE_URL } from "@/lib/seo"

export function proxy(request: NextRequest) {
  const hostHeader =
    request.headers.get("x-forwarded-host") || request.headers.get("host") || ""
  const hostname = extractHostname(hostHeader)
  const { pathname, search } = request.nextUrl

  if (isAgentsSubdomain(hostname)) {
    if (pathname === "/opengraph-image") {
      return NextResponse.rewrite(new URL(`/agents/opengraph-image${search}`, request.url))
    }

    if (pathname === "/" || pathname === "") {
      return NextResponse.rewrite(new URL(`/agents${search}`, request.url))
    }

    if (pathname === "/agents" || pathname.startsWith("/agents/")) {
      const stripped = pathname.slice("/agents".length) || "/"
      return NextResponse.redirect(new URL(`${stripped}${search}`, request.url), 308)
    }

    if (isMainAppRoute(pathname)) {
      const mainOrigin = mainOriginForAgentsHost(hostHeader, request.nextUrl.protocol)
      return NextResponse.redirect(new URL(`${pathname}${search}`, mainOrigin), 307)
    }

    return NextResponse.rewrite(new URL(`/agents${pathname}${search}`, request.url))
  }

  if (pathname === "/agent" || pathname === "/connect") {
    if (isProductionMainDomain(hostname)) {
      return NextResponse.redirect(new URL(AGENTS_SITE_URL), 308)
    }
    return NextResponse.redirect(new URL("/agents", request.url), 307)
  }

  return NextResponse.next()
}

export const config = {
  matcher: [
    "/((?!api|_next/static|_next/image|ingest|images|favicon\\.ico|icon\\.svg|apple-icon\\.png|manifest\\.webmanifest|robots\\.txt|sitemap\\.xml|logo\\.svg|logo\\.png|resumer-icon-512\\.png|support-sw\\.js|.*\\.(?:svg|png|jpg|jpeg|gif|webp|ico|css|js|map|txt|xml|json|woff2?|html)$).*)",
  ],
}
