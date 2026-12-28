---
title: Multimodal Image Input and Generated-Image Output
created: 2026-08-24
modified: 2026-09-17
status: draft
author: maintainers
---

# Multimodal Image Input and Generated-Image Output

provider-neutral image attachments for conversational input, followed by a
separately capability-gated path for generated-image outputs. The first phase
makes it possible to ask a capable chat model about a local image or a trusted
HTTPS image URL. It does not promise that every provider, model, or OAuth
transport supports vision. Image generation is a distinct feature with distinct
wire contracts, artifact handling, and availability risks.


## problem

The legacy `ConversationManager` remains text-oriented, but the CLI/TUI and
browser composer now carry text-and-image turns through the structured message
path described below. The CLI reads the OS clipboard only on an explicit
`Ctrl+V` input, displays opaque `[imageN]` tokens, and submits the corresponding
structured parts. The OpenAI Responses request builder and the other provider
adapters translate that structured content at the wire boundary; durable media
lifecycle and generated-image output still need separate design work.

The `openai_responses` provider can call the public `/responses` endpoint and
is also used for the ChatGPT OAuth profile (`openai-oauth`) against the Codex
backend. These are not interchangeable contracts. The current provider already
omits fields such as `store`, output-token controls, server continuation IDs,
and public cache controls for OAuth/Codex because that transport rejects them.
No evidence currently establishes whether it accepts public Responses
`input_image` content, image-generation tools, image bytes, image URLs, or
streamed generated-image blocks.

There is also no normalized output type for an image. The Responses transformer
keeps text, function calls, and reasoning; it drops unrecognized output items
and non-text message blocks. Therefore even a backend that emitted an image
would lose it before the terminal or Web UI could render it.

## implemented browser input slice

The browser composer now accepts pasted image files through the existing
assistant-ui attachment adapter. Each image is represented in the composer by
an editable `[imageN]` token and a removable attachment tile; removing an
attachment removes its token and renumbers the remaining images. When a draft
is restored, the composer rebuilds these tokens from the current attachments;
orphaned tokens are removed, while escaped `[[imageN]]` text remains literal.
The transport submits text and image parts together, the daemon normalizes
pasted data URLs into bounded process-local media IDs, and provider adapters
resolve those IDs only while building the provider-native request.

The model catalog exposes an explicit `supports_vision` boolean per model.
Explicit `false` entries reject image turns before provider I/O. Missing or
stale capability metadata is treated as unknown, so Kollab attempts the
selected model's native image request and lets the provider confirm support.
If that request is rejected specifically because images are unsupported,
Kollab preserves managed uploads as private, session-scoped media artifacts,
then reports that the model rejected the attachment and tells the user to
choose a model with image support and resend it. If no compatible
image-reading connector is available, Kollab does not claim the image was
analyzed. Unrelated provider errors retain their original classification.
The API-key OpenAI default is
`gpt-5.6-luna`; the separate ChatGPT OAuth/Codex Responses profile remains on
its existing transport-specific model path. The durable media upload/read
authorization and generated-image output remain outside this slice.

OpenAI's [API model catalog](https://developers.openai.com/api/docs/models)
lists the model IDs `gpt-6-luna` and `gpt-6.1-terra` and states that its latest
models support image input. Both IDs already have explicit vision-enabled
entries in `bundles/data/models.json`.


## implemented CLI input slice

In the interactive CLI/TUI, copy an image into the operating-system clipboard
and press `Ctrl+V`. Kollab inserts `[image1]` at the current cursor position;
additional images receive the next token. `Backspace`/`Delete` remove a token as
one unit and renumber the remaining tokens. `Enter` emits ordered text and image
parts through the same event path used by the browser composer. If the clipboard
does not contain a supported image, `Ctrl+V` retains the existing text-clipboard
fallback. Raw image data is held only in the process-local input state until the
turn is submitted, then the normal bounded media/capability path applies.

The exact key sent by a terminal emulator varies. `Ctrl+V` is the portable CLI
trigger; terminals configured to reserve `Ctrl+V` or use `Cmd+V` must bind that
key to transmit control character `0x16` for this flow.


## goals

1. Define one provider-neutral, JSON-safe representation for text plus image
   input and for generated-image artifacts.
2. Preserve existing text-only messages, session history, tools, and provider
   behavior without migration or wire-format regression.
3. Ship local-image and HTTPS-URL input through an explicit terminal command,
   with clear validation, consent, size limits, and display feedback.
4. Translate normalized image input at providers/models that explicitly allow
   it, and make a best-effort native request when catalog metadata is absent.
