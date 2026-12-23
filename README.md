# 🛍️ Aisle: Multi-Agent E-Commerce Support Assistant

<div align="center">

[![Python](https://img.shields.io/badge/Python-3.11%20%7C%203.12%20%7C%203.13-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://python.org)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.168+-009688?style=for-the-badge&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com)
[![LangGraph](https://img.shields.io/badge/LangGraph-State_Machine-FF6F00?style=for-the-badge&logo=langchain&logoColor=white)](https://langchain-ai.github.io/langgraph/)
[![Google Gemini](https://img.shields.io/badge/Google_Gemini-3.8_Flash_%7C_3.5_Lite-4285F4?style=for-the-badge&logo=google&logoColor=white)](https://ai.google.dev)
[![Next.js](https://img.shields.io/badge/Next.js-16_App_Router-000000?style=for-the-badge&logo=next.js&logoColor=white)](https://nextjs.org)
[![Vercel](https://img.shields.io/badge/Vercel-Frontend_Live-000000?style=for-the-badge&logo=vercel&logoColor=white)](https://aisle-theta-nine.vercel.app/)
[![Render](https://img.shields.io/badge/Render-Backend_API-46E3B7?style=for-the-badge&logo=render&logoColor=white)](https://aisle-backend-a1hs.onrender.com/docs)
[![Supabase](https://img.shields.io/badge/Supabase-PostgreSQL_Pooler-3ECF8E?style=for-the-badge&logo=supabase&logoColor=white)](https://supabase.com)
[![Tests](https://img.shields.io/badge/Pytest-53%2F53_Passing-brightgreen?style=for-the-badge&logo=pytest&logoColor=white)](https://docs.pytest.org)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg?style=for-the-badge)](https://opensource.org/licenses/MIT)

<p align="center">
  <b>A state-driven multi-agent storefront assistant and customer support engine (demo deployment).</b><br>
  Built with LangGraph state machines, Microsoft Presidio PII guardrails, Human-in-the-Loop manager approval workflows, and real-time SSE streaming.
</p>

### 🌐 Live Demo Deployments
| Layer | Service | Live URL |
| :--- | :--- | :--- |
| **Frontend Storefront** | Next.js 16 on Vercel | [https://aisle-theta-nine.vercel.app/](https://aisle-theta-nine.vercel.app/) |
| **Backend Multi-Agent API** | FastAPI + LangGraph on Render | [https://aisle-backend-a1hs.onrender.com/docs](https://aisle-backend-a1hs.onrender.com/docs) |
| **Database & Checkpoints** | Supabase Managed PostgreSQL | Session Pooler (Port 5432) |

[Live Storefront](https://aisle-theta-nine.vercel.app/) • [Swagger Docs](https://aisle-backend-a1hs.onrender.com/docs) • [Key Features](#-core-architectural-highlights) • [Architecture](#-system-architecture) • [Agent Roster](#-multi-agent-system-roster) • [Live UI Experience](#-interactive-ui-walkthrough) • [Quick Start](#-quick-start-docker) • [API Docs](#-api-specification)

---

</div>

## 📌 Executive Overview

Traditional e-commerce platforms force users through fragmented friction points: complex category filtering, static order lookup tables, disconnected refund forms, and unresponsive ticketing queues.

**Aisle is a conversational assistant over a seeded demo catalogue and order database.** It covers product discovery, order tracking, and customer service under one chat interface, built as a **state-driven LangGraph multi-agent system** with guardrails. Scope note: there is no cart, checkout, or payment flow yet — orders are seeded demo data, and the agents operate on them through ownership-checked tools.

```
Customer: "Where is my order ord_1001?"
┌────────────────────────────────────────────────────────────────────────┐
│ ⚡ Fast Router (keyword, word-boundary) ➔ single specialist per turn    │
│ └── 📦 Order Agent: ownership-checked tool lookup for ord_1001          │
│ ↳ Natural response + live pipeline/latency events over SSE              │
└────────────────────────────────────────────────────────────────────────┘
```
Routing picks one specialist per message (order / recommendation / support / greeting / human handoff); multi-intent messages are handled one intent at a time, not decomposed in parallel.

---

## 🌟 Core Architectural Highlights

Aisle's engineering focus is the guardrail layer around the agents: identity, approvals, PII scrubbing, and cost control.

### 1. ⚡ Sub-10ms Fast Intent Routing
* Implemented a zero-latency regex classifier that intercepts common transactional intents (order lookups, status queries, human handoff requests) in **under 10 milliseconds**.
* Gracefully delegates complex, ambiguous multi-step queries to **Gemini 3.8 Flash**, avoiding unnecessary LLM token latency and cost on routine calls.

### 2. 🛡️ Data Privacy, PII Scrubbing & Ownership
* Every incoming prompt is sanitized through **Microsoft Presidio Analyzer & Anonymizer** before reaching any external LLM endpoint. Presidio runs on the small `en_core_web_sm` spaCy model (~12 MB, pinned as a wheel dependency and baked into the Docker image — no runtime model download); the entities scanned for are pattern-recognizer based, so the ~400 MB default model isn't needed. If no spaCy model is installed, a regex scanner is used as fallback and a warning is logged.
* Entities including **Email addresses, US/International phone numbers, Credit Card numbers, Social Security Numbers (SSN), and IP addresses** are automatically detected and replaced with typed surrogate tokens (e.g., `[EMAIL_ADDRESS_REDACTED]`).
* Integrated prompt-injection and jailbreak defense layers block known adversarial patterns.
* Identity comes from the JWT only: tools act for the signed-in customer, other customers' orders/profiles return "not found", and admin endpoints require the admin role. Registration always creates a customer account.

### 3. 🚦 Human-in-the-Loop (HITL) Manager Approvals
* Order cancellation is **approval-gated**: the agent's cancel tool files a `PendingApproval` request instead of cancelling, and tells the customer it is pending manager approval.
* A manager approves or rejects in the Next.js Admin Dashboard (admin login required). Approval executes the cancellation after re-validating the order's status; rejection leaves the order untouched; responding twice returns `409`.
* This is approval-gated execution, not graph interrupt/resume — the conversation itself does not pause.

### 4. 📊 Real-Time Server-Sent Events (SSE) & Latency Telemetry
* Streams LangGraph state node transitions to the frontend in real time via a `/chat/stream` SSE channel.
* The Next.js pipeline visualizer computes node execution duration in real time, rendering live status badges (`fast_intent (4ms)`, `order_agent (420ms)`) to provide complete transparency into multi-agent thought processes.

### 5. 💰 Budget Guardrails & Graceful Degradation
* After each chat turn, token usage reported by the models (`usage_metadata`, summed across each specialist's tool-calling turns) is recorded against session and daily budgets. Known limitation: supervisor LLM routing calls never enter graph state, so they are not counted.
* Enforces hard spending caps (\$10/day, \$2/session, in-memory counters) with degradation at 80% usage.
* **Graceful model degradation**: at 80% of budget, specialist agents swap to low-cost models (`gemini-3.5-flash-lite` or `openai/gpt-oss-20b`).

### 6. 🌐 Unified Ingress via Nginx Gateway (Port 80)
* Single reverse proxy handles all client traffic under port `80`.
* Eliminates CORS headers, protects backend FastAPI endpoints from direct public exposure, and provides specialized `proxy_buffering off;` handling for uninterrupted SSE streaming.

---

## 🏗️ System Architecture

```mermaid
flowchart TD
    subgraph ClientLayer ["Client Layer"]
        Client["Browser Client / Storefront"]
    end

    subgraph Ingress ["Ingress & Gateway (Port 80)"]
        Nginx["Nginx Reverse Proxy"]
    end

    subgraph AppLayer ["Application & Security Layer"]
        FastAPI["FastAPI Application Gateway"]
        Auth["JWT Authentication & RBAC"]
        Presidio["Microsoft Presidio PII & Prompt Security"]
        Budget["Budget & Token Controller"]
    end

    subgraph GraphLayer ["LangGraph Multi-Agent State Machine"]
        Supervisor{"Fast Intent Router (<10ms)"}
        OrderAgent["Order Specialist Agent<br/>(Gemini 3.5 Flash-Lite)"]
        RecAgent["Recommendation Agent<br/>(Gemini 3.8 Flash)"]
        SupportAgent["Customer Support Agent<br/>(Gemini 3.5 Flash-Lite)"]
        ProfileAgent["Silent Profiling Extractor<br/>(Gemini 3.5 Flash-Lite)"]
        HandoffNode["Human Escalation Node"]
    end

    subgraph DataLayer ["Persistence & Governance"]
        DB[("PostgreSQL / SQLite<br/>SQLModel Database")]
        HITLQueue["Pending Approval Queue"]
        AdminUI["Next.js Admin Dashboard"]
    end

    Client -->|HTTP / SSE| Nginx
    Nginx -->|/api/*| FastAPI
    Nginx -->|/*| Client

    FastAPI --> Auth
    Auth --> Presidio
    Presidio --> Budget
    Budget --> Supervisor

    Supervisor -->|Order Inquiries| OrderAgent
    Supervisor -->|Product Discovery| RecAgent
    Supervisor -->|Store Policy / FAQs| SupportAgent
    Supervisor -->|Ambiguous / Complex| RecAgent
    Supervisor -->|Help / Operator| HandoffNode

    OrderAgent --> DB
    RecAgent --> DB
    SupportAgent --> DB
    ProfileAgent -.->|Async Tagging| DB

    OrderAgent -->|High-Risk Mutation| HITLQueue
    HITLQueue --> AdminUI
    AdminUI -->|Approve / Reject| OrderAgent
```

---

## 🤖 Multi-Agent System Roster

Aisle allocates specialized models based on task complexity, balancing high reasoning power against low cost and sub-second latency:

| Agent Role | Active Gemini Model | Active Groq Fallback | Responsibility | Cost / 1K Tokens |
| :--- | :--- | :--- | :--- | :--- |
| **Supervisor Router** | `gemini-3.8-flash` | `openai/gpt-oss-120b` | Intent classification, query decomposition, agent delegation | \$0.00075 / \$0.00375 |
| **Recommendation Specialist** | `gemini-3.8-flash` | `openai/gpt-oss-120b` | Catalog search, customer interest matching, cross-selling | \$0.00075 / \$0.00375 |
| **Order Specialist** | `gemini-3.5-flash-lite` | `openai/gpt-oss-20b` | Structured tool execution, shipment tracking, cancellation requests | \$0.00030 / \$0.00250 |
| **Customer Support Agent** | `gemini-3.5-flash-lite` | `openai/gpt-oss-20b` | Store policy queries, return terms, FAQs | \$0.00030 / \$0.00250 |
| **Silent Profiling Extractor** | `gemini-3.5-flash-lite` | `openai/gpt-oss-20b` | Background JSON preference extraction from user turns | \$0.00030 / \$0.00250 |
| **Degraded Fallback Mode** | `gemini-3.5-flash-lite` | `openai/gpt-oss-20b` | High-speed, minimal-cost fallback when approaching budget limits | \$0.00030 / \$0.00250 |

> [!NOTE]
> The dynamic model factory ([llm_factory.py](file:///f:/Portfolio%20projects/Aisle(langgraph%20agent)/app/agents/llm_factory.py)) routes to **ChatGoogleGenerativeAI** when Gemini is configured, and automatically switches to **ChatGroq** when non-Gemini models are selected in `.env`.

---

## 💻 Interactive UI Walkthrough

Aisle features a modular, reactive UI built with **Next.js 16**, **Tailwind CSS**, and **Radix UI**:

* **Conversational Storefront ([chat-interface.tsx](file:///f:/Portfolio%20projects/Aisle(langgraph%20agent)/frontend/src/components/chat/chat-interface.tsx)):** Supports multi-turn dialogues, Markdown formatting, real-time typing indicators, and embedded interactive product and order cards.
* **Live Agent Pipeline Visualizer ([pipeline-visualizer.tsx](file:///f:/Portfolio%20projects/Aisle(langgraph%20agent)/frontend/src/components/pipeline/pipeline-visualizer.tsx)):** Real-time animated diagram showing which agent nodes are active, tools invoked, and execution latencies in milliseconds.
* **Human-in-the-Loop Admin Queue:** Manager interface (admin login required) to view pending customer cancellation requests and approve or decline with a single click; approval executes the cancellation.
* **LLMOps Budget Dashboard ([budget-gauge.tsx](file:///f:/Portfolio%20projects/Aisle(langgraph%20agent)/frontend/src/components/dashboard/budget-gauge.tsx)):** Live visualization of session token usage, cumulative daily API spend, and remaining quota.

---

## ⚖️ Architectural Design Decisions: Demo vs. Production

When evaluating this platform, it is important to understand the design rationale between sandbox protections and production enterprise architecture:

### 1. Hard Budget Cutoffs
* **In this Demo:** If a user session exceeds `$2.00` in token consumption or submits excessive requests, the system halts execution and escalates to human handoff. This safeguards personal API keys from denial-of-wallet attacks.
* **In a real deployment:** A hard block creates friction. A production version would use customer tier-based limits (VIP vs. Anonymous) and rely more on graceful model degradation than hard stops.

### 2. State Checkpointing
* **Locally / SQLite:** Employs an in-memory `MemorySaver` checkpointer.
* **With a Postgres `DATABASE_URL`:** Checkpointing uses `AsyncPostgresSaver` so conversation state survives restarts.

---

## 🚀 Quick Start (Docker)

Launch the entire stack—Nginx Gateway, PostgreSQL, FastAPI Backend, and Next.js Frontend—with a single command:

### 1. Clone & Configure
```bash
git clone https://github.com/Saumojit30/Aisle.git
cd Aisle

# Copy environment template
cp .env.example .env
```

### 2. Add API Keys in `.env`
```env
# Required: Gemini API Key (from https://aistudio.google.com)
GEMINI_API_KEY=your_gemini_api_key_here

# Optional: Groq API Key (for alternative fallback)
GROQ_API_KEY=your_groq_api_key_here
```

### 3. Spin Up Container Stack
```bash
docker compose up --build
```

### 4. Access the Application
* **Storefront & Admin Dashboard:** [http://localhost](http://localhost) *(Served via Nginx Port 80)*
* **Interactive API Documentation:** [http://localhost/docs](http://localhost/docs)
* **OpenAPI Schema:** [http://localhost/openapi.json](http://localhost/openapi.json)

**Demo logins (seeded):** customer `customer@example.com` / `password123` (owns orders `ord_1001`, `ord_1002`) · admin `admin@aisle.com` / `admin123` (approval queue, all orders/profiles). Product browsing and general chat work anonymously; order/account actions require login.

---

## 🛠️ Local Development (Without Docker)

### Backend Setup (FastAPI & LangGraph)
```bash
# 1. Create and activate virtual environment
python -m venv .venv
# Windows: .venv\Scripts\activate | macOS/Linux: source .venv/bin/activate

# 2. Install dependencies
pip install -e ".[dev]"

# 3. Initialize database with seed data
python -m app.db.seed

# 4. Start backend server
uvicorn app.main:app --reload --port 8080
```

### Frontend Setup (Next.js 16)
```bash
cd frontend
npm install
npm run dev
# Accessible at http://localhost:3000
```

---

## 📖 API Specification

| Method | Endpoint | Description | Auth Level |
| :--- | :--- | :--- | :--- |
| `POST` | `/auth/register` | Register new customer account & receive JWT token | Public |
| `POST` | `/auth/login` | OAuth2 password login & receive JWT token | Public |
| `GET` | `/auth/me` | Retrieve authenticated user profile | Bearer Token |
| `POST` | `/chat` | Standard request/response chat interaction | Optional |
| `GET` | `/chat/stream` | Server-Sent Events (SSE) stream with per-node latencies | Optional |
| `GET` | `/admin/approvals` | List pending Human-in-the-Loop manager approval tasks | Admin |
| `POST` | `/admin/approvals/{id}/respond` | Approve or reject a high-risk agent action | Admin |
| `GET` | `/products` | Filter product catalog with pricing and stock data | Public |
| `GET` | `/orders` | Retrieve authenticated user's order history | Bearer Token |

---

## 🔬 Evaluation & Testing

Aisle includes a pytest suite plus a small routing/PII evaluation script (`tests/eval_suite.py`: 5 routing cases + 1 PII redaction check — a smoke benchmark, not a comprehensive eval):

```bash
.venv\Scripts\python.exe -m pytest tests/ -v
```

### Test Suite Highlights:
* **Supervisor Routing (`test_eval_suite.py`, `test_p0_security.py`):** The 5-case routing suite passes, plus regression cases for word-boundary matching and intent priority (e.g. "hi, where is my order ord_1001" routes to order).
* **Presidio PII Anonymization (`test_v2_enterprise.py`):** Tests accurate masking of emails, phone numbers, and SSNs.
* **Security & Prompt Injection (`test_v2_enterprise.py`):** Asserts adversarial injection payloads are neutralized before entering the graph.
* **Token Budget Controller (`test_graph.py`):** Verifies cost estimation, daily limit rollover, and session rate limits.
* **Dynamic Model Degradation (`test_model_degradation.py`):** Verifies the guardrail flags degraded mode at 80% budget capacity; specialist agents then use the low-cost model variant.
* **Authorization & Approvals (`test_p0_security.py`):** Unauthenticated/customer/admin access to orders, profiles, budget and approvals; approval-gated cancellation (approve executes, reject doesn't, double-respond `409`); tool ownership checks; budget usage recording.
* **Database & Auth Lifecycle (`test_memory_persistence.py`):** Verifies SQLModel CRUD operations, password hashing, and JWT expiration.

---

## 📂 Project Directory Structure

```
Aisle/
├── app/
│   ├── agents/               # Specialist agent definitions & LLM factory
│   │   ├── llm_factory.py    # Dynamic Gemini / Groq provider switch
│   │   ├── supervisor.py     # Fast sub-10ms intent router & LLM fallback
│   │   ├── order_agent.py    # Order status, shipment, and cancellation tools
│   │   ├── rec_agent.py      # Product search & recommendation synthesis
│   │   ├── support_agent.py  # Return policy and FAQ assistant
│   │   └── profiling_agent.py# Background customer interest extractor
│   ├── graph/                # LangGraph StateGraph workflow definition
│   │   └── graph.py          # State machine, conditional edges & checkpointers
│   ├── db/                   # SQLModel models, database connection, and seeding
│   ├── security/             # Presidio PII sanitizer, JWT auth, and budget controller
│   ├── api.py                # FastAPI routes & SSE streaming endpoints
│   ├── config.py             # Pydantic Settings & Docker secrets loader
│   └── main.py               # Application entry point
├── frontend/
│   ├── src/
│   │   ├── app/              # Next.js 16 App Router pages
│   │   ├── components/       # Storefront, pipeline visualizer, and admin queue
│   │   └── lib/              # API client and authentication hooks
│   └── Dockerfile            # Multi-stage Next.js production build
├── deploy/                   # Cloud Run and container deployment manifests
├── tests/                    # Pytest suite & small routing/PII eval script
├── docker-compose.yml        # Multi-container orchestration (Nginx, App, DB)
├── nginx.conf                # Unified reverse proxy configuration
└── README.md
```

---

## 📄 License

This project is licensed under the [MIT License](LICENSE).
