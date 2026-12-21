# Live proof: Use This Computer's Network and grouping (#1844)

`proof.sh` checks the one-click folder join and grouping under the computer from
`docs/specs/computer-network-membership.md` against the real kollabor.ai relay:

1. An engine and two folder sessions start in a private namespace (own HOME,
   own /tmp, own PIDs).
2. Folder A starts a throwaway network.
3. Folder B's Network panel offers Use This Computer's Network; the driver
   clicks it and expects `Joined <network>.`
4. Each folder sees the other's agent.
5. A second computer (its own HOME, /tmp and engine) joins by a code from
   folder A; its sidebar tree must list folder B's agents under A's computer,
   in folder row `folder-proj`, with no public key in the tree.
6. No log or conversation holds a join code.

Linux only (`unshare`). From the repository root:

    KOLLAB_PYTHON=.venv/bin/python tests/live/computer-network/proof.sh
