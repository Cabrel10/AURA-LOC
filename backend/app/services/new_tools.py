"""
New tools registry and runner.
This module handles dispatch to new/external tools.
"""
import logging

logger = logging.getLogger(__name__)

# Register new tools here
NEW_TOOLS = {
    # Examples:
    # "ghostintel": run_ghostintel,
    # "telespotter": run_telespotter,
}


def is_new_tool(tool_name: str) -> bool:
    """Check if a tool is registered as a new tool."""
    return tool_name.lower() in NEW_TOOLS


def run_new_tool(tool_name: str, target: str) -> dict:
    """Run a new tool by name."""
    runner = NEW_TOOLS.get(tool_name.lower())
    if not runner:
        return {
            "tool": tool_name,
            "status": "error",
            "error": f"Unknown new tool: {tool_name}",
            "found": False,
        }
    
    logger.info(f"[{tool_name}] Running new tool")
    return runner(target)
