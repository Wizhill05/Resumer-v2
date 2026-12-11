"use client"

import { useState } from "react"
import Link from "next/link"
import { Check } from "lucide-react"
import { AgentMarks } from "@/components/landing/AgentMarks"
import { FluidField } from "@/components/landing/FluidField"
import { agentPrompt } from "@/lib/agent-prompt"
import { AGENTS_SITE_URL } from "@/lib/seo"

interface ConnectClientProps {
  mcpUrl: string
}

export function ConnectClient({ mcpUrl }: ConnectClientProps) {
  const [copyStatus, setCopyStatus] = useState<"idle" | "copied" | "error">("idle")
  const prompt = agentPrompt(mcpUrl)

  const copyWithSelection = () => {
    const previousFocus = document.activeElement
    const selection = window.getSelection()
    const ranges = selection
      ? Array.from({ length: selection.rangeCount }, (_, index) => selection.getRangeAt(index))
      : []
    const textarea = document.createElement("textarea")
    textarea.value = prompt
    textarea.readOnly = true
    textarea.style.cssText = "position:fixed;top:0;left:0;width:1px;height:1px;opacity:0;font-size:16px"
    document.body.appendChild(textarea)
    try {
      textarea.focus({ preventScroll: true })
      textarea.select()
      textarea.setSelectionRange(0, textarea.value.length)
      return document.execCommand("copy")
    } finally {
      textarea.remove()
      if (previousFocus instanceof HTMLElement) previousFocus.focus({ preventScroll: true })
      selection?.removeAllRanges()
      ranges.forEach((range) => selection?.addRange(range))
    }
  }

  const handleCopy = async () => {
    // HTTP links need the synchronous selection method inside the click gesture.
    if (window.isSecureContext && navigator.clipboard?.writeText) {
      try {
        await navigator.clipboard.writeText(prompt)
        setCopyStatus("copied")
        return
      } catch {
        // A denied Clipboard API permission can still allow selection copying.
      }
    }
    try {
      setCopyStatus(copyWithSelection() ? "copied" : "error")
    } catch {
      setCopyStatus("error")
    }
  }

  return (
    <div className="-mt-11 flex-1">
      <section aria-labelledby="agent-heading" className="agent-hero">
        <FluidField className="agent-field" sheen={false} />
        <div className="agent-hero-content">
          <h1 id="agent-heading">Connect Résumer over MCP</h1>
          <p className="agent-intro"><AgentMarks /><span className="agent-intro-text">Give ChatGPT, Claude or your agent this prompt to get started.</span></p>
          <div className="agent-prompt-stage">
            <div className="agent-rectangles" aria-hidden="true"><span /><span /><span /></div>
            <button
              type="button"
              onClick={handleCopy}
              aria-label="Copy the agent prompt"
              aria-describedby="agent-copy-status"
              className="agent-prompt"
              data-copied={copyStatus === "copied"}
            >
              <span className="agent-prompt-text"><span aria-hidden="true">“</span>{prompt}<span aria-hidden="true">”</span></span>
            </button>
          </div>
          <p id="agent-copy-status" role="status" aria-live="polite" className="agent-copy-status">
            {copyStatus === "copied" && <Check size={16} aria-hidden="true" />}
            {copyStatus === "error" ? "Copy was blocked. Select and copy the prompt below." : copyStatus === "copied" ? "Prompt copied to clipboard." : "Click the prompt to copy."}
          </p>
          {copyStatus === "error" && (
            <textarea
              className="agent-manual-copy"
              aria-label="Select the agent prompt to copy manually"
              readOnly
              value={prompt}
              onFocus={(event) => event.currentTarget.select()}
            />
          )}
          <p className="mt-4 text-sm leading-relaxed text-zinc-600 dark:text-zinc-300">
            Prefer a local coding agent?{" "}
            <a href={AGENTS_SITE_URL} className="font-bold underline underline-offset-4 hover:text-[#ff4e26]">
              See the agents page
            </a>{" "}
            for the one-line local setup.
          </p>
        </div>
      </section>

      <div className="page-wrap mx-auto max-w-4xl pb-16 pt-8 md:pb-24">
        <section aria-labelledby="steps-heading" className="py-2">
          <h2 id="steps-heading" className="text-2xl font-black tracking-tight">How to get started</h2>
          <ol className="mt-5 divide-y divide-zinc-200 border-y border-zinc-200 dark:divide-zinc-700 dark:border-zinc-700">
            {[
              ["Copy and send the prompt", "Open ChatGPT, Claude or another AI app and paste the prompt above. The app needs to support remote MCP servers with OAuth, or be able to guide you through its setup."],
              ["Follow the sign-in link", "The agent will configure the connection or explain the steps it cannot perform. Open the authorization link it provides, sign in to Résumer, and approve access. Follow any instructions about which device must open the link or callback. Never share your password or tokens in the chat."],
              ["Check your profile", "Return to your agent after signing in. It should check your profile for missing information. Share an old résumé with the agent, or import PDFs or enter your details on your Résumer profile. Some agents may need a restart or a reconnect before tools appear."],
              ["Provide a job description", "Once the agent confirms your profile is ready, give it a job description and ask it to generate a tailored résumé. Review the result and follow the agent’s link to your PDF."],
            ].map(([title, description], index) => (
              <li key={title} className="flex gap-4 py-5 sm:gap-6">
                <span className="flex h-8 w-8 shrink-0 items-center justify-center border border-zinc-900 text-sm font-black dark:border-zinc-400">{index + 1}</span>
                <div><h3 className="font-bold">{title}</h3><p className="mt-1 max-w-2xl text-sm leading-relaxed text-zinc-600 dark:text-zinc-400">{description}</p></div>
              </li>
            ))}
          </ol>
          <p className="mt-5 text-sm leading-relaxed text-zinc-600 dark:text-zinc-400">
            If setup fails, share the error with your agent and ask it to check the MCP connection and authentication. You can also <Link href="/profile" className="font-bold underline underline-offset-4 hover:text-[#ff4e26]">update your profile</Link> or visit <Link href="/support" className="font-bold underline underline-offset-4 hover:text-[#ff4e26]">support</Link>.
          </p>
        </section>

        <section aria-labelledby="server-url-heading" className="border-t border-zinc-200 py-8 dark:border-zinc-800">
          <h2 id="server-url-heading" className="text-sm font-bold">Or add it by URL</h2>
          <p className="mt-2 max-w-2xl text-sm leading-relaxed text-zinc-600 dark:text-zinc-400">
            In ChatGPT, claude.ai or any app that takes a remote MCP server, add a custom connector with this
            server URL, then sign in to Résumer when it asks.
          </p>
          <code className="mt-3 inline-block max-w-full overflow-x-auto border border-zinc-300 bg-white/60 px-3 py-2 font-mono text-sm dark:border-zinc-700 dark:bg-zinc-800/60">{mcpUrl}</code>
        </section>

        <section aria-labelledby="own-model-heading" className="border-t border-zinc-200 py-8 dark:border-zinc-800">
          <h2 id="own-model-heading" className="text-sm font-bold">Let your agent&apos;s model write the résumé</h2>
          <p className="mt-2 max-w-2xl text-sm leading-relaxed text-zinc-600 dark:text-zinc-400">
            By default Résumer&apos;s AI writes résumés your agent asks for, and each one counts toward your daily
            limit. You can switch so your agent&apos;s own model writes the text instead, while Résumer still fills
            in your real history, fits everything on one page and checks every line. Those builds don&apos;t count
            toward the daily limit. Ask your agent to switch and open the confirmation link it gives you, or change
            it on your{" "}
            <Link href="/account" className="font-bold underline underline-offset-4 hover:text-[#ff4e26]">account page</Link>.
          </p>
        </section>

        <section aria-labelledby="local-agent-heading" className="border-t border-zinc-200 py-8 dark:border-zinc-800">
          <h2 id="local-agent-heading" className="text-sm font-bold">Using a coding agent on your computer?</h2>
          <p className="mt-2 max-w-2xl text-sm leading-relaxed text-zinc-600 dark:text-zinc-400">
            Claude Code, Codex, Cursor, OpenCode and Antigravity can also run Résumer locally, with its own MCP
            server and skills on your machine. See the{" "}
            <a href={AGENTS_SITE_URL} className="font-bold underline underline-offset-4 hover:text-[#ff4e26]">agents page</a>{" "}
            for the one-line setup.
          </p>
        </section>
      </div>
    </div>
  )
}
