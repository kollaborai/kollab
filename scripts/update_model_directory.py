#!/usr/bin/env python3
"""Regenerate the model directory (bundles/data/models.json) from external
sources, so model capabilities (image input, reasoning, tools, context
windows, pricing) stay current without hand-editing every release.

Sources (both keyless, fetched live by default):
  * models.dev api.json          — cross-provider catalog (openai, anthropic,
                                   google; provider slugs map to kollab's)
  * OpenRouter /api/v1/models   — the full OpenRouter catalog, stored under
                                   its vendor-prefixed ids with provider
                                   "openrouter"

Merge semantics are curated-safe:
  * existing entries are UPDATED only on fields the sources provide;
    curated-only fields (notes, effort_levels, thinking_default, default_output,
    supports_streaming, retired, aliases) are never touched, except that a
    default_output above the entry's max_output is lowered to it;
  * invalid retained price fields are normalized to null, even when a source
    omits those prices;
  * new models are ADDED, flagged with an "Auto-generated" note for review;
  * nothing is ever deleted — retire models by hand;
  * _meta.updated bumps only when something actually changed.

Modes:
  * default          — fetch, merge, write
  * --check          — fetch, merge, report; exit 1 if the file would change
                       (drift gate for CI / release prep)
  * --source-* PATH  — use a local payload instead of the network (offline
                       review, tests)

Run it during release prep (docs/release-process.md) or let the scheduled
model-directory-refresh workflow open a PR with the diff.
"""

import argparse
import json
import math
import sys
import urllib.request
from datetime import date, datetime, timezone
from pathlib import Path

REGISTRY = Path(__file__).resolve().parents[1] / "bundles" / "data" / "models.json"
MODELS_DEV_URL = "https://models.dev/api.json"
OPENROUTER_URL = "https://openrouter.ai/api/v1/models"

# models.dev provider slugs this directory carries, mapped to kollab provider
# names. Anything else in the payload is skipped (openrouter models come from
# the OpenRouter source instead). Extend deliberately: every name here feeds
# the model picker and compaction defaults.
MODELS_DEV_PROVIDERS = {
    "openai": "openai",
    "anthropic": "anthropic",
    "google": "gemini",
}

# Fields a source may refresh on an existing entry. Everything else on the
# entry is curated-only and survives every run.
PRICE_FIELDS = ("pricing_in", "pricing_out", "pricing_cached_in")
OUTPUT_LIMIT_FIELDS = ("max_output",)
CAPABILITY_FIELDS = ("supports_vision", "supports_tools", "supports_thinking")

SOURCED_FIELDS = (
    "context_window",
    "max_output",
    "pricing_in",
    "pricing_out",
    "pricing_cached_in",
    "supports_tools",
    "supports_thinking",
    "supports_vision",
    "supports_sampling",
    "released",
)


class _InvalidRetainedContextWindow(ValueError):
    """A required registry field cannot safely survive a refresh."""


# OpenRouter's top-provider cap can be larger than the model-level completion
# limit. Keep these sourced values aligned with the provider's model specs so
# a catalog refresh does not replace them with a provider-specific cap.
# DeepSeek documents a 384K cap for V4.1 Flash. Keep stricter OpenRouter
# provider caps when present; the 1214 alias target reports 384000 tokens.
# https://api-docs.deepseek.com/quick_start/pricing/
# GLM 5.2 and 5.3 list a 128K cap in Model Studio; GLM 5.4 lists it in
# Zhipu's API release notes.
# https://help.aliyun.com/en/model-studio/glm-5-2
# https://help.aliyun.com/en/model-studio/glm-5-3
# https://docs.bigmodel.cn/cn/update/new-releases
OPENROUTER_MAX_OUTPUT_OVERRIDES = {
    "deepseek/deepseek-v4-flash-vision-exp": 262144,  # openrouter.ai/deepseek/deepseek-v4-flash-vision-exp
    "deepseek/deepseek-v4.1-flash": 393216,
    "deepseek/deepseek-v4.1-flash-1017": 393216,
    "deepseek/deepseek-v4.1-flash-1214": 384000,
    "gryphe/mythomax-l2-13b": 4096,  # openrouter.ai/gryphe/mythomax-l2-13b/providers
    "meta-llama/llama-3.1-8b-instruct": 16384,  # openrouter.ai/meta-llama/llama-3.1-8b-instruct/providers
    "z-ai/glm-5.2": 131072,
    "z-ai/glm-5.3": 131072,
    "z-ai/glm-5.3-flash": 131072,  # https://docs.bigmodel.cn/cn/guide/models/vlm/glm-5.3-flash
    "z-ai/glm-5.4": 131072,  # GLM model specs: max 128K
}


