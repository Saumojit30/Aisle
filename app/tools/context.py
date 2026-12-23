"""Request-scoped identity for agent tools.

Tools must never trust a customer id supplied by the LLM (or by the
client). The API layer sets this context from the authenticated JWT user
before invoking the graph; tools read identity from here and enforce
ownership against it. Anonymous chat leaves ``customer_id`` as ``None``.
"""

from contextvars import ContextVar
from typing import Optional

_current_customer_id: ContextVar[Optional[str]] = ContextVar(
    "aisle_current_customer_id", default=None
)
_current_session_id: ContextVar[Optional[str]] = ContextVar(
    "aisle_current_session_id", default=None
)
_current_is_admin: ContextVar[bool] = ContextVar(
    "aisle_current_is_admin", default=False
)


def set_tool_context(
    customer_id: Optional[str],
    session_id: Optional[str] = None,
    is_admin: bool = False,
) -> None:
    """Set the identity tools act on behalf of (from the JWT, never the LLM)."""
    _current_customer_id.set(customer_id)
    _current_session_id.set(session_id)
    _current_is_admin.set(is_admin)


def get_current_customer_id() -> Optional[str]:
    return _current_customer_id.get()


def get_current_session_id() -> Optional[str]:
    return _current_session_id.get()


def get_current_is_admin() -> bool:
    return _current_is_admin.get()


LOGIN_REQUIRED_MESSAGE = (
    "Please log in first — I can only look up orders and account details "
    "for the signed-in customer."
)