5. Treat image generation separately from image understanding. It must remain
   unavailable unless its provider/model/transport contract is verified.
6. Preserve generated images as managed artifacts with textual fallbacks rather
   than inserting raw binary into history, logs, prompts, or terminal streams.
7. Make failures actionable: say whether a source is invalid, the selected
   model lacks vision, the transport is unverified, or a backend rejected a
   feature.
8. Keep a future Web UI attachment composer possible without making it a phase
   1 prerequisite.


## non-goals

- universal vision support across providers or models;
- silently converting arbitrary pasted bytes or local paths in normal prose into
  uploads; clipboard image reads happen only after the explicit `Ctrl+V` action;
- OCR, image editing, image annotation, albums, camera capture, or drag/drop
  in the first release;
- a new generic blob store or a permanent remote image host;
- storing image bytes/base64 values in conversation history, JSONL logs,
  hub messages, rendered prompts, terminal output, SSE/history payloads, or browser
  local storage;
- treating a server filesystem path as a browser URL or otherwise exposing a
  filesystem path to a browser client;
- allowing a browser to retrieve media by guessed identifier, direct storage path, or
  static-file route without explicit session authorization;
- assuming ChatGPT OAuth/Codex matches the public OpenAI Responses API;
- exposing a public Images API call through OAuth without an explicitly
  verified, permitted OAuth contract;
- durable Web UI media upload/read authorization in this slice; the browser
  composer currently uses bounded in-memory session media.


## terminology

- **image input**: an image supplied with a user message so a model can inspect
  it. This is also called vision or multimodal input.
- **source descriptor**: the persisted JSON-safe reference to an image. It is
  metadata, not the image bytes.
- **local source**: a regular image file selected under the allowed workspace
  policy and encoded only at the request boundary.
- **URL source**: a normalized `https://` URL sent as a remote reference when a
  provider supports URLs and policy permits the hostname.
- **provider file ID**: an opaque file/image identifier previously uploaded by
  a provider-specific implementation. It is deferred for phase 1.
- **generated-image artifact**: a managed local file containing a successful
  generated image, represented outside storage by an opaque `media_id`, with durable
  metadata and a human-readable textual representation.
- **media ID**: a high-entropy opaque identifier. It is the only media locator that
  may cross API/UI boundaries; it is not a filename, absolute/relative path, URL, or
  provider credential.
- **media authorization boundary**: the server-side resolver that maps a `media_id`
  to bytes only after authenticating the requesting Web UI client and authorizing the
  requested action against the active session. This is required separately for upload
  (create/write) and retrieval (read/download).
- **vision capability**: provider/model/transport declares it can accept a
  particular normalized image source type.
- **generation capability**: provider/model/transport declares both a supported
  request mechanism and a supported output retrieval mechanism. This is not
  implied by vision capability.
- **transport**: a concrete HTTP contract, not merely a provider label. For
  OpenAI Responses, public API and ChatGPT OAuth/Codex are separate transports.


## current implementation and exact gaps

### input and persistence

- `kollabor/llm/message_handler.py`,
  `MessageHandler.handle_user_input()`, reads `data["message"]` as text or
  structured content and passes it to `process_user_input()`.
- `packages/kollabor-tui/src/kollabor_tui/input/paste_processor.py` handles
  pasted text plus process-local CLI image tokens and attachment data.
- `packages/kollabor-tui/src/kollabor_tui/clipboard.py` reads supported image
  representations from the OS clipboard on explicit `Ctrl+V`, with fixed
  commands, timeout, signature checks, and byte limits.
- `packages/kollabor-tui/src/kollabor_tui/widgets/file_browser.py` is a
  reusable browser widget, but it is not connected to composition or message
  submission.
- `ConversationManager.add_message()` remains the legacy text-search/reporting
  store; the primary `conversation_history` retains structured image
  descriptors while those helpers receive `[imageN]` text projections.
- `packages/kollabor-ai/src/kollabor_ai/system_prompt_builder.py` supports
  configured `attachment_files`, but reads them as UTF-8 text and injects their
  contents into the system prompt. It is not a binary attachment mechanism.

### OpenAI Responses translation

- `OpenAIResponsesProvider._prepare_request()` now translates canonical image
  descriptors into documented `input_image` parts. Capability validation and
  media resolution happen before and during request construction.
- Its existing OAuth guard uses `_requires_streaming` to omit public API fields
  rejected by Codex. This is the required pattern for any image capability:
  serialize only after the selected transport has an affirmative capability.
