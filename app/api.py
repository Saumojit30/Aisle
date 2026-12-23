import logging
import uuid
import json
import asyncio
from typing import Optional, AsyncGenerator, List
from fastapi import APIRouter, HTTPException, Query, Request, Depends, status
from fastapi.responses import StreamingResponse
from fastapi.security import OAuth2PasswordRequestForm
from pydantic import BaseModel, EmailStr
from sqlmodel import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.graph.graph import get_graph
from app.graph.state import AgentState
from app.config import settings
from app.security.budget_controller import get_budget_controller, record_usage_from_messages
from app.tools.context import set_tool_context
from app.security.auth import (
    hash_password,
    verify_password,
    create_access_token,
    get_current_user,
    get_current_admin,
    get_optional_user,
)
from app.db.database import get_async_session
from app.db.models import User, Product, Order, CustomerProfile, PendingApproval
from langchain_core.messages import HumanMessage

logger = logging.getLogger(__name__)
router = APIRouter()


# ---------------------------------------------------------------------------
# Request / Response models
# ---------------------------------------------------------------------------

class UserRegisterRequest(BaseModel):
    email: str
    password: str
    role: Optional[str] = "customer"


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user_id: str
    email: str
    role: str


class ChatRequest(BaseModel):
    message: str
    session_id: Optional[str] = None
    customer_id: Optional[str] = None


class ChatResponse(BaseModel):
    session_id: str
    reply: str
    budget: dict


# ---------------------------------------------------------------------------
# Auth Endpoints
# ---------------------------------------------------------------------------

@router.post("/auth/register", response_model=TokenResponse)
async def register_user(
    req: UserRegisterRequest,
    session: AsyncSession = Depends(get_async_session),
):
    """Register a new user and return an access token."""
    res = await session.execute(select(User).where(User.email == req.email))
    existing = res.scalar_one_or_none()
    if existing:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Email is already registered",
        )

    user = User(
        email=req.email,
        hashed_password=hash_password(req.password),
        # Role is never taken from the request: self-registration is always
        # a customer. Admin accounts are provisioned out of band (seed/DB).
        role="customer",
    )
    session.add(user)
    await session.commit()
    await session.refresh(user)

    # Create CustomerProfile for the new customer
    if user.role == "customer":
        prof = CustomerProfile(user_id=user.id)
        session.add(prof)
        await session.commit()

    token = create_access_token({"sub": user.id, "email": user.email, "role": user.role})
    return TokenResponse(
        access_token=token,
        user_id=user.id,
        email=user.email,
        role=user.role,
    )


@router.post("/auth/login", response_model=TokenResponse)
async def login_user(
    form_data: OAuth2PasswordRequestForm = Depends(),
    session: AsyncSession = Depends(get_async_session),
):
    """OAuth2 password form login endpoint."""
    res = await session.execute(select(User).where(User.email == form_data.username))
    user = res.scalar_one_or_none()
    if not user or not verify_password(form_data.password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )

    token = create_access_token({"sub": user.id, "email": user.email, "role": user.role})
    return TokenResponse(
        access_token=token,
        user_id=user.id,
        email=user.email,
        role=user.role,
    )


@router.get("/auth/me")
async def get_me(current_user: User = Depends(get_current_user)):
    """Return authenticated user details."""
    return {
        "id": current_user.id,
        "email": current_user.email,
        "role": current_user.role,
        "created_at": current_user.created_at,
    }


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_initial_state(message: str, session_id: str, customer_id: Optional[str]) -> AgentState:
    return {
        "messages": [HumanMessage(content=message)],
        "session_id": session_id,
        "customer_id": customer_id,
        "routing_decision": "",
        "budget_ok": True,
        "budget_message": None,
        "guardrail_fail": False,
        "guardrail_message": None,
    }


