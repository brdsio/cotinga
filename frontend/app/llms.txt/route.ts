import { agentGuide } from "@/lib/investments/agent-guide"

// The same text for everyone: it has no data of the user, only how an agent
// reaches the forms and the list of what was recorded.
export const dynamic = "force-static"

export function GET() {
  return new Response(agentGuide(), {
    headers: { "Content-Type": "text/plain; charset=utf-8" },
  })
}
