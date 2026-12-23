from typing import Optional
from langchain_core.tools import tool
from sqlmodel import select
from app.db.database import async_session_maker
from app.db.models import CustomerProfile, User
from app.tools.context import LOGIN_REQUIRED_MESSAGE, get_current_customer_id
from app.tools.utils import run_async_sync


async def _get_customer_profile_db(customer_id: str) -> Optional[dict]:
    async with async_session_maker() as session:
        res = await session.execute(
            select(CustomerProfile).where(CustomerProfile.user_id == customer_id)
        )
        prof = res.scalar_one_or_none()
        if prof:
            return {
                "customer_id": prof.user_id,
                "preferences": prof.preferences,
                "interests": prof.interests,
                "created_at": prof.created_at,
            }
        res_u = await session.execute(select(User).where(User.id == customer_id))
        user = res_u.scalar_one_or_none()
        if user:
            return {
                "customer_id": user.id,
                "email": user.email,
                "role": user.role,
                "created_at": user.created_at,
            }
        return None


@tool
def get_customer_profile() -> str:
    """Look up the signed-in customer's own profile information."""
    customer_id = get_current_customer_id()
    if not customer_id:
        return LOGIN_REQUIRED_MESSAGE
    try:
        data = run_async_sync(_get_customer_profile_db(customer_id))
    except Exception:
        data = None
    if not data:
        return "No profile found for your account yet."
    lines = [f"Customer ID: {data['customer_id']}"]
    if "email" in data:
        lines.append(f"Email: {data['email']}")
    if "preferences" in data and data["preferences"]:
        lines.append(f"Preferences: {data['preferences']}")
    if "interests" in data and data["interests"]:
        lines.append(f"Interests: {', '.join(data['interests'])}")
    lines.append(f"Member since: {data['created_at'][:10]}")
    return "\n".join(lines)


@tool
def get_purchase_summary() -> str:
    """Get a summary of the signed-in customer's order history."""
    if not get_current_customer_id():
        return LOGIN_REQUIRED_MESSAGE
    from .order_tools import get_order_history

    return get_order_history.invoke({})