- `packages/kollabor-ai/src/kollabor_ai/oauth/openai_oauth.py` authenticates the
  ChatGPT device flow; it does not establish media upload, generation, or
  artifact-download support.

### output and rendering

- `packages/kollabor-ai/src/kollabor_ai/providers/models.py` has text, tool,
  tool-result, and thinking content blocks only; no image input/output block or
  image streaming delta exists.
- `packages/kollabor-ai/src/kollabor_ai/providers/openai_responses_transformer.py`,
  `_transform_message_item()`, concatenates only `text`/`output_text` blocks.
  `transform_response()` logs unknown top-level output types and drops them.
  `transform_streaming_chunk()` is text/function/reasoning-centric.
- `OpenAIResponsesProvider._call_via_stream()` accumulates `TextDelta` values;
  a non-text final artifact would not survive its current aggregation.
- No terminal or Web UI renderer accepts a generated-image artifact today.

### tests and docs

`tests/unit/test_message_content.py`,
`tests/unit/test_paste_processor.py`,
`tests/unit/test_clipboard.py`,
`tests/unit/test_openai_responses_provider.py`,
`tests/unit/providers/test_local_message_metadata.py`, and
`packages/kollabor-engine/tests/test_assistant_route.py` cover canonical image
normalization, provider wire serialization, and assistant-transport submission.
Generated-image output, provider file uploads, durable media authorization, and
legacy standalone attach-client clipboard handling remain open work.


## product UX

### terminal phase 1: clipboard image input

Use an explicit key action so ordinary text remains ordinary text:

```
copy image to OS clipboard
press Ctrl+V
inspect [image1]
```

Multiple images remain editable in the same turn:

```
compare [image1] with [image2]
Backspace/Delete on a token removes it and renumbers the rest
```

The CLI reads an image only after `Ctrl+V`; it does not poll or monitor the
clipboard in the background. Supported image bytes pass signature checks before
entering the structured message path. If no image is present, the same key
falls back to ordinary text clipboard paste.

The future explicit file/URL command remains a separate source contract:

```
/image <path> [prompt]
/image https://example.com/diagram.png [prompt]
```

Examples:

```
/image screenshots/error.png explain the exception and likely fix
/image https://example.com/chart.png summarize the trend
```

When implemented, `/image` will resolve the argument as follows:

1. `https://` is a URL source. HTTP, `file:`, `data:`, localhost/private
   network URLs, credentials in URLs, and unsupported URL forms are rejected.
2. Any other value is a local path. Expand `~` only when the permission policy
   allows it; resolve symlinks before scope checking. It must resolve to a
   readable regular file inside an allowed scope.
3. The optional prompt becomes a text part in the same user turn. When absent,
   use a stable, non-deceptive default such as `Please analyze this image.`
4. The terminal echoes a compact user-turn summary, for example
   `[image: error.png, 1280x720, 284 KiB] explain the exception...`; it never
   renders base64 or binary.
5. The input is accepted only if the active loadout reports vision capability
   for the selected source type. An unsupported provider fails before network
   I/O and suggests a vision-capable profile/model.

The command remains intentionally separate from clipboard composition. Multiple
clipboard images are supported by the CLI slice above; file-browser composition
and durable upload/read authorization remain future work.

### URL handling

URLs are references, not local downloads, when the selected provider explicitly
supports `image_url`. Kollab must not fetch a user-provided URL merely to
validate it; this avoids SSRF and avoids altering the remote resource privacy
model. Basic syntactic parsing, HTTPS-only enforcement, credential rejection,
and an optional host allow/deny policy happen locally.

If a provider supports only encoded image bytes, the initial URL feature is
unavailable for that provider rather than fetching the URL server-side. A later
explicitly designed fetch/proxy feature requires separate SSRF, redirect,
DNS-rebinding, content-type, content-size, and provenance controls.

### Web UI

The browser composer is enabled for pasted image files and uses the existing
assistant-ui attachment lifecycle. The media boundary is still mandatory: raw
data URLs exist only in the transient browser request/state and are converted
to bounded process-local media IDs before daemon history and provider calls.
The durable server media endpoint is not part of this implementation.

The durable upload/read contract below remains the design required for a future
cross-reload media store; the current in-memory path does not claim to satisfy
that contract.

A later Web UI composer must reuse the normalized descriptor and validation service;
it must not invent a browser-only request shape. It requires two distinct, explicitly
authorized daemon operations:

1. `upload/create`: authenticate the caller, authorize attachment creation for the
   active session, enforce origin/CSRF policy plus byte/MIME/quota limits, ingest the
   stream into managed storage, and return only an opaque `media_id` and safe metadata.
