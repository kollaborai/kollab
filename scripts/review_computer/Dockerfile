FROM python:3.14-slim-bookworm

ARG RELEASE_TAG
ENV HOME=/var/lib/kollab/home \
    SHELL=/bin/bash \
    KOLLAB_NO_KEYRING=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates git libsodium23 nftables \
    && rm -rf /var/lib/apt/lists/* \
    && test -n "$RELEASE_TAG" \
    && git clone --depth 1 --branch "$RELEASE_TAG" https://github.com/kollaborai/kollab.git /opt/kollab \
    && test "$(git -C /opt/kollab describe --exact-match --tags HEAD)" = "$RELEASE_TAG"
WORKDIR /opt/kollab
RUN python -m pip install --no-cache-dir .
# review.py starts as root to close the network, then becomes this user.
RUN useradd --uid 10001 --home-dir "$HOME" --shell /bin/bash reviewer \
    && install -d -o reviewer -g reviewer /var/lib/kollab /seed \
    && git config --system user.name "App Review" \
    && git config --system user.email "review@example.com" \
    && git config --system core.pager cat
COPY --chmod=0755 review.py /usr/local/bin/review
ENTRYPOINT ["review"]
CMD ["run"]
