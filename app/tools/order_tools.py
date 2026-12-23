from typing import Optional
from langchain_core.tools import tool
from sqlmodel import select
from app.db.database import async_session_maker
from app.db.models import Order, PendingApproval
from app.tools.context import (
    LOGIN_REQUIRED_MESSAGE,
    get_current_customer_id,
    get_current_is_admin,
    get_current_session_id,
)
from app.tools.utils import run_async_sync


async def _get_order_db(order_id: str) -> Optional[Order]:
    async with async_session_maker() as session:
        res = await session.execute(select(Order).where(Order.id == order_id))
        return res.scalar_one_or_none()


def _owned_order(order: Optional[Order]) -> Optional[Order]:
    """Return the order only if the signed-in customer owns it (or is admin).

    Orders belonging to someone else look exactly like missing orders, so
    existence of other customers' orders is never leaked.
    """
    if order is None:
        return None
    if get_current_is_admin() or order.customer_id == get_current_customer_id():
        return order
    return None


@tool
def get_order_status(order_id: str) -> str:
    """Look up the status and details of one of the signed-in customer's orders."""
    if not get_current_customer_id():
        return LOGIN_REQUIRED_MESSAGE
    try:
        order = _owned_order(run_async_sync(_get_order_db(order_id)))
    except Exception:
        order = None
    if not order:
        return f"Order '{order_id}' not found."
    items_str = ", ".join(
        f"{item.get('name', 'Item')} x{item.get('quantity', 1)}" for item in order.items
    )
    lines = [
        f"Order {order.id} — Status: {order.status}",
        f"Items: {items_str}",
        f"Total: ${order.total:.2f}",
        f"Created At: {order.created_at}",
    ]
    if order.tracking_number:
        lines.append(f"Tracking: {order.tracking_number}")
    return "\n".join(lines)


@tool
def track_shipment(order_id: str) -> str:
    """Get tracking information for a shipped order of the signed-in customer."""
    if not get_current_customer_id():
        return LOGIN_REQUIRED_MESSAGE
    try:
        order = _owned_order(run_async_sync(_get_order_db(order_id)))
    except Exception:
        order = None
    if not order:
        return f"Order '{order_id}' not found."
    if order.status not in ("shipped", "delivered"):
        return f"Order {order_id} has not shipped yet (current status: {order.status})."
    return (
        f"Order {order.id}\n"
        f"Status: {order.status}\n"
        f"Tracking Number: {order.tracking_number or 'TRK-GENERIC-12345'}"
    )


async def _request_cancellation_db(order_id: str, reason: str) -> str:
    """Approval-gated cancellation: create a PendingApproval, do NOT cancel.

    A manager approves or rejects in the admin queue; approval is what
    actually executes the cancellation (POST /admin/approvals/{id}/respond).
    """
    customer_id = get_current_customer_id()
    session_id = get_current_session_id() or "unknown"
    async with async_session_maker() as session:
        res = await session.execute(select(Order).where(Order.id == order_id))
        order = _owned_order(res.scalar_one_or_none())
        if not order:
            return f"Order '{order_id}' not found."
        if order.status in ("shipped", "delivered"):
            return f"Cannot cancel order {order_id} – it has already been {order.status}."
        if order.status == "cancelled":
            return f"Order {order_id} is already cancelled."

        # Dedupe: one pending cancellation request per order.
        res = await session.execute(
            select(PendingApproval).where(
                PendingApproval.customer_id == customer_id,
                PendingApproval.action_type == "cancel_order",
                PendingApproval.status == "pending",
            )
        )
        for existing in res.scalars().all():
            if (existing.payload or {}).get("order_id") == order_id:
                return (
                    f"A cancellation request for order {order_id} is already "
                    f"pending manager approval (approval ID: {existing.id}). "
                    "The order has not been cancelled yet."
                )

        approval = PendingApproval(
            thread_id=session_id,
            session_id=session_id,
            customer_id=customer_id,
            action_type="cancel_order",
            payload={"order_id": order_id, "reason": reason},
        )
        session.add(approval)
        await session.commit()
        await session.refresh(approval)
        return (
            f"Cancellation request for order {order_id} submitted for manager "
            f"approval (approval ID: {approval.id}). The order has NOT been "
            "cancelled yet — it will only be cancelled if a manager approves "
            "the request."
        )


@tool
def cancel_order(order_id: str, reason: str) -> str:
    """Request cancellation of an order that hasn't shipped yet.

    This does not cancel immediately: it files a request that a manager
    must approve before the cancellation is executed.
    """
    if not get_current_customer_id():
        return LOGIN_REQUIRED_MESSAGE
    try:
        return run_async_sync(_request_cancellation_db(order_id, reason))
    except Exception as e:
        return f"Failed to request cancellation for order '{order_id}': {str(e)}"


async def _get_order_history_db(customer_id: str, limit: int = 10) -> str:
    async with async_session_maker() as session:
        res = await session.execute(
            select(Order).where(Order.customer_id == customer_id).limit(limit)
        )
        orders = res.scalars().all()
        if not orders:
            return "No orders found for your account."
        lines = [f"Found {len(orders)} order(s):"]
        for o in orders:
            lines.append(f"  • {o.id} — {o.status} — ${o.total:.2f} ({o.created_at[:10]})")
        return "\n".join(lines)


@tool
def get_order_history(limit: Optional[int] = 10) -> str:
    """Retrieve recent orders for the signed-in customer."""
    customer_id = get_current_customer_id()
    if not customer_id:
        return LOGIN_REQUIRED_MESSAGE
    try:
        return run_async_sync(_get_order_history_db(customer_id, limit or 10))
    except Exception as e:
        return f"Failed to fetch order history: {str(e)}"
