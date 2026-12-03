import asyncio
import os
import sys
from datetime import timedelta

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from backend.config import ROOT, Settings


def server_env(settings: Settings, project_id: str, *, internet: bool = False) -> dict[str, str]:
    env = {"INKFLOW_PROJECT_SCOPE": project_id, "SQLITE_PATH": str(settings.database),
           "WIKIMEDIA_USER_AGENT": settings.wiki_agent, "PYTHONUTF8": "1"}
    if internet:
        names = {"http_proxy", "https_proxy", "all_proxy", "no_proxy", "ssl_cert_file", "ssl_cert_dir"}
        env.update((key, value) for key, value in os.environ.items() if key.lower() in names)
    return env


def call_server(name: str, tool: str, arguments: dict, settings: Settings, project_id: str) -> dict:
    async def invoke() -> dict:
        params = StdioServerParameters(command=sys.executable, args=["-m", f"backend.mcp_servers.{name}"],
                                       cwd=ROOT, env=server_env(settings, project_id, internet=name == "wikimedia"))
        async with asyncio.timeout(35), stdio_client(params) as (reader, writer):
            async with ClientSession(reader, writer, read_timeout_seconds=timedelta(seconds=25)) as session:
                await session.initialize()
                result = await session.call_tool(tool, arguments)
                if result.isError:
                    raise ValueError(f"La herramienta {tool} devolvió un error.")
                if result.structuredContent is None:
                    raise ValueError(f"La herramienta {tool} no devolvió un resultado estructurado.")
                return result.structuredContent

    return asyncio.run(invoke())
