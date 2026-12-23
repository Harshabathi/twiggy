---
description: Create a spec file for the next Twiggy Genie feature
argument-hint: "Step number and feature name e.g. 1 db-seed"
allowed-tools: Read, Write, Glob
---

You are a senior developer spinning up a new feature for **Twiggy Genie** (India AI Open Hackathon 2026). Always follow the rules in `CLAUDE.md`.

User input: $ARGUMENTS

## Step 1 — Parse the arguments
From `$ARGUMENTS` extract:
1. `step_number` — zero-padded to 2 digits: `1` → `01`, `11` → `11`
2. `feature_title` — human-readable title in Title Case (e.g., `"Database and Seeding"`, `"MCP Server"`)
3. `feature_slug` — file-safe slug: lowercase, kebab-case, only `a-z`, `0-9`, `-`, max 40 chars (e.g., `db-seed`, `mcp-server`)

If you cannot infer these from `$ARGUMENTS`, ask the user to clarify before proceeding.

## Step 2 — Research the codebase
Read these files before writing the spec:
- `CLAUDE.md` — M1–M6 requirements, guardrails, architecture, coding rules
- `backend/main.py` (if it exists) — existing REST routes, SSE chat endpoint, `/mcp` mount
- `backend/models.py` (if it exists) — existing SQLAlchemy schema
- `backend/services.py` (if it exists) — existing business logic and guardrail checks
- `backend/mcp_server.py` (if it exists) — existing MCP tools
- All files in `.claude/specs/` — avoid duplicating existing specs

Check if the requested step already has a spec in `.claude/specs/`. If it does, warn the user and stop.

## Step 3 — Write the spec
Generate a spec document with this exact structure:

---
# Spec: <feature_title>

## Overview
One paragraph describing what this feature does, which M1–M6 requirement(s) it covers, and why it exists at this stage of Twiggy Genie.

## Depends on
Which previous steps this feature requires to be complete.

## Endpoints & MCP Tools
Every new REST route or MCP tool needed:
- REST: `METHOD /path` — description — access level (public / bearer-token)
- MCP: `tool_name(args) -> OutputSchema` — description

If none: state "No new endpoints or MCP tools".

## Database changes
Any new tables, columns, indexes, or constraints needed.
Always verify against `backend/models.py` before writing this.
If none: state "No database changes".

## Frontend components
- **Create:** list new React components/files under `frontend/src/`
- **Modify:** list existing frontend files and what changes

If backend-only: state "No frontend changes".

## Files to change
Every existing file that will be modified.

## Files to create
Every new file that will be created.

## New dependencies
Any new pip or npm packages. If none: state "No new dependencies".

## Guardrails & Rules for implementation
Specific constraints Claude must follow. Always include:
- All business logic and M5 guardrails live strictly in `backend/services.py` (never duplicated in `mcp_server.py` or `/api/chat`)
- Never accept `user_id` as an MCP tool argument — always resolve it from the Bearer token
- Enforce structured error codes where applicable (`ALLERGEN_VIOLATION`, `DIET_VIOLATION`, `RESTAURANT_CLOSED`, `BUDGET_EXCEEDED`, `INVALID_CONFIRMATION_ID`, `CROSS_RESTAURANT_CONFLICT`, `HIGH_VALUE_RECONFIRM_REQUIRED`, `NOT_CANCELLABLE`)
- Keep SQLAlchemy models compatible with both SQLite and Supabase PostgreSQL (`postgresql://`)
- Never use `print()` on stdout in MCP code paths — use Python `logging`

## Definition of done
A specific, testable checklist. Each item must be verifiable by running a command, test, API call, or UI check.
---

## Step 4 — Save the spec
Save to: `.claude/specs/<step_number>-<feature_slug>.md`

## Step 5 — Report to the user
Print a short summary in this exact format:
