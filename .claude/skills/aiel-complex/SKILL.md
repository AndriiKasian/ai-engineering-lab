---
name: aiel-complex
description: Manual Opus route for complex, concurrency- or security-sensitive AI Engineering Lab tasks.
disable-model-invocation: true
model: opus
---

Engineering task entry point. The complete task, exactly as supplied:

<task>
$ARGUMENTS
</task>

If the task block is empty, reply `BLOCKED: no task supplied` and stop without reading, running or changing anything.

Otherwise execute only that task:

- Follow CLAUDE.md, docs/AI_ENGINEERING_WORKFLOW.md and the task's scope, constraints, quality gates and approval boundaries.
- Prefer deterministic tools and repository scripts over reasoning. Reuse valid context and inspect only the necessary deltas.
- Read only the files the task needs.
- Do not invoke subagents, delegate execution, escalate or switch models. If required, stop and report BLOCKED for Architect approval.
- If the task exceeds its authorized scope or needs an unresolved decision, stop and report BLOCKED with the reason.
- Report in the format and budget the task requests, otherwise per docs/templates/REPORT.md.
