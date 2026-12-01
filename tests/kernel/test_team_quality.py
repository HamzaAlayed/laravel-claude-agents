"""Tests for Agent Teams quality-gate hooks and guild-kernel Agent Teams safeguards."""

from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

REPO = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts" / "guild-kernel"))

import kernel  # noqa: E402

TEAM_QUALITY_HOOK = REPO / "scripts" / "enforce-team-quality.sh"
BUDGET_HOOK = REPO / "scripts" / "enforce-kernel-budgets.sh"
GUILD_CLI = REPO / "scripts" / "guild-kernel" / "guild.py"


class TeamQualityHookTest(unittest.TestCase):
    def _run_hook(self, payload, *, raw=False):
        stdin_text = payload if raw else json.dumps(payload)
        return subprocess.run(
            [str(TEAM_QUALITY_HOOK)],
            input=stdin_text,
            text=True,
            capture_output=True,
            check=False,
        )

    def test_malformed_json_fails_closed(self):
        proc = self._run_hook("{not-json", raw=True)
        self.assertEqual(proc.returncode, 2)
        self.assertIn("malformed JSON", proc.stderr)

    def test_task_completed_allows_clean_verified_task(self):
        proc = self._run_hook(
            {
                "hook_event_name": "TaskCompleted",
                "session_id": "s1",
                "cwd": "/tmp",
                "task_id": "task-1",
                "task_subject": "Review auth policies for OrderController",
                "task_description": "Verified all controller actions call authorize() and have feature tests.",
                "teammate_name": "security-reviewer",
                "team_name": "pr-review",
            }
        )
        self.assertEqual(proc.returncode, 0)

    def test_task_completed_blocks_empty_subject(self):
        proc = self._run_hook(
            {
                "hook_event_name": "TaskCompleted",
                "task_subject": "   ",
                "task_description": "Done",
            }
        )
        self.assertEqual(proc.returncode, 2)
        self.assertIn("non-empty task_subject", proc.stderr)

    def test_task_completed_blocks_unresolved_markers(self):
        for marker in ("BLOCKED", "NEEDS-DECISION", "UNVERIFIED", "WIP"):
            with self.subTest(marker=marker):
                proc = self._run_hook(
                    {
                        "hook_event_name": "TaskCompleted",
                        "task_subject": "Investigate queue timeout",
                        "task_description": f"Still {marker} waiting for DB dump.",
                    }
                )
                self.assertEqual(proc.returncode, 2)
                self.assertIn("unresolved status marker", proc.stderr)

    def test_task_completed_blocks_todo_subject(self):
        proc = self._run_hook(
            {
                "hook_event_name": "TaskCompleted",
                "task_subject": "TODO: finish query audit",
            }
        )
        self.assertEqual(proc.returncode, 2)
        self.assertIn("TODO/FIXME", proc.stderr)

    def test_task_completed_blocks_secret_without_echoing(self):
        secret = "ghp_1234567890abcdef1234567890abcdef1234"
        proc = self._run_hook(
            {
                "hook_event_name": "TaskCompleted",
                "task_subject": "Rotate token",
                "task_description": f"Found leaked {secret} in logs",
            }
        )
        self.assertEqual(proc.returncode, 2)
        self.assertIn("secret-shaped", proc.stderr)
        self.assertNotIn(secret, proc.stderr)
        self.assertNotIn(secret, proc.stdout)

    def test_teammate_idle_allows_standard_clean_payload(self):
        proc = self._run_hook(
            {
                "hook_event_name": "TeammateIdle",
                "session_id": "s1",
                "cwd": "/tmp",
                "teammate_name": "hypothesis-1",
                "team_name": "investigate-500",
            }
        )
        self.assertEqual(proc.returncode, 0)

    def test_teammate_idle_blocks_explicit_blocked_status(self):
        proc = self._run_hook(
            {
                "hook_event_name": "TeammateIdle",
                "teammate_name": "hypothesis-2",
                "status": "blocked",
            }
        )
        self.assertEqual(proc.returncode, 2)
        self.assertIn("blocked", proc.stderr)

    def test_teammate_idle_blocks_incomplete_task_flag(self):
        proc = self._run_hook(
            {
                "hook_event_name": "TeammateIdle",
                "teammate_name": "hypothesis-3",
                "incomplete_task": True,
            }
        )
        self.assertEqual(proc.returncode, 2)
        self.assertIn("incomplete claimed task", proc.stderr)


class AgentTeamsKernelSafeguardTest(unittest.TestCase):
    def test_guild_plan_warns_when_agent_teams_env_enabled(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            stage_json = json.dumps(
                {
                    "id": "backend",
                    "agent": "backend-developer",
                    "role": "Implement feature",
                    "success_criteria": ["tests pass"],
                    "criterion_ids": ["tests-pass"],
                    "owned_paths": ["app/", "docs/delivery/demo/stages/backend-developer.md"],
                    "approval_categories": [],
                }
            )
            env = dict(os.environ)
            env["CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS"] = "1"
            proc = subprocess.run(
                [
                    sys.executable,
                    str(GUILD_CLI),
                    "plan",
                    "--root",
                    str(root),
                    "--name",
                    "demo",
                    "--done-when",
                    "tests pass",
                    "--stage-json",
                    stage_json,
                ],
                env=env,
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(proc.stdout.strip(), "RULES: none")
            self.assertIn("CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS", proc.stderr)

    def test_budget_hook_warns_on_async_launched_when_agent_teams_enabled(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            kernel.plan(
                root=root,
                name="demo",
                done_when="tests pass",
                stages=[
                    kernel.StageSpec(
                        id="backend",
                        agent="backend-developer",
                        role="Build API",
                        success_criteria=["tests pass"],
                        criterion_ids=["tests-pass"],
                        depends_on=[],
                        owned_paths=["app/", "docs/delivery/demo/stages/backend-developer.md"],
                        approval_categories=[],
                    )
                ],
            )
            kernel.claim_stage(root, "demo", "backend")
            payload = {
                "hook_event_name": "PostToolUse",
                "tool_name": "Agent",
                "cwd": str(root),
                "tool_input": {"subagent_type": "laravel-team:backend-developer"},
                "tool_response": {"status": "async_launched"},
            }
            env = dict(os.environ)
            env["CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS"] = "1"
            env["CLAUDE_PROJECT_DIR"] = str(root)
            proc = subprocess.run(
                [str(BUDGET_HOOK)],
                input=json.dumps(payload),
                env=env,
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0)
            self.assertIn("CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS", proc.stderr)
            self.assertIn("demo/backend", proc.stderr)


if __name__ == "__main__":
    unittest.main()
