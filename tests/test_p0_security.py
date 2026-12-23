"""P0 honesty/security regression tests.

Covers: API authorization + ownership, approval-gated cancellation,
tool identity context, supervisor routing regressions, and budget usage
recording. Runs against a temporary SQLite database (seeded demo data:
customer@example.com/password123 owns ord_1001+ord_1002,
admin@aisle.com/admin123 is admin, ord_1003 belongs to another customer).
"""

import asyncio

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage, HumanMessage
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import sessionmaker
from sqlmodel import select

import app.db.database as database_module
import app.db.seed as seed_module
import app.memory.customer_memory as memory_module
import app.tools.customer_tools as customer_tools_module
import app.tools.order_tools as order_tools_module
import app.tools.product_tools as product_tools_module
from app.agents.supervisor import SupervisorAgent
from app.db.models import Order, PendingApproval
from app.main import app
from app.security.budget_controller import (
    BudgetConfig,
    BudgetController,
    record_usage_from_messages,
)
from app.tools import order_tools
from app.tools.context import set_tool_context

CUSTOMER = ("customer@example.com", "password123")
ADMIN = ("admin@aisle.com", "admin123")


@pytest.fixture()
def client(tmp_path, monkeypatch):
    """TestClient backed by a fresh temp SQLite DB with seeded demo data."""
    engine = create_async_engine(
        f"sqlite+aiosqlite:///{tmp_path}/test.db",
        connect_args={"check_same_thread": False},
    )
    maker = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    for module in (
        database_module,
        seed_module,
        memory_module,
        customer_tools_module,
        order_tools_module,
        product_tools_module,
    ):
        monkeypatch.setattr(module, "async_session_maker", maker, raising=False)
    monkeypatch.setattr(database_module, "async_engine", engine)
    monkeypatch.setattr(seed_module, "async_engine", engine, raising=False)

    asyncio.run(seed_module.seed_data())
    set_tool_context(None, session_id=None)
    yield TestClient(app)
    set_tool_context(None, session_id=None)
    asyncio.run(engine.dispose())


def login(client, creds):
    res = client.post(
        "/auth/login", data={"username": creds[0], "password": creds[1]}
    )
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def order_status(order_id):
    async def _get():
        async with database_module.async_session_maker() as session:
            res = await session.execute(select(Order).where(Order.id == order_id))
            return res.scalar_one().status

    return asyncio.run(_get())


def pending_approvals():
    async def _get():
        async with database_module.async_session_maker() as session:
            res = await session.execute(
                select(PendingApproval).where(PendingApproval.status == "pending")
            )
            return res.scalars().all()

    return asyncio.run(_get())


# ---------------------------------------------------------------------------
# API authorization / ownership
# ---------------------------------------------------------------------------

def test_unauthenticated_orders_401(client):
    assert client.get("/orders").status_code == 401
    assert client.get("/orders/ord_1001").status_code == 401
    assert client.get("/admin/approvals").status_code == 401
    assert client.get("/memory/customers").status_code == 401
    assert client.get("/budget/sess-1").status_code == 401


def test_customer_lists_only_own_orders(client):
    headers = login(client, CUSTOMER)
    res = client.get("/orders", headers=headers)
    assert res.status_code == 200
    ids = {o["id"] for o in res.json()}
    assert ids == {"ord_1001", "ord_1002"}


def test_admin_lists_all_orders(client):
    headers = login(client, ADMIN)
    ids = {o["id"] for o in client.get("/orders", headers=headers).json()}
    assert {"ord_1001", "ord_1002", "ord_1003"} <= ids


def test_other_customers_order_404(client):
    headers = login(client, CUSTOMER)
    assert client.get("/orders/ord_1003", headers=headers).status_code == 404
    assert client.get("/orders/ord_1001", headers=headers).status_code == 200


def test_customer_cannot_access_admin_approvals(client):
    headers = login(client, CUSTOMER)
    assert client.get("/admin/approvals", headers=headers).status_code == 403
    res = client.post(
        "/admin/approvals/whatever/respond",
        json={"action": "approved"},
        headers=headers,
    )
    assert res.status_code == 403
    assert client.get("/memory/customers", headers=headers).status_code == 403


def test_register_role_admin_still_customer(client):
    res = client.post(
        "/auth/register",
        json={"email": "sneaky@example.com", "password": "password123", "role": "admin"},
    )
    assert res.status_code == 200
    assert res.json()["role"] == "customer"
    headers = {"Authorization": f"Bearer {res.json()['access_token']}"}
    assert client.get("/admin/approvals", headers=headers).status_code == 403


def test_memory_profile_self_or_admin_only(client):
    headers = login(client, CUSTOMER)
    assert client.get("/memory/customers/usr_cust_123", headers=headers).status_code == 200
    assert client.get("/memory/customers/usr_admin_999", headers=headers).status_code == 404


