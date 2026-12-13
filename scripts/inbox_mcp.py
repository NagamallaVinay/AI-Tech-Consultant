"""Local stdio MCP review tools for the simulated Inbox Agent."""
import os
from uuid import UUID

import httpx
try:
    from mcp.server.mcpserver import MCPServer
except ImportError:
    from mcp.server.fastmcp import FastMCP as MCPServer
from mcp.types import ToolAnnotations

mcp = MCPServer("inbox-agent")


async def read(path: str):
    port = int(os.environ.get("INBOX_AGENT_PORT", "8002"))
    async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", timeout=10, trust_env=False) as client:
        response = await client.get("/api/v1/" + path)
        if response.is_error:
            raise ValueError(f"Inbox API returned HTTP {response.status_code}")
        return response.json()


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
async def review_inbox_draft(draft_id: UUID) -> dict:
    """Read a draft version, its supporting citations, risk and human review state."""
    draft = await read(f"drafts/{draft_id}")
    email = await read(f"emails/{draft['email_id']}")
    return {"draft": draft, "category": email["category"], "risk": email["risk"] or "unassessed"}


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
async def inbox_quality_summary() -> dict:
    """Read simulated delivery outcomes, autonomy eligibility, prompt versions, latency and estimated cost."""
    return {"learning": await read("learning/stats"), "metrics": await read("metrics")}


if __name__ == "__main__":
    mcp.run()
