"""
test_mcp.py
-----------
Checks that the MCP server publishes the four tools, and that calling them
through MCP gives the same results as calling the Python functions directly.
No API key needed.
"""

import os
import tempfile

os.environ.setdefault("SUPPORT_DB_PATH", os.path.join(tempfile.mkdtemp(), "test.db"))

import pytest  # noqa: E402

from app.database import init_db  # noqa: E402
from app.toolbox import LocalToolbox, MCPToolbox  # noqa: E402


@pytest.fixture(scope="module")
def boxes():
    init_db()
    mcp_box = MCPToolbox()
    yield LocalToolbox(), mcp_box
    mcp_box.close()


def test_server_lists_all_tools(boxes):
    _, mcp_box = boxes
    names = {t["name"] for t in mcp_box.schemas()}
    assert names == {"lookup_order", "check_stock", "list_products", "get_policy", "create_ticket"}
    for t in mcp_box.schemas():
        assert t["description"]
        assert t["input_schema"]["type"] == "object"


@pytest.mark.parametrize("name,args", [
    ("lookup_order", {"order_id": "ORD1001"}),
    ("lookup_order", {"order_id": "ORD9999"}),
    ("list_products", {}),
    ("check_stock", {"product_name": "hub"}),
    ("get_policy", {"topic": "returns"}),
    ("get_policy", {"topic": "unknown"}),
])
def test_mcp_matches_local(boxes, name, args):
    local, mcp_box = boxes
    assert mcp_box.call(name, args) == local.call(name, args)


def test_ticket_through_mcp(boxes):
    _, mcp_box = boxes
    r = mcp_box.call("create_ticket", {"summary": "test ticket"})
    assert r["created"] is True and isinstance(r["ticket_id"], int)


def test_bad_arguments_return_error(boxes):
    _, mcp_box = boxes
    assert "error" in mcp_box.call("lookup_order", {})
