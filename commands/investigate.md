---
description: Run a competing-hypothesis root-cause investigation for gnarly Laravel bugs, flaky tests, queue failures, or regressions.
argument-hint: <symptom-or-incident> [--team]
allowed-tools: Agent, Read, Grep, Glob, Bash, AskUserQuestion
---

# Investigate — `{{args}}`

Structured competing-hypothesis debugging for bugs whose root cause is unclear (intermittent test failures, production regressions, race conditions, queue retries, query timeouts, or authorization mismatches).

This command is a **read-only diagnostic workflow** — it does **not** run `guild-kernel` and does **not** edit production code. Its deliverable is a verified root cause with disproof evidence and a concrete fix brief for the owning specialist.

## What you do

1. **Frame the symptom.**
   - Capture the exact failure message, stack trace, failing test or route, and recent history (`git log -n 10 --oneline`).
   - Do not guess at a fix yet.

2. **Generate 3–4 genuinely distinct hypotheses.**
   Pick competing explanations across different layers rather than variations of one guess. Common Laravel axes:
   - **Data / Eloquent / schema** (`database-developer` / `performance-engineer`): missing index, lock contention, implicit cast, stale migration, N+1, or transaction boundary.
   - **Application / queue / cache** (`backend-developer`): stale cached state, non-idempotent job retry, middleware order, container binding, or race condition.
   - **Security / authorization** (`security-engineer`): policy mismatch, guard/middleware drift, mass-assignment filtering, or signed URL/token expiry.
   - **Frontend / Livewire / Inertia** (`frontend-developer` / `qa-engineer`): stale prop hydration, optimistic state mismatch, validation error key drift, or test fixture leak.

3. **Investigate in parallel — actively trying to disprove each hypothesis.**
   - **Team mode (`--team`, interactive Claude Code with `CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS=1`):**
     - Spawn 3–4 teammates (one per hypothesis). Name each teammate after its hypothesis rather than a vague label.
     - Explicitly instruct teammates to **challenge and try to disprove** each other's hypotheses via direct messages (`SendMessage`) using concrete `file:line` references, query shapes, and read-only command outputs.
     - Note: Claude Code Agent Teams does not auto-load subagent `skills` frontmatter onto teammates. Inline the essential Laravel verification rules (read-only inspection, Sail vs local PHP detection, no `.env`/secret reads) directly in each spawn prompt.
     - Wait for teammates to converge on the surviving hypothesis before shutting down the team.
   - **Subagent fallback (default, or when `CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS` is off, or in Console / headless `-p` / Agent SDK sessions):**
     - Spawn parallel read-only subagents (`tech-lead`, `performance-engineer`, `security-engineer`, `qa-engineer`) with one assigned hypothesis each, requesting concrete `file:line` evidence that confirms or refutes the theory.
     - Cross-examine their findings in the main thread and run a focused read-only verification command if two hypotheses remain plausible.

4. **Deliver the Investigation Report.**

   ```
   # Investigation — <symptom>

   ## Root cause (surviving hypothesis)
   - **Cause:** <one-paragraph explanation>
   - **Evidence:** `path:line` — <what was observed>
   - **Reproduction:** `<minimal command or test>`

   ## Hypothesis matrix
   | Hypothesis | Verdict | Disproof / Proof evidence |
   | --- | --- | --- |
   | H1: ... | Disproved / Confirmed | `path:line` / command output |

   ## Recommended fix
   - **Owner:** `<specialist-agent>` (e.g. `backend-developer`, `database-developer`)
   - **Plan:** <concise ordered steps>
   - **Follow-up command:** `/make-feature` or `/add-test` as appropriate

   VERIFIED: <read-only commands actually run>
   NOT-CHECKED: <what could not be checked, or "none">
   ```

5. **Do not edit production code.** Hand the verified fix plan to the user or launch the appropriate delivery command once confirmed.
