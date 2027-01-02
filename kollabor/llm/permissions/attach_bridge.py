"""Attach-mode permission prompt bridge."""

from __future__ import annotations

import asyncio
import logging
import uuid
from typing import Any, Callable, Dict, Optional

from kollabor_events.permissions_models import ConfirmationResponse
from kollabor_tui.turn_context import current_turn

logger = logging.getLogger(__name__)

PERMISSION_RESPONSE_RPC_METHOD = "permission.respond_owned"
LEGACY_PERMISSION_RESPONSE_RPC_METHOD = "permission.respond"
DEFAULT_VISIBLE_CLIENT_GRACE_SECONDS = 2.0

# An approving response and the scope the engine's permission_granted event
# names (kollabor_engine.session._APPROVE_SCOPE_RESPONSES, inverted).
_GRANTED_SCOPES = {
    "APPROVE_ONCE": "once",
    "APPROVE_SESSION": "session",
    "APPROVE_PROJECT": "project",
    "APPROVE_ALWAYS": "always_edits",
    "APPROVE_TOOL_ALWAYS": "trust_tool",
}


def resolution_event(
    tool_id: str,
    response: Any,
    details: dict[str, Any] | None = None,
) -> Dict[str, Any]:
    """Resolve the offered choice without losing its explicit turn owner."""
    event = _permission_resolution(tool_id, response, details)
    if details:
        for key in ("permission_id", "request_id", "turn_id", "input_source", "generation", "thread_id"):
            if details.get(key) is not None:
                event[key] = details[key]
        if details.get("parked") is True:
            event["parked"] = True
    return event


def _permission_resolution(
    tool_id: str,
    response: Any,
    details: dict[str, Any] | None = None,
) -> Dict[str, Any]:
    """Build the broadcast emitted when an attached prompt is resolved.

    ACP option IDs are opaque strings and must be resolved before native enum
    names.  An ACP provider is allowed to offer an ID such as
    ``APPROVE_ONCE`` for a rejecting option; treating that ID as a native
    control would incorrectly grant access to every attached window.
    """
    if isinstance(response, str) and details:
        options = details.get("acp_options")
        if isinstance(options, (list, tuple)):
            for option in options:
                if not isinstance(option, dict):
                    continue
                if str(option.get("optionId") or "") != response:
                    continue
                kind = str(option.get("kind") or "").lower()
                if kind == "allow_once":
                    return {
                        "type": "permission_granted",
                        "tool_id": tool_id,
                        "scope": option.get("scope") or "once",
                        "option_id": response,
                    }
                if kind == "reject_once":
                    return {"type": "permission_denied", "tool_id": tool_id}
                if kind in {"allow_always", "reject_always"}:
                    return {
                        "type": "permission_granted"
                        if kind == "allow_always"
                        else "permission_denied",
                        "tool_id": tool_id,
                        "option_id": response,
                        "vendor_saved": True,
                        "warning": (
                            "Saved by the ACP provider; Kollab cannot undo it."
                        ),
                    }
                return {"type": "permission_denied", "tool_id": tool_id}

    if response is ConfirmationResponse.CANCEL:
        return {
            "type": "permission_denied",
            "tool_id": tool_id,
            "outcome": "cancelled",
        }

    response_name = getattr(response, "name", None)
    scope = _GRANTED_SCOPES.get(response_name or str(response))
    if scope:
        return {"type": "permission_granted", "tool_id": tool_id, "scope": scope}
    return {"type": "permission_denied", "tool_id": tool_id}