2. `read/download`: authenticate the caller, authorize the requested media action
   against the active session, resolve `media_id` server-side, and stream bytes with
   exact content type, `X-Content-Type-Options: nosniff`, restrictive cache headers,
   and safe content disposition.

There is no static media directory or path-derived browser URL. The browser must never
receive a server filesystem path, and the backend must not accept a client-provided
path as a retrieval target. `media_id` guesses, cross-session reads, expired media,
symlink targets, traversal forms, and unauthorized upload/retrieval requests must all
fail without disclosing whether a file exists. Browser upload needs this authorization
review in addition to size/type limits, temporary-storage lifecycle, and an explicit
transmission-consent affordance.

### generated-image UX (future, gated)

Generation must be invoked through an explicit command or an explicitly exposed
provider tool, never inferred from conversational wording. The exact surface is
deferred until a supported provider contract exists. A successful result should
show a compact message such as:

```
Generated image: sunset.png (1024x1024, PNG)
Media: generated image available in this session
```

The terminal may offer an explicit safe open/save action, but it must not reveal a
managed filesystem path. A UI capable of image preview resolves an opaque `media_id`
through the authorized media-read endpoint; it never interpolates a local path into a
browser URL. If preview is unavailable, the textual artifact summary remains usable.
Failure must state that generation is unavailable, rejected by the provider, or failed
while safely persisting the returned artifact.


## architecture and contracts

### canonical message shape

Do not replace legacy text messages. Introduce a discriminated content value
that can be either a legacy string or a structured list of content parts:

```python
MessageContent = str | list[MessagePart]

TextPart = {
    "type": "text",
    "text": str,
}
ImagePart = {
    "type": "image",
    "source": ImageSourceDescriptor,
    "detail": "auto" | "low" | "high" | None,
}

ImageSourceDescriptor = {
    "kind": "managed_upload" | "url" | "provider_file",
    # managed_upload: opaque media_id plus safe display metadata; storage locator stays server-side
    # url: normalized HTTPS URL (when direct provider URL input is explicitly allowed)
    # provider_file: provider name + opaque file id
}
```

The exact Python implementation may use dataclasses/Pydantic/TypedDicts, but
must preserve these invariants:

- every persisted message is JSON serializable;
- legacy `str` content stays byte-for-byte compatible with existing histories;
- an image part never contains base64, raw bytes, access tokens, a data URI, or
  an absolute/relative filesystem path;
- local image bytes are first ingested into managed media storage and represented by
  `media_id`; only a server-side request-boundary adapter, after provider capability
  and explicit send consent, may authorize a read and encode/upload those bytes;
- a provider-specific file ID is scoped to its named provider/transport and may
  never be replayed through another provider;
- display text and source metadata are distinct so logs/history can safely show
  a filename/URL redacted as needed without exposing bytes or a storage locator.

For phase 1, generated assistant output uses an explicit content block and
metadata rather than making assistant `content` a raw image:

```python
GeneratedImageContent = {
    "type": "generated_image",
    "media_id": str,             # opaque managed-media handle, never a path or secret URL
    "media_type": "image/png" | "image/jpeg" | "image/webp",
    "width": int | None,
    "height": int | None,
    "revised_prompt": str | None,
    "provider_reference": str | None,
}
```

`UnifiedResponse.content` and streaming unions must gain a matching final image
content/event representation. An image is an atomic final artifact: streaming
may report progress, but never emit base64 or partial binary tokens through
`TextDelta`.

### attachment preparation boundary

Create one reusable attachment service at the application/agent boundary, not
inside terminal widgets and not inside every provider. Its responsibilities:

1. parse `/image` arguments, resolve and permission-check the selected local path,
   then ingest it into managed session media storage under a new opaque `media_id`;
2. identify media type from trusted file signature plus a conservative extension
   allowlist; do not rely only on client-declared MIME;
3. enforce configurable byte, pixel, frame-count/animation, and image-count
   limits before a provider request;
4. produce safe display/history metadata (basename, media type, bytes,
   dimensions where safely obtainable, source kind, optional digest) and construct
   normalized text/image parts containing the `media_id`, not a filesystem path;
5. make storage resolution private: request preparation reads only through a
   server-side `media_id` resolver that reauthorizes the session and source state;
6. defer provider-directed local-byte reads/base64 encoding until the selected provider
   adapter has approved the source and the user has confirmed external transmission;
7. return typed, actionable errors rather than silently converting an image to
   prompt text.