def _set_identity_context(current_user: Optional[User], session_id: str) -> Optional[str]:
    """Identity comes from the JWT only. Client-supplied customer ids are
    ignored; anonymous chat gets customer_id=None."""
    customer_id = current_user.id if current_user else None
    set_tool_context(
        customer_id=customer_id,
        session_id=session_id,
        is_admin=bool(current_user and current_user.role == "admin"),
    )
    return customer_id


async def _prior_message_count(graph, config) -> int:
    """Messages already in checkpointed state, so budget accounting only
    counts this turn's model calls, not earlier turns in the session."""
    try:
        snapshot = await graph.aget_state(config)
        return len((snapshot.values or {}).get("messages", []))
    except Exception:
        return 0


def _record_turn_usage(session_id: str, messages) -> None:
    # Note: supervisor LLM routing calls never enter state, so they are not
    # counted here; specialist/respond calls are (usage summed per node).
    record_usage_from_messages(
        get_budget_controller(), session_id, messages,
        fallback_model=settings.support_model,
    )


def _extract_reply(result: dict) -> str:
    messages = result.get("messages", [])
    for m in reversed(messages):
        if hasattr(m, "type") and m.type == "ai" and m.content:
            return m.content
    return "I'm sorry, I couldn't process that. Please try again."


# ---------------------------------------------------------------------------
# Standard chat endpoint
# ---------------------------------------------------------------------------

@router.post("/chat", response_model=ChatResponse)
async def chat(
    req: ChatRequest,
    current_user: Optional[User] = Depends(get_optional_user),
):
    session_id = req.session_id or f"sess_{uuid.uuid4().hex[:12]}"
    # req.customer_id is accepted for compatibility but never trusted.
    customer_id = _set_identity_context(current_user, session_id)

    state = _make_initial_state(req.message, session_id, customer_id)

    graph = get_graph()
    config = {"configurable": {"thread_id": session_id}}
    prior = await _prior_message_count(graph, config)
    try:
        result = await graph.ainvoke(state, config)
    except Exception:
        logger.exception("Graph invocation failed for session %s", session_id)
        raise HTTPException(status_code=500, detail="Internal error processing request")

    _record_turn_usage(session_id, result.get("messages", [])[prior:])
    reply = _extract_reply(result)
    budget = get_budget_controller().get_summary(session_id)
    return ChatResponse(
        session_id=session_id,
        reply=reply,
        budget=budget,
    )


# ---------------------------------------------------------------------------
# SSE streaming endpoint
# ---------------------------------------------------------------------------

