import { ImageResponse } from "next/og"

export const alt = "Résumer: free AI resume builder that tailors your résumé to every job"
export const size = { width: 1200, height: 630 }
export const contentType = "image/png"

const INK = "#230a04"
const INK_SOFT = "#78200b"

export default function Image() {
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
          resumer.buzz
        </div>

        <div style={{ display: "flex", flexDirection: "column" }}>
          <div style={{ display: "flex", fontSize: 128, fontWeight: 800, letterSpacing: -4, lineHeight: 1 }}>
            Résumer
          </div>
          <div style={{ display: "flex", marginTop: 28, fontSize: 46, lineHeight: 1.2, maxWidth: 900 }}>
            Free AI resume builder. A résumé tailored to every job.
          </div>
        </div>

        <div style={{ display: "flex", gap: 36, fontSize: 24, color: INK_SOFT }}>
          <span>ATS-friendly PDF</span>
          <span>·</span>
          <span>No sign-up</span>
          <span>·</span>
          <span>Works with AI agents</span>
        </div>
      </div>
    ),
    size,
  )
}
