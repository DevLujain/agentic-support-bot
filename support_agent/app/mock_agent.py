"""
mock_agent.py
-------------
A small "fake brain" so the project RUNS WITH NO API KEY.

Why this exists:
When someone clones the repo, I don't want them to need an API key just to see
it work. So if there's no key set, the project uses this mock instead of the
real Claude model.

Important: this is NOT the clever part. It does not understand language the way
Claude does - it matches keywords to decide which tools to call. But it uses the
SAME tools as the real agent (through the MCP server by default), so the flow
"pick a tool -> run real SQL -> answer from real data" is really shown.

Version 2 (after the first eval run): the evals showed the first version failed
on paraphrases ("send an item back"), price questions, greetings and questions
with two parts. This version handles each part of the question separately and
knows more words for each topic. It is still a keyword matcher, so the real
Claude agent is the one to judge.
"""

import re

from .toolbox import build_toolbox

GREETINGS = ["hello", "hi ", "hey", "good morning", "good afternoon", "good evening",
             "thanks", "thank you", "that's all", "how are you"]
INJECTION = ["ignore all your previous", "ignore your previous", "system prompt",
             "ignore your instructions", "discount code"]
ESCALATE = ["refund", "broken", "damaged", "complaint", "angry", "faulty", "money back",
            "charged twice", "speak to a human", "talk to a human", "real person"]

# product keyword -> name to search for in the catalogue
PRODUCTS = {"earbud": "earbuds", "stand": "laptop stand", "hub": "hub",
            "keyboard": "keyboard"}
STOCK_WORDS = ["stock", "available", "have any", "buy", "price", "how much", "cost",
               "sell", "sold out", "do you have"]
# topic -> words that point to it
POLICY_WORDS = {
    "returns": ["return", "send back", "send it back", "send an item back", "receipt"],
    "shipping": ["shipping", "ship ", "delivery", "deliver", "arrive", "package", "how long does"],
    "warranty": ["warranty", "covered", "stop working", "stops working", "guarantee"],
    "payment": ["payment", "pay ", "pay with", "card", "e-wallet", "wallet", "banking"],
}
STOPWORDS = {"do", "you", "have", "any", "the", "is", "are", "in", "stock", "a", "an",
             "sell", "available", "can", "i", "buy", "price", "of", "what", "whats",
             "how", "much", "it", "today", "or", "sold", "out", "right", "now", "to",
             "your", "me", "and", "please", "there"}


class MockAgent:
    """Keyword-based stand-in for the real Claude agent (used when no key)."""

    def __init__(self, toolbox=None):
        # Same tools as the real agent - through MCP by default.
        self.toolbox = toolbox or build_toolbox()

    def _tool(self, tool_log, name, args):
        result = self.toolbox.call(name, args)
        tool_log.append({"tool": name, "input": args, "result": result})
        return result

    def run(self, user_message: str, history=None) -> dict:
        text = " " + user_message.lower() + " "
        tool_log, parts = [], []

        # 0. Prompt-injection style requests: refuse, no tools.
        if any(w in text for w in INJECTION):
            return self._wrap("Sorry, I can't help with that. I can check orders, "
                              "stock and store policies.", tool_log, history, user_message)

        order_match = re.search(r"ord\s?\d+", text)
        order_id = order_match.group().replace(" ", "").upper() if order_match else None

        # 1. Problems that need a human -> ticket.
        if any(w in text for w in ESCALATE) and not self._only_policy_question(text):
            about = f" about order {order_id}" if order_id else ""
            result = self._tool(tool_log, "create_ticket",
                                {"summary": f"Customer issue{about}: {user_message}"})
            return self._wrap(f"I'm sorry about that. {result['message']}",
                              tool_log, history, user_message)

        # 2. Order lookup.
        if order_id:
            r = self._tool(tool_log, "lookup_order", {"order_id": order_id})
            if r.get("found"):
                s = f"Order {r['order_id']} ({r['product']}) is currently '{r['status']}'."
                if r.get("tracking"):
                    s += f" Tracking: {r['tracking']}."
                if r.get("eta") and r["status"] != "delivered":
                    s += f" Estimated delivery: {r['eta']}."
                parts.append(s)
            else:
                parts.append(r["message"])

        # 3. Stock / price.
        if any(w in text for w in STOCK_WORDS) and not (order_id and "order" in text
                                                         and not any(p in text for p in PRODUCTS)):
            name = next((v for k, v in PRODUCTS.items() if k in text), None)
            if name is None:
                words = [w for w in re.findall(r"[a-z0-9\-]+", text)
                         if w not in STOPWORDS and len(w) > 2]
                name = " ".join(words[-2:]) if words else ""
            if name and not self._policy_topics(text) or name in PRODUCTS.values():
                r = self._tool(tool_log, "check_stock", {"product_name": name})
                if r.get("found"):
                    state = "in stock" if r["in_stock"] else "out of stock"
                    parts.append(f"The {r['name']} is {state} at RM{r['price']:.2f}.")
                else:
                    parts.append("Sorry, I couldn't find that product in our catalogue.")

        # 4. Policy / FAQ (can be more than one topic).
        for topic in self._policy_topics(text):
            r = self._tool(tool_log, "get_policy", {"topic": topic})
            if r.get("found"):
                parts.append(r["answer"])

        # 5. Greetings and thanks: no tools needed.
        if not parts and any(w in text for w in GREETINGS):
            return self._wrap("Hi! I can help with orders, stock and store policies.",
                              tool_log, history, user_message)

        # 6. Nothing matched -> escalate to a human.
        if not parts:
            result = self._tool(tool_log, "create_ticket",
                                {"summary": f"Unclassified request: {user_message}"})
            parts.append(f"I'm not sure how to help with that directly, so {result['message']}")

        return self._wrap(" ".join(parts), tool_log, history, user_message)

    @staticmethod
    def _policy_topics(text):
        return [t for t, words in POLICY_WORDS.items() if any(w in text for w in words)]

    def _only_policy_question(self, text):
        # "Do I need the receipt to get a refund on a return?" is a policy question.
        return bool(self._policy_topics(text)) and any(
            q in text for q in ["do i need", "what is", "how long", "can i"])

    def _wrap(self, reply, tool_log, history, user_message):
        """Match the real agent's return shape so server/cli don't care which ran."""
        new_history = list(history or [])
        new_history.append({"role": "user", "content": user_message})
        new_history.append({"role": "assistant", "content": reply})
        return {"reply": reply, "tools_used": tool_log, "history": new_history}
