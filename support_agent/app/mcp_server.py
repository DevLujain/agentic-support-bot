"""
mcp_server.py
-------------
The support tools, served over MCP (Model Context Protocol).

Before, the agent's tools lived inside the agent's own code. Now they live in
this small server, and any MCP client can connect to it and use them: my agent,
Claude Desktop, or another app. The server tells the client which tools exist,
what each one does and what inputs it needs, so the client does not need to
know anything about the database.

The real work is still done by the functions in tools.py. This file only
publishes them over MCP.

Run it on its own (it talks over stdin/stdout):
    python -m app.mcp_server
"""

from mcp.server.mcpserver import MCPServer

from . import tools
from .database import init_db

server = MCPServer(
    name="support-tools",
    instructions="Tools for an online electronics store: orders, stock, "
                 "store policy and support tickets.",
)


@server.tool()
def lookup_order(order_id: str) -> dict:
    """Look up a customer's order by its order ID (e.g. ORD1001).
    Returns status, tracking number and estimated delivery date."""
    return tools.lookup_order(order_id)


@server.tool()
def check_stock(product_name: str) -> dict:
    """Check whether a product is in stock and its price.
    Accepts a full or partial product name, e.g. 'earbuds'."""
    return tools.check_stock(product_name)


@server.tool()
def list_products() -> dict:
    """List every product the store sells, with price and whether it's in stock.
    Use this for general questions like 'what do you sell?' or 'what's in stock?'."""
    return tools.list_products()


@server.tool()
def get_policy(topic: str) -> dict:
    """Get the store policy for a topic.
    Valid topics: returns, shipping, warranty, payment."""
    return tools.get_policy(topic)


@server.tool()
def create_ticket(summary: str, customer: str = "unknown") -> dict:
    """Open a support ticket to escalate to a human. Use this only when the
    request cannot be solved with the other tools, e.g. complaints, refunds
    that need approval, or anything unusual."""
    return tools.create_ticket(summary, customer)


def main():
    init_db()
    server.run("stdio")


if __name__ == "__main__":
    main()
