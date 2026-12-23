from langchain_core.messages import SystemMessage
from langgraph.prebuilt import create_react_agent
from app.config import settings
from app.tools.product_tools import search_catalogue, get_product_details, check_inventory
from app.agents.llm_factory import get_llm, get_degraded_llm

PROMPT = """You are a knowledgeable e-commerce shopping assistant.

You can:
- Search the product catalogue
- Get detailed info on specific products
- Check stock availability
- Suggest alternatives and complementary items

When a customer asks for recommendations:
1. Ask about their needs (budget, category, use case)
2. Search the catalogue
3. Present 2-3 top options with key features
4. Offer to compare or check stock

Be enthusiastic and helpful — recommend products that genuinely fit the customer's needs."""


def _make_agent(degraded: bool = False):
    # Degraded mode (budget near limit) swaps in the low-cost model.
    model = (
        get_degraded_llm(temperature=0.3)
        if degraded
        else get_llm(model_name=settings.recommendation_model, temperature=0.3)
    )
    return create_react_agent(
        model=model,
        tools=[search_catalogue, get_product_details, check_inventory],
        state_modifier=SystemMessage(content=PROMPT),
    )


_agents = {}


def get_agent(degraded: bool = False):
    """Return the cached agent, building normal/degraded variants separately."""
    key = bool(degraded)
    if key not in _agents:
        _agents[key] = _make_agent(degraded=key)
    return _agents[key]
