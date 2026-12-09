# GigBid — Local-First Agentic Freelancer Copilot

[![CI](https://github.com/CtrlAltHamza/gigbid/actions/workflows/ci.yml/badge.svg)](https://github.com/CtrlAltHamza/gigbid/actions/workflows/ci.yml)
[![Nightly Eval Gates](https://github.com/CtrlAltHamza/gigbid/actions/workflows/eval.yml/badge.svg)](https://github.com/CtrlAltHamza/gigbid/actions/workflows/eval.yml)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-blue.svg)](https://www.python.org/)
[![React 19](https://img.shields.io/badge/React-19.0-61dafb.svg)](https://react.dev/)
[![LangGraph](https://img.shields.io/badge/Orchestrator-LangGraph-orange.svg)](https://langchain-ai.github.io/langgraph/)
[![FastMCP](https://img.shields.io/badge/Protocol-Model_Context_Protocol_(MCP)-emerald.svg)](https://modelcontextprotocol.io/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

> **AI-4016 Advanced Agentic AI — R&D Assignment 2 (FAST-NUCES Islamabad)**  
> **Student**: Hamza ([@CtrlAltHamza](https://github.com/CtrlAltHamza))  
> **Submission Repository**: [https://github.com/CtrlAltHamza/gigbid](https://github.com/CtrlAltHamza/gigbid)

---

## 1. Executive Summary & Core Deliverables

**GigBid** is a local-first student prototype for researching simulated freelance listings and preparing evidence-grounded proposal drafts. Its marketplace is GigSim; it does not submit bids to Upwork or another live platform. Submission requires an explicit human approval.

The repository includes a React/TypeScript frontend, FastAPI backend, a LangGraph workflow, local portfolio retrieval, and a GigSim marketplace. The existing [Vercel deployment](https://gigbid-orpin.vercel.app/) is a previously deployed build and does not include unpushed local changes.

The default model mode is offline and deterministic. Gemini-backed writer, critic, and entailment-review paths are optional (`LLM_PROVIDER=gemini`) and require a user-supplied API key. Normal app verification may send proposal and portfolio evidence text to Google; evaluation runners make no Gemini calls. The offline claim verifier uses lexical overlap heuristics, not a trained NLI model.

---

## 2. System Architecture

GigBid currently runs as a local application with this architecture:

```
[ React 19 / TypeScript / Vite frontend ]
                   |
             HTTP REST API
                   v
          [ FastAPI application ]
             |             |
             v             v
 [ LangGraph workflow ] [ Local tool modules ]
 scout -> analyst       portfolio retrieval
       -> risk check    GigSim marketplace
       -> fit check     Workspace calendar simulator or Google Calendar
       -> decision
       -> pricing
       -> writer
       -> claim verifier
       -> critic -> compliance
       -> human approval interrupt
       -> idempotent simulated submission
             |
             +-- MemorySaver in development
             +-- Postgres checkpointer when configured
```

The tools are called through local Python integrations. Marketplace actions remain simulator-only. Calendar scheduling can use the local simulator or an explicitly authorized Google Calendar account.

---

## 3. Web Interface: 9 Full-Stack Views

GigBid includes a modern, responsive web application built with React 19, TypeScript, Vite, and Tailwind CSS (no Gradio or Streamlit):

1. **Sign-In & Onboarding (`onboarding`)**: Persona selection (`AI Engineer`, `Full-Stack Dev`, `Data Analyst`) and account settings.
2. **Job Inbox (`inbox`)**: GigSim listings ranked by deterministic skill overlap, with rule-based risk flags and filters.
3. **Job Detail (`job_detail`)**: Listing details, retrieved portfolio excerpts, deterministic risk results, and the graph's budget-midpoint pricing estimate.
4. **Proposal Studio (`proposal_studio`)**: Proposal draft editor, interactive evidence citation popovers on hover with excerpt preview, inline Critic and Compliance scores, visual side-by-side revision diff editor, dry-run Connects cost preview, and human approval/rejection modal.
5. **Pipeline Board (`pipeline`)**: Displays proposal statuses returned by the API; stages are not client-side draggable.
6. **Client Messages (`messages`)**: GigSim message threads with local simulator or optional Google Calendar FreeBusy availability and tentative, no-invitation event holds.
7. **Agent Run Viewer (`runs`)**: Displays saved graph node events and approval interruptions. Token and model-cost telemetry are not currently recorded; a separate SSE endpoint exists but the viewer does not subscribe to it.
8. **Analytics Dashboard (`analytics`)**: Displays recorded simulator outcomes. Revenue, model costs, and latency are reported as unavailable when not measured.
9. **Settings & Memory Store (`settings`)**: User settings and persisted memory-rule controls. The "full auto" setting does not bypass the explicit approval gate.

---

## 4. Evaluation Status

The retrieval evaluator can measure Recall@5, nDCG@10, MRR, and local retrieval p95 latency against the checked-in evaluation set. These are retrieval measurements only; proposal quality, NLI accuracy, reply/hire outcomes, model cost, and controlled ablation effects are not established by that runner. Run the evaluator to generate current results rather than relying on hard-coded benchmark figures:

```bash
python -m evals.runners.rag_eval
python -m evals.runners.ablation
```

---

## 5. Quickstart & Deployment

### 5.1 Docker Compose
The Compose stack includes the web app, FastAPI API, GigSim, worker, Redis, and Postgres. Copy `.env.example` to `.env` and set unique `POSTGRES_PASSWORD` and `APP_SECRET_KEY` values before starting:
```bash
# Start all containers
docker compose -f infra/docker-compose.yml up -d --build

# Access services:
# Web UI:       http://localhost:3000
# Backend API:  http://localhost:8000/docs
# GigSim:       http://localhost:8001/docs
```
Gemini is disabled by default. To enable it, set `LLM_PROVIDER=gemini` and provide `GEMINI_API_KEY`; relevant listing and portfolio text will then be sent to Google's Gemini API.

The Compose stack defaults to the calendar simulator. To use Google Calendar, set `WORKSPACE_CALENDAR_PROVIDER=google` in `.env`, create a Google OAuth Desktop app client, and authorize from the host (never from the container):

```powershell
New-Item -ItemType Directory -Force .secrets
# Save the downloaded OAuth client JSON as .secrets/google-calendar-client.json
python -m mcp_servers.workspace.google_auth
```

The OAuth client and token stay under the Git-ignored `.secrets/` directory. GigBid requests only FreeBusy and event-management scopes; it creates a tentative, opaque event after explicit user approval and does not send an invitation. Google Calendar access requires network connectivity and valid OAuth files. Keep `WORKSPACE_CALENDAR_PROVIDER=simulator` to avoid external calendar access.

### 5.2 Local Development Setup
```bash
# 1. Setup virtual environment
python -m venv .venv
source .venv/bin/activate  # On Windows: .venv\Scripts\activate

# 2. Install backend dependencies
pip install -e ".[dev]"

# 3. Install frontend dependencies
cd apps/web
npm install
npm run build
cd ../..

# 4. Start services in separate terminals
# Terminal 1: GigSim Simulator
uvicorn gigsim.app:app --port 8001 --reload

# Terminal 2: FastAPI API
uvicorn apps.api.main:app --port 8000 --reload --env-file .env

# Terminal 3: Background Worker
python -m worker

# Terminal 4: Frontend Dev Server
cd apps/web && npm run dev
```

---

## 6. Running Tests & Benchmarks

### 6.1 Backend Unit & Integration Tests
```bash
# Run complete pytest suite
pytest -v
```

### 6.2 Frontend Playwright End-to-End Tests (5 specs)
```bash
cd apps/web
npm run test:e2e
```

### 6.3 Evaluation runners
```bash
# Measures retrieval metrics on the labeled development set
python -m evals.runners.rag_eval

# Compares implemented retrieval variants; not a controlled ablation
python -m evals.runners.ablation

# Offline, local-only architecture experiment and reviewed-label calibration
python -m evals.runners.judge_calibration
python -m evals.runners.tool_design_eval
python -m evals.runners.multi_agent_comparison
```

The architecture experiment compares sequential execution with the parallel LangGraph implementation of the same offline nodes on a balanced synthetic/local sample. It makes no model calls or marketplace writes; results do not demonstrate production generalization or compare against a ReAct agent. Judge calibration requires at least 30 manually reviewed normal-app Gemini claim judgments (at least five per label class). Copy the row format from `evals/datasets/gemini_calibration_observations.example.jsonl` into the ignored `evals/private/gemini_calibration_observations.jsonl`, replacing the example values. Label each claim independently based on whether its supplied portfolio evidence entails it. The runner makes zero model calls, uses five-fold threshold selection against a 95% target precision, and reports `not_measured` until the sample and a threshold meeting that target are available. Gemini confidence is model-reported; this selects an acceptance threshold, it does not train an NLI model or calibrate probabilities.

To opt into a generated threshold in normal app verification, set `GEMINI_VERIFIER_CALIBRATION_FILE` to the generated `evals/results/judge_calibration.json` path (inside Compose: `/app/evals/results/judge_calibration.json`). Without that setting, Gemini verification uses the documented fixed 0.75 threshold.

---

## 7. Local Simulator and Model Configuration

The local GigSim marketplace is the only marketplace used by this repository. It does not use real platform credentials, submit live bids, or spend real Connects. Google Calendar is an optional live integration; no calendar calls occur when the simulator is selected or Google OAuth is not configured. The optional Gemini mode sends relevant listing and portfolio text to Google's API; keep `LLM_PROVIDER=offline` if that data sharing is not desired. Evaluation scripts never call Gemini.

---

## 8. License & Academic Integrity

This project is licensed under the MIT License. See [`docs/AI_USAGE.md`](docs/AI_USAGE.md) for the project's AI-use disclosure.
