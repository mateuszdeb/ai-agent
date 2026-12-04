import base64
import os
from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image, JpegImagePlugin

from agent_project.vision.image import (
    MAX_IMAGE_BYTES,
    InvalidImageError,
    prepare_image_part,
)

RECEIPT = Path(__file__).parent / "data" / "vision" / "receipt_a.jpg"


def _part_bytes(path: Path) -> bytes:
    part = prepare_image_part(path)
    assert part["type"] == "image_url"
    prefix, payload = part["image_url"]["url"].split(",", maxsplit=1)
    assert prefix == "data:image/jpeg;base64"
    return base64.b64decode(payload, validate=True)


def test_prepare_receipt_image() -> None:
    with Image.open(BytesIO(_part_bytes(RECEIPT))) as image:
        assert image.format == "JPEG"
        assert image.size == (840, 685)
        image.load()


def test_applies_orientation_and_discards_metadata(tmp_path: Path) -> None:
    path = tmp_path / "receipt.jpg"
    exif = Image.Exif()
    exif[274] = 6  # Rotate 90 degrees clockwise.
    exif[315] = "Private EXIF value"
    with Image.new("RGB", (80, 40), color="red") as source:
        source.paste((0, 0, 255), (40, 0, 80, 40))
        source.save(
            path,
            exif=exif,
            comment=b"Private comment",
            icc_profile=b"Private profile",
        )

    payload = _part_bytes(path)
    with Image.open(BytesIO(payload)) as image:
        assert image.size == (40, 80)
        top = image.getpixel((20, 20))
        bottom = image.getpixel((20, 60))
        assert top[0] > 220 and bottom[2] > 220
        assert not image.getexif()
        assert {"exif", "comment", "icc_profile"}.isdisjoint(image.info)
    assert b"Private" not in payload


@pytest.mark.parametrize("kind", ["missing", "directory", "pipe"])
def test_rejects_unusable_paths(tmp_path: Path, kind: str) -> None:
    source = tmp_path / "receipt.jpg"
    if kind == "directory":
        source.mkdir()
    elif kind == "pipe":
        os.mkfifo(source)

    with pytest.raises(InvalidImageError) as error:
        prepare_image_part(source)
    assert str(source) not in str(error.value)
    if kind == "missing":
        assert "does not exist" in str(error.value)
    else:
        assert "regular file" in str(error.value)


def test_rejects_wrong_format_with_jpeg_extension(tmp_path: Path) -> None:
    path = tmp_path / "receipt.jpg"
    with Image.new("RGB", (80, 40)) as image:
        image.save(path, format="BMP")
    with pytest.raises(InvalidImageError, match="readable JPEG"):
        prepare_image_part(path)


def test_requires_full_jpeg_decode(tmp_path: Path) -> None:
    path = tmp_path / "receipt.jpg"
    path.write_bytes(RECEIPT.read_bytes()[:-2])
    with Image.open(path) as image:
        assert image.format == "JPEG"
    with pytest.raises(InvalidImageError, match="readable JPEG"):
        prepare_image_part(path)


def test_file_size_boundary(tmp_path: Path) -> None:
    path = tmp_path / "receipt.jpg"
    path.write_bytes(RECEIPT.read_bytes())
    with path.open("r+b") as handle:
        handle.truncate(MAX_IMAGE_BYTES)

    assert _part_bytes(path)

    with path.open("ab") as handle:
        handle.write(b"X")
    with pytest.raises(InvalidImageError, match="5 MiB"):
        prepare_image_part(path)


def test_rejects_excess_pixels_before_decoding(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "receipt.jpg"
    with Image.new("L", (4001, 3000)) as image:
        image.save(path)

    def unexpected_decode(self):
        pytest.fail("Decoding started before the pixel limit was checked")

    monkeypatch.setattr(JpegImagePlugin.JpegImageFile, "load", unexpected_decode)
    with pytest.raises(InvalidImageError, match="12 megapixel"):
        prepare_image_part(path)
