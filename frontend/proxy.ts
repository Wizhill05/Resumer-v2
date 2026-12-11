import { NextResponse, type NextRequest } from "next/server"
import {
  extractHostname,
  isAgentsSubdomain,
  isMainAppRoute,
  mainOriginForAgentsHost,
} from "@/lib/agents-routing"
import { duplicatedSessionCookies, expiredHostOnlyCookie } from "@/lib/session-cookie"

export function proxy(request: NextRequest) {
  const response = route(request)
  // Drop the old host-only session cookie once the shared one exists, so
  // sign-out (which clears the shared cookie) signs the browser out fully.
  for (const name of duplicatedSessionCookies(request.headers.get("cookie"))) {
    response.headers.append("Set-Cookie", expiredHostOnlyCookie(name))
  }
  return response
}

function route(request: NextRequest): NextResponse {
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

  // The old hosted-MCP connect pages now live at /mcp.
  if (pathname === "/agent" || pathname === "/connect") {
    return NextResponse.redirect(new URL(`/mcp${search}`, request.url), 308)
  }

  return NextResponse.next()
}

export const config = {
  matcher: [
    "/((?!api|_next/static|_next/image|ingest|images|favicon\\.ico|icon\\.svg|apple-icon\\.png|manifest\\.webmanifest|robots\\.txt|sitemap\\.xml|logo\\.svg|logo\\.png|resumer-icon-512\\.png|support-sw\\.js|.*\\.(?:svg|png|jpg|jpeg|gif|webp|ico|css|js|map|txt|xml|json|woff2?|html)$).*)",
  ],
}
