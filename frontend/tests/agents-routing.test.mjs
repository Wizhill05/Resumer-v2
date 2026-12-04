import assert from "node:assert/strict"
import { readFileSync } from "node:fs"
import path from "node:path"
import test from "node:test"
import vm from "node:vm"
import ts from "typescript"

function loadTsModule(relPath) {
  const source = readFileSync(path.join(process.cwd(), relPath), "utf8")
  const compiled = ts.transpileModule(source, {
    compilerOptions: {
      module: ts.ModuleKind.CommonJS,
      target: ts.ScriptTarget.ES2022,
    },
  }).outputText
  const context = { exports: {} }
  vm.runInNewContext(compiled, context)
  return context.exports
}

const routing = loadTsModule("lib/agents-routing.ts")

test("extractHostname normalizes ports, whitespace, and case", () => {
  assert.equal(routing.extractHostname("Agents.Resumer.Buzz"), "agents.resumer.buzz")
  assert.equal(routing.extractHostname("agents.localhost:3000"), "agents.localhost")
  assert.equal(routing.extractHostname("resumer.buzz:443, proxy.local"), "resumer.buzz")
  assert.equal(routing.extractHostname(null), "")
})

test("isAgentsSubdomain identifies agents.resumer.buzz and agents.localhost", () => {
  assert.equal(routing.isAgentsSubdomain("agents.resumer.buzz"), true)
  assert.equal(routing.isAgentsSubdomain("agents.localhost"), true)
  assert.equal(routing.isAgentsSubdomain("resumer.buzz"), false)
  assert.equal(routing.isAgentsSubdomain("localhost"), false)
})

test("mainOriginForAgentsHost maps agents subdomain back to main origin", () => {
  assert.equal(routing.mainOriginForAgentsHost("agents.resumer.buzz", "https:"), "https://resumer.buzz")
  assert.equal(routing.mainOriginForAgentsHost("agents.localhost:3000", "http:"), "http://localhost:3000")
})

test("isMainAppRoute catches main-site routes that should redirect off agents subdomain", () => {
  assert.equal(routing.isMainAppRoute("/cli-auth"), true)
  assert.equal(routing.isMainAppRoute("/cli-auth/device"), true)
  assert.equal(routing.isMainAppRoute("/try"), true)
  assert.equal(routing.isMainAppRoute("/account"), true)
  assert.equal(routing.isMainAppRoute("/"), false)
  assert.equal(routing.isMainAppRoute("/docs"), false)
})

test("agentsRedirectTarget redirects to external subdomain in prod and /agents in local dev", () => {
  assert.equal(
    routing.agentsRedirectTarget("resumer.buzz", "https://agents.resumer.buzz"),
    "https://agents.resumer.buzz",
  )
  assert.equal(
    routing.agentsRedirectTarget("www.resumer.buzz", "https://agents.resumer.buzz"),
    "https://agents.resumer.buzz",
  )
  assert.equal(
    routing.agentsRedirectTarget("localhost:3000", "https://agents.resumer.buzz"),
    "/agents",
  )
})