# ---------------------------------------------------------------------------
# Approval-gated cancellation
# ---------------------------------------------------------------------------

def _request_cancellation(client):
    """Customer asks the tool to cancel ord_1002; returns approval id."""
    set_tool_context("usr_cust_123", session_id="sess-test")
    result = order_tools.cancel_order.invoke(
        {"order_id": "ord_1002", "reason": "Changed mind"}
    )
    assert "manager approval" in result
    approvals = pending_approvals()
    assert len(approvals) == 1
    return approvals[0].id


def test_cancel_tool_creates_pending_approval_without_cancelling(client):
    approval_id = _request_cancellation(client)
    assert approval_id
    assert order_status("ord_1002") == "processing"

    # Second request dedupes instead of creating another approval.
    result = order_tools.cancel_order.invoke(
        {"order_id": "ord_1002", "reason": "Again"}
    )
    assert "already" in result and "pending" in result
    assert len(pending_approvals()) == 1


def test_admin_approve_executes_cancellation(client):
    approval_id = _request_cancellation(client)
    headers = login(client, ADMIN)
    listed = client.get("/admin/approvals", headers=headers)
    assert [a["id"] for a in listed.json()] == [approval_id]

    res = client.post(
        f"/admin/approvals/{approval_id}/respond",
        json={"action": "approved"},
        headers=headers,
    )
    assert res.status_code == 200
    assert order_status("ord_1002") == "cancelled"


def test_admin_reject_leaves_order_unchanged(client):
    approval_id = _request_cancellation(client)
    headers = login(client, ADMIN)
    res = client.post(
        f"/admin/approvals/{approval_id}/respond",
        json={"action": "rejected", "reason": "No"},
        headers=headers,
    )
    assert res.status_code == 200
    assert order_status("ord_1002") == "processing"


def test_double_respond_409(client):
    approval_id = _request_cancellation(client)
    headers = login(client, ADMIN)
    first = client.post(
        f"/admin/approvals/{approval_id}/respond",
        json={"action": "rejected"},
        headers=headers,
    )
    assert first.status_code == 200
    second = client.post(
        f"/admin/approvals/{approval_id}/respond",
        json={"action": "approved"},
        headers=headers,
    )
    assert second.status_code == 409
    assert order_status("ord_1002") == "processing"


# ---------------------------------------------------------------------------
# Tool identity context
# ---------------------------------------------------------------------------

def test_tool_other_customers_order_not_found(client):
    set_tool_context("usr_cust_123", session_id="sess-test")
    result = order_tools.get_order_status.invoke({"order_id": "ord_1003"})
    assert "not found" in result
    assert "cust_456" not in result


def test_tool_no_context_asks_to_log_in(client):
    set_tool_context(None, session_id="sess-anon")
    result = order_tools.get_order_status.invoke({"order_id": "ord_1001"})
    assert "log in" in result.lower()
    result = order_tools.cancel_order.invoke(
        {"order_id": "ord_1002", "reason": "x"}
    )
    assert "log in" in result.lower()
    assert pending_approvals() == []


def test_tool_order_history_uses_context_identity(client):
    set_tool_context("usr_cust_123", session_id="sess-test")
    result = order_tools.get_order_history.invoke({})
    assert "ord_1001" in result and "ord_1002" in result
    assert "ord_1003" not in result


# ---------------------------------------------------------------------------
# Supervisor routing regressions
# ---------------------------------------------------------------------------

def _route(text):
    supervisor = SupervisorAgent()
    return supervisor.decide({"messages": [HumanMessage(content=text)]})[
        "routing_decision"
    ]


def test_router_shipping_is_not_greeting():
    # "hi" inside "shipping"/"this" must not trigger the greeting route.
    assert _route("shipping info for this item") == "order"


def test_router_greeting_plus_order_routes_to_order():
    assert _route("hi, where is my order ord_1001") == "order"


def test_router_refund_beats_recommendation_and_greeting():
    assert _route("hello, I want a refund for this product") == "support"


# ---------------------------------------------------------------------------
# Budget usage recording
# ---------------------------------------------------------------------------

def test_budget_helper_records_usage_from_messages():
    budget = BudgetController(BudgetConfig())
    messages = [
        HumanMessage(content="hi"),
        AIMessage(
            content="hello",
            usage_metadata={"input_tokens": 100, "output_tokens": 50, "total_tokens": 150},
            response_metadata={"model_name": "gemini-3.5-flash-lite"},
        ),
        AIMessage(content="no usage here"),
    ]
    recorded = record_usage_from_messages(
        budget, "sess-budget", messages, fallback_model="gemini-3.5-flash-lite"
    )
    assert recorded == 1
    summary = budget.get_summary("sess-budget")
    assert summary["session_tokens"] == 150
    assert summary["session_cost"] > 0