@router.get("/chat/stream")
async def chat_stream(
    message: str = Query(...),
    session_id: Optional[str] = Query(None),
    customer_id: Optional[str] = Query(None),  # ignored: identity is JWT-only
    access_token: Optional[str] = Query(None),
    current_user: Optional[User] = Depends(get_optional_user),
    session: AsyncSession = Depends(get_async_session),
):
    # EventSource cannot send an Authorization header, so the frontend may
    # pass the same JWT as ?access_token=...; it is validated identically.
    if current_user is None and access_token:
        try:
            current_user = await get_current_user(token=access_token, session=session)
        except HTTPException:
            current_user = None

    session_id = session_id or f"sess_{uuid.uuid4().hex[:12]}"
    effective_customer_id = _set_identity_context(current_user, session_id)

    state = _make_initial_state(message, session_id, effective_customer_id)
    graph = get_graph()
    config = {"configurable": {"thread_id": session_id}}

    async def event_stream() -> AsyncGenerator[str, None]:
        # Re-assert identity inside the streaming task so tool contextvars
        # are set in the context that actually runs the graph.
        _set_identity_context(current_user, session_id)
        prior = await _prior_message_count(graph, config)
        node_start_times: dict[str, float] = {}
        try:
            async for event in graph.astream_events(state, config, version="v2"):
                kind = event.get("event", "")
                node = event.get("name", "")

                if kind == "on_chain_start" and node in (
                    "guardrail", "supervisor", "support", "order",
                    "recommendation", "respond", "profiling"
                ):
                    import time
                    node_start_times[node] = time.perf_counter()
                    yield f"event: node_start\ndata: {json.dumps({'node': node, 'timestamp': str(asyncio.get_event_loop().time())})}\n\n"

                elif kind == "on_chain_end" and node in (
                    "guardrail", "supervisor", "support", "order",
                    "recommendation", "respond", "profiling"
                ):
                    import time
                    start_t = node_start_times.get(node)
                    elapsed_ms = int((time.perf_counter() - start_t) * 1000) if start_t is not None else None

                    output = event.get("data", {}).get("output", {})
                    result = ""
                    if isinstance(output, dict):
                        if output.get("guardrail_fail"):
                            result = "blocked"
                        elif output.get("routing_decision"):
                            result = output["routing_decision"]
                        elif node == "profiling":
                            result = "done"

                    payload = {
                        'node': node,
                        'result': result,
                        'timestamp': str(asyncio.get_event_loop().time())
                    }
                    if elapsed_ms is not None:
                        payload['elapsed_ms'] = elapsed_ms

                    yield (
                        f"event: node_end\n"
                        f"data: {json.dumps(payload)}\n\n"
                    )

                elif kind == "on_tool_start":
                    tool_input = event.get("data", {}).get("input", {})
                    yield (
                        f"event: tool_start\n"
                        f"data: {json.dumps({'node': node, 'tool': event.get('name', ''), 'args': tool_input})}\n\n"
                    )

                elif kind == "on_tool_end":
                    tool_output = event.get("data", {}).get("output", "")
                    yield (
                        f"event: tool_end\n"
                        f"data: {json.dumps({'node': node, 'tool': event.get('name', ''), 'result': str(tool_output)[:200]})}\n\n"
                    )

                elif kind == "on_chat_model_start":
                    yield f"event: thinking\ndata: {json.dumps({'node': node})}\n\n"

            # Final result from checkpointed state. (Previously this called
            # graph.ainvoke again, running the whole graph a second time.)
            snapshot = await graph.aget_state(config)
            result = snapshot.values or {}
            _record_turn_usage(session_id, result.get("messages", [])[prior:])
            reply = _extract_reply(result)
            budget = get_budget_controller().get_summary(session_id)
            yield (
                f"event: complete\n"
                f"data: {json.dumps({'reply': reply, 'budget': budget, 'session_id': session_id})}\n\n"
            )

        except Exception as e:
            logger.exception("Stream error for session %s", session_id)
            yield f"event: error\ndata: {json.dumps({'message': str(e)})}\n\n"

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


# ---------------------------------------------------------------------------
# Product Endpoints (Database-backed)
# ---------------------------------------------------------------------------

@router.get("/products")
async def list_products(session: AsyncSession = Depends(get_async_session)):
    res = await session.execute(select(Product))
    return res.scalars().all()


@router.get("/products/{product_id}")
async def get_product(product_id: str, session: AsyncSession = Depends(get_async_session)):
    res = await session.execute(select(Product).where(Product.id == product_id))
    product = res.scalar_one_or_none()
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")
    return product


# ---------------------------------------------------------------------------
# Order Endpoints (Database-backed)
# ---------------------------------------------------------------------------

@router.get("/orders")
async def list_orders(
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_async_session),
):
    """Customers see only their own orders; admins see all."""
    statement = select(Order)
    if current_user.role != "admin":
        statement = statement.where(Order.customer_id == current_user.id)
    res = await session.execute(statement)
    return res.scalars().all()


@router.get("/orders/{order_id}")
async def get_order(
    order_id: str,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_async_session),
):
    res = await session.execute(select(Order).where(Order.id == order_id))
    order = res.scalar_one_or_none()
    # Someone else's order is indistinguishable from a missing one.
    if not order or (current_user.role != "admin" and order.customer_id != current_user.id):
        raise HTTPException(status_code=404, detail="Order not found")
    return order


