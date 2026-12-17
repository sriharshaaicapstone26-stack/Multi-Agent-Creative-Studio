"""Image generation tool: make an image, upload it to GCS, return its gcs_uri.

The image model is called directly from this FunctionTool, not wired in as an agent:
native image models do not support tool-calling.

DESIGNER_IMAGE_MODE controls cost while developing (every mode uploads to GCS and
returns a real gcs_uri, so the Critic and orchestrator behave the same):
  real         call GEMINI_IMAGE_MODEL every time (default; what graders run)
  cached       reuse real images from a small pool in the bucket; generate (and add
               to the pool) only until the pool for that aspect ratio is full
  placeholder  a plain-colour PNG at the right size, made locally. Free.
"""

from __future__ import annotations

import hashlib
import io
import os
import re
import struct
import uuid
import zlib

from google.adk.tools import ToolContext
from google.genai import types

ASPECTS = {
    "1:1": (1080, 1080, "square 1:1 aspect ratio (1080x1080)"),
    "4:5": (1080, 1350, "portrait 4:5 aspect ratio (1080x1350)"),
}
MODES = ("real", "cached", "placeholder")
IMAGE_PREFIX = "campaign-images"
CACHE_PREFIX = f"{IMAGE_PREFIX}/cache"
DEFAULT_CACHE_POOL = 3

# Image quota (DSQ) refills slowly, so back off longer than for text calls.
IMAGE_RETRY = types.HttpRetryOptions(
    attempts=5, exp_base=2, initial_delay=30, http_status_codes=[429, 500, 503, 504]
)


class ImageToolError(Exception):
    """An expected failure, reported to the agent as {"status": "error"}."""


# ---- pure helpers (unit-tested) ------------------------------------------------

def prompt_with_aspect(image_prompt: str, aspect_ratio: str) -> str:
    # Aspect ratio is not an API parameter for native Gemini image generation,
    # so it is stated in the prompt.
    hint = ASPECTS[aspect_ratio][2]
    return f"{image_prompt.strip()}\n\nGenerate this as a {hint} image."


def safe_name(concept_name: str) -> str:
    name = re.sub(r"[^A-Za-z0-9_-]+", "-", concept_name.strip()).strip("-").lower()
    return (name or "concept")[:60]


def placeholder_png(width: int, height: int, seed: str) -> bytes:
    """A solid-colour PNG, colour derived from the seed. Standard library only."""
    r, g, b = hashlib.sha256(seed.encode()).digest()[:3]
    row = b"\x00" + bytes((r, g, b)) * width  # filter byte + RGB pixels
    raw = row * height

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw, 9))
        + chunk(b"IEND", b"")
    )


def image_size(data: bytes) -> tuple[int, int] | None:
    """(width, height) from a PNG or JPEG header, or None if unknown."""
    if data[:8] == b"\x89PNG\r\n\x1a\n" and len(data) >= 24:
        return struct.unpack(">II", data[16:24])
    if data[:2] == b"\xff\xd8":
        i = 2
        while i + 9 < len(data):
            if data[i] != 0xFF:
                i += 1
                continue
            marker = data[i + 1]
            if marker in (0xC0, 0xC1, 0xC2):  # start-of-frame: height, width
                h, w = struct.unpack(">HH", data[i + 5:i + 9])
                return w, h
            seg_len = struct.unpack(">H", data[i + 2:i + 4])[0]
            i += 2 + seg_len
    return None


def extension(mime_type: str) -> str:
    return "jpg" if "jpeg" in mime_type or "jpg" in mime_type else "png"


# ---- cloud calls (patched in tests) ------------------------------------------------

