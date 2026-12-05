const AGENTS_MAIN_APP_ROUTE_RE =
  /^\/(try|dashboard|profile|account|cli-auth|auth|mcp|oauth|connect|admin|onboarding|welcome|support|privacy|resume-templates|tailor-resume-to-job-description)(\/|$)/

export function extractHostname(hostHeader: string | null | undefined): string {
  if (!hostHeader) return ""
  return hostHeader.split(",")[0].trim().split(":")[0].toLowerCase()
}

export function isAgentsSubdomain(hostname: string): boolean {
  return (
    hostname === "agents.resumer.buzz" ||
    hostname === "agents.localhost" ||
    hostname.startsWith("agents.resumer.")
  )
}

export function isProductionMainDomain(hostname: string): boolean {
  return hostname === "resumer.buzz" || hostname === "www.resumer.buzz"
}

export function isMainAppRoute(pathname: string): boolean {
  return AGENTS_MAIN_APP_ROUTE_RE.test(pathname)
}

export function mainOriginForAgentsHost(
  hostHeader: string | null | undefined,
  protocol = "https:",
): string {
  const firstHost = (hostHeader || "").split(",")[0].trim()
  const lowerHost = firstHost.toLowerCase()
  if (lowerHost.startsWith("agents.localhost")) {
    const proto = protocol === "http:" ? "http:" : "http:"
    return `${proto}//${firstHost.replace(/^agents\./i, "")}`
  }
  if (lowerHost.startsWith("agents.")) {
    return `https://${firstHost.replace(/^agents\./i, "")}`
  }
  return "https://resumer.buzz"
}

export function agentsRedirectTarget(hostHeader: string | null | undefined, agentsSiteUrl: string): string {
  const hostname = extractHostname(hostHeader)
  if (isProductionMainDomain(hostname)) {
    return agentsSiteUrl
  }
  return "/agents"
}
