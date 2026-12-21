# Coordinator take-over live proof (#2240)

`proof.sh` starts two real detached agents (`lapis`, then `onyx`) in one scratch
folder inside a private Linux user, PID and mount namespace, with their own HOME
and /tmp. `lapis` wins the coordinator election. The script stops `lapis` and
passes when `onyx` holds the role (the hub's `state.json` names it) within 30 s.

```bash
KOLLAB_PYTHON=.venv/bin/python tests/live/coordinator-takeover/proof.sh
```

Linux only (`unshare`). Needs no network. Evidence stays in the printed run folder.
Before #2240 the folder kept naming the exited agent; after it `onyx` took the role
in about 3 s.