def _required(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value or value.startswith("your-"):
        raise ImageToolError(f"{name} env var not set")
    return value


def generate_real(prompt: str) -> tuple[bytes, str]:
    from google import genai

    client = genai.Client(
        vertexai=True,
        project=_required("GOOGLE_CLOUD_PROJECT"),
        location=os.environ.get("GOOGLE_CLOUD_LOCATION", "global"),
    )
    response = client.models.generate_content(
        model=_required("GEMINI_IMAGE_MODEL"),
        contents=prompt,
        config=types.GenerateContentConfig(
            response_modalities=["IMAGE", "TEXT"],
            http_options=types.HttpOptions(retry_options=IMAGE_RETRY, timeout=180_000),
        ),
    )
    for candidate in response.candidates or []:
        for part in (candidate.content.parts if candidate.content else None) or []:
            if part.inline_data is not None and part.inline_data.data:
                return part.inline_data.data, part.inline_data.mime_type or "image/png"
    reason = response.candidates[0].finish_reason if response.candidates else "no candidates"
    raise ImageToolError(f"Gemini returned no image data (finish_reason={reason})")


def _bucket(bucket_name: str):
    from google.cloud import storage

    return storage.Client(project=os.environ.get("GOOGLE_CLOUD_PROJECT") or None).bucket(bucket_name)


def upload(bucket_name: str, blob_name: str, data: bytes, mime_type: str) -> str:
    from google.cloud.storage.retry import DEFAULT_RETRY

    blob = _bucket(bucket_name).blob(blob_name)
    # if_generation_match=0 = "create only": makes the upload safe to retry.
    blob.upload_from_file(io.BytesIO(data), content_type=mime_type,
                          if_generation_match=0, retry=DEFAULT_RETRY)
    return f"gs://{bucket_name}/{blob_name}"


def list_cache(bucket_name: str, aspect_ratio: str) -> list[str]:
    prefix = f"{CACHE_PREFIX}/{aspect_ratio.replace(':', 'x')}/"
    return sorted(b.name for b in _bucket(bucket_name).list_blobs(prefix=prefix))


def download(bucket_name: str, blob_name: str) -> bytes:
    return _bucket(bucket_name).blob(blob_name).download_as_bytes()


# ---- the tool ----------------------------------------------------------------------

def make_image(concept_name: str, image_prompt: str, aspect_ratio: str) -> dict:
    """Synchronous core of the tool; returns the result dict plus private bytes."""
    if aspect_ratio not in ASPECTS:
        raise ImageToolError(f'aspect_ratio must be "1:1" or "4:5", got "{aspect_ratio}"')
    if not image_prompt.strip():
        raise ImageToolError("image_prompt is empty")
    mode = os.environ.get("DESIGNER_IMAGE_MODE", "real").strip().lower() or "real"
    if mode not in MODES:
        raise ImageToolError(f"DESIGNER_IMAGE_MODE must be one of {MODES}, got {mode!r}")
    bucket_name = _required("GCS_IMAGES_BUCKET")
    width, height, _ = ASPECTS[aspect_ratio]
    name = safe_name(concept_name)
    prompt = prompt_with_aspect(image_prompt, aspect_ratio)

    if mode == "placeholder":
        data, mime = placeholder_png(width, height, seed=name + image_prompt), "image/png"
        blob_name = f"{IMAGE_PREFIX}/placeholder/{name}-{uuid.uuid4().hex[:8]}.png"
        gcs_uri = upload(bucket_name, blob_name, data, mime)
    elif mode == "cached":
        pool = list_cache(bucket_name, aspect_ratio)
        pool_size = int(os.environ.get("DESIGNER_CACHE_POOL", DEFAULT_CACHE_POOL))
        if len(pool) >= pool_size:
            blob_name = pool[int(hashlib.sha256(name.encode()).hexdigest(), 16) % len(pool)]
            data = download(bucket_name, blob_name)
            mime = "image/jpeg" if blob_name.endswith(".jpg") else "image/png"
            gcs_uri = f"gs://{bucket_name}/{blob_name}"
        else:
            data, mime = generate_real(prompt)
            blob_name = (f"{CACHE_PREFIX}/{aspect_ratio.replace(':', 'x')}/"
                         f"{name}-{uuid.uuid4().hex[:8]}.{extension(mime)}")
            gcs_uri = upload(bucket_name, blob_name, data, mime)
    else:
        data, mime = generate_real(prompt)
        blob_name = f"{IMAGE_PREFIX}/{name}-{uuid.uuid4().hex[:8]}.{extension(mime)}"
        gcs_uri = upload(bucket_name, blob_name, data, mime)

    size = image_size(data)
    return {
        "status": "success",
        "gcs_uri": gcs_uri,
        "concept_name": concept_name,
        "aspect_ratio": aspect_ratio,
        "width": size[0] if size else None,
        "height": size[1] if size else None,
        "mode": mode,
        "_bytes": data,
        "_mime": mime,
    }


async def generate_image(
    concept_name: str,
    image_prompt: str,
    aspect_ratio: str,
    tool_context: ToolContext,
) -> dict:
    """
    Generate one Instagram image for a visual concept and store it in Cloud Storage.

    Args:
        concept_name: Short identifier for this image concept (e.g. "caption1_streak").
        image_prompt: Full image-generation prompt: subject, setting, lighting, angle, style.
        aspect_ratio: "1:1" for a square post (1080x1080) or "4:5" for portrait (1080x1350).

    Returns:
        {"status": "success", "gcs_uri": "gs://...", "concept_name": ..., "aspect_ratio": ...,
         "width": ..., "height": ..., "mode": ...} or {"status": "error", "error": "..."}.
        Never returns image bytes.
    """
    try:
        result = make_image(concept_name, image_prompt, aspect_ratio)
    except ImageToolError as e:
        return {"status": "error", "error": str(e), "concept_name": concept_name}
    except Exception as e:  # cloud/SDK failures after retries: report, don't crash the agent
        return {"status": "error", "error": f"{type(e).__name__}: {e}", "concept_name": concept_name}

    data, mime = result.pop("_bytes"), result.pop("_mime")
    # Show the image inline in `adk web`. No artifact service on Cloud Run: skip.
    try:
        part = types.Part.from_bytes(data=data, mime_type=mime)
        await tool_context.save_artifact(f"{safe_name(concept_name)}.{extension(mime)}", part)
    except (ValueError, AttributeError):
        pass
    return result
