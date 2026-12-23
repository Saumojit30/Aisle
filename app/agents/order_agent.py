from langchain_core.messages import SystemMessage
from langgraph.prebuilt import create_react_agent
from app.config import settings
from app.tools.order_tools import get_order_status, track_shipment, cancel_order, get_order_history
from app.agents.llm_factory import get_llm, get_degraded_llm

PROMPT = """You are an e-commerce order management assistant.

You can:
- Check the status of the signed-in customer's order
- Provide shipment tracking details
- Request cancellation of orders that haven't shipped (a manager must approve before the cancellation happens — tell the customer it is pending approval, never say it is already cancelled)
- Show the signed-in customer's recent order history

Always ask for the order ID if it's not provided. If a tool says to log in, ask the customer to log in.
Be clear and concise — avoid markdown in responses."""


def _make_agent(degraded: bool = False):
    # Degraded mode (budget near limit) swaps in the low-cost model.
    model = (
        get_degraded_llm(temperature=0.1)
        if degraded
        else get_llm(model_name=settings.order_model, temperature=0.1)
    )
    return create_react_agent(
        model=model,
        tools=[get_order_status, track_shipment, cancel_order, get_order_history],
        state_modifier=SystemMessage(content=PROMPT),
    )


_agents = {}


def get_agent(degraded: bool = False):
    """Return the cached agent, building normal/degraded variants separately."""
    key = bool(degraded)
    if key not in _agents:
        _agents[key] = _make_agent(degraded=key)
    return _agents[key]
