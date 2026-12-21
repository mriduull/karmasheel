"""Turn untrusted photo uploads into small, clean JPEGs.

The file's own leading bytes decide its format. The filename and the declared
content type are only cross-checked against that, and Pillow is then given a
single permitted decoder instead of choosing among every format it supports.

Only the re-encoded picture is ever kept, so GPS positions, camera details,
comments and trailing data in the original are not stored.
"""

import errno
import logging
import os
import re
import tempfile
import threading
import time
import uuid
from contextlib import contextmanager
from io import BytesIO
from pathlib import Path

from django.core.files.base import ContentFile
from PIL import Image, ImageCms

try:
    import fcntl
except ImportError:  # Windows, which is supported for development only.
    fcntl = None

logger = logging.getLogger(__name__)

MAX_PHOTO_BYTES = 2 * 1024 * 1024
MAX_PHOTO_SIDE = 4096
MAX_PHOTO_PIXELS = 16_000_000
# WebP takes about 17 bytes of memory per pixel to decode, against about 4 for
# the other formats.
MAX_WEBP_PIXELS = 4_000_000
# Progressive JPEGs are decoded one scan at a time, and each scan can cost a pass
# over the whole picture. Ordinary encoders write about ten.
MAX_JPEG_SCANS = 50
# A JPEG sent in several scans, as progressive ones are, is held in memory as
# coefficients at full size until the last scan. With the usual colour subsampling
# (4:2:0) a 16-megapixel photo stays below this. Files that store more per pixel
# reach it sooner: 4:2:2 at 13.5 megapixels, 4:4:4 at 9 and CMYK at 6.75. Measured
# peaks at those sizes are below 70 MB.
MAX_JPEG_COEFFICIENT_BYTES = 54_000_000
# Printing profiles are the largest in normal use, at a little over 0.5 MB.
MAX_ICC_BYTES = 1024 * 1024

OUTPUT_SIDE = 512
OUTPUT_QUALITY = 85

# How long one request waits for other photos to finish.
PHOTO_LOCK_TIMEOUT = 10.0
PHOTO_LOCK_POLL = 0.05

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
_ORIENTATION_TAG = 0x0112
_ORIENTATIONS = {
    2: Image.Transpose.FLIP_LEFT_RIGHT,
    3: Image.Transpose.ROTATE_180,
    4: Image.Transpose.FLIP_TOP_BOTTOM,
    5: Image.Transpose.TRANSPOSE,
    6: Image.Transpose.ROTATE_270,
    7: Image.Transpose.TRANSVERSE,
    8: Image.Transpose.ROTATE_90,
}
_GENERATED_NAME = re.compile(r"[0-9a-f]{32}\.jpg")


class InvalidPhoto(ValueError):
    """The photo was refused. The message is safe to show to the user."""


class PhotoProcessingBusy(Exception):
    """Other photos kept the server busy for too long. Retrying may work."""


_thread_lock = threading.Lock()


def _lock_path():
    user = os.getuid() if hasattr(os, "getuid") else "user"
    return Path(tempfile.gettempdir()) / f"karmasheel-photo-{user}.lock"


@contextmanager
def photo_decoding(timeout=None):
    """Allow one photo decode at a time across every process on this host.

    A full-size photo needs tens of megabytes, so parallel requests could
    exhaust a small server. The operating system releases the lock when its
    holder exits for any reason, including being killed.
    """

    timeout = PHOTO_LOCK_TIMEOUT if timeout is None else timeout
    deadline = time.monotonic() + timeout

    if fcntl is None:
        if not _thread_lock.acquire(timeout=timeout):
            raise PhotoProcessingBusy
        try:
            yield
        finally:
            _thread_lock.release()
        return

    # Opening the file each time makes the lock work between threads as well.
    # O_NOFOLLOW refuses a link planted in the shared temporary directory.
    descriptor = os.open(
        _lock_path(), os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600
    )
    try:
        while True:
            try:
                fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError as exc:
                if exc.errno not in (errno.EAGAIN, errno.EACCES, errno.EINTR):
                    raise
            if time.monotonic() >= deadline:
                raise PhotoProcessingBusy
            time.sleep(PHOTO_LOCK_POLL)
        yield
    finally:
        os.close(descriptor)


def detect_photo_format(header):
    """Return the permitted format these leading bytes belong to, or ``None``."""

    if header.startswith(b"\xff\xd8\xff"):
        return "JPEG"
    if header.startswith(b"\x89PNG\r\n\x1a\n"):
        return "PNG"
    if header[:4] == b"RIFF" and header[8:12] == b"WEBP":
        return "WEBP"
    return None


