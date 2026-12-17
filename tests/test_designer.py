"""Offline checks for the Designer's image tool. GCS and Gemini are replaced by fakes."""

from __future__ import annotations

import asyncio
import struct
import zlib

import pytest

from designer import image_gen_tool as t


class FakeCloud:
    def __init__(self, pool=None):
        self.uploads: list[tuple[str, str, bytes, str]] = []
        self.generated: list[str] = []
        self.pool = list(pool or [])

    def generate_real(self, prompt):
        self.generated.append(prompt)
        return t.placeholder_png(1080, 1350, "real"), "image/png"

    def upload(self, bucket, blob, data, mime):
        self.uploads.append((bucket, blob, data, mime))
        return f"gs://{bucket}/{blob}"

    def list_cache(self, bucket, aspect):
        return self.pool

    def download(self, bucket, blob):
        return t.placeholder_png(1080, 1080, blob)


class FakeToolContext:
    def __init__(self):
        self.artifacts = {}

    async def save_artifact(self, name, part):
        self.artifacts[name] = part


@pytest.fixture
def cloud(monkeypatch):
    fake = FakeCloud()
    for fn in ("generate_real", "upload", "list_cache", "download"):
        monkeypatch.setattr(t, fn, getattr(fake, fn))
    monkeypatch.setenv("GCS_IMAGES_BUCKET", "test-bucket")
    monkeypatch.setenv("DESIGNER_IMAGE_MODE", "placeholder")
    return fake


def run_tool(**kwargs):
    ctx = FakeToolContext()
    args = {"concept_name": "caption1_morning streak!", "image_prompt": "A runner with a bottle",
            "aspect_ratio": "4:5", **kwargs}
    return asyncio.run(t.generate_image(tool_context=ctx, **args)), ctx


# ---- pure helpers ---------------------------------------------------------------

def test_aspect_is_injected_into_prompt():
    assert t.prompt_with_aspect("A bottle.", "4:5").endswith("portrait 4:5 aspect ratio (1080x1350) image.")
    assert "square 1:1" in t.prompt_with_aspect("A bottle.", "1:1")


@pytest.mark.parametrize("w,h", [(1080, 1080), (1080, 1350)])
def test_placeholder_png_is_valid_and_sized(w, h):
    png = t.placeholder_png(w, h, "seed")
    assert t.image_size(png) == (w, h)
    idat_len = struct.unpack(">I", png[33:37])[0]
    raw = zlib.decompress(png[41:41 + idat_len])
    assert len(raw) == h * (1 + 3 * w)


def test_image_size_reads_jpeg_header():
    sof = b"\xff\xc0" + struct.pack(">HBHH", 17, 8, 1350, 1080)
    app0 = b"\xff\xe0" + struct.pack(">H", 4) + b"\x00\x00"
    assert t.image_size(b"\xff\xd8" + app0 + sof + b"\x00" * 10) == (1080, 1350)


def test_safe_name():
    assert t.safe_name("Caption 1: Morning Streak!") == "caption-1-morning-streak"
    assert t.safe_name("///") == "concept"


# ---- tool behaviour ---------------------------------------------------------------

def test_placeholder_mode_uploads_and_returns_uri_not_bytes(cloud):
    result, ctx = run_tool()
    assert result["status"] == "success" and result["mode"] == "placeholder"
    assert result["gcs_uri"].startswith("gs://test-bucket/campaign-images/placeholder/caption1_morning-streak-")
    assert (result["width"], result["height"]) == (1080, 1350)
    assert not any(isinstance(v, bytes) for v in result.values())
    assert cloud.generated == [] and len(cloud.uploads) == 1
    assert list(ctx.artifacts) == ["caption1_morning-streak.png"]


def test_square_and_portrait_differ(cloud):
    square, _ = run_tool(aspect_ratio="1:1")
    portrait, _ = run_tool(aspect_ratio="4:5")
    assert (square["width"], square["height"]) == (1080, 1080)
    assert (portrait["width"], portrait["height"]) == (1080, 1350)


def test_real_mode_calls_model_with_aspect_prompt(cloud, monkeypatch):
    monkeypatch.setenv("DESIGNER_IMAGE_MODE", "real")
    result, _ = run_tool()
    assert result["mode"] == "real"
    assert cloud.generated and "portrait 4:5" in cloud.generated[0]
    assert cloud.uploads[0][1].startswith("campaign-images/caption1_morning-streak-")


def test_mode_defaults_to_real(cloud, monkeypatch):
    monkeypatch.delenv("DESIGNER_IMAGE_MODE")
    assert run_tool()[0]["mode"] == "real"


def test_cached_mode_fills_pool_then_reuses(cloud, monkeypatch):
    monkeypatch.setenv("DESIGNER_IMAGE_MODE", "cached")
    monkeypatch.setenv("DESIGNER_CACHE_POOL", "2")
    first, _ = run_tool()  # pool empty -> generate + store in cache
    assert len(cloud.generated) == 1
    assert cloud.uploads[0][1].startswith("campaign-images/cache/4x5/")
    cloud.pool = ["campaign-images/cache/4x5/a.png", "campaign-images/cache/4x5/b.png"]
    second, _ = run_tool()  # pool full -> reuse, no new model call or upload
    assert len(cloud.generated) == 1 and len(cloud.uploads) == 1
    assert second["gcs_uri"] in {f"gs://test-bucket/{b}" for b in cloud.pool}


@pytest.mark.parametrize(
    "kwargs,env,needle",
    [
        ({"aspect_ratio": "16:9"}, {}, 'aspect_ratio must be "1:1" or "4:5"'),
        ({"image_prompt": "  "}, {}, "image_prompt is empty"),
        ({}, {"DESIGNER_IMAGE_MODE": "free"}, "DESIGNER_IMAGE_MODE must be one of"),
        ({}, {"GCS_IMAGES_BUCKET": ""}, "GCS_IMAGES_BUCKET env var not set"),
    ],
)
def test_bad_input_returns_error_not_exception(cloud, monkeypatch, kwargs, env, needle):
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    result, _ = run_tool(**kwargs)
    assert result["status"] == "error" and needle in result["error"]


def test_cloud_failure_is_reported_not_raised(cloud, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("403 bucket permission denied")
    monkeypatch.setattr(t, "upload", boom)
    result, _ = run_tool()
    assert result == {"status": "error", "error": "RuntimeError: 403 bucket permission denied",
                      "concept_name": "caption1_morning streak!"}


def test_artifact_failure_does_not_fail_tool(cloud):
    class NoArtifacts:
        async def save_artifact(self, name, part):
            raise ValueError("Artifact service is not initialized.")
    result = asyncio.run(t.generate_image("c1", "A bottle", "1:1", NoArtifacts()))
    assert result["status"] == "success"


# ---- agent wiring ---------------------------------------------------------------

def test_agent_registers_tool_and_uses_env_model():
    from designer.agent import SYSTEM_INSTRUCTION, root_agent

    assert root_agent.model == "test-model"
    assert [getattr(x, "name", None) for x in root_agent.tools] == ["generate_image"]
    assert "{" not in SYSTEM_INSTRUCTION and "}" not in SYSTEM_INSTRUCTION
