import { headers } from "next/headers"
import { permanentRedirect, redirect } from "next/navigation"
import { agentsRedirectTarget, isProductionMainDomain, extractHostname } from "@/lib/agents-routing"
import { AGENTS_SITE_URL } from "@/lib/seo"

export default async function AgentRedirectPage() {
  const hdrs = await headers()
  const hostHeader = hdrs.get("x-forwarded-host") || hdrs.get("host")
  const target = agentsRedirectTarget(hostHeader, AGENTS_SITE_URL)
  if (isProductionMainDomain(extractHostname(hostHeader))) {
    permanentRedirect(target)
  }
  redirect(target)
}
