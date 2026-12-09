import asyncio
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from typing import Any

try:
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    HAS_MCP = True
except ImportError:
    ClientSession = None  # type: ignore[assignment]
    StdioServerParameters = None  # type: ignore[assignment]
    stdio_client = None  # type: ignore[assignment]
    HAS_MCP = False

DEFAULT_MCP_SERVER_SCRIPT = os.environ.get(
    "JARVIS_CHROME_MCP_SERVER",
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "chrome_mcp_server.py"),
)
DEFAULT_MCP_TIMEOUT_SEC = float(os.environ.get("JARVIS_CHROME_MCP_TIMEOUT", "20.0"))


async def _call_mcp_tool(
    tool_name: str,
    arguments: dict[str, Any],
    server_script: str = DEFAULT_MCP_SERVER_SCRIPT,
) -> str:
    if not HAS_MCP:
        return "La librería 'mcp' no está instalada. Ejecuta: pip install mcp"
    if not os.path.isfile(server_script):
        return f"Servidor MCP no encontrado en: {server_script}"

    server_params = StdioServerParameters(
        command=sys.executable,
        args=[server_script],
    )
    try:
        async with asyncio.timeout(DEFAULT_MCP_TIMEOUT_SEC):
            async with stdio_client(server_params) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    result = await session.call_tool(tool_name, arguments=arguments or {})
                    texts = [
                        getattr(chunk, "text", "").strip()
                        for chunk in (result.content or [])
                        if getattr(chunk, "text", "").strip()
                    ]
                    return " ".join(texts) or "Listo."
    except TimeoutError:
        return f"Tiempo de espera agotado ejecutando herramienta MCP '{tool_name}'."
    except Exception as exc:
        return f"Error ejecutando herramienta MCP '{tool_name}': {exc}"


def call_chrome_mcp(
    tool_name: str,
    arguments: dict[str, Any] | None = None,
    server_script: str = DEFAULT_MCP_SERVER_SCRIPT,
) -> str:
    """Ejecuta una herramienta MCP de forma segura haya o no un event loop activo."""
    coro = _call_mcp_tool(tool_name, arguments or {}, server_script=server_script)
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)

    with ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, coro).result(timeout=DEFAULT_MCP_TIMEOUT_SEC + 5.0)
