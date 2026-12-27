# The App Review computer

A throwaway Kollab computer for App Store and Google Play reviewers. A phone with its link pairs without an approval and gets a chat, a terminal and a small project. Issue #3303, spec `docs/specs/review-computer-2642.md`.

## Set it up

You need a Linux machine with Docker Compose. The computer calls out to the relay, so it needs no open port and no web address.

1. Copy `Dockerfile`, `compose.yml` and `review.py` to a folder there, and add a `.env` that only you can read:

   ```sh
   (umask 077; printf 'KOLLAB_REF=v0.35.0\nKOLLAB_REVIEW_PAIRING_TOKEN=%s\n' "$(openssl rand -hex 32)" > .env)
   ```

   `KOLLAB_REF` is a release tag. Use the full hash of a commit when the review needs a fix that no release has yet.

2. Build it from that version, make its link once, then start it:

   ```sh
   docker compose build computer
   docker compose run --rm seed
   docker compose up -d computer
   ```

3. Get the link and its QR code for the review notes (`docs/store/review-notes.md`):

   ```sh
   docker compose exec -T computer review link
   docker compose exec -T computer review qr > review-qr.png
   ```

The link and the QR code let anyone in. Put them only in the review notes and their attachment, never in a file in this repository.

## While a review is open

- Keep the seed volume. The link stays the same through restarts, reboots and a new `KOLLAB_REF`, and it dies with the volume.
- The link holds one phone at a time. For a tester with two devices, run a second computer with its own link: use `docker compose -p kollab-review-2` in the commands above.
- `docker compose logs computer` says why it last started clean.
- To close the door after a review, remove the containers and their volumes.

## How it stays clean

The home folder and the project live in memory and come from the read-only seed, so every start is the same clean computer. It restarts by itself, in about ten seconds, when:

- the phone is unpaired
- another phone keeps asking to pair and the last one is gone
- it was used, and the phone has been gone for an hour
- it lost the relay for three minutes

It never restarts while a phone is connected.
A phone gets in only when the sample chat is there, so a phone that waits for the restart opens that chat.

## How it is closed off

A reviewer gets a real terminal, so the container is the fence:

- `review.py` starts as root, lets the container reach DNS and the relay and nothing else, then leaves root for good. It refuses to start when that fails.
- No open ports, no host folders, a read-only disk, and limits on memory, processor and processes.
- The agent's answers come from a script in `review.py`. No account, key or model is inside.
