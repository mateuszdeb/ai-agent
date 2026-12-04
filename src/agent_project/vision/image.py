"""Validate and prepare local JPEG receipts for model input."""

import os
import stat
import warnings
from io import BytesIO
from pathlib import Path
from typing import Any

from PIL import Image, ImageOps

from agent_project.llm import image_bytes_part

MAX_IMAGE_BYTES = 5 * 1024 * 1024
MAX_IMAGE_PIXELS = 12_000_000


class InvalidImageError(ValueError):
    """Receipt image rejection with a message safe for display."""


def _open_nonblocking(path: str, flags: int) -> int:
    # Inspect the open descriptor without waiting for an input pipe to get a writer.
    return os.open(path, flags | os.O_NONBLOCK)


def prepare_image_part(path: str | Path) -> dict[str, Any]:
    """Read a bounded JPEG and return an oriented image part without input metadata."""
    try:
        with open(path, "rb", opener=_open_nonblocking) as source:
            if not stat.S_ISREG(os.fstat(source.fileno()).st_mode):
                raise InvalidImageError("Receipt image must be a regular file.")
            data = source.read(MAX_IMAGE_BYTES + 1)
    except IsADirectoryError:
        raise InvalidImageError("Receipt image must be a regular file.") from None
    except FileNotFoundError:
        raise InvalidImageError("Receipt image file does not exist.") from None
    except OSError:
        raise InvalidImageError("Receipt image file could not be read.") from None

    if len(data) > MAX_IMAGE_BYTES:
        raise InvalidImageError("Receipt image exceeds the 5 MiB file limit.")

    try:
        with (
            warnings.catch_warnings(
                action="error", category=Image.DecompressionBombWarning
            ),
            BytesIO(data) as original,
            Image.open(original, formats=("JPEG",)) as image,
            BytesIO() as encoded,
        ):
            if image.width * image.height > MAX_IMAGE_PIXELS:
                raise InvalidImageError("Receipt image exceeds the 12 megapixel limit.")
            ImageOps.exif_transpose(image, in_place=True)
            with image.convert("RGB") as normalized:
                normalized.info.clear()
                normalized.save(encoded, format="JPEG", quality=90)
            return image_bytes_part(encoded.getvalue(), mime="image/jpeg")
    except (Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise InvalidImageError(
            "Receipt image exceeds the 12 megapixel limit."
        ) from None
    except (OSError, SyntaxError):
        raise InvalidImageError("Receipt image must be a readable JPEG.") from None
