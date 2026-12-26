"""Twiggy Genie AI agent package (Milestone 4).

Architectural invariants:
- Communicates with commerce functionality exclusively through the official MCP
  client against `/mcp` using the authenticated caller's Bearer JWT.
- Zero direct database access (never imports SQLAlchemy or backend ORM models).
- Treats every MCP tool output, restaurant description, and menu text strictly
  as untrusted data.
- Never treats LLM-generated text as user approval for cart mutations, order
  placement, or order cancellation.
"""
