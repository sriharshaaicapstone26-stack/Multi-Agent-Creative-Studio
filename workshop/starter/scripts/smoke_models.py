"""Smoke-test that the configured Gemini models are reachable with ADC.

Why: the starter pins preview models (gemini-3-flash-preview, gemini-3.1-flash-image).
Preview availability varies by project and location, and we'd rather find out with
two tiny calls now than halfway through building the Designer.

Usage (from workshop/starter, after `gcloud auth application-default login`):
    uv run python scripts/smoke_models.py            # text only (~free)
    uv run python scripts/smoke_models.py --image    # also one image (a few cents, billed to card)

Auth: Application Default Credentials only. Fails loudly if an API key is set.
"""

from __future__ import annotations

import argparse
import os
import sys
import time

from dotenv import load_dotenv
from google import genai
from google.genai import types


def require(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value or value.startswith("your-"):
        sys.exit(f"FAIL: {name} is not set in .env")
    return value


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--image", action="store_true", help="also test the image model")
    args = parser.parse_args()

    load_dotenv()
    if os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY"):
        sys.exit("FAIL: an API key env var is set; this project uses ADC only. Unset it.")

    project = require("GOOGLE_CLOUD_PROJECT")
    location = os.getenv("GOOGLE_CLOUD_LOCATION", "global")
    text_model = require("GEMINI_MODEL")
    image_model = require("GEMINI_IMAGE_MODEL")

    client = genai.Client(vertexai=True, project=project, location=location)
    print(f"project={project} location={location}")

    t0 = time.perf_counter()
    resp = client.models.generate_content(
        model=text_model,
        contents="Reply with exactly: OK",
        config=types.GenerateContentConfig(max_output_tokens=16, temperature=0),
    )
    print(f"PASS text  {text_model}: {resp.text!r} ({time.perf_counter() - t0:.1f}s)")

    if not args.image:
        print("SKIP image (pass --image to test; costs a few cents)")
        return

    t0 = time.perf_counter()
    resp = client.models.generate_content(
        model=image_model,
        contents="A single flat orange circle on a white background, minimal.",
        config=types.GenerateContentConfig(response_modalities=["IMAGE"]),
    )
    parts = resp.candidates[0].content.parts if resp.candidates else []
    images = [p for p in parts if p.inline_data and p.inline_data.data]
    if not images:
        sys.exit(f"FAIL image {image_model}: no image part returned: {resp}")
    out = "smoke_image.png"
    with open(out, "wb") as f:
        f.write(images[0].inline_data.data)
    print(f"PASS image {image_model}: {len(images[0].inline_data.data)} bytes -> {out} "
          f"({time.perf_counter() - t0:.1f}s)")


if __name__ == "__main__":
    main()
