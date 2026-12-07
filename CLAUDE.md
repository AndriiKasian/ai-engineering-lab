# CLAUDE.md

Project instructions for Claude Code. This is the **Track B baseline** version (Stage 0, Block 0.4): intentionally minimal. Do not add rules, skills, hooks or subagents here without the benchmark process in `docs/benchmarks/`.

## Project

AI Engineering Lab: a portfolio AI Knowledge & Research Assistant (React/TypeScript frontend, Python/FastAPI backend, PostgreSQL with pgvector). It is built block by block following the implementation roadmap. The developer owns architecture, decisions and verification; Claude Code implements scoped tasks, tests and documentation.

## Where to find context

Read what is relevant to the task — not every document for every change.

| Need | Document |
|---|---|
| Requirements and scope | `docs/PROJECT_BRIEF.md` |
| Current checkpoint and next block | `docs/PROJECT_STATUS.md` |
| Stage sequence and block protocol | `docs/IMPLEMENTATION_ROADMAP.md` |
| Architecture, module boundaries, deferred decisions | `docs/ARCHITECTURE.md`, `docs/adr/` |
| Technologies and their status | `docs/TECH_STACK.md` |
| Coding, testing, quality gates, Definition of Done | `docs/ENGINEERING_STANDARDS.md` |
| Threat model and security controls | `docs/SECURITY.md` |
| Learning goals | `docs/LEARNING_ROADMAP.md` |
| UI visual direction, application shell and navigation | `docs/UI_DESIGN_SPECIFICATION.md` |

Approved documents are the source of truth. If a task conflicts with them, stop and report the conflict.

## Working rules

- Stay within the requested task scope. No unrelated refactoring or extra features.
- Respect the approved architecture, module boundaries and dependency rules.
- Follow the engineering and security standards. Do not change approved architecture, scope, technology status or security policy without the developer's explicit approval.
- Deferred decisions stay deferred unless the task is to make them.
- Use `corepack pnpm` for JavaScript and `uv` for Python. Use only commands and scripts that actually exist in the repository.
- Run the relevant deterministic checks that are available. Report the actual results, including failures and checks that could not be run.
- Never invent test results, metrics, measurements or implementation claims.
- Never expose private data, credentials, `.env` contents or anything under `.local/`. Never copy private planning material into tracked files.
- Do not stage, commit or push unless explicitly instructed.
- Update canonical documentation when the task requests it or the approved workflow requires it (for example `docs/PROJECT_STATUS.md` at the end of a block).
