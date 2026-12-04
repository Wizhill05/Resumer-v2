import { ImageResponse } from "next/og"

export const alt = "resumer for AI agents — local-first MCP server, CLI, and skills"
export const size = { width: 1200, height: 630 }
export const contentType = "image/png"

const INK = "#230a04"
const INK_SOFT = "#78200b"

export default function AgentsOgImage() {
  return new ImageResponse(
    (
      <div
        style={{
          width: "100%",
          height: "100%",
          display: "flex",
          flexDirection: "column",
          justifyContent: "space-between",
          padding: "72px 80px",
          color: INK,
          backgroundColor: "#fdf0e8",
          backgroundImage:
            "radial-gradient(circle at 88% 18%, #ffbba9 0%, rgba(255,187,169,0) 46%), radial-gradient(circle at 12% 100%, #ff7d5c 0%, rgba(255,125,92,0) 42%), radial-gradient(circle at 60% 70%, #ffded0 0%, rgba(255,222,208,0) 55%)",
        }}
      >
        <div
          style={{
            display: "flex",
            fontSize: 22,
            letterSpacing: 4,
            textTransform: "uppercase",
            color: INK_SOFT,
          }}
        >
          agents.resumer.buzz
        </div>

        <div style={{ display: "flex", flexDirection: "column" }}>
          <div style={{ display: "flex", fontSize: 108, fontWeight: 800, letterSpacing: -4, lineHeight: 1 }}>
            resumer
          </div>
          <div style={{ display: "flex", marginTop: 28, fontSize: 42, lineHeight: 1.25, maxWidth: 940 }}>
            Local-first resume builder for coding agents. Zero quota, full repo access, deterministic ATS PDFs.
          </div>
        </div>

        <div style={{ display: "flex", gap: 32, fontSize: 24, color: INK_SOFT }}>
          <span>uvx agent-resumer setup</span>
          <span>·</span>
          <span>Stdio MCP + CLI</span>
          <span>·</span>
          <span>3 Bundled Skills</span>
        </div>
      </div>
    ),
    size,
  )
}
