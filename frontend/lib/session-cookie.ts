// Session cookie settings, shared by Auth.js (lib/auth.ts), the proxy and API
// routes that clear the session. Kept free of NextAuth imports so the proxy can
// use it.

const authUrl = process.env.AUTH_URL || process.env.NEXTAUTH_URL

export const SESSION_COOKIE_SECURE = authUrl
  ? authUrl.startsWith("https:")
  : Boolean(process.env.VERCEL) || process.env.NODE_ENV === "production"

// Custom session cookie name. Renaming it from the Auth.js default (`authjs.session-token`)
// invalidated every pre-existing session at deploy: old sessions have no `uid`, never went
// through /internal/auth/resolve and could carry the wrong provider. Auth.js uses the cookie
// name as the JWT salt, so anything that decodes the session cookie must use this name too.
export const SESSION_COOKIE_NAME = SESSION_COOKIE_SECURE
  ? "__Secure-resumer.session-token"
  : "resumer.session-token"

function productionCookieDomain(): string | undefined {
  if (process.env.VERCEL_ENV !== "production") return undefined
  try {
    const host = new URL(process.env.NEXT_PUBLIC_SITE_URL || "https://resumer.buzz").hostname
    return host === "localhost" || /^[\d.]+$/.test(host) ? undefined : `.${host.replace(/^www\./, "")}`
  } catch {
    return undefined
  }
}

/**
 * Domain for the session cookie, so agents.resumer.buzz sees the same sign-in as
 * resumer.buzz. Unset (host-only) in development and on preview deployments.
 * AUTH_COOKIE_DOMAIN overrides it; set it to an empty string to turn sharing off.
 */
export const SESSION_COOKIE_DOMAIN: string | undefined =
  process.env.AUTH_COOKIE_DOMAIN !== undefined
    ? process.env.AUTH_COOKIE_DOMAIN || undefined
    : productionCookieDomain()

export function isSessionCookieName(name: string): boolean {
  // Auth.js may split a large session into `<name>.0`, `<name>.1`, ...
  return name === SESSION_COOKIE_NAME || name.startsWith(`${SESSION_COOKIE_NAME}.`)
}

function expiredCookie(name: string, domain?: string): string {
  return [
    `${name}=`,
    "Path=/",
    "Max-Age=0",
    "Expires=Thu, 01 Jan 1970 00:00:00 GMT",
    "HttpOnly",
    "SameSite=Lax",
    ...(SESSION_COOKIE_SECURE ? ["Secure"] : []),
    ...(domain ? [`Domain=${domain}`] : []),
  ].join("; ")
}

/** Set-Cookie values that remove a session cookie, both host-only and shared. */
export function expiredSessionCookies(name: string): string[] {
  const out = [expiredCookie(name)]
  if (SESSION_COOKIE_DOMAIN) out.push(expiredCookie(name, SESSION_COOKIE_DOMAIN))
  return out
}

/**
 * Before the cookie was shared across subdomains it was host-only. After the
 * switch a browser can hold both (same name, different domain); the Cookie
 * header then repeats the name. Returns the names that appear more than once,
 * so the proxy can drop the old host-only copy and sign-out stays complete.
 */
export function duplicatedSessionCookies(cookieHeader: string | null): string[] {
  if (!SESSION_COOKIE_DOMAIN || !cookieHeader) return []
  const counts = new Map<string, number>()
  for (const part of cookieHeader.split(";")) {
    const name = part.split("=", 1)[0]?.trim()
    if (name && isSessionCookieName(name)) counts.set(name, (counts.get(name) ?? 0) + 1)
  }
  return [...counts].filter(([, n]) => n > 1).map(([name]) => name)
}

/** Host-only Set-Cookie value that deletes the pre-sharing copy of a cookie. */
export function expiredHostOnlyCookie(name: string): string {
  return expiredCookie(name)
}
