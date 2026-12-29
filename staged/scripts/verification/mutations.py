"""One fault at a time, in an exported HEAD. Compare matched, green test sets."""

from run import NEW, run, snapshot

ENGINE = "packages/kollabor-engine/"
LINK = "tests/unit/test_relay_link_backend.py"
# Each replacement must match exactly once. A moved site requires revalidation.
CASES = {
    "hub": (
        "plugins/hub/delivery.py",
        ["tests/unit/test_hub_delivery_policy.py"],
        [
            ("omit-auto", '{"approved", "auto_approved"}', '{"approved"}'),
            ("omit-wake", '"sender approved", True', '"sender approved", False'),
            ("remote-drop", '"quarantine",\n', '"reject",\n'),
            ("ignore-folder", "context.same_project and not", "not"),
        ],
    ),
    "relay": (
        "plugins/hub/relay_backend.py",
        [
            "tests/unit/test_hub_relay_double_key.py",
            f"{LINK}::test_a_device_is_found_by_key_from_any_room_and_only_while_registered[memory]",
            f"{LINK}::test_a_late_removal_does_not_unlist_a_device_that_moved_rooms[memory]",
        ],
        [
            ("stale-leave", "room.get(member.key) != member", "member.key not in room"),
            ("duplicate", 'return "duplicate_identity", []', 'return "room_capacity", []'),
            ("false-ack", "return False, list(room.values()) if room", "return True, list(room.values()) if room"),
            ("no-locate", "self.presence[member.key] = room_hash", "pass"),
        ],
    ),
    "permissions": (
        "kollabor/llm/permissions/attach_bridge.py",
        ["tests/unit/test_attach_permission_bridge.py"],
        [
            ("zero-generation", "if details.get(key) is not None:", "if details.get(key):"),
            ("lose-thread", '"generation", "thread_id"):', '"generation"):'),
            ("scope", '"scope": "once",', '"scope": "session",'),
            ("unsaved", '"vendor_saved": True,', '"vendor_saved": False,'),
        ],
    ),
    "engine": (
        ENGINE + "src/kollabor_engine/routes/sessions.py",
        [
            ENGINE + "tests/test_issue_2311_malformed_handle.py",
            ENGINE + "tests/test_session_id_reservation.py",
            ENGINE + "tests/test_issue_2572_launch_agent_profile.py",
        ],
        [
            ("drop-id", "_reserve_session_id(registry, body.session_id)", "_reserve_session_id(registry, None)"),
            (
                "partial-handle",
                'requested_id and "@" in requested_id:',
                'requested_id and requested_id.startswith("@"):',
            ),
            ("wrong-status", 'status_code=400, detail=f"{requested_id}', 'status_code=409, detail=f"{requested_id}'),
            ("reject-local", 'requested_id and "@" in requested_id:', "requested_id:"),
        ],
    ),
}


def main() -> None:
    survived = []
    with snapshot("HEAD") as root:
        for area, (path, baseline, faults) in CASES.items():
            target = root / path
            source = target.read_text()
            suites = [baseline, [*baseline, NEW]]
            counts = []
            for suite in suites:
                _, failures, count = run(root, *suite)
                if failures:
                    raise RuntimeError(f"Red control: {failures}")
                counts.append(count)
            print(area, "clean", *counts, flush=True)
            for label, old, new in faults:
                if source.count(old) != 1:
                    raise RuntimeError(f"Recheck {path} {label}")
                target.write_text(source.replace(old, new))
                # Rejecting *all* requested IDs also raises directly in the plain-ID control.
                expected_error = (
                    "fastapi.exceptions.HTTPException: 400: issue-2311-plain is not an agent@computer name"
                    if label == "reject-local"
                    else None
                )
                results = []
                for suite, expected in zip(suites, counts, strict=True):
                    _, failures, count = run(root, *suite, expected_error=expected_error)
                    if count != expected:
                        raise RuntimeError(f"Collection changed for {label}")
                    results.append(",".join(sorted(failures)) or "survived")
                print(area, label, *results, sep="\t", flush=True)
                if results[1] == "survived":
                    survived.append(label)
                target.write_text(source)
    if survived:
        raise SystemExit(f"Survivors: {survived}")


if __name__ == "__main__":
    main()
