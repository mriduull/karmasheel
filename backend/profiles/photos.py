"""Validation of profile photos, which are untrusted files from users.

The file's own leading bytes decide its format. The filename and the declared
content type are only cross-checked against that, and Pillow is then given a
single permitted decoder instead of choosing among every format it supports.
"""

import logging
import threading
from pathlib import Path

from PIL import Image

logger = logging.getLogger(__name__)

MAX_PHOTO_BYTES = 2 * 1024 * 1024
MAX_PHOTO_SIDE = 4096
MAX_PHOTO_PIXELS = 16_000_000
# Progressive JPEGs are decoded one scan at a time, and each scan can cost a pass
# over the whole picture. Ordinary encoders write about ten.
MAX_JPEG_SCANS = 50

# A photo at the limits needs tens of megabytes to decode, or more for WebP. One
# at a time per process keeps parallel requests from exhausting a small host.
photo_decoding = threading.Lock()

PHOTO_CONTENT_TYPES = {
    "JPEG": "image/jpeg",
    "PNG": "image/png",
    "WEBP": "image/webp",
}
PHOTO_EXTENSIONS = {
    "JPEG": {".jpg", ".jpeg"},
    "PNG": {".png"},
    "WEBP": {".webp"},
}


class InvalidPhoto(ValueError):
    """The photo was refused. The message is safe to show to the user."""


def detect_photo_format(header):
    """Return the permitted format these leading bytes belong to, or ``None``."""

    if header.startswith(b"\xff\xd8\xff"):
        return "JPEG"
    if header.startswith(b"\x89PNG\r\n\x1a\n"):
        return "PNG"
    if header[:4] == b"RIFF" and header[8:12] == b"WEBP":
        return "WEBP"
    return None


def open_photo(file):
    """Open a permitted photo within the dimension limits.

    Only the header is parsed: pixels stay undecoded until the caller loads
    them. Raises ``InvalidPhoto`` for anything else.
    """

    file.seek(0)
    photo_format = detect_photo_format(file.read(16))
    if photo_format is None:
        raise InvalidPhoto("The uploaded file is not a valid image.")

    file.seek(0)
    if photo_format == "JPEG" and file.read().count(b"\xff\xda") > MAX_JPEG_SCANS:
        raise InvalidPhoto("The uploaded file is not a valid image.")

    file.seek(0)
    try:
        image = Image.open(file, formats=(photo_format,))
    except Exception as exc:
        # Malformed files make the parsers raise many unrelated exception
        # types. All of them mean the same thing here.
        logger.info("Refused unreadable %s photo: %s", photo_format, type(exc).__name__)
        raise InvalidPhoto("The uploaded file is not a valid image.") from exc

    # Pillow turns a JPEG holding several pictures into its own MPO format.
    if image.format != photo_format:
        raise InvalidPhoto("The image contents do not match the declared file type.")

    width, height = image.size
    if (
        width > MAX_PHOTO_SIDE
        or height > MAX_PHOTO_SIDE
        or width * height > MAX_PHOTO_PIXELS
    ):
        raise InvalidPhoto(
            "Profile photo dimensions must not exceed 4096 px or 16 megapixels."
        )

    return image


def validate_photo_upload(upload):
    """Raise ``InvalidPhoto`` unless ``upload`` is an acceptable profile photo.

    Checks run from cheapest to most expensive, so pixels are decoded only for
    a file that has passed every other check.
    """

    if upload.size > MAX_PHOTO_BYTES:
        raise InvalidPhoto("Profile photo must be 2 MB or smaller.")

    content_type = getattr(upload, "content_type", "")
    if content_type not in PHOTO_CONTENT_TYPES.values():
        raise InvalidPhoto("Upload a JPG, PNG, or WebP image.")

    try:
        upload.seek(0)
        photo_format = detect_photo_format(upload.read(16))
        if photo_format is None:
            raise InvalidPhoto("The uploaded file is not a valid image.")
        if PHOTO_CONTENT_TYPES[photo_format] != content_type:
            raise InvalidPhoto(
                "The image contents do not match the declared file type."
            )
        if Path(upload.name).suffix.lower() not in PHOTO_EXTENSIONS[photo_format]:
            raise InvalidPhoto(
                "The image contents do not match the filename extension."
            )

        image = open_photo(upload)
        # The dimension limits are per frame, so an animation multiplies them.
        if getattr(image, "is_animated", False):
            raise InvalidPhoto(
                "Animated images are not supported. Upload a still photo."
            )
        if photo_format == "WEBP":
            # Decoding a large WebP takes several times the memory of the other
            # formats, so compare the length recorded in the file instead.
            # That finds truncated files, though not every damaged one.
            upload.seek(4)
            if int.from_bytes(upload.read(4), "little") + 8 > upload.size:
                raise InvalidPhoto("The uploaded file is not a valid image.")
            return

        try:
            with photo_decoding:
                # JPEG only: decode at reduced size. The whole file is still
                # read, so damage is found, but it needs far less memory.
                image.draft("RGB", (320, 320))
                image.load()
        except Exception as exc:
            logger.info(
                "Refused undecodable %s photo: %s", photo_format, type(exc).__name__
            )
            raise InvalidPhoto("The uploaded file is not a valid image.") from exc
    finally:
        upload.seek(0)
