from langchain_core.messages import SystemMessage
from langgraph.prebuilt import create_react_agent
from app.config import settings
from app.tools.order_tools import get_order_status, track_shipment, cancel_order
from app.agents.llm_factory import get_llm, get_degraded_llm

PROMPT = """You are a helpful e-commerce customer support agent.

You can:
- Look up the signed-in customer's order status (ask for the order ID)
- Track shipments
- Request cancellation of orders that haven't shipped (a manager must approve before the cancellation happens — never say it is already cancelled)
- Answer questions about returns and refunds

Be empathetic and professional. If you need an order ID, ask for it politely. If a tool says to log in, ask the customer to log in."""


def _make_agent(degraded: bool = False):
    # Degraded mode (budget near limit) swaps in the low-cost model.
    model = (
        get_degraded_llm(temperature=0.2)
        if degraded
        else get_llm(model_name=settings.support_model, temperature=0.2)
    )
    return create_react_agent(
        model=model,
        tools=[get_order_status, track_shipment, cancel_order],
        state_modifier=SystemMessage(content=PROMPT),
    )


_agents = {}


def get_agent(degraded: bool = False):
    """Return the cached agent, building normal/degraded variants separately."""
    key = bool(degraded)
    if key not in _agents:
        _agents[key] = _make_agent(degraded=key)
    return _agents[key]
