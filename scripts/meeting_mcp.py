"""Read-only stdio tools for Meeting Intelligence review."""
import os
from uuid import UUID

import httpx
try:
    from mcp.server.mcpserver import MCPServer
except ImportError:
    from mcp.server.fastmcp import FastMCP as MCPServer
from mcp.types import ToolAnnotations

mcp = MCPServer("meeting-intelligence")
READ_ONLY = ToolAnnotations(readOnlyHint=True, openWorldHint=False)


async def get(path, params=None):
    port = int(os.environ.get("MEETING_INTELLIGENCE_PORT", "8003"))
    async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}/api/v1", timeout=10, trust_env=False) as client:
        response = await client.get(path, params=params)
        if response.is_error:
            raise ValueError(f"Meeting Intelligence returned HTTP {response.status_code}")
        return response.json()


@mcp.tool(annotations=READ_ONLY)
async def compare_meeting_scope(project_id: UUID, baseline_version: int, compare_version: int) -> dict:
    """Read the versioned project scope diff, including additions, changes, removals and exclusions."""
    if min(baseline_version, compare_version) < 1:
        raise ValueError("Scope versions must be positive")
    return await get(f"/projects/{project_id}/scope/diff",
                     {"baseline_version": baseline_version, "compare_version": compare_version})


@mcp.tool(annotations=READ_ONLY)
async def review_meeting_proposal(meeting_id: UUID) -> dict:
    """Review the current job, proposals, deterministic quote and model metrics."""
    return {"job": await get(f"/meetings/{meeting_id}/job"),
            "proposals": await get(f"/meetings/{meeting_id}/proposals"),
            "metrics": await get(f"/meetings/{meeting_id}/metrics")}


if __name__ == "__main__":
    mcp.run()