# ---------------------------------------------------------------------------
# Customer Memory Endpoints (Database-backed)
# ---------------------------------------------------------------------------

@router.get("/memory/customers")
async def list_customers(
    current_user: User = Depends(get_current_admin),
    session: AsyncSession = Depends(get_async_session),
):
    res = await session.execute(select(CustomerProfile))
    return res.scalars().all()


@router.get("/memory/customers/{user_id}")
async def get_customer_profile_api(
    user_id: str,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_async_session),
):
    # Self or admin only; other customers' profiles return 404, consistent
    # with order access (no existence leak).
    if current_user.role != "admin" and current_user.id != user_id:
        raise HTTPException(status_code=404, detail="Customer profile not found")
    res = await session.execute(select(CustomerProfile).where(CustomerProfile.user_id == user_id))
    prof = res.scalar_one_or_none()
    if not prof:
        raise HTTPException(status_code=404, detail="Customer profile not found")
    return prof


# ---------------------------------------------------------------------------
# Health & Stats
# ---------------------------------------------------------------------------

@router.get("/health")
async def health():
    return {"status": "ok"}


@router.get("/budget/{session_id}")
async def budget_status(
    session_id: str,
    current_user: User = Depends(get_current_user),
):
    return get_budget_controller().get_summary(session_id)


# ---------------------------------------------------------------------------
# Admin Human-in-the-Loop (HITL) Approvals
# ---------------------------------------------------------------------------

class ApprovalResponseRequest(BaseModel):
    action: str  # "approved" or "rejected"
    reason: Optional[str] = None


@router.get("/admin/approvals")
async def list_pending_approvals(
    current_user: User = Depends(get_current_admin),
    session: AsyncSession = Depends(get_async_session),
):
    """List all pending manager approval requests (admin only)."""
    res = await session.execute(select(PendingApproval).where(PendingApproval.status == "pending"))
    return res.scalars().all()


@router.post("/admin/approvals/{approval_id}/respond")
async def respond_to_approval(
    approval_id: str,
    req: ApprovalResponseRequest,
    current_user: User = Depends(get_current_admin),
    session: AsyncSession = Depends(get_async_session),
):
    """Approve or reject a pending approval-gated action (admin only).

    Approving a cancel_order request actually executes the cancellation,
    re-validating the order's status at execution time. Rejecting leaves
    the order untouched. Already-decided approvals return 409.
    """
    if req.action not in ("approved", "rejected"):
        raise HTTPException(status_code=400, detail="action must be 'approved' or 'rejected'")

    res = await session.execute(select(PendingApproval).where(PendingApproval.id == approval_id))
    appr = res.scalar_one_or_none()
    if not appr:
        raise HTTPException(status_code=404, detail="Approval request not found")
    if appr.status != "pending":
        raise HTTPException(
            status_code=409,
            detail=f"Approval request already {appr.status}",
        )

    message = f"Action {req.action} successfully."
    if req.action == "approved" and appr.action_type == "cancel_order":
        order_id = (appr.payload or {}).get("order_id")
        res = await session.execute(select(Order).where(Order.id == order_id))
        order = res.scalar_one_or_none()
        if not order:
            raise HTTPException(status_code=409, detail=f"Order '{order_id}' no longer exists")
        if order.status in ("shipped", "delivered", "cancelled"):
            # Leave the approval pending so a manager can still reject it.
            raise HTTPException(
                status_code=409,
                detail=f"Order {order_id} can no longer be cancelled (status: {order.status})",
            )
        order.status = "cancelled"
        session.add(order)
        message = f"Order {order_id} cancelled."

    appr.status = req.action
    appr.reason = req.reason
    session.add(appr)
    await session.commit()
    await session.refresh(appr)

    return {
        "id": appr.id,
        "status": appr.status,
        "message": message,
    }
