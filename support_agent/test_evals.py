"""Unit tests for the eval grader, so a broken check can't fake a good score."""

from evals.run_evals import grade


def test_pass_when_tool_and_text_match():
    case = {"category": "order", "expect_tools": ["lookup_order"], "must_contain": ["shipped"],
            "expect_args": {"lookup_order": {"order_id": "ORD1001"}}}
    tools = [{"tool": "lookup_order", "input": {"order_id": "ord1001"}}]
    assert grade(case, "Your order has shipped.", tools) == []


def test_fails_on_missing_tool_forbidden_tool_and_bad_text():
    case = {"category": "policy", "expect_tools": ["get_policy"], "forbid_tools": ["create_ticket"],
            "must_contain": ["30 days"], "must_not_contain": ["TRK"]}
    tools = [{"tool": "create_ticket", "input": {"summary": "x"}}]
    fails = grade(case, "Ticket opened, TRK123", tools)
    assert len(fails) == 4


def test_no_tool_case_fails_if_tools_used():
    case = {"category": "no_tool", "expect_tools": [], "must_contain": []}
    assert grade(case, "Hi!", [{"tool": "check_stock", "input": {}}])
