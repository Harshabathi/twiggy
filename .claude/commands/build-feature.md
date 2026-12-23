Read `CLAUDE.md` , `.claude/plans/$ARGUMENTS.md` and `.claude/specs/$ARGUMENTS.md`.
Implement strictly what is defined in the approved spec and plan — no extra features or shortcuts.

Rules:
- All business logic and guardrails live strictly in `backend/services.py`.
- Never accept `user_id` as an MCP tool argument; resolve it from the Bearer token.
- Never use `print()` in MCP code paths (use `logging`).
- Keep SQLAlchemy models compatible with both SQLite and Supabase PostgreSQL.

When done, run import/syntax/test checks and summarize what changed.