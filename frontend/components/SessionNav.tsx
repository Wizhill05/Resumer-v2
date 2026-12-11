import { auth } from "@/lib/auth"
import { Nav } from "@/components/Nav"

/**
 * The shared Nav for public pages. It checks the session on the server, so a
 * signed-in visitor gets their links and account menu in the first paint
 * instead of the signed-out bar until the client session loads.
 */
export async function SessionNav() {
  const session = await auth()
  return <Nav signedIn={Boolean(session?.user)} />
}