def _jpeg_coefficient_bytes_per_pixel(data):
    """Memory the decoder must keep per pixel for a JPEG in several scans.

    Reads the frame header and the first scan header, and returns 0 for an
    ordinary JPEG, which is decoded a few rows at a time. libjpeg uses the same
    rule: several scans are expected if the file is progressive or if its first
    scan leaves out a channel.
    """

    invalid = InvalidPhoto("The uploaded file is not a valid image.")
    position = 2
    sampling = progressive = None
    while True:
        # Any number of fill bytes may come before a marker.
        while data[position : position + 2] == b"\xff\xff":
            position += 1
        if position + 4 > len(data) or data[position] != 0xFF:
            raise invalid
        marker = data[position + 1]
        if marker < 0xC0 or 0xD0 <= marker <= 0xD9:
            # Not a segment that may come before the first scan. Skipping it could
            # hide a frame header that the decoder would still find.
            raise invalid
        length = int.from_bytes(data[position + 2 : position + 4], "big")
        segment = data[position + 4 : position + 2 + length]
        if length < 2 or len(segment) != length - 2:
            raise invalid

        if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
            if sampling is not None or len(segment) < 6:
                raise invalid
            channels = segment[5]
            if channels not in (1, 3, 4) or len(segment) != 6 + 3 * channels:
                raise invalid
            sampling = [
                (segment[7 + 3 * index] >> 4, segment[7 + 3 * index] & 15)
                for index in range(channels)
            ]
            if not all(1 <= h <= 4 and 1 <= v <= 4 for h, v in sampling):
                raise invalid
            progressive = marker in (0xC2, 0xCA)
        elif marker == 0xDA:
            if sampling is None or not segment:
                raise invalid
            if not progressive and segment[0] == len(sampling):
                return 0
            widest = max(h for h, _ in sampling)
            tallest = max(v for _, v in sampling)
            # Two bytes for each stored sample of each channel.
            return 2 * sum(h * v for h, v in sampling) / (widest * tallest)
        position += 2 + length


def _open_photo(data):
    """Open a permitted photo within the limits, without decoding its pixels."""

    photo_format = detect_photo_format(data[:16])
    if photo_format is None:
        raise InvalidPhoto("The uploaded file is not a valid image.")
    if photo_format == "JPEG" and data.count(b"\xff\xda") > MAX_JPEG_SCANS:
        raise InvalidPhoto("The uploaded file is not a valid image.")
    if (
        photo_format == "WEBP"
        and int.from_bytes(data[4:8], "little") + 8 > len(data)
    ):
        raise InvalidPhoto("The uploaded file is not a valid image.")

    image = Image.open(BytesIO(data), formats=(photo_format,))

    width, height = image.size
    if (
        width > MAX_PHOTO_SIDE
        or height > MAX_PHOTO_SIDE
        or width * height > MAX_PHOTO_PIXELS
    ):
        raise InvalidPhoto(
            "Profile photo dimensions must not exceed 4096 px or 16 megapixels."
        )
    if photo_format == "JPEG":
        per_pixel = _jpeg_coefficient_bytes_per_pixel(data)
        if width * height * per_pixel > MAX_JPEG_COEFFICIENT_BYTES:
            limit = MAX_JPEG_COEFFICIENT_BYTES / per_pixel / 1_000_000
            # Rounded down, so that a photo of the size named here is accepted.
            limit = int(limit * 100) / 100
            raise InvalidPhoto(
                f"Progressive JPG photos of this type must not exceed {limit:g} "
                "megapixels. Upload a smaller photo, or save it as a standard JPG."
            )
    if photo_format == "WEBP" and width * height > MAX_WEBP_PIXELS:
        raise InvalidPhoto(
            f"WebP photos must not exceed {MAX_WEBP_PIXELS / 1_000_000:g} megapixels. "
            "Upload a smaller photo, or a JPG."
        )

    # Pillow reports a JPEG holding several pictures, as some phones write, as
    # MPO. Only its first picture is decoded, so it is an ordinary photo here.
    if image.format != "MPO" and getattr(image, "is_animated", False):
        raise InvalidPhoto("Animated images are not supported. Upload a still photo.")
    return image


def _srgb_transform(icc_profile, mode):
    """A transform from the photo's own colours to sRGB, or ``None``."""

    if not icc_profile or len(icc_profile) > MAX_ICC_BYTES:
        return None
    try:
        return ImageCms.buildTransform(
            ImageCms.ImageCmsProfile(BytesIO(icc_profile)),
            ImageCms.createProfile("sRGB"),
            mode,
            "RGB",
        )
    except Exception as exc:
        # A damaged or mismatched profile only costs colour accuracy.
        logger.info("Ignored unusable colour profile: %s", type(exc).__name__)
        return None