def _parse_json_int(text: str) -> int | float:
    """Read a JSON integer literal without raising past Python's digit limit.

    int() refuses a literal longer than sys.get_int_max_str_digits() with a
    plain ValueError, which json.loads does not wrap. Such a price is
    unrepresentable, so it reads as the float it overflows to (inf or -inf),
    which _catalog_price maps to unknown.
    """
    try:
        return int(text)
    except ValueError:
        return float(text)


def fetch_json(url: str) -> dict:
    request = urllib.request.Request(
        url,
        headers={
            "Accept": "application/json",
            "User-Agent": "kollab-model-directory/1.0 (+https://github.com/kollaborai/kollab)",
        },
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.loads(response.read().decode("utf-8"), parse_int=_parse_json_int)


def unix_to_date(unix: int) -> str:
    return datetime.fromtimestamp(int(unix), tz=timezone.utc).date().isoformat()


def openrouter_catalog_id(model_id: str) -> str:
    """The catalog key for an OpenRouter id: the ":free"/":nitro" style tag
    comes off; lookups match tagged variants through longest-prefix."""
    return model_id.rsplit(":", 1)[0] if ":" in model_id else model_id


def _catalog_price(
    value, *, multiplier: float = 1.0, precision: int = 6
) -> float | None:
    """Return a finite, non-negative catalog price, or None when unknown."""
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return None
    try:
        price = float(value)
    except TypeError, ValueError, OverflowError:
        return None
    if not math.isfinite(price) or price < 0:
        return None
    scaled = price * multiplier
    if not math.isfinite(scaled):
        return None
    return round(scaled, precision)


def _is_valid_existing_price(value) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        price = float(value)
    except (TypeError, ValueError, OverflowError):
        return False
    return math.isfinite(price) and price >= 0


def _is_positive_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _is_valid_existing_output_limit(value) -> bool:
    return _is_positive_int(value)


def map_models_dev_model(name: str, entry: dict, provider_slug: str) -> dict:
    """Map one models.dev model entry onto the kollab schema."""
    mapped: dict = {"provider": MODELS_DEV_PROVIDERS[provider_slug]}
    limit = entry.get("limit")
    if not isinstance(limit, dict):
        limit = {}
    context_window = limit.get("context")
    if _is_positive_int(context_window):
        mapped["context_window"] = context_window
    output_limit = limit.get("output")
    if _is_positive_int(output_limit):
        mapped["max_output"] = output_limit
    modalities = entry.get("modalities")
    if isinstance(modalities, dict):
        input_modalities = modalities.get("input")
        if isinstance(input_modalities, list) and all(
            isinstance(modality, str) for modality in input_modalities
        ):
            mapped["supports_vision"] = "image" in input_modalities
    tool_call = entry.get("tool_call")
    if isinstance(tool_call, bool):
        mapped["supports_tools"] = tool_call
    reasoning = entry.get("reasoning")
    if isinstance(reasoning, bool):
        mapped["supports_thinking"] = reasoning
    temperature = entry.get("temperature")
    if isinstance(temperature, bool):
        mapped["supports_sampling"] = temperature
    if entry.get("release_date"):
        mapped["released"] = entry["release_date"]
    pricing = entry.get("pricing")
    if not isinstance(pricing, dict):
        pricing = {}
    for source_field, target_field in (
        ("input", "pricing_in"),
        ("output", "pricing_out"),
        ("cache_read", "pricing_cached_in"),
    ):
        if source_field in pricing:
            mapped[target_field] = _catalog_price(pricing[source_field])
    return mapped


def map_openrouter_model(entry: dict) -> dict:
    """Map one OpenRouter catalog entry onto the kollab schema."""
    mapped: dict = {"provider": "openrouter"}
    context_window = entry.get("context_length")
    if _is_positive_int(context_window):
        mapped["context_window"] = context_window
    top_provider = entry.get("top_provider")
    if not isinstance(top_provider, dict):
        top_provider = {}
    max_completion = top_provider.get("max_completion_tokens")
    output_limits = []
    if _is_positive_int(max_completion):
        output_limits.append(max_completion)
    output_override = _openrouter_max_output_override(entry)
    if _is_positive_int(output_override):
        output_limits.append(output_override)
    if output_limits:
        mapped["max_output"] = min(output_limits)
    architecture = entry.get("architecture")
    if isinstance(architecture, dict):
        input_modalities = architecture.get("input_modalities")
        if isinstance(input_modalities, list) and all(
            isinstance(modality, str) for modality in input_modalities
        ):
            mapped["supports_vision"] = "image" in input_modalities
    parameters = entry.get("supported_parameters")
    if isinstance(parameters, list) and all(
        isinstance(parameter, str) for parameter in parameters
    ):
        mapped["supports_tools"] = "tools" in parameters
        mapped["supports_thinking"] = (
            "reasoning" in parameters or "include_reasoning" in parameters
        )
    pricing = entry.get("pricing")
    if not isinstance(pricing, dict):
        pricing = {}
    # OpenRouter prices are per-token strings; the directory is per-million.
    for source_field, target_field in (
        ("prompt", "pricing_in"),
        ("completion", "pricing_out"),
        ("input_cache_read", "pricing_cached_in"),
    ):
        if source_field in pricing:
            mapped[target_field] = _catalog_price(
                pricing[source_field], multiplier=1_000_000, precision=4
            )
    if isinstance(entry.get("created"), int) and not isinstance(entry["created"], bool):
        mapped["released"] = unix_to_date(entry["created"])
    return mapped


def _openrouter_max_output_override(entry: dict) -> int | None:
    """Return a curated cap for a model or an alias of that model."""
    model_id = entry.get("id")
    if isinstance(model_id, str):
        override = OPENROUTER_MAX_OUTPUT_OVERRIDES.get(openrouter_catalog_id(model_id))
        if override is not None:
            return override

    alias_target = entry.get("alias_target")
    if isinstance(alias_target, dict):
        target_id = alias_target.get("slug")
        if isinstance(target_id, str):
            return OPENROUTER_MAX_OUTPUT_OVERRIDES.get(openrouter_catalog_id(target_id))
    return None


LIMIT_FIELDS = ("context_window", "max_output")


def _merge_openrouter_variants(
    registry_key: str, entries: list[dict], known: dict
) -> dict[str, dict]:
    """Map the OpenRouter IDs that share a registry key to registry entries.

    The untagged ID keeps its own context window and output cap. A tagged ID
    (``id:tag``) with a lower value for either gets its own entry under its
    full ID, and one that has an entry in ``known`` (the registry) keeps it
    current. The registry lookup returns an exact entry before a prefix match,
    so the tagged ID reports its lower value. A key with no untagged row takes
    the lowest positive value any variant reports.
    """
    ordered_entries = sorted(
        entries,
        key=lambda entry: (
            entry["id"] != registry_key,
            entry["id"],
            json.dumps(entry, sort_keys=True, separators=(",", ":")),
        ),
    )
    mapped_entries = [map_openrouter_model(entry) for entry in ordered_entries]
    merged = dict(mapped_entries[0])
    has_untagged = ordered_entries[0]["id"] == registry_key

    def saved(name: str) -> dict:
        entry = known.get(name)
        return entry if isinstance(entry, dict) else {}

    # The untagged ID keeps its own limits: what its row reports, or else what
    # the registry holds. A key without either takes the lowest positive limit
    # any variant reports.
    for field in LIMIT_FIELDS:
        own = [row.get(field) for row in (mapped_entries[0], saved(registry_key))]
        limit = next(filter(_is_positive_int, own), None)
        if has_untagged and limit is not None:
            merged[field] = limit
            continue
        limits = [
            mapped[field]
            for mapped in mapped_entries
            if _is_positive_int(mapped.get(field))
        ]
        if limits:
            merged[field] = min(limits)
        else:
            merged.pop(field, None)

    # Prefer the untagged row; stable variants fill omitted or unknown fields.
    for mapped in mapped_entries[1:]:
        for field, value in mapped.items():
            if field not in merged or (merged[field] is None and value is not None):
                merged[field] = value

    variants = {registry_key: merged}
    untagged = {**saved(registry_key), **merged}  # the key's entry after this refresh
    for entry, mapped in zip(ordered_entries, mapped_entries):
        if entry["id"] == registry_key:
            continue
        # A lookup takes every field from an exact entry, also a missing one.
        # So what the tagged row does not state comes from the entry it has, or
        # else from the untagged one, which the lookup used until now.
        variant = {**untagged, **saved(entry["id"]), **mapped}
        for field in LIMIT_FIELDS:
            limits = [
                value
                for value in (variant.get(field), untagged.get(field))
                if _is_positive_int(value)
            ]
            if limits:
                variant[field] = min(limits)
            else:
                variant.pop(field, None)
        if entry["id"] in known or any(
            variant.get(field) != untagged.get(field) for field in LIMIT_FIELDS
        ):
            variants[entry["id"]] = variant
    return variants


def merge_sources(data: dict, models_dev: dict, openrouter: dict):
    """Plan the merge. Returns (additions, planned) where additions maps new
    catalog keys to mapped entries (curated-safe: unsupported provider slugs
    are skipped here) and planned records every existing-entry field change."""
    models = data.get("models", {})
    additions: dict = {}
    changed: list = []

    mapped_by_key: dict = {}
    models_dev_keys: set[str] = set()
    if not isinstance(models_dev, dict):
        models_dev = {}
    for provider_slug, provider_data in models_dev.items():
        target = MODELS_DEV_PROVIDERS.get(provider_slug)
        if not target or not isinstance(provider_data, dict):
            continue
        provider_models = provider_data.get("models")
        if not isinstance(provider_models, dict):
            continue
        for name, entry in provider_models.items():
            if isinstance(entry, dict) and not entry.get("deprecated"):
                mapped_by_key[name] = map_models_dev_model(name, entry, provider_slug)
                models_dev_keys.add(name)
    if not isinstance(openrouter, dict):
        openrouter = {}
    openrouter_entries = openrouter.get("data")
    if not isinstance(openrouter_entries, list):
        openrouter_entries = []
    openrouter_by_key: dict[str, list[dict]] = {}
    for entry in openrouter_entries:
        if not isinstance(entry, dict) or not isinstance(entry.get("id"), str) or not entry["id"]:
            continue
        key = openrouter_catalog_id(entry["id"])
        if key in models_dev_keys:
            continue  # a curated/native entry owns this model name
        openrouter_by_key.setdefault(key, []).append(entry)

    for key, entries in openrouter_by_key.items():
        mapped_by_key.update(_merge_openrouter_variants(key, entries, models))

    for key, mapped in sorted(mapped_by_key.items()):
        existing = models.get(key)
        if existing is None:
            if not _is_positive_int(mapped.get("context_window")):
                # New registry entries require a valid context window.
                continue
            entry = dict(mapped)
            # A tagged entry is a copy of the untagged one, unknown capabilities too.
            if openrouter_catalog_id(key) not in models:
                for field in CAPABILITY_FIELDS:
                    entry.setdefault(field, False)
            additions[key] = entry
        elif not isinstance(existing, dict):
            continue
        elif not _is_positive_int(mapped.get("context_window")) and not _is_positive_int(
            existing.get("context_window")
        ):
            # Without a valid source or retained context, this entry cannot
            # safely survive a refresh.
            continue
        else:
            for field in SOURCED_FIELDS:
                if field not in mapped:
                    continue
                # Sampling defaults to supported when the catalog is silent.
                # Keep that implicit default (and an unchanged catalog) while
                # still allowing a sourced True to clear an explicit False.
                if field == "supports_sampling" and mapped[field] is True and field not in existing:
                    continue
                if existing.get(field) != mapped[field]:
                    changed.append((key, field, existing.get(field), mapped[field]))
    return additions, {"added": sorted(additions), "changed": changed}


def apply_merge(data: dict, models_dev: dict, openrouter: dict, today: str):
    """Apply a planned merge in place. Returns (changed, report lines)."""
    additions, planned = merge_sources(data, models_dev, openrouter)
    report: list = []
    models = data.setdefault("models", {})
    for key, mapped in additions.items():
        entry = dict(mapped)
        source = "OpenRouter" if entry.get("provider") == "openrouter" else "models.dev"
        entry.setdefault(
            "notes",
            f"Auto-generated from {source} on {today}; review capability and pricing before relying on them.",
        )
        models[key] = entry
        report.append(f"added {key} ({entry.get('provider')})")
    for key, field, old, new_value in planned["changed"]:
        models[key][field] = new_value
        report.append(f"{key}.{field}: {old!r} -> {new_value!r}")
    for key, entry in models.items():
        if not isinstance(entry, dict):
            continue
        for field in PRICE_FIELDS:
            value = entry.get(field)
            if value is not None and not _is_valid_existing_price(value):
                entry[field] = None
                report.append(f"{key}.{field}: invalid existing price -> null")
        for field in OUTPUT_LIMIT_FIELDS:
            value = entry.get(field)
            if value is not None and not _is_valid_existing_output_limit(value):
                entry[field] = None
                report.append(f"{key}.{field}: invalid existing output limit -> null")
        suggested, ceiling = entry.get("default_output"), entry.get("max_output")
        if _is_positive_int(suggested) and _is_positive_int(ceiling) and suggested > ceiling:
            entry["default_output"] = ceiling
            report.append(f"{key}.default_output: {suggested} -> {ceiling}, the entry's max_output")
    invalid_context_windows = [
        key
        for key, entry in models.items()
        if isinstance(entry, dict)
        and (
            isinstance(entry.get("context_window"), bool)
            or not isinstance(entry.get("context_window"), int)
            or entry["context_window"] <= 0
        )
    ]
    if invalid_context_windows:
        invalid = ", ".join(sorted(invalid_context_windows)[:10])
        raise _InvalidRetainedContextWindow(
            "invalid required context_window remains in model registry; "
            f"refresh not written for: {invalid}"
        )
    if not report:
        return False, ["no changes; model directory already matches the sources"]
    data.setdefault("_meta", {})["updated"] = today
    return True, report


def load_registry(path: Path) -> dict:
    return json.loads(path.read_text(), parse_int=_parse_json_int)


def write_registry(path: Path, data: dict) -> None:
    text = json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
    path.write_text(text)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--check",
        action="store_true",
        help="report what would change; exit 1 if the registry is stale",
    )
    parser.add_argument("--dry-run", action="store_true", help="never write")
    parser.add_argument(
        "--source-models-dev",
        type=Path,
        default=None,
        help="local models.dev api.json payload instead of the network",
    )
    parser.add_argument(
        "--source-openrouter",
        type=Path,
        default=None,
        help="local OpenRouter /api/v1/models payload instead of the network",
    )
    parser.add_argument(
        "--registry",
        type=Path,
        default=REGISTRY,
        help="registry file (default: bundles/data/models.json)",
    )
    args = parser.parse_args(argv)

    try:
        models_dev = (
            json.loads(args.source_models_dev.read_text(), parse_int=_parse_json_int)
            if args.source_models_dev
            else fetch_json(MODELS_DEV_URL)
        )
        openrouter = (
            json.loads(args.source_openrouter.read_text(), parse_int=_parse_json_int)
            if args.source_openrouter
            else fetch_json(OPENROUTER_URL)
        )
    except (OSError, json.JSONDecodeError) as exc:
        print(f"FAIL: cannot load sources: {exc}")
        return 2

    data = load_registry(args.registry)
    today = date.today().isoformat()
    try:
        changed, report = apply_merge(data, models_dev, openrouter, today)
    except _InvalidRetainedContextWindow as exc:
        print(f"FAIL: {exc}")
        return 2

    for line in report:
        print(line)
    if not changed:
        if args.check:
            print(f"OK: {args.registry} matches the sources")
        return 0

    if args.check:
        print(f"STALE: {args.registry} differs from the sources ({len(report)} change(s))")
        return 1
    if args.dry_run:
        print("dry run: nothing written")
        return 0
    try:
        write_registry(args.registry, data)
    except ValueError as exc:
        print(f"FAIL: registry cannot be written as strict JSON: {exc}")
        return 2
    print(f"wrote {args.registry} ({data['_meta']['updated']})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
