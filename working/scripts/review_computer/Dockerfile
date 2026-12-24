ARG RELEASE_TAG
FROM python:3.14-slim-bookworm

ARG RELEASE_TAG
ENV HOME=/var/lib/kollab/home \
    KOLLAB_NO_KEYRING=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates git libsodium23 \
    && rm -rf /var/lib/apt/lists/* \
    && test -n "$RELEASE_TAG" \
    && git clone --depth 1 --branch "$RELEASE_TAG" https://github.com/kollaborai/kollab.git /opt/kollab \
    && test "$(git -C /opt/kollab describe --exact-match --tags HEAD)" = "$RELEASE_TAG"
WORKDIR /opt/kollab
RUN python -m pip install --no-cache-dir .
COPY scripts/review_computer/run.sh /usr/local/bin/kollab-review-run
RUN chmod 0755 /usr/local/bin/kollab-review-run \
    && mkdir -p /var/lib/kollab/home /var/lib/kollab/project
HEALTHCHECK --interval=1m --timeout=5s --retries=2 CMD ["/usr/local/bin/kollab-review-run", "healthcheck"]
ENTRYPOINT ["/usr/local/bin/kollab-review-run"]