The service is also the intended seam for a future Web UI upload flow. It must
not depend on a terminal-specific event type.

### conversation and context handling

`ConversationManager` must accept `MessageContent` while maintaining old
sessions. Context windows, compaction, logging, session save/restore, and
history endpoints must understand structured content. Token budgeting must use
an image-aware estimate/capability signal; it must not stringify an image source
into an accidental prompt or silently drop the part during trimming.

A context reducer that cannot retain an image part must make the loss visible:
replace it with a bounded explanatory text/reference, preserve descriptor
metadata where privacy policy permits, and never claim the model still sees the
image. Initial phase behavior may conservatively retain the complete turn or
reject submissions that cannot fit the selected model's input budget.

### provider capability registry

Capability is evaluated at `provider + transport + model`, not only provider.
Use a typed capability record owned by the provider/model registry, for example:

```python
MultimodalCapabilities(
    image_input_url: bool,
    image_input_data: bool,
    image_input_file_id: bool,
    image_input_max_bytes: int | None,
    image_generation: bool,
    image_generation_transport: Literal[
        "none", "responses_tool", "images_api", "provider_native"
    ],
    generated_image_delivery: Literal[
        "none", "url", "base64_final", "file_id", "artifact_download"
    ],
    generated_image_streaming: bool,
)
```

Unknown is represented as false/`none`, never as optimistic support. Registry
entries should be static, versioned configuration until a provider offers a
safe discovery API; dynamic capability probing must not run on normal message
submission.

The active profile/loadout surface should expose a concise read-only capability
summary so `/image` can explain why it is unavailable. Capability data is
configuration/metadata, not an OAuth credential.

### OpenAI public Responses mapping

Only when a public OpenAI Responses model has a verified capability:

- translate a `TextPart` to the standard text input part;
- translate a local image at request time into the documented image data form;
- translate a URL source to the documented remote image form;
- translate a provider file ID only when its provider/transport scope matches;
- retain the existing legacy string request serialization unchanged when no
  structured parts are present.

The mapper belongs in `OpenAIResponsesProvider._prepare_request()` or a small
provider-local serializer it calls. The canonical models and attachment service
must not embed OpenAI wire names such as `input_image`.

### OpenAI OAuth/Codex safety boundary

For `openai-oauth`, the capability baseline is:

```text
image_input_url: false (unverified)
image_input_data: false (unverified)
image_input_file_id: false (unverified)
image_generation: false (unverified)
generated_image_delivery: none (unverified)
generated_image_streaming: false (unverified)
```

This is deliberately conservative. The use of the `openai_responses` provider
does not prove that the ChatGPT/Codex backend implements the public Responses
multimodal contract. Existing code proves the opposite principle: it requires a
special OAuth wire path and has observed rejection of public fields.

Before enabling any OAuth image capability, a maintainer must run a credentialed,
non-production contract probe against the exact active backend/model, capture
redacted request/response evidence, and add a regression fixture. The probe
must separately test:

1. text + HTTPS image URL;
2. text + supported encoded/local image form, if documented;
3. accepted/declined `image_generation` tool/request form;
4. final generated-image delivery shape (URL, file ID, base64, etc.);
5. SSE sequence for generation, including any output-item/delta/done events;
6. error responses for unsupported models and oversized sources.

An OAuth enablement must be narrowly scoped to verified model family and
transport version. A 4xx response disables the capability for the request and
produces an explicit error; no fallback to an undocumented Images API or a
public API endpoint is permitted.

### generated-image artifact boundary

Generation has two independently verified stages: request acceptance and output
retrieval. Once a provider transformer receives a complete generated-image
reference/value, a shared artifact service must:

1. validate the delivery form against the capability record;
2. retrieve/decode exactly once, with strict response-size, MIME/signature,
   pixel, redirect, and timeout limits where network retrieval is necessary;
3. write a managed session-scoped artifact with private directory/file modes,
   collision-resistant names, atomic temp-file replacement, and a new opaque `media_id`;
4. record digest, byte count, media type, dimensions, provider/model, creation
   time, source delivery kind, and safe provider reference in metadata; storage paths
   remain internal and are never serialized into content/history/UI payloads;
5. expose `GeneratedImageContent` containing only `media_id` and safe metadata to
   renderers after artifact persistence succeeds;
6. preserve a bounded textual failure/result record if persistence fails.

Base64 delivery belongs only inside this artifact boundary. It is decoded and
written as a file; it must not become conversation text, a stream delta, or a
logger payload. A remote generated URL is treated as a short-lived provider
reference and fetched under the same controlled boundary; it is not exposed as
a durable public artifact URL unless policy explicitly allows it.


