"""The product-photo manifest: which image goes where, its provenance, and its bytes.

scripts/image_manifest.json maps each product slug to its images, in gallery
order. Every photo is a generated WebP committed under ASSETS_DIR; the entry
records the file's path and the sha256 of its exact bytes, which becomes the
image's key in PostgreSQL. The seed reads the bytes straight from the repo.

Paths are relative to the repo root: run scripts from there.
"""

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

MANIFEST_PATH = Path("scripts/image_manifest.json")
ASSETS_DIR = Path("assets/product-photos")


@dataclass(frozen=True)
class ManifestImage:
    position: int  # 1 is the primary image
    sha256: str  # lowercase hex sha256 of the file's bytes
    content_type: str  # image/webp
    path: str  # the file, relative to the repo root, under ASSETS_DIR
    licence: str  # "Generated for CommerceLab"
    credit: str  # "OpenAI image model via Codex"
    alt: str


def load_manifest() -> dict[str, list[ManifestImage]]:
    """{slug: [ManifestImage, ...]}, each list in position order."""
    raw = json.loads(MANIFEST_PATH.read_text())
    return {
        slug: sorted((ManifestImage(**entry) for entry in entries), key=lambda i: i.position)
        for slug, entries in raw.items()
    }


def cached_bytes(sha256: str) -> bytes:
    """The bytes of one manifest image. Raises FileNotFoundError naming the file if it is
    missing or its hash differs from the manifest's."""
    for images in load_manifest().values():
        for image in images:
            if image.sha256 == sha256:
                path = Path(image.path)
                if not path.is_file():
                    raise FileNotFoundError(f"Image file {path} is missing")
                data = path.read_bytes()
                if hashlib.sha256(data).hexdigest() != sha256:
                    raise FileNotFoundError(f"Image file {path} does not match its manifest hash")
                return data
    raise FileNotFoundError(f"Image {sha256} is not in the manifest")
