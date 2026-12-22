# Kollab review computer image

Build from an exact Kollab release tag:

```sh
scripts/review_computer/build.sh 0.32.0
```

Run the container with a fresh deployment secret. Do not pass host paths or
mounts; the image keeps HOME and the demo project in its disposable filesystem.
The deployment must connect the computer to the Kollab relay and route the
reviewer's phone to it, as for any PhoneLink computer.

```sh
docker run -d --restart unless-stopped --name kollab-review \
  -e KOLLAB_REVIEW_PAIRING_TOKEN="$REVIEW_TOKEN" \
  kollab-review:0.32.0
docker exec kollab-review /usr/local/bin/kollab-review-run invite
```

The invite command prints the QR/link response for the operator to transfer to
App Store Connect. The token is submitted only to the local PhoneLink route and
is not part of that response. Rotate it for every submission.

The review image sets `KOLLAB_DEMO_REVIEW_WORKSPACE=1` for its local scripted
model, which enables a short canned response to unscripted reviewer messages.
Without that flag, the README screenshot model stays silent outside its scripted
turns.

The Dockerfile installs this healthcheck so the container runtime marks the
review computer unhealthy and the configured deployment monitor can alert.

## Hourly reset

Use a host cron job to wipe only the container's HOME and project data. The
image has no host mounts, so reset remains inside its disposable container:

```cron
0 * * * * docker exec kollab-review /usr/local/bin/kollab-review-run reset && docker restart kollab-review
```

The restart reseeds an empty project and clears in-memory pairings. The operator
can request a fresh invite with the `invite` command. No timer is installed by
the build or run scripts.