## validation, privacy, and persistence

### input validation

Initial defaults should be conservative and configurable, for example:

- formats: PNG, JPEG, WEBP; GIF/animated formats disabled unless frame policy is
  deliberately implemented;
- one image per `/image` turn;
- byte limit and decoded-pixel limit set below all enabled provider limits;
- reject zero-byte, malformed, non-regular, inaccessible, or unsupported files;
- image metadata parsing must be bounded and protected against decompression
  bombs; avoid decoding full pixel data before the size/pixel guard;
- resolve symlinks before workspace/scope checks and re-check at read time to
  reduce time-of-check/time-of-use exposure;
- reject remote URLs with userinfo, non-HTTPS scheme, oversized textual form,
  or policy-denied hosts.

Provider limits may be lower than global limits. The effective allowed size is
the minimum of policy, attachment-service, and selected-capability limits.

### privacy and consent

An image may contain credentials, source code, faces, location data, or other
sensitive data. Before its first external transmission in a session, show a
clear terminal confirmation unless the user has configured an explicit trusted
policy. The confirmation identifies the selected provider/profile and whether
the source is local or remote. It does not print the entire path when that path
may be sensitive; basename is enough by default.

Local images are read only when the user invokes `/image`; no background folder
scan, thumbnail generation, or clipboard surveillance is allowed. For URLs,
Kollab should tell the user that the provider may fetch the remote URL directly.

EXIF and other metadata should not be sent unless the provider requires original
bytes and the user chose that behavior. The default local preparation should
strip metadata by re-encoding only if doing so remains within acceptable image
fidelity/cost boundaries; otherwise, prominently disclose that original metadata
may be transmitted and require an opt-in. This tradeoff requires an explicit
implementation decision, not an accidental library default.

### persistence and retention

Conversation history stores structured descriptors with `media_id` and safe metadata,
not image bytes/data URIs or storage paths. Exports must support redaction of source
names and URLs; `media_id` is meaningful only to the original authorized session and
must not become a portable read credential.

A restored conversation may display that an image was previously attached but must not
automatically re-read/re-send the original local file. On resend/retry, it must resolve
the managed media record, verify it is retained and authorized for the active session,
and obtain fresh transmission consent. If it is unavailable, the turn remains readable
but reports that the original image cannot be resent.

Generated image artifacts use a session-scoped managed directory and follow the same
private-permission discipline as tool-output artifacts. Define retention, explicit
user-authorized export, cleanup, and deleted-session behavior before enabling generation.
Conversation logs record artifact metadata and digest, never binary/base64, `media_id`
resolution details, or a storage path.


## errors and user feedback

All errors must include a code suitable for tests/logging and a user action.
Representative messages:

- `image_source_not_found`: `Cannot attach image: file does not exist or is not
  readable. Choose a readable PNG, JPEG, or WEBP inside the allowed scope.`
- `image_source_out_of_scope`: `That image is outside the permitted file scope.
  Move it into the project or grant the required scope.`
- `image_type_unsupported`: `This file is not a supported image format. Use
  PNG, JPEG, or WEBP.`
- `image_too_large`: `Image is 14.2 MiB; the active model allows 8 MiB. Resize
  it or select a different profile.`
- `image_input_unsupported`: `The active profile <name>/<model> does not have
  verified image-input support. Switch to a vision-capable public profile.`
- `image_oauth_unverified`: `Image input is not enabled for openai-oauth because
  the ChatGPT/Codex media contract is unverified. Use a verified profile.`
- `image_generation_unsupported`: `The active profile does not have verified
  image-generation support.`
- `image_generation_transport_rejected`: `The provider rejected image
  generation for this transport/model. No image was generated; capability has
  not been assumed.`
- `generated_image_artifact_failed`: `The provider returned an image but Kollab
  could not persist it safely. The image data was not added to history.`

Provider raw errors may be retained in debug logs with standard secret/redaction
rules; user-facing strings must not expose OAuth tokens, signed URLs, base64, or
private local paths unnecessarily.


## phased implementation plan

### phase 0: contracts and capability plumbing

1. Define the normalized part/source/generated-artifact types in
   `packages/kollabor-ai/src/kollabor_ai/providers/models.py` or its canonical
   message-model layer.
2. Add typed capability records to the provider/model/loadout registry.
3. Mark all unknown transports false, including `openai-oauth`; add no optimistic
   fallback.
