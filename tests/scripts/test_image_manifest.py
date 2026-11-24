"""Tests for the product-photo manifest: generated WebP files with recorded provenance."""

import hashlib
import re
import struct
from pathlib import Path

import pytest

from scripts import catalogue_data as cd
from scripts import image_manifest
from scripts.image_manifest import load_manifest

SHA256 = re.compile(r"^[0-9a-f]{64}$")


def active_rows():
    return [row for row in cd.PRODUCTS if row[0] != cd.DISCONTINUED_SKU]


def highlighted_skus() -> set[str]:
    return {sku for slug, _, _, skus in cd.COLLECTIONS if slug in ("spotlight", "featured") for sku in skus}


def webp_width(data: bytes) -> int:
    assert data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    kind, chunk = data[12:16], data[20:]
    if kind == b"VP8X":
        return 1 + int.from_bytes(data[24:27], "little")
    if kind == b"VP8L":
        return 1 + (struct.unpack("<I", chunk[1:5])[0] & 0x3FFF)
    assert kind == b"VP8 "
    return struct.unpack("<H", chunk[6:8])[0] & 0x3FFF


def test_every_product_has_at_least_one_photo():
    manifest = load_manifest()
    for _, slug, *_ in active_rows():
        assert manifest.get(slug), slug
    assert set(manifest) == {row[1] for row in active_rows()}


def test_spotlight_and_featured_have_three_photos():
    manifest = load_manifest()
    for sku, slug, *_ in active_rows():
        count = len(manifest[slug])
        if sku in highlighted_skus():
            assert count == 3, slug
        assert [i.position for i in manifest[slug]] == list(range(1, count + 1)), slug


def test_manifest_hashes_match_the_files():
    keys = []
    for slug, images in load_manifest().items():
        for image in images:
            assert SHA256.match(image.sha256), (slug, image.position)
            assert Path(image.path).parent == image_manifest.ASSETS_DIR
            assert hashlib.sha256(Path(image.path).read_bytes()).hexdigest() == image.sha256, image.path
            keys.append(image.sha256)
    assert len(set(keys)) == len(keys)


def test_every_photo_is_webp_at_most_1600_wide():
    for slug, images in load_manifest().items():
        for image in images:
            assert image.content_type == "image/webp", slug
            assert webp_width(Path(image.path).read_bytes()) <= 1600, image.path


def test_provenance_is_recorded():
    for slug, images in load_manifest().items():
        for image in images:
            assert image.licence == "Generated for CommerceLab", slug
            assert image.credit == "OpenAI image model via Codex", slug
            assert image.alt.strip(), slug


def test_cached_bytes_reads_the_file_and_names_it_when_missing_or_changed(tmp_path, monkeypatch):
    good = tmp_path / "a.webp"
    good.write_bytes(b"photo")
    digest = hashlib.sha256(b"photo").hexdigest()

    def entry(sha, path):
        return image_manifest.ManifestImage(1, sha, "image/webp", str(path), "L", "C", "alt")

    other = tmp_path / "b.webp"
    monkeypatch.setattr(image_manifest, "load_manifest", lambda: {
        "p": [entry(digest, good)], "q": [entry("1" * 64, other)], "r": [entry("2" * 64, good)]})
    assert image_manifest.cached_bytes(digest) == b"photo"
    with pytest.raises(FileNotFoundError, match="b.webp"):
        image_manifest.cached_bytes("1" * 64)
    with pytest.raises(FileNotFoundError, match="a.webp"):
        image_manifest.cached_bytes("2" * 64)
