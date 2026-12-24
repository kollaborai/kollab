"""Goal command handler for /goal (goal-command-harnesses spec section 5).

Goal control subcommands are daemon-side state operations: they must work
while a turn is processing (the RPC path routes them ahead of the
is_processing gate), pause/clear record stop intents immediately, and
status/history render from the durable store.
"""

from __future__ import annotations

import logging
import os
import re
import socket
from typing import Any, Optional, Set

from kollabor_events.models import (
    CommandCategory,
    CommandDefinition,
    CommandMode,
    CommandResult,
    SlashCommand,
    SubcommandInfo,
)

from ..base import BaseCommandHandler

logger = logging.getLogger(__name__)

CONTROL_SUBCOMMANDS = ("show", "pause", "resume", "clear", "history", "pending", "requests", "discard")


class GoalCommandHandler(BaseCommandHandler):
    """Handles the /goal command surface."""

    MODAL_ACTIONS: Set[str] = set()

    def __init__(self, command_registry, event_bus, config_manager=None):
        super().__init__(command_registry, event_bus, config_manager)
        self._service = None
        self._service_failed = False

    # ------------------------------------------------------------------
    # service access
    # ------------------------------------------------------------------

    def _daemon_id(self) -> str:
        return f"{socket.gethostname()}:{os.getpid()}"

    def _goal_profile_name(self) -> Optional[str]:
        """Return the active profile identity without persisting profile data."""
        try:
            profile_manager = self.event_bus.get_service("profile_manager")
            profile = (
                profile_manager.get_active_profile()
                if profile_manager is not None
                else None
            )
            return getattr(profile, "name", None) or getattr(
                profile_manager, "active_profile_name", None
            )
        except Exception:
            return None

    @property
    def service(self):
        """GoalService via the event bus registry, or a local fallback."""
        if self._service is not None:
            return self._service
        if self._service_failed:
            return None
        svc = None
        try:
            svc = self.event_bus.get_service("goal_service")
        except Exception:
            svc = None
        if svc is None:
            try:
                from kollabor.goals.service import GoalService
                from kollabor.state.goal_store import open_default_store

                svc = GoalService(open_default_store(), daemon_id=self._daemon_id())
            except Exception as exc:
                logger.warning("goal service unavailable: %s", exc)
                self._service_failed = True
                return None
        self._service = svc
        return svc

    def _conversation_uid(self) -> Optional[str]:
        try:
            state = self.event_bus.get_service("state_service")
        except Exception:
            state = None
        if state is not None and hasattr(state, "get_conversation_uid"):
            try:
                uid: Optional[str] = state.get_conversation_uid()
                return uid
            except Exception:
                return None
        return None

    def _project_root(self) -> str:
        try:
            from plugins.hub.project_scope import resolve_project_root

            return str(resolve_project_root())
        except Exception:
            return os.getcwd()

    def _execution_unavailable_reason(self) -> Optional[str]:
        from kollabor.goals.driver import goal_execution_unavailable_reason

        try:
            coordinator = self.event_bus.get_service("llm_service")
            if coordinator is None:
                driver = self.event_bus.get_service("goal_driver")
                coordinator = getattr(driver, "coord", None)
        except Exception:
            coordinator = None
        return goal_execution_unavailable_reason(coordinator)

    # ------------------------------------------------------------------
    # registration
    # ------------------------------------------------------------------

    def register_commands(self) -> None:
        goal_command = CommandDefinition(
            name="goal",
            description="Durable session goal with bounded continuation",
            handler=self.handle_goal,
            plugin_name="system",
            category=CommandCategory.SYSTEM,
            mode=CommandMode.NORMAL,
            aliases=["goals"],
            icon="[GOAL]",
            subcommands=[
                SubcommandInfo("", "[--budget N] [--turns N] [--time N] [--] <objective>", "Create a goal and start"),
                SubcommandInfo("show", "", "Show the active goal in full"),
                SubcommandInfo("pause", "", "Pause at the next safe boundary"),
                SubcommandInfo(
                    "resume",
                    "[--budget N] [--turns N] [--time N]",
                    "Resume after a stop",
                ),
                SubcommandInfo("clear", "", "Stop and keep as history"),
                SubcommandInfo("history", "[N]", "Recent finished goals"),
                SubcommandInfo("pending", "", "List image requests awaiting retry"),
                SubcommandInfo("requests", "", "List image requests and created goals"),
                SubcommandInfo("retry", "<id> <objective>", "Retry one image request"),
                SubcommandInfo("discard", "<id>", "Discard one image request"),
            ],
        )
        self.command_registry.register_command(goal_command)
        self.logger.info("Goal command registered")

    # ------------------------------------------------------------------
    # parsing (spec 5)
    # ------------------------------------------------------------------

    @staticmethod
    def _raw_remainder(command: SlashCommand) -> str:
        """Remainder after the command token, whitespace preserved."""
        raw = (command.raw_input or "").strip()
        if raw.startswith("/"):
            raw = raw[1:]
        match = re.match(r"(?is)^(?:goal|goals)(?:\s+|$)(.*)$", raw)
        return match.group(1).strip() if match else raw.strip()

    @staticmethod
    def _parse_objective(remainder: str):
        """Parse leading options, retaining the objective's original text."""
        options = {}
        rest = remainder.strip()
        while rest:
            parts = rest.split(None, 1)
            flag = parts[0]
            tail = parts[1] if len(parts) > 1 else ""
            if flag == "--":
                return options, tail.strip() or None, None
            if not flag.startswith("--"):
                return options, rest, None
            if flag not in ("--budget", "--turns", "--time"):
                return None, None, f"unknown option {flag!r}; use -- to start an objective that begins with --"
            value_parts = tail.split(None, 1)
            if not value_parts:
                return None, None, f"{flag} requires a value"
            value = value_parts[0]
            try:
                if flag == "--budget":
                    parsed = float(value)
                    if not (0 <= parsed < float("inf")):
                        raise ValueError
                elif flag == "--turns":
                    parsed = int(value)
                    if parsed < 0:
                        raise ValueError
                else:
                    match = re.fullmatch(r"(\d+)([mh]?)", value.lower())
                    if not match:
                        raise ValueError
                    parsed = int(match.group(1)) * {"": 1, "m": 60, "h": 3600}[match.group(2)]
            except ValueError:
                suffix = " of seconds (or m/h)" if flag == "--time" else ""
                return None, None, f"{flag} requires a non-negative number{suffix}"
            options[flag] = parsed
            rest = value_parts[1].strip() if len(value_parts) > 1 else ""
        return options, None, None

    def _create_limits(self, options):
        try:
            config = self.config_manager
        except (AttributeError, TypeError):
            config = None

        def value(flag, key):
            return options[flag] if flag in options else (config.get(key, 0) if config else 0)
        return (
            value("--budget", "goals.token_budget") or None,
            value("--turns", "goals.auto_turn_limit") or 0,
            value("--time", "goals.auto_time_limit_s") or 0,
        )

    # ------------------------------------------------------------------
    # handler
    # ------------------------------------------------------------------

    async def handle_goal(self, command: SlashCommand) -> CommandResult:
        try:
            remote = self._remote_state()
            if remote is not None:
                # Attach client: the daemon owns the conversation identity,
                # goal store, and driver (goal spec 5 + 10.2). Route the
                # whole command daemon-side; goal.state_changed events
                # stream back over the attach socket.
                try:
                    result = await remote.goal_command(command.raw_input or "")
                except Exception as exc:
                    return CommandResult(
                        success=False,
                        message=f"daemon goal command failed: {exc}",
                        display_type="error",
                    )
                return CommandResult(
                    success=bool(result.get("success")),
                    message=str(result.get("message", "")),
                    display_type=str(result.get("display_type", "info")),
                )
            return await self._dispatch(command)
        except Exception as exc:
            self.logger.error("goal command error: %s", exc, exc_info=True)
            return CommandResult(
                success=False,
                message=f"goal command error: {exc}",
                display_type="error",
            )

    def _remote_state(self):
        """The state service when it is an RPC proxy (attach clients)."""
        try:
            state = self.event_bus.get_service("state_service")
        except Exception:
            return None
        if getattr(state, "_rpc", None) is not None and hasattr(
            state, "goal_command"
        ):
            return state
        return None

    async def _dispatch(self, command: SlashCommand) -> CommandResult:
        remainder = self._raw_remainder(command)
        first = remainder.split(None, 1)[0].lower() if remainder else ""
        staged = getattr(command, "_goal_attachment_request", None)
        uid = self._conversation_uid()
        if hasattr(command, "_goal_origin_uid") and uid != command._goal_origin_uid:
            return CommandResult(
                success=False,
                message="conversation changed; the goal command was not executed",
                display_type="error",
            )
        if staged is not None:
            staged_uid, request_id = staged
            if uid != staged_uid:
                return CommandResult(
                    success=False,
                    message="conversation changed; return to the original conversation and use /goal pending",
                    display_type="error",
                )
            staged_request = self.service.attachment_request(uid, request_id) if self.service else None
            if staged_request is None:
                return CommandResult(
                    success=False,
                    message="attachment request not found in this conversation",
                    display_type="error",
                )
            if staged_request["goal_id"]:
                return self._committed_request_result(staged_request["goal_id"], remainder)
            if not remainder or first in (*CONTROL_SUBCOMMANDS, "retry"):
                return CommandResult(
                    success=False,
                    message="Images require a goal objective; the command was not executed."
                    + self._staged_attachment_notice(request_id),
                    display_type="error",
                )
        else:
            request_id = None

        if not remainder or first == "show":
            return self._render_status(full=True)
        if first in ("pause", "clear", "history", "resume", "pending", "requests", "discard", "retry"):
            args = remainder.split(None, 1)
            sub = args[0].lower()
            rest = args[1].strip() if len(args) > 1 else ""
            if sub == "pause":
                return self._do_pause()
            if sub == "clear":
                return self._do_clear()
            if sub == "history":
                return self._do_history(rest)
            if sub == "pending":
                return self._do_pending()
            if sub == "requests":
                return self._do_pending(include_committed=True)
            if sub == "discard":
                return self._do_discard(rest)
            if sub == "retry":
                parts = rest.split(" ", 1)
                retry_id = parts[0] if parts else ""
                if not re.fullmatch(r"[0-9a-f]{32}", retry_id):
                    return CommandResult(
                        success=False, message="use /goal retry <id> <objective>", display_type="error"
                    )
                staged_request = self.service.attachment_request(uid, retry_id) if uid and self.service else None
                if staged_request is None:
                    return CommandResult(
                        success=False, message="attachment request not found in this conversation", display_type="error"
                    )
                objective = parts[1].strip() if len(parts) > 1 else ""
                if staged_request["goal_id"]:
                    return self._committed_request_result(staged_request["goal_id"], objective)
                if not objective:
                    return CommandResult(
                        success=False,
                        message="retry requires an objective" + self._staged_attachment_notice(retry_id),
                        display_type="error",
                    )
                return self._do_create(objective, retry_id)
            return self._do_resume(rest)

        return self._do_create(remainder, request_id)

    # -- create --------------------------------------------------------

    def _do_create(self, remainder: str, request_id: Optional[str] = None) -> CommandResult:
        svc = self.service
        if svc is None:
            return CommandResult(
                success=False,
                message="goal storage unavailable",
                display_type="error",
            )
        options, objective, error = self._parse_objective(remainder)
        if error:
            return CommandResult(
                success=False,
                message=error + self._staged_attachment_notice(request_id),
                display_type="error",
            )
        budget, turn_limit, time_limit = self._create_limits(options)
        uid = self._conversation_uid()
        if not uid:
            return CommandResult(
                success=False,
                message="no conversation identity available; open a session first",
                display_type="error",
            )
        from kollabor.goals.service import GoalError
        from kollabor.state.goal_store import GoalAttachmentRequestCommitted, GoalAttachmentRequestConflict

        capability_error = self._execution_unavailable_reason()
        if capability_error:
            return CommandResult(
                success=False,
                message=capability_error + self._staged_attachment_notice(request_id),
                display_type="error",
            )
        try:
            record = svc.create_goal(
                conversation_uid=uid,
                objective=objective or "",
                project_root=self._project_root(),
                session_id=self._session_id(),
                token_budget=budget,
                auto_turn_limit=turn_limit,
                auto_time_limit_s=time_limit,
                attachment_request_id=request_id,
                goal_profile_name=self._goal_profile_name(),
            )
        except GoalAttachmentRequestCommitted as exc:
            return self._committed_request_result(exc.goal_id, remainder)
        except GoalAttachmentRequestConflict:
            return CommandResult(
                success=False, message="attachment request already created a different goal", display_type="error"
            )
        except GoalError as exc:
            return CommandResult(
                success=False,
                message=str(exc) + self._staged_attachment_notice(request_id),
                display_type="error",
            )
        except Exception as exc:
            self.logger.error("goal creation failed (%s)", type(exc).__name__)
            return CommandResult(
                success=False,
                message="goal storage failed" + self._staged_attachment_notice(request_id),
                display_type="error",
            )
        self._schedule_goal_turn(record)
        budget_txt = f"  budget: {int(record.token_budget)} tokens" if record.token_budget else ""
        return CommandResult(
            success=True,
            message=(f"goal {record.short_id} created — turn 1 scheduled{budget_txt}\nobjective: {record.objective}"),
            display_type="success",
            data={"goal_id": record.goal_id},
        )

    @staticmethod
    def _staged_attachment_notice(request_id: Optional[str]) -> str:
        if not request_id:
            return ""
        return (
            f" For pending images {request_id}, use /goal retry {request_id} <objective> or /goal discard {request_id}."
        )

    def _committed_request_result(self, goal_id: str, remainder: str) -> CommandResult:
        record = self.service.store.get(goal_id)
        if remainder:
            options, objective, error = self._parse_objective(remainder)
            budget, turn_limit, time_limit = self._create_limits(options or {})
            if (
                error or objective != record.objective or budget != record.token_budget
                or turn_limit != record.auto_turn_limit or time_limit != record.auto_time_limit_s
            ):
                return CommandResult(
                    success=False, message="attachment request already created a different goal", display_type="error"
                )
        return CommandResult(
            success=True,
            message=f"goal {record.short_id} was already created from this image request",
            display_type="success",
            data={"goal_id": record.goal_id},
        )

    def _do_pending(self, include_committed: bool = False) -> CommandResult:
        svc = self.service
        uid = self._conversation_uid()
        if not svc or not uid:
            return CommandResult(
                success=False, message="goal storage or conversation unavailable", display_type="error"
            )
        requests = svc.attachment_requests(uid) if include_committed else svc.pending_attachment_requests(uid)
        if not requests:
            return CommandResult(success=True, message="no pending goal image requests", display_type="info")
        lines = [
            f"  {r['request_id']}  "
            + (f"created {r['goal_id'][:8]}  " if r.get("goal_id") else "pending  ")
            + r["command_preview"]
            for r in requests
        ]
        return CommandResult(
            success=True,
            message="goal image requests:\n"
            + "\n".join(lines)
            + "\nUse /goal retry <id> <objective> or /goal discard <id>.",
            display_type="info",
        )

    def _do_discard(self, request_id: str) -> CommandResult:
        svc = self.service
        uid = self._conversation_uid()
        if not re.fullmatch(r"[0-9a-f]{32}", request_id):
            return CommandResult(success=False, message="use /goal discard <id>", display_type="error")
        if not svc or not uid or not svc.discard_attachment_request(uid, request_id):
            return CommandResult(
                success=False, message="attachment request not found in this conversation", display_type="error"
            )
        return CommandResult(success=True, message="pending goal image request discarded", display_type="success")

    def _session_id(self) -> Optional[str]:
        try:
            state = self.event_bus.get_service("state_service")
            conv_mgr = getattr(
                getattr(state, "_llm_service", None), "conversation_manager", None
            )
            return getattr(conv_mgr, "current_session_id", None)
        except Exception:
            return None

    def _schedule_goal_turn(self, record) -> None:
        """Kick the goal driver's first turn through the normal queue (8.2:
        the command handler never calls a provider synchronously)."""
        try:
            driver = self.event_bus.get_service("goal_driver")
        except Exception:
            driver = None
        if driver is not None and hasattr(driver, "schedule"):
            try:
                driver.schedule(record.goal_id)
                return
            except Exception as exc:
                logger.warning("goal driver schedule failed: %s", exc)
        # no driver (read-only contexts): the goal persists; resume when a
        # full daemon attaches and the next boundary check runs

    # -- controls ------------------------------------------------------

    def _require_active(self) -> tuple[Optional[Any], Optional[CommandResult]]:
        svc = self.service
        if svc is None:
            return None, CommandResult(
                success=False,
                message="goal storage unavailable",
                display_type="error",
            )
        uid = self._conversation_uid()
        record = svc.active(uid) if uid else None
        if record is None:
            return None, CommandResult(
                success=False,
                message="no active goal",
                display_type="info",
            )
        return record, None

    def _do_pause(self) -> CommandResult:
        record, err = self._require_active()
        if err is not None or record is None:
            assert err is not None
            return err
        from kollabor.goals.service import GoalError

        try:
            updated = self.service.pause(record.goal_id)
        except GoalError as exc:
            return CommandResult(success=False, message=str(exc), display_type="error")
        if updated.pause_requested:
            return CommandResult(
                success=True,
                message=f"pause requested — applies at the next safe boundary ({record.short_id})",
                display_type="info",
            )
        return CommandResult(
            success=True,
            message=f"goal {record.short_id} paused",
            display_type="success",
        )

    def _do_clear(self) -> CommandResult:
        record, err = self._require_active()
        if err is not None or record is None:
            assert err is not None
            return err
        from kollabor.goals.service import GoalError

        try:
            updated = self.service.clear(record.goal_id)
        except GoalError as exc:
            return CommandResult(success=False, message=str(exc), display_type="error")
        if updated.clear_requested:
            return CommandResult(
                success=True,
                message=f"clear requested — applies at the next safe boundary ({record.short_id}); history retained",
                display_type="info",
            )
        return CommandResult(
            success=True,
            message=f"goal {record.short_id} cleared (kept in /goal history)",
            display_type="success",
        )

    def _do_resume(self, rest: str) -> CommandResult:
        record, err = self._require_active()
        if err is not None or record is None:
            assert err is not None
            return err
        from kollabor.goals.service import GoalError

        budget = None
        turn_limit = None
        time_limit = None
        while rest:
            parts = rest.split(" ", 1)
            flag = parts[0]
            value_rest = parts[1] if len(parts) > 1 else ""
            if flag == "--budget" and value_rest:
                try:
                    budget = float(value_rest.split(" ", 1)[0])
                    rest = value_rest.split(" ", 1)[1] if " " in value_rest else ""
                except ValueError:
                    return CommandResult(
                        success=False,
                        message="--budget requires a number",
                        display_type="error",
                    )
            elif flag == "--turns" and value_rest:
                try:
                    turn_limit = int(value_rest.split(" ", 1)[0])
                    rest = value_rest.split(" ", 1)[1] if " " in value_rest else ""
                except ValueError:
                    return CommandResult(
                        success=False,
                        message="--turns requires a whole number",
                        display_type="error",
                    )
            elif flag == "--time":
                if not value_rest:
                    return CommandResult(
                        success=False,
                        message="--time requires a whole number of seconds",
                        display_type="error",
                    )
                try:
                    time_limit = int(value_rest.split(" ", 1)[0])
                    rest = value_rest.split(" ", 1)[1] if " " in value_rest else ""
                except ValueError:
                    return CommandResult(
                        success=False,
                        message="--time requires a whole number of seconds",
                        display_type="error",
                    )
            elif flag.startswith("--"):
                return CommandResult(
                    success=False,
                    message=f"unknown option {flag!r}",
                    display_type="error",
                )
            else:
                rest = ""
        capability_error = self._execution_unavailable_reason()
        if capability_error:
            return CommandResult(
                success=False, message=capability_error, display_type="error"
            )
        if (
            record.status == "active"
            and budget is None
            and turn_limit is None
            and time_limit is None
        ):
            # A driver can stop after a persistence error without saving the
            # paused state. Scheduling is idempotent while a driver is active.
            self._schedule_goal_turn(record)
            return CommandResult(
                success=True,
                message=f"goal {record.short_id} driver restarted",
                display_type="success",
            )
        try:
            updated = self.service.resume(
                record.goal_id,
                token_budget=budget,
                auto_turn_limit=turn_limit,
                auto_time_limit_s=time_limit,
            )
        except GoalError as exc:
            return CommandResult(success=False, message=str(exc), display_type="error")
        self._schedule_goal_turn(updated)
        return CommandResult(
            success=True,
            message=(
                f"goal {record.short_id} resumed "
                f"(generation {updated.execution_generation})"
            ),
            display_type="success",
        )

    def _do_history(self, rest: str) -> CommandResult:
        svc = self.service
        if svc is None:
            return CommandResult(
                success=False,
                message="goal storage unavailable",
                display_type="error",
            )
        limit = 10
        if rest:
            try:
                limit = max(1, min(50, int(rest.split(" ", 1)[0])))
            except ValueError:
                return CommandResult(
                    success=False,
                    message="history takes a count",
                    display_type="error",
                )
        uid = self._conversation_uid()
        records = svc.history(uid, limit) if uid else []
        if not records:
            return CommandResult(
                success=True,
                message="no finished goals yet",
                display_type="info",
            )
        lines = []
        for rec in records:
            status = rec.status
            declared = " (model-declared)" if rec.completion_declared else ""
            reason = f" — {rec.last_reason}" if rec.last_reason else ""
            lines.append(
                f"  {rec.short_id}  {status}{declared}  turns {rec.turn_count}{reason}"
            )
        return CommandResult(
            success=True,
            message="finished goals (newest first):\n" + "\n".join(lines),
            display_type="info",
        )

    # -- status (10.2) -------------------------------------------------

    def _render_status(self, full: bool = False) -> CommandResult:
        svc = self.service
        if svc is None:
            return CommandResult(
                success=False,
                message="goal storage unavailable",
                display_type="error",
            )
        uid = self._conversation_uid()
        record = svc.active(uid) if uid else None
        if record is None and full and uid:
            recent = svc.history(uid, limit=1)
            if recent and any(event.kind.startswith("review_") for event in svc.store.events(recent[0].goal_id)):
                record = recent[0]
        if record is None:
            return CommandResult(
                success=True,
                message="no active goal — create one with /goal <objective>",
                display_type="info",
            )
        tokens = (
            "unavailable"
            if record.tokens_used is None
            else f"{int(record.tokens_used)}/{int(record.token_budget) if record.token_budget else '-'}"
        )
        objective = (
            record.objective
            if full or len(record.objective) <= 80
            else record.objective[:77] + "..."
        )
        declared = " (model-declared)" if record.completion_declared else ""
        pending = ""
        if record.pause_requested:
            pending = "\npause requested — applies at next boundary"
        elif record.clear_requested:
            pending = "\nclear requested — applies at next boundary"
        budget_resume_flags = ["--budget"]
        if record.blocked_reason and record.blocked_reason.startswith(
            "auto_time_limit"
        ):
            budget_resume_flags = ["--time"]
        elif record.blocked_reason and record.blocked_reason.startswith(
            "auto_turn_limit"
        ):
            budget_resume_flags = ["--turns"]
        if record.blocked_reason and record.blocked_reason.startswith(
            ("auto_time_limit", "auto_turn_limit")
        ):
            if (
                record.auto_time_limit_s and record.time_used_seconds >= record.auto_time_limit_s
                and "--time" not in budget_resume_flags
            ):
                budget_resume_flags.append("--time")
            if (
                record.auto_turn_limit and record.turn_count >= record.auto_turn_limit
                and "--turns" not in budget_resume_flags
            ):
                budget_resume_flags.append("--turns")
        nxt = {
            "active": "continue",
            "paused": "/goal resume",
            "blocked": f"resolve blocker and /goal resume — {record.blocked_reason}",
            "usage_limited": "resolve provider quota and /goal resume",
            "budget_limited": (
                f"/goal resume {' '.join(f'{flag} N' for flag in budget_resume_flags)} — "
                f"{record.blocked_reason or 'budget reached'}"
            ),
            "complete": "done",
            "cleared": "cleared",
        }.get(record.status, record.status)
        time_limit = f"/{record.auto_time_limit_s}s" if record.auto_time_limit_s else ""
        message = (
            f"goal {record.short_id}  {record.status}{declared}{pending}\n"
            f"objective: {objective}\n"
            f"turns: {record.turn_count}{f'/{record.auto_turn_limit}' if record.auto_turn_limit else ''}  "
            f"time: {int(record.time_used_seconds)}s{time_limit}  tokens: {tokens}\n"
            f"last: {record.last_reason or '-'}\n"
            f"evidence: {len(record.last_evidence)}  linked tasks: "
            f"{len(record.task_ids)}\n"
            f"next: {nxt}"
        )
        if full:
            reviews = [event for event in svc.store.events(record.goal_id, limit=100)
                       if event.kind in ("review_met", "review_rejected", "review_impossible", "review_skipped")]
            if reviews and reviews[0].evidence_refs:
                review = reviews[0].evidence_refs[0]
                message += f"\nreviewer: {review.get('verdict', 'error')}  model: {review.get('model') or '-'}"
        return CommandResult(
            success=True,
            message=message,
            display_type="info",
            data={"goal_id": record.goal_id},
        )
