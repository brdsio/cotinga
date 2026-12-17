import type { NextConfig } from "next"

const apiUrl = (process.env.COTINGA_API_URL ?? "http://127.0.0.1:8000").replace(
  /\/$/,
  ""
)

const securityHeaders = [
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "X-Frame-Options", value: "DENY" },
  { key: "Referrer-Policy", value: "same-origin" },
  {
    key: "Content-Security-Policy",
    value:
      "frame-ancestors 'none'; base-uri 'self'; form-action 'self'; object-src 'none'",
  },
]

const nextConfig: NextConfig = {
  // The Docker image runs the self-contained server in .next/standalone
  // (server.js plus only the node_modules it uses). Elsewhere `next start`
  // keeps working, which standalone output does not support.
  output: process.env.COTINGA_STANDALONE === "1" ? "standalone" : undefined,
  experimental: {
    agentUpgrade: "security",
    // Brokerage note previews may wait for B3 historical data.
    proxyTimeout: 300_000,
  },
  async headers() {
    return [{ source: "/:path*", headers: securityHeaders }]
  },
  async rewrites() {
    return [
      {
        source: "/api/:path*",
        destination: `${apiUrl}/api/:path*`,
      },
    ]
  },
}

export default nextConfig
