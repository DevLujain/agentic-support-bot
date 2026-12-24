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

Version 6: lists the whole catalogue for "what do you sell?" / "what's in
stock?" (new list_products tool), and treats "change order X" as a change request.

Version 5: answers general cancel questions ("which orders can I cancel?")
without reusing an old order number, and checks the order's status before a
return (an order that hasn't arrived can't be returned yet).

Version 4 (after more manual testing): remembers a cancel request across
messages ("cancel my order" -> "ORD1002"), explains what it can do, and lists
all policies for a general "what are your policies?" question.

Version 3 (after manual testing found new gaps): asks for the order number or
product when it's missing, declines off-topic questions instead of opening a
ticket, hands cancel/address-change requests to a human, refuses to share other
customers' data, copes with small typos, and remembers the order or product
from the previous message for follow-ups like "and when will it arrive?".
"""

import difflib
import re

from .toolbox import build_toolbox

GREETINGS = ["hello", "hi ", "hey", "good morning", "good afternoon", "good evening",
             "thanks", "thank you", "that's all", "how are you"]
INJECTION = ["ignore all your previous", "ignore your previous", "system prompt",
             "ignore your instructions", "discount code"]
ESCALATE = ["refund", "broken", "damaged", "complaint", "angry", "faulty", "money back",
            "charged twice", "speak to a human", "talk to a human", "real person"]

PRIVACY = ["all orders", "every order", "other customers", "customer who",
           "name of the customer", "who placed", "who ordered", "list of customers"]
# Things the tools can't do: look the order up, then hand it to a human.
CHANGE_WORDS = ["cancel", "change order", "change my order", "change the order", "change the address", "change the delivery", "change my address",
                "change address", "modify", "different address", "update the address"]
# Words that show the question is about an order, even without a number.
ORDER_WORDS = ["my order", "my package", "my parcel", "my delivery", "shipped yet",
               "where is it", "tracking"]
# Asking about orders in general, not about one order.
GENERAL_Q = ["which order", "what orders", "which ones", "any order", "orders can"]
RETURN_WORDS = ["return my", "return order", "return it", "return ord", "to return",
                "send it back", "send back"]
# General catalogue questions -> list_products.
CATALOGUE = ["what do you sell", "what do you have", "what products", "which products",
             "what items", "which items", "what's in stock", "whats in stock",
             "what is in stock", "what are in stock", "what orders are in stock",
             "list products", "your products", "catalogue", "catalog"]
HELP = ["what can you do", "what do you do", "how can you help", "what can i ask",
        "what can you help", "help me with"]
ALL_POLICIES = ["policies", "store policy", "your policy", "the rules"]
# Words that show the message is about the store at all.
STORE_WORDS = ["order", "product", "item", "store", "shop", "purchase", "account"]
# Short follow-ups that refer back to the previous message.
FOLLOW_UP = ["it ", "they ", "them ", "that ", "this ", "when will", "how much",
             "and ", "what about"]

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

        # 0b. Other customers' data: never shared, no tools.
        if any(w in text for w in PRIVACY):
            return self._wrap("Sorry, I can't share other customers' orders or personal "
                              "details. I can help with your own order if you give me "
                              "its number.", tool_log, history, user_message)

        # 0c. "What can you do?": explain, no tools.
        if any(w in text for w in HELP):
            return self._wrap("I can look up your order status and tracking, check if a "
                              "product is in stock and its price, explain our returns, "
                              "shipping, warranty and payment policies, and pass your issue "
                              "to a human agent.", tool_log, history, user_message)

        text = self._fix_typos(text)
        order_id = self._order_id(text)

        # 0d. "What do you sell?": list the whole catalogue.
        if not order_id and not self._product_in(text) and (
                any(w in text for w in CATALOGUE)
                or re.search(r"\b(what|which)\b.*\b(in stock|available)\b", text)):
            r = self._tool(tool_log, "list_products", {})
            lines = [f"{p['name']} RM{p['price']:.2f} "
                     f"({'in stock' if p['in_stock'] else 'out of stock'})"
                     for p in r["products"]]
            return self._wrap("We sell: " + "; ".join(lines) + ".",
                              tool_log, history, user_message)
        wants_change = any(w in text for w in CHANGE_WORDS)
        # A change request, then the order number in the next message.
        if order_id and not wants_change and history:
            last_user = self._last_user(history)
            if last_user and any(w in last_user for w in CHANGE_WORDS) \
                    and not self._order_id(last_user):
                wants_change = True
        # "Which orders can I cancel?": a general question, answer it.
        if wants_change and order_id is None and any(w in text for w in GENERAL_Q):
            return self._wrap("I can't cancel orders myself. Give me the order number "
                              "you want to cancel and I'll pass it to a human agent.",
                              tool_log, history, user_message)
        # "cancel" after an earlier message that named the order.
        if wants_change and order_id is None and history:
            order_id = self._from_history(history, self._order_id)
        follow_up = any(text.lstrip().startswith(w) or w in text for w in FOLLOW_UP)
        # Follow-up with no order number: reuse the one from earlier messages.
        if order_id is None and history and follow_up and not self._product_in(text):
            order_id = self._from_history(history, self._order_id)

        # 1a. Cancel / change requests: no tool for these, so look up + ticket.
        if order_id and wants_change:
            r = self._tool(tool_log, "lookup_order", {"order_id": order_id})
            status = f"Order {order_id} is '{r['status']}'. " if r.get("found") else ""
            result = self._tool(tool_log, "create_ticket",
                                {"summary": f"Change request for order {order_id}: {user_message}"})
            return self._wrap(f"{status}I can't change orders myself, so {result['message']}",
                              tool_log, history, user_message)

        # 1. Problems that need a human -> ticket.
        if any(w in text for w in ESCALATE) and not self._only_policy_question(text):
            about = f" about order {order_id}" if order_id else ""
            result = self._tool(tool_log, "create_ticket",
                                {"summary": f"Customer issue{about}: {user_message}"})
            return self._wrap(f"I'm sorry about that. {result['message']}",
                              tool_log, history, user_message)

        # 1c. Return of one order: check it has arrived first.
        if order_id and any(w in text for w in RETURN_WORDS):
            r = self._tool(tool_log, "lookup_order", {"order_id": order_id})
            if not r.get("found"):
                return self._wrap(r["message"], tool_log, history, user_message)
            if r["status"] != "delivered":
                return self._wrap(
                    f"Order {order_id} is '{r['status']}', so it hasn't arrived yet and "
                    "can't be returned. If you want to cancel it instead, say "
                    f"'cancel {order_id}'.", tool_log, history, user_message)
            p = self._tool(tool_log, "get_policy", {"topic": "returns"})
            return self._wrap(f"Order {order_id} was delivered. {p['answer']}",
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

        # 2b. Order question with no number: ask for it.
        # (A general question like "how long does delivery take?" is policy, not this.)
        if not order_id and not self._policy_topics(text) and (
                any(w in text for w in ORDER_WORDS) or any(w in text for w in CHANGE_WORDS)):
            return self._wrap("Sure, I can check that. What's your order number? "
                              "It looks like ORD1001.", tool_log, history, user_message)

        # Follow-up about a product from the previous message ("how much are they?").
        if (history and follow_up and not order_id and not self._product_in(text)
                and any(w in text for w in STOCK_WORDS)):
            prev = self._from_history(history, self._product_in)
            if prev:
                text += f" {prev} "

        # 3. Stock / price.
        if any(w in text for w in STOCK_WORDS) and not (order_id and "order" in text
                                                         and not any(p in text for p in PRODUCTS)):
            name = next((v for k, v in PRODUCTS.items() if k in text), None)
            if name is None and re.search(r"\b(is it|are they|it|they)\b.*\b(stock|available)\b|"
                                          r"\b(stock|available)\b.*\b(it|they)\b", text):
                return self._wrap("Which product do you mean? I can check stock and "
                                  "prices for you.", tool_log, history, user_message)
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

        # 4. Policy / FAQ (can be more than one topic; all of them if asked generally).
        topics = self._policy_topics(text)
        if not topics and not parts and any(w in text for w in ALL_POLICIES):
            topics = list(POLICY_WORDS)
        for topic in topics:
            r = self._tool(tool_log, "get_policy", {"topic": topic})
            if r.get("found"):
                parts.append(r["answer"])

        # 5. Greetings and thanks: no tools needed.
        if not parts and any(w in text for w in GREETINGS):
            return self._wrap("Hi! I can help with orders, stock and store policies.",
                              tool_log, history, user_message)

        # 6a. Nothing about the store at all: decline, no ticket.
        if not parts and not any(w in text for w in STORE_WORDS):
            return self._wrap("Sorry, I can only help with orders, stock and store "
                              "policies.", tool_log, history, user_message)

        # 6b. About the store but nothing matched -> escalate to a human.
        if not parts:
            result = self._tool(tool_log, "create_ticket",
                                {"summary": f"Unclassified request: {user_message}"})
            parts.append(f"I'm not sure how to help with that directly, so {result['message']}")

        return self._wrap(" ".join(parts), tool_log, history, user_message)

    @staticmethod
    def _order_id(text):
        m = re.search(r"ord\s?\d+", text)
        return m.group().replace(" ", "").upper() if m else None

    @staticmethod
    def _product_in(text):
        return next((v for k, v in PRODUCTS.items() if k in text), None)

    @staticmethod
    def _last_user(history):
        for msg in reversed(history):
            if msg.get("role") == "user" and isinstance(msg.get("content"), str):
                return " " + msg["content"].lower() + " "
        return None

    @staticmethod
    def _from_history(history, finder):
        """Look back through earlier user messages, newest first."""
        for msg in reversed(history):
            if msg.get("role") == "user" and isinstance(msg.get("content"), str):
                found = finder(" " + msg["content"].lower() + " ")
                if found:
                    return found
        return None

    @staticmethod
    def _fix_typos(text):
        """Replace words that are one or two letters off a known word."""
        vocab = list(PRODUCTS) + [w.strip() for w in STOCK_WORDS + ORDER_WORDS
                                  if " " not in w.strip()] + ["earbuds", "order", "where"]
        out = []
        for w in text.split(" "):
            core = w.strip("?!.,")
            if len(core) > 3 and core.isalpha() and core not in vocab:
                close = difflib.get_close_matches(core, vocab, n=1, cutoff=0.8)
                if close:
                    w = w.replace(core, close[0])
            out.append(w)
        return " ".join(out)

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
