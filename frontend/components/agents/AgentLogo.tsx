import type { AgentInfo } from "./agents-data"

interface AgentLogoProps {
  agent: AgentInfo
  size?: number
  className?: string
}

/**
 * One-colour agent mark in the current text colour, like the /mcp page's marks.
 * The SVG is used as a mask so every logo reads on the peach hero, in dark
 * mode and inside the terminal without per-theme variants.
 */
export function AgentLogo({ agent, size = 18, className = "" }: AgentLogoProps) {
  return (
    <span
      aria-hidden="true"
      className={`inline-block shrink-0 bg-current ${className}`}
      style={{
        width: size,
        height: size,
        maskImage: `url(${agent.icon})`,
        WebkitMaskImage: `url(${agent.icon})`,
        maskSize: "contain",
        WebkitMaskSize: "contain",
        maskRepeat: "no-repeat",
        WebkitMaskRepeat: "no-repeat",
        maskPosition: "center",
        WebkitMaskPosition: "center",
      }}
    />
  )
}
