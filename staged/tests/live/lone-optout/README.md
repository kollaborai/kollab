# Live proof: the lone counting machine cannot opt out (#2238)

`proof.sh` checks the opt-out rule in `docs/specs/network-sync-and-control.md`
against the real kollabor.ai relay: one member's opt-out cannot take a network
from one counting machine to none, or no machine could add a device.

1. An engine and two folder sessions start in a private namespace (own HOME,
   own /tmp, own PIDs).
2. Folder A starts a throwaway network, so it is the only machine that counts.
3. Do Not Count Here on folder A, sent through the engine's Halt and Resume
   panel as the page sends it, must be refused, and This Machine must still
   read `Counts`.
4. Folder B's Network panel then offers Use This Computer's Network; the driver
   clicks it and expects `Joined <network>.`

Before the fix the opt-out was accepted and step 4 timed out: the network had
no counting machine left, so no device could be added.

Linux only (`unshare`). From the repository root:

    KOLLAB_PYTHON=.venv/bin/python tests/live/lone-optout/proof.sh
