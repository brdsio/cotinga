"""The MCP server: the investor's portfolio for an LLM harness (Claude
Desktop, Claude Code and the like), over stdio (``docs/mcp.md``).

``python -m app.mcp_server`` opens the same encrypted database as the API,
for one investor, and answers with the services the screens use: positions,
movements, the details of an investment, allocation, liquidity, guarantees,
income tax, the evolution and the benchmarks. It also records, edits and
deletes, in two steps: a tool prepares the change and shows it, and
``confirm_changes`` saves it. Nothing listens on the network.
"""