class AttachPermissionBridge:
    """Routes daemon permission prompts to the visible attach client."""

    def __init__(self) -> None:
        self._pending: Dict[tuple[str, str], asyncio.Future[ConfirmationResponse | str]] = {}
        self._pending_option_ids: Dict[tuple[str, str], set[str]] = {}
        self._pending_details: Dict[tuple[str, str], dict[str, Any]] = {}
        self._pending_request_ids: Dict[tuple[str, str], str | None] = {}
        self._pending_taps: Dict[tuple[str, str], Any] = {}
        self._registered_rpc_servers: set[int] = set()
        # Attach-client side: one prompt on screen at a time, and the prompts
        # (shown or queued) that another window answered first.
        self._prompt_lock = asyncio.Lock()
        self._showing: Optional[tuple[str, str]] = None
        self._showing_task: Optional[asyncio.Task[Any]] = None
        self._queued: set[tuple[str, str]] = set()
        self._answered_elsewhere: set[tuple[str, str]] = set()

    def register_response_handler(self, rpc_server: Any) -> None:
        """Register the daemon-side RPC handler that resolves prompts."""
        server_id = id(rpc_server)
        if server_id in self._registered_rpc_servers:
            return

        async def _respond(params: dict[str, Any]) -> dict[str, Any]:
            tool_id = str(params.get("tool_id") or "")
            permission_id = str(params.get("permission_id") or "")
            key = (tool_id, permission_id)
            option_id = params.get("option_id")
            control_name = params.get("control")
            response_field = params.get("response")
            selector_count = sum(
                value is not None
                for value in (option_id, control_name, response_field)
            )
            if selector_count != 1:
                return {"ok": False, "error": f"mixed permission response for {tool_id}"}
            if not permission_id:
                return {"ok": False, "error": "permission_id is required; refresh the prompt"}
            future = self._pending.get(key)
            offered_ids = self._pending_option_ids.get(key, set())
            details = self._pending_details.get(key, {})
            if details.get("permission_id") != permission_id:
                return {"ok": False, "error": f"stale permission owner for {tool_id}"}
            if option_id is not None:
                response_name = str(option_id)
                if response_name not in offered_ids:
                    return {"ok": False, "error": f"unoffered option for {tool_id}"}
                response: ConfirmationResponse | str = response_name
            else:
                response_name = str(control_name if control_name is not None else response_field or "")
                if not self._is_native_response_name(response_name):
                    return {"ok": False, "error": f"unsupported control for {tool_id}"}
                response = self._parse_response(response_name)
                if not self._native_response_allowed(details, response, response_name):
                    return {"ok": False, "error": f"unoffered control for {tool_id}"}
            if future is None or future.done():
                return {"ok": False, "error": f"no pending prompt for {tool_id}"}
            if not self.try_settle_response(tool_id, permission_id, response):
                return {"ok": False, "error": f"no pending prompt for {tool_id}"}
            return {"ok": True}

        for method in (PERMISSION_RESPONSE_RPC_METHOD, LEGACY_PERMISSION_RESPONSE_RPC_METHOD):
            try:
                rpc_server.register(method, _respond)
            except ValueError:
                # The bridge can be wired by both the foreground app and the
                # permission manager. The first handler owns both names.
                pass
        self._registered_rpc_servers.add(server_id)

    def try_settle_response(self, tool_id: str, permission_id: str, response: Any) -> bool:
        """Atomically settle one response for the exact pending permission."""
        key = (tool_id, permission_id)
        future = self._pending.get(key)
        if future is None or future.done():
            return False
        details = self._pending_details.get(key, {})
        if not permission_id or details.get("permission_id") != permission_id:
            return False
        if isinstance(response, str):
            if response not in self._pending_option_ids.get(key, set()):
                return False
        elif isinstance(response, ConfirmationResponse):
            if not self._native_response_allowed(details, response, response.name):
                return False
        else:
            return False
        future.set_result(response)
        return True

    def cancel_pending(self, request_id: str | None = None) -> None:
        """Cancel only prompts owned by this request; an unknown owner is a no-op."""
        if not isinstance(request_id, str) or not request_id:
            return
        for (tool_id, permission_id), owner in list(self._pending_request_ids.items()):
            if owner == request_id:
                self.try_settle_response(tool_id, permission_id, ConfirmationResponse.CANCEL)

    def cancel_all_pending(self) -> None:
        """Answer every open prompt cancelled during explicit application shutdown."""
        for tool_id, permission_id in list(self._pending):
            self.try_settle_response(tool_id, permission_id, ConfirmationResponse.CANCEL)

    def park(self, tool_id: str, permission_id: str) -> None:
        """Its turn went on unanswered: terminals close the prompt, its card stays open."""
        key = (tool_id, permission_id)
        details = self._pending_details.get(key)
        tap = self._pending_taps.get(key)
        if details is None or tap is None or details.get("parked"):
            return
        details["parked"] = True
        tap.publish({
            "type": "permission_parked",
            "tool_id": tool_id,
            "permission_id": permission_id,
            **({"request_id": details["request_id"]} if details.get("request_id") else {}),
        })

    async def request_confirmation(
        self,
        *,
        display_tap: Any,
        rpc_server: Any,
        details: dict[str, Any],
        timeout: float | None,
        local_layout_manager: Any = None,
    ) -> ConfirmationResponse | str:
        """Share one pending decision between local and attached surfaces.

        ``timeout=None`` waits for an answer: a parked prompt's card stays open.
        """
        self.register_response_handler(rpc_server)
        tool_id = str(details.get("tool_id") or uuid.uuid4().hex)
        details["tool_id"] = tool_id
        permission_id = str(details.get("permission_id") or uuid.uuid4().hex)
        details["permission_id"] = permission_id
        details.setdefault("parked", False)
        request_id = details.get("request_id")
        if not isinstance(request_id, str) or not request_id:
            context_request_id = current_turn.get().get("request_id")
            request_id = context_request_id if isinstance(context_request_id, str) and context_request_id else None
        if request_id:
            details["request_id"] = request_id
        key = (tool_id, permission_id)
        future = asyncio.get_running_loop().create_future()
        self._pending[key] = future
        self._pending_details[key] = details
        self._pending_request_ids[key] = request_id
        self._pending_taps[key] = display_tap
        self._pending_option_ids[key] = {
            str(option.get("optionId"))
            for option in details.get("acp_options", ())
            if isinstance(option, dict) and option.get("optionId")
        }
        local_task = None
        response: ConfirmationResponse | str = ConfirmationResponse.CANCEL
        try:
            if local_layout_manager is not None:
                async def local_answer() -> None:
                    try:
                        candidate = await local_layout_manager.show_permission_prompt(details)
                    except asyncio.CancelledError:
                        raise
                    except Exception:
                        logger.exception("local ACP permission prompt failed for %s", tool_id)
                        self.try_settle_response(tool_id, permission_id, ConfirmationResponse.CANCEL)
                        return
                    if not (details.get("parked") and candidate is ConfirmationResponse.CANCEL):
                        self.try_settle_response(tool_id, permission_id, candidate)
                local_task = asyncio.create_task(local_answer())
            display_tap.publish({"type": "permission_request", "details": details})
            if details.get("parked"):  # asked while its turn stopped
                display_tap.publish({
                    "type": "permission_parked",
                    "tool_id": tool_id,
                    "permission_id": permission_id,
                })
            try:
                response = await asyncio.wait_for(future, timeout=timeout)
            except asyncio.TimeoutError:
                response = ConfirmationResponse.DENY
        finally:
            self._pending.pop(key, None)
            self._pending_option_ids.pop(key, None)
            self._pending_details.pop(key, None)
            self._pending_request_ids.pop(key, None)
            self._pending_taps.pop(key, None)
            if not details.pop("_acp_resolution_published", False):
                display_tap.publish(resolution_event(tool_id, response, details))
            if local_task is not None:
                if not local_task.done():
                    local_task.cancel()
                await asyncio.gather(local_task, return_exceptions=True)
        return response

    async def handle_client_event(
        self,
        *,
        rpc_client: Any,
        layout_manager: Any,
        event: dict[str, Any],
        wait_for_rpc_reply: bool = True,
        on_response_failure: Callable[[str], None] | None = None,
    ) -> None:
        """Show a permission_request event locally and send the answer back.

        Another window can answer first (handle_client_resolution): then the
        prompt closes here and no answer is sent.
        """
        details = event.get("details") or {}
        if not isinstance(details, dict):
            details = {}
        tool_id = str(details.get("tool_id") or "")
        permission_id = str(details.get("permission_id") or event.get("permission_id") or "")
        if not tool_id or not permission_id:
            message = (
                "Cannot safely answer this permission prompt because its owner identity is missing. "
                "Update and reload Kollab."
            )
            logger.error("refusing permission prompt without owner identity: %s", tool_id or "<missing tool id>")
            if on_response_failure is not None:
                on_response_failure(message)
            return
        key = (tool_id, permission_id)
        if details.get("parked"):
            return  # asked while its turn stopped: only its card shows

        self._queued.add(key)
        try:
            async with self._prompt_lock:
                self._queued.discard(key)
                if key in self._answered_elsewhere:
                    self._answered_elsewhere.discard(key)
                    return
                self._showing = key
                try:
                    self._showing_task = asyncio.current_task()
                    try:
                        response = await layout_manager.show_permission_prompt(details)
                    except asyncio.CancelledError:
                        task = asyncio.current_task()
                        if key not in self._answered_elsewhere or task.cancelling() != 1:
                            raise
                        task.uncancel()
                        self._answered_elsewhere.discard(key)
                        return
                finally:
                    self._showing_task = None
                    self._showing = None
                if key in self._answered_elsewhere:
                    self._answered_elsewhere.discard(key)
                    return
        finally:
            self._queued.discard(key)
            self._answered_elsewhere.discard(key)
        response_name = getattr(response, "name", None)
        response_params = {"tool_id": tool_id, "permission_id": permission_id}
        if response_name is not None:
            response_params["control"] = response_name
        else:
            response_params["option_id"] = str(response)

        response_call = rpc_client.call(
            PERMISSION_RESPONSE_RPC_METHOD,
            response_params,
            timeout=10,
        )
        if wait_for_rpc_reply:
            reply = await response_call
            if not isinstance(reply, dict) or reply.get("ok") is not True:
                message = "Permission response was rejected as stale; reload this chat before answering again."
                logger.error("permission response rejected for %s: %s", tool_id, reply)
                if on_response_failure is not None:
                    on_response_failure(message)
            return

        task = asyncio.create_task(response_call)

        def _log_response_error(done_task: asyncio.Task[Any]) -> None:
            # Cancellation is expected during attach shutdown; do not surface it
            # as an unhandled callback exception (CancelledError is BaseException).
            if done_task.cancelled():
                return
            try:
                reply = done_task.result()
            except Exception as exc:
                logger.warning(
                    "attach permission response rpc failed: %s",
                    exc,
                    exc_info=True,
                )
                if on_response_failure is not None:
                    on_response_failure(
                        "Permission response could not reach the daemon. "
                        "Update or restart Kollab, then reload this chat."
                    )
                return
            if not isinstance(reply, dict) or reply.get("ok") is not True:
                message = "Permission response was rejected as stale; reload this chat before answering again."
                logger.error("permission response rejected for %s: %s", tool_id, reply)
                if on_response_failure is not None:
                    on_response_failure(message)

        task.add_done_callback(_log_response_error)

    def handle_client_resolution(self, *, layout_manager: Any, event: dict[str, Any]) -> None:
        """A prompt closed on the daemon (any window answered it): close it here.

        Only a prompt this window is showing or has queued; the echo of this
        window's own answer finds neither and does nothing.
        """
        tool_id = str(event.get("tool_id") or "")
        permission_id = str(event.get("permission_id") or "")
        if not tool_id or not permission_id:
            return
        key = (tool_id, permission_id)
        if key == self._showing:
            self._answered_elsewhere.add(key)
            if self._showing_task is not None:
                self._showing_task.cancel()
        elif key in self._queued:
            self._answered_elsewhere.add(key)

    def has_visible_attach_client(self, display_tap: Any) -> bool:
        """Return true when at least one attach client can answer prompts."""
        return bool(getattr(display_tap, "subscriber_count", 0))

    async def wait_for_visible_attach_client(
        self,
        display_tap: Any,
        *,
        timeout: float = DEFAULT_VISIBLE_CLIENT_GRACE_SECONDS,
    ) -> bool:
        """Wait briefly for an attach client subscription to become visible.

        Attach sends its ack before the streaming subscription is registered.
        A fast first tool call can otherwise fall back to the hidden daemon TUI
        and leave the visible client stuck at "executing tools".
        """
        if self.has_visible_attach_client(display_tap):
            return True

        deadline = asyncio.get_running_loop().time() + max(timeout, 0)
        while asyncio.get_running_loop().time() < deadline:
            await asyncio.sleep(0.05)
            if self.has_visible_attach_client(display_tap):
                return True

        return self.has_visible_attach_client(display_tap)

    @staticmethod
    def _is_native_response_name(value: str) -> bool:
        return value.strip().upper() in ConfirmationResponse.__members__

    @staticmethod
    def _native_response_allowed(
        details: dict[str, Any],
        response: ConfirmationResponse,
        response_name: str,
    ) -> bool:
        """Allow only explicitly eligible native controls for this prompt."""
        if str(details.get("source") or "").lower() == "acp":
            if response is ConfirmationResponse.CANCEL:
                return True
            options = details.get("acp_options") or []
            once = [
                item for item in options
                if isinstance(item, dict) and item.get("kind") == "allow_once"
            ]
            operation = details.get("operation")
            if response is ConfirmationResponse.APPROVE_ONCE:
                return len(once) == 1
            if response in (
                ConfirmationResponse.APPROVE_SESSION,
                ConfirmationResponse.APPROVE_PROJECT,
            ):
                return len(once) == 1 and bool(operation)
            if response is ConfirmationResponse.APPROVE_ALWAYS:
                return (
                    len(once) == 1
                    and bool(operation)
                    and (
                        (isinstance(operation, dict) and operation.get("kind") == "edit")
                        or (isinstance(operation, str) and operation.split(":", 1)[0] == "edit")
                    )
                )
            return response is ConfirmationResponse.DENY
        if not details.get("acp_options"):
            return True
        return response in {
            ConfirmationResponse.APPROVE_ONCE,
            ConfirmationResponse.DENY,
            ConfirmationResponse.CANCEL,
        }


    def _parse_response(self, response_name: str) -> ConfirmationResponse:
        """Parse wire response names from the attach client."""
        value = response_name.strip()
        if not value:
            return ConfirmationResponse.DENY
        if value in ConfirmationResponse.__members__:
            return ConfirmationResponse[value]
        upper = value.upper()
        if upper in ConfirmationResponse.__members__:
            return ConfirmationResponse[upper]
        return ConfirmationResponse.DENY
