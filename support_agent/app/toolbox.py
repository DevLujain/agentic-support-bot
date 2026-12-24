"""
toolbox.py
----------
One small interface for "the tools the agent can use", with two versions:

  LocalToolbox - calls the Python functions in tools.py directly (the old way).
  MCPToolbox   - starts the MCP server (mcp_server.py) and talks to it as an
                 MCP client. The agent asks the server which tools exist, and
                 every tool call goes through MCP.

Both have the same two methods, so the agents don't care which one they get:
    schemas() -> list of tools in the format Claude expects
    call(name, arguments) -> dict with the tool's result

The MCP client is async, but the rest of the project is plain synchronous
code. So MCPToolbox runs the MCP session on a background event loop and keeps
the connection open, instead of starting a new server for every call.
"""

import asyncio
import json
import os
import sys
import threading

from .tools import TOOL_FUNCTIONS, TOOL_SCHEMAS


class LocalToolbox:
    name = "local"

    def schemas(self) -> list:
        return TOOL_SCHEMAS

    def call(self, name: str, arguments: dict) -> dict:
        fn = TOOL_FUNCTIONS.get(name)
        if fn is None:
            return {"error": f"Unknown tool {name}"}
        try:
            return fn(**arguments)
        except TypeError as e:  # wrong or missing arguments from the model
            return {"error": f"Bad arguments for {name}: {e}"}


class MCPToolbox:
    """MCP client that keeps one connection to the support-tools server."""

    name = "mcp"

    def __init__(self, command: str | None = None, args: list | None = None):
        # By default, start our own server with the same Python interpreter.
        self.command = command or sys.executable
        self.args = args or ["-m", "app.mcp_server"]
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._loop.run_forever, daemon=True)
        self._thread.start()
        self._session = None
        self._stop = None
        self._ready = threading.Event()
        self._error = None
        self._runner = asyncio.run_coroutine_threadsafe(self._connect(), self._loop)
        self._ready.wait(timeout=30)
        if self._error:
            raise RuntimeError(f"Could not start the MCP server: {self._error}")
        if self._session is None:
            raise RuntimeError("Timed out starting the MCP server")
        self._schemas = self._run(self._list_tools())

    async def _connect(self):
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        params = StdioServerParameters(
            command=self.command,
            args=self.args,
            cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            env=dict(os.environ),
        )
        try:
            async with stdio_client(params) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    self._session = session
                    self._stop = asyncio.Event()
                    self._ready.set()
                    await self._stop.wait()  # stay connected until close()
        except Exception as e:  # noqa: BLE001 - report any start-up problem
            self._error = e
            self._ready.set()

    def _run(self, coro, timeout: float = 60):
        return asyncio.run_coroutine_threadsafe(coro, self._loop).result(timeout)

    async def _list_tools(self) -> list:
        result = await self._session.list_tools()
        # Turn MCP's tool list into the format the Anthropic API expects.
        return [
            {
                "name": t.name,
                "description": t.description or "",
                "input_schema": t.input_schema,
            }
            for t in result.tools
        ]

    async def _call_tool(self, name: str, arguments: dict) -> dict:
        result = await self._session.call_tool(name, arguments)
        if getattr(result, "is_error", False):
            text = " ".join(getattr(c, "text", "") for c in result.content)
            return {"error": text or f"Tool {name} failed"}
        structured = getattr(result, "structured_content", None)
        if structured:
            # Tools that return a dict may be wrapped as {"result": {...}}.
            if set(structured) == {"result"} and isinstance(structured["result"], dict):
                return structured["result"]
            return structured
        for c in result.content:
            text = getattr(c, "text", None)
            if text:
                try:
                    return json.loads(text)
                except json.JSONDecodeError:
                    return {"text": text}
        return {}

    def schemas(self) -> list:
        return self._schemas

    def call(self, name: str, arguments: dict) -> dict:
        return self._run(self._call_tool(name, arguments))

    def close(self):
        if self._stop is not None:
            self._loop.call_soon_threadsafe(self._stop.set)
            try:
                self._runner.result(timeout=10)
            except Exception:  # noqa: BLE001
                pass
        self._loop.call_soon_threadsafe(self._loop.stop)


def build_toolbox():
    """MCP by default. Set USE_MCP=0 to call the functions directly."""
    if os.environ.get("USE_MCP", "1") == "0":
        return LocalToolbox()
    return MCPToolbox()
