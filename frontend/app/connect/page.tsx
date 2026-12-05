import { permanentRedirect } from "next/navigation"

// The hosted MCP connect page moved to /mcp. proxy.ts redirects first; this is the fallback.
export default function LegacyConnectRedirect() {
  permanentRedirect("/mcp")
}
