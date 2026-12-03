# Live proof: Use This Computer's Network (#1844)

`proof.sh` checks the one-click folder join from
`docs/specs/computer-network-membership.md` against the real kollabor.ai relay:

1. An engine and two folder sessions start in a private namespace (own HOME,
   own /tmp, own PIDs).
2. Folder A starts a throwaway network.
3. Folder B's Network panel offers Use This Computer's Network; the driver
   clicks it and expects `Joined <network>.`
4. Each folder sees the other's agent, and no log holds a join code.

Linux only (`unshare`). From the repository root:

    KOLLAB_PYTHON=.venv/bin/python tests/live/computer-network/proof.sh