def _shrink_to_rgb(image):
    """Convert to sRGB on white, at reduced size, a strip at a time.

    Converting the whole picture at once would double the memory it needs.
    """

    width, height = image.size
    # Keep at least twice the output size, for the quality of the final resize.
    factor = max(1, max(width, height) // (2 * OUTPUT_SIDE))
    has_alpha = image.has_transparency_data and not image.mode.startswith("I")
    if has_alpha:
        colour_mode = "RGB"
    else:
        colour_mode = image.mode if image.mode in ("L", "CMYK") else "RGB"
    # A grayscale profile does not fit pixels that are expanded to RGB.
    transform = _srgb_transform(image.info.get("icc_profile"), colour_mode)

    result = Image.new("RGB", (-(-width // factor), -(-height // factor)))
    strip_height = factor * max(1, 128 // factor)
    for top in range(0, height, strip_height):
        strip = image.crop((0, top, width, min(top + strip_height, height)))
        alpha = None
        if has_alpha:
            strip = strip.convert("RGBA")
            alpha = strip.getchannel("A")
        elif strip.mode.startswith("I"):
            # 16-bit grayscale, which convert() would clip instead of scale.
            strip = strip.convert("I").point(lambda value: value * (1 / 257))
            strip = strip.convert("L")
        strip = strip.convert(colour_mode)
        if transform is not None:
            strip = ImageCms.applyTransform(strip, transform)
        strip = strip.convert("RGB")
        if alpha is not None:
            flat = Image.new("RGB", strip.size, "white")
            flat.paste(strip, mask=alpha)
            strip = flat
        result.paste(strip.reduce(factor), (0, top // factor))
    return result


def _orientation(image):
    try:
        return image.getexif().get(_ORIENTATION_TAG, 1)
    except Exception:
        return 1


def normalize_photo(data):
    """Return ``data`` re-encoded as a clean JPEG of at most 512 px a side.

    Raises ``InvalidPhoto`` for a file that is not an acceptable photo, and
    ``PhotoProcessingBusy`` when the decoder stays in use for too long.
    """

    if len(data) > MAX_PHOTO_BYTES:
        raise InvalidPhoto("Profile photo must be 2 MB or smaller.")
    if detect_photo_format(data[:16]) is None:
        raise InvalidPhoto("The uploaded file is not a valid image.")

    with photo_decoding():
        image = None
        try:
            image = _open_photo(data)
            # JPEG only: decode at a reduced size that is still large enough.
            # Pillow scales by the side that needs it least, so ask in the
            # photo's own shape or a wide one would be decoded at full size.
            scale = min(1, 2 * OUTPUT_SIDE / max(image.size))
            image.draft(None, tuple(max(1, int(side * scale)) for side in image.size))
            # Before reading the orientation, which for PNG would decode the
            # pixels itself and hide any damage found.
            image.load()
            orientation = _orientation(image)
            picture = _shrink_to_rgb(image)
        except InvalidPhoto:
            raise
        except Exception as exc:
            # Malformed files make the parsers raise many unrelated exception
            # types. All of them mean the same thing here.
            logger.info("Refused unreadable photo: %s", type(exc).__name__)
            raise InvalidPhoto("The uploaded file is not a valid image.") from exc
        finally:
            # Free the pixels before the next photo gets its turn.
            if image is not None:
                image.close()

    picture.thumbnail((OUTPUT_SIDE, OUTPUT_SIDE), Image.Resampling.LANCZOS)
    if orientation in _ORIENTATIONS:
        picture = picture.transpose(_ORIENTATIONS[orientation])
    output = BytesIO()
    # ``picture`` was built from pixels alone, so it has no metadata to write.
    picture.save(output, "JPEG", quality=OUTPUT_QUALITY, optimize=True)
    return output.getvalue()


def is_normalized_photo(data):
    """Whether ``data`` already is a clean photo such as this module writes."""

    if detect_photo_format(data[:16]) != "JPEG" or len(data) > MAX_PHOTO_BYTES:
        return False
    try:
        image = Image.open(BytesIO(data), formats=("JPEG",))
        return (
            image.format == "JPEG"
            and image.mode == "RGB"
            and max(image.size) <= OUTPUT_SIDE
            # Metadata lives in the other application and comment segments.
            and {segment for segment, _ in image.applist} <= {"APP0"}
            # Nothing may follow the end-of-image marker.
            and data.find(b"\xff\xd9") == len(data) - 2
        )
    except Exception:
        return False


def is_generated_photo_name(name):
    """Whether a stored name is random, rather than chosen by the user."""

    return _GENERATED_NAME.fullmatch(Path(name).name) is not None


def make_photo_file(data):
    """Wrap a normalized photo for storage under a random name."""

    return ContentFile(data, name=f"{uuid.uuid4().hex}.jpg")


def normalize_photo_upload(upload):
    """Check ``upload`` and return the clean file to store in its place."""

    if upload.size > MAX_PHOTO_BYTES:
        raise InvalidPhoto("Profile photo must be 2 MB or smaller.")

    content_type = getattr(upload, "content_type", "")
    if content_type not in PHOTO_CONTENT_TYPES.values():
        raise InvalidPhoto("Upload a JPG, PNG, or WebP image.")

    upload.seek(0)
    data = upload.read()
    photo_format = detect_photo_format(data[:16])
    if photo_format is None:
        raise InvalidPhoto("The uploaded file is not a valid image.")
    if PHOTO_CONTENT_TYPES[photo_format] != content_type:
        raise InvalidPhoto("The image contents do not match the declared file type.")
    if Path(upload.name).suffix.lower() not in PHOTO_EXTENSIONS[photo_format]:
        raise InvalidPhoto("The image contents do not match the filename extension.")

    return make_photo_file(normalize_photo(data))
