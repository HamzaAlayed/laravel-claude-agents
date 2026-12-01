# Claude Code Agent Teams & Laravel Guild

Laravel Guild uses a **Two-Track Architecture** so deterministic software delivery and interactive multi-agent debate each use the execution model that fits them best.

## Two-Track Architecture

| Track | Mechanism | Best for | Guarantees |
| --- | --- | --- | --- |
| **Track A — Deterministic Kernel Delivery** (default) | `guild-kernel` + synchronous subagents | `/make-feature`, `/ship-checklist`, `/upgrade-laravel`, `/console`, CI, headless `-p` | Atomic lane claims, hard 5-dimension budgets, `owned_paths`, approval & checkpoint gates, hash-chained `events.jsonl`, deterministic `/resume`, Console & Agent SDK compatibility |
| **Track B — Interactive Agent Teams** (opt-in) | Claude Code Agent Teams (`CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS=1`) | `/review-pr --team`, `/investigate --team`, architecture trade-off debates | Direct peer messaging (`SendMessage`), shared team task list, adversarial cross-checking where teammates actively challenge each other's findings |

## Why Track A stays on `guild-kernel` + subagents

Claude Code's Agent Teams feature is **experimental and interactive-only** (see [Claude Code Agent Teams docs](https://code.claude.com/docs/en/agent-teams)):

1. **No headless (`-p`) or Claude Agent SDK support:** `/console` (`scripts/console/engine.py`) and CI eval harnesses run on the Agent SDK / headless CLI. Named subagents fall back to ordinary subagents there.
2. **Asynchronous spawns bypass synchronous `PostToolUse` budget telemetry:** When `CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS=1` is set during a kernel delivery, named subagent spawns can turn into asynchronous teammates (`status: "async_launched"`), so completion totals (turns, tokens, cost) do not arrive on synchronous `PostToolUse`. Laravel Guild now warns on `guild.py plan` and in `enforce-kernel-budgets.py` if Agent Teams is enabled during an active kernel delivery.
3. **No session `/resume` or `/rewind` for in-process teammates:** In-process teammates are lost across session resume; `guild-kernel` persists durable state (`kernel.json`, `events.jsonl`, `recoveries.md`, `checkpoints.md`) on disk.
4. **No dual task-list conflict:** Never mix `guild-kernel` stage claims and Agent Teams tasks in the same run.

Keep `CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS` unset (or `0`) for standard kernel deliveries.

## Using Track B (Interactive Agent Teams)

Enable Agent Teams only for interactive Claude Code sessions where peer-to-peer debate adds genuine value:

```json
{
  "env": {
    "CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS": "1"
  }
}
```

Two Guild commands support native `--team` mode with automatic fallback to parallel subagents when Agent Teams is disabled or unavailable:

- **`/review-pr [base-branch] --team`** — Spawns read-only review teammates (`tech-lead`, `security-engineer`, `performance-engineer`, `qa-engineer`) who inspect the diff independently and challenge each other's findings via `SendMessage` before the lead synthesizes one verdict.
- **`/investigate <symptom> --team`** — Runs a competing-hypothesis root-cause investigation where 3–4 teammates actively try to disprove each other's theories with concrete `file:line` and read-only command evidence.

## Quality-gate hooks (`TaskCompleted` and `TeammateIdle`)

Laravel Guild ships `scripts/enforce-team-quality.sh` (backed by `scripts/enforce-team-quality.py`), wired automatically in `hooks/hooks.json` and `install.sh` on both native Agent Teams hook events:

- **`TaskCompleted`**: Fails closed on malformed JSON, requires a non-empty `task_subject`, blocks secret literals (without echoing them), blocks unfinished `TODO:`/`FIXME:` subjects, and rejects completion when `BLOCKED`, `NEEDS-DECISION`, `UNVERIFIED`, or `WIP` markers remain (exiting `2` so stderr feedback returns directly to the teammate).
- **`TeammateIdle`**: Fails closed on malformed JSON, blocks secret literals, and exits `2` if a teammate tries to go idle while reporting an explicit `blocked`/`error`/`failed` status or `incomplete_task: true` so it escalates to the team lead instead of going silent.

## Claude Code Agent Teams caveats to keep in mind

When authoring spawn prompts for `--team` workflows, remember the platform-level behavioral differences documented by Claude Code:

| Subagent frontmatter / feature | In-process mode | Split-pane mode (`tmux` / iTerm2) | Guild guidance |
| --- | --- | --- | --- |
| `tools` & `model` | Applied | Applied | Safe to rely on for read-only reviewers |
| `skills` | **Ignored** | **Ignored** | Inline critical Laravel checks directly in the spawn prompt |
| `disallowedTools`, `effort`, `autoCompactWindow` | Applied | **Ignored** | Never rely solely on `disallowedTools` in split-pane; keep `PreToolUse` hooks active |
| `mcpServers` | **Ignored** | Applied | Do not assume MCP tools are available in in-process teammates |
| Agent markdown `Body` | Appended to default teammate prompt | **Replaces** default teammate prompt | Keep spawn prompts self-contained with clear output & messaging instructions |
| Session `/resume` / `/rewind` | Not restored | Not restored | Use Track A (`guild-kernel`) for resumable multi-stage work |

## Deprecation of `--adaptive` and `peer-router`

The `--adaptive` flag and `peer-router` packet-handoff hop (introduced in v2.1 before Claude Code had native peer messaging) are **deprecated for interactive peer collaboration** in favor of Track B Agent Teams (`/review-pr --team`, `/investigate --team`).

Both `--adaptive` and `peer-router` remain fully functional and tested throughout the `9.x` release line so existing workflows and evals keep working without breaking changes. Removal will only be considered in a future major release (`10.0+`) after Claude Code Agent Teams graduates from experimental status and adds SDK / session-resume support.