4. Widen conversation/history serialization to preserve legacy string content
   and structured content safely.
5. Add tests proving old saved sessions and all text-only provider payloads are
   unchanged.

Exit criterion: capability lookup and schema round trips work, but no UI command
sends image input yet.

### phase 1: public provider image input

1. Build the shared attachment validation/preparation service.
2. Add `/image <path-or-https-url> [prompt]` through the existing slash-command
   registry and user-input pipeline.
3. Add an affirmative, model-specific public Responses capability only after
   official wire contract validation.
4. Implement provider-local text/image-part serialization in
   `OpenAIResponsesProvider._prepare_request()` while keeping legacy string
   payloads identical.
5. Add compact terminal attachment echo/display and structured history handling using
   opaque media IDs internally; terminal output never reveals a managed storage path.
6. Implement consent, policy configuration, managed-media lifecycle, size/type/scope
   guards, and clear errors.
7. Document usage, supported models, limits, privacy behavior, and the separate
   Web UI upload/read authorization contract.

Exit criterion: a supported public profile can answer a text-plus-local-image
and text-plus-HTTPS-image turn; unsupported/OAuth profiles reject locally before
media leaves the machine.

### phase 2: output model and artifact rendering foundation

1. Add generated-image content/event types to unified response and streaming
   contracts.
2. Update the Responses transformer to preserve documented image outputs rather
   than dropping them.
3. Add the managed artifact writer/metadata/persistence contract.
4. Teach terminal history/display to render artifact summaries and only explicitly
   user-invoked safe open/save actions, never storage paths.
5. Add artifact lifecycle/retention controls, authorized media resolution, and tests.

Exit criterion: a fixture representing a supported provider result produces a
managed artifact and textual fallback with no base64/binary leakage.

### phase 3: image generation, provider by provider

1. Select one non-OAuth provider/model with a documented generation mechanism.
2. Verify request and output delivery against a real test account without
   credentials in fixtures/logs.
3. Add a narrowly scoped generation capability, explicit invocation UX, request
   serializer, transformer, and artifact path.
4. Add end-to-end tests and a manual smoke test.
5. Keep generation disabled for every other transport, especially OAuth/Codex.

Exit criterion: the selected provider can generate a safe managed artifact and
all unsupported profiles fail explicitly.

### phase 4: OAuth/Codex decision and optional Web UI

OAuth enablement is contingent, not scheduled. Run the contract probe described
above. If any required stage is undocumented/rejected/unstable, retain false
capabilities and document that limitation. If all stages are proven, implement a
separate OAuth serializer/event parser and tests rather than broadening the
public-path code with assumptions.

Web UI attachment composition can be proposed after terminal and canonical contracts
are stable. It must reuse phase 1 services and complete a dedicated browser upload and
media-read authorization review; no static filesystem route or client-supplied path is
allowed.


## test plan

### schema and persistence

- legacy string messages serialize/restore exactly as before;
- text-plus-image descriptors round-trip as JSON without bytes/base64;
- session/history export redaction removes sensitive source-name/URL details when
  configured and never includes a storage path;
- restore never performs a local read or automatic resend;
- context trim either retains a supported multimodal turn or makes its loss
  explicit; it never silently stringifies/drops the image.

### attachment validation and command

- accepted PNG/JPEG/WEBP local files and accepted HTTPS URL;
- absent, directory, FIFO/device, unreadable, symlink-out-of-scope, malformed,
  zero-byte, oversized, excessive-pixel, and unsupported-format inputs;
- path scope checked at selection/managed-media ingestion; subsequent request-time
  reads resolve only the opaque media ID server-side;
- URL rejects HTTP, file/data schemes, userinfo, and policy-denied hosts;
- `/image` produces one user turn with ordered text/image parts;
- confirmation allowed/denied behavior and no provider call on denial;
- ordinary pasted text and normal path-like chat text retain current behavior.

### provider serialization

- public Responses legacy strings generate byte-equivalent existing input items;
- public Responses text plus URL/local image maps to the documented wire shape;
- provider-specific file IDs cannot cross providers/transports;
- source/size/capability validation happens before HTTP request;
- unsupported model/provider rejects locally;
- OAuth/Codex requests contain no image fields while capability is false;
- every known OAuth field restriction remains preserved (`store`, output budget,
  continuations, public cache controls).

### output and artifacts

- text/tool/reasoning transformer regression tests remain green;
- fixture image output produces `GeneratedImageContent`, not an empty text block;
- output-item and SSE variants preserve a final artifact event; progress does
  not leak binary/base64 through text deltas;
- URL/base64/file-id delivery validates type/size/signature and writes private
  session artifact files;
- artifact write/download/decode failures leave a bounded error record and no
  orphan raw data;
- media retrieval authorizes session ownership and requested action; guessed IDs,
  cross-session IDs, expired media, traversal, and symlink targets do not disclose
  file existence or bytes;
- Web UI upload authorizes attachment creation before ingesting bytes, and browser
  history/SSE/local storage never receive base64 or a storage path;
- terminal and history show safe artifact summaries and preserve metadata.

### live probes and regression

- maintain redacted, fixture-based unit tests for every enabled capability;
- before each new OpenAI OAuth capability, run a manual credentialed probe
  against the exact Codex endpoint/model and capture only redacted structural
  evidence;
- run focused provider/transformer/conversation/command tests, then relevant
  TUI/Web UI tests and the broader suite affected by changed message models.


## acceptance criteria

### phase 1 image input

- [ ] `/image <path> [prompt]` accepts one validated local PNG/JPEG/WEBP only
      under the permitted scope and with explicit transmission consent.
- [ ] `/image https://... [prompt]` works only where the active capability
      permits URL input; unsafe URL forms are rejected locally.
- [ ] Text-only input, existing saved conversations, tool calls, and legacy
      provider request payloads remain unchanged.
- [ ] Structured image turns persist opaque `media_id` descriptors/safe metadata without
      bytes/base64 or storage paths and are never automatically re-read on restore.
- [ ] A Web UI media upload requires authenticated, session-authorized create permission;
      a Web UI retrieval requires an independently authenticated, session-authorized read
      permission. Neither operation accepts or returns a filesystem path.
- [ ] Guessed/cross-session/expired media IDs, traversal forms, and symlink targets fail
      without bytes or existence disclosure; authorized reads send precise MIME, nosniff,
      restrictive cache, and safe disposition headers.
- [ ] A public, verified Responses profile serializes documented image parts.
- [ ] `openai-oauth` rejects image input locally as unverified unless a
      model/transport-specific probe and test explicitly enable it.
- [ ] Every validation/capability failure is actionable and makes no network
      request or secret/media leak.

### phase 2/3 generated images

- [ ] Generation is disabled unless an affirmative provider/model/transport
      capability declares both request and delivery support.
- [ ] Transformer and streaming code retain a final generated-image artifact
      without treating binary or base64 as text tokens.
- [ ] A generated image is persisted in private managed storage with digest,
      MIME, dimensions where known, safe provenance metadata, and an opaque `media_id`;
      paths remain server-private.
- [ ] Terminal/UI surfaces render a textual artifact fallback even where image preview
      is unavailable; Web UI previews resolve only the `media_id` through the authorized
      read endpoint and never use a filesystem path as a browser URL.
- [ ] Provider rejection, download/decode failure, and artifact-write failure
      are visible and do not corrupt conversation history.
- [ ] `openai-oauth` generation remains disabled until real contract evidence
      covers tool/request acceptance, binary/final delivery, and SSE behavior.


## rollout, observability, and rollback

### rollout

Ship behind a disabled-by-default multimodal feature setting and capability
registry. Enable phase 1 only for a narrowly selected public model/profile after
unit tests plus a manual smoke test. Do not use an OAuth account as the first
launch target. Enable generation independently after phase 2/3 acceptance.

Use staged rollout flags at the provider/model/transport level, not a global
`images_enabled` boolean. This prevents a verified public API capability from
accidentally enabling the separate OAuth/Codex transport.

### observability

Emit structured, redacted events/counters for:

- image command attempted/accepted/rejected, with source kind and rejection
  reason but no raw path, URL query, bytes, or tokens;
- selected provider/model/transport capability decision;
- validation byte/pixel buckets and request-time encoding duration;
- provider image-input request success/failure status;
- generation request/delivery kind, artifact write success/failure, and artifact
  byte-size bucket;
- unknown image output item/SSE event types, sampled and redacted, to identify
  contract drift without recording image payloads.

Logs must never contain image data, base64, signed generated-image URLs, OAuth
credentials, or unredacted local paths by default. Capability probe records must
be stored outside ordinary session logs and scrubbed before sharing.

### rollback

Disable the relevant capability entry first; `/image` then returns the local
unsupported-capability error and no media request is made. Revert the affected
provider serializer/transformer/artifact feature independently where possible,
while preserving backward-compatible reading of already persisted structured
message descriptors and generated artifact metadata. Do not delete user
artifacts automatically as part of a code rollback.
