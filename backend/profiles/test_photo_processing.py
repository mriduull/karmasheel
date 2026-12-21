"""What normalizing a photo removes and keeps, and the decoding lock."""

import multiprocessing
import os
import random
import re
import subprocess
import sys
import tempfile
import threading
import time
from io import BytesIO
from pathlib import Path
from unittest import skipIf, skipUnless
from unittest.mock import patch

from django.conf import settings
from django.test import SimpleTestCase
from PIL import Image, ImageCms, PngImagePlugin

from . import photos
from .photos import (
    InvalidPhoto,
    PhotoProcessingBusy,
    is_generated_photo_name,
    is_normalized_photo,
    make_photo_file,
    normalize_photo,
    photo_decoding,
)

SECRET = "PRIVATE-MARKER"


def encode(image, image_format, **options):
    buffer = BytesIO()
    image.save(buffer, format=image_format, **options)
    return buffer.getvalue()


def decode(data):
    image = Image.open(BytesIO(data))
    image.load()
    return image


def progressive(size, subsampling, color="navy"):
    """``None`` as subsampling makes a CMYK photo, which has four channels."""

    if subsampling is None:
        return encode(Image.new("CMYK", size, (200, 150, 0, 60)), "JPEG", progressive=True)
    return encode(
        Image.new("RGB", size, color), "JPEG", progressive=True, subsampling=subsampling
    )


def private_exif():
    exif = Image.Exif()
    exif[0x010E] = SECRET
    exif[0x0110] = SECRET
    gps = exif.get_ifd(0x8825)
    gps[1], gps[2] = "N", (27.0, 43.0, 1.92)
    gps[3], gps[4] = "E", (85.0, 19.0, 26.4)
    return exif


class NormalizationTests(SimpleTestCase):
    def assert_colour(self, actual, expected, tolerance=6):
        for got, wanted in zip(actual, expected, strict=True):
            self.assertAlmostEqual(got, wanted, delta=tolerance, msg=(actual, expected))

    def test_private_metadata_is_removed(self):
        image = Image.effect_noise((900, 600), 60).convert("RGB")
        profile = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
        xmp = f'<x:xmpmeta xmlns:x="adobe:ns:meta/">{SECRET}</x:xmpmeta>'.encode()
        text = PngImagePlugin.PngInfo()
        text.add_text("Comment", SECRET)
        text.add_itxt("XML:com.adobe.xmp", xmp.decode())
        marker = SECRET.encode()
        originals = {
            "jpeg": encode(
                image,
                "JPEG",
                exif=private_exif(),
                xmp=xmp,
                icc_profile=profile,
                comment=marker,
            )
            + marker,
            "png": encode(
                image, "PNG", exif=private_exif(), pnginfo=text, icc_profile=profile
            ),
            "webp": encode(
                image, "WEBP", exif=private_exif(), xmp=xmp, icc_profile=profile
            ),
        }
        for label, original in originals.items():
            with self.subTest(label):
                self.assertIn(marker, original)
                self.assertTrue(decode(original).getexif().get_ifd(0x8825))

                data = normalize_photo(original)

                self.assertNotIn(marker, data)
                clean = decode(data)
                self.assertFalse(clean.getexif())
                self.assertFalse(clean.getexif().get_ifd(0x8825))
                self.assertLessEqual(
                    set(clean.info),
                    {"jfif", "jfif_version", "jfif_unit", "jfif_density"},
                )
                self.assertTrue(is_normalized_photo(data))

    def test_every_orientation_is_corrected(self):
        upright = Image.new("RGB", (1600, 800), "white")
        upright.paste("red", (0, 0, 400, 400))
        transpose = Image.Transpose
        # How a camera would store the picture for each orientation value.
        stored_as = {
            1: None,
            2: transpose.FLIP_LEFT_RIGHT,
            3: transpose.ROTATE_180,
            4: transpose.FLIP_TOP_BOTTOM,
            5: transpose.TRANSPOSE,
            6: transpose.ROTATE_90,
            7: transpose.TRANSVERSE,
            8: transpose.ROTATE_270,
        }
        for value, operation in stored_as.items():
            for image_format in ("JPEG", "PNG", "WEBP"):
                with self.subTest(value=value, image_format=image_format):
                    stored = upright if operation is None else upright.transpose(operation)
                    exif = Image.Exif()
                    exif[0x0112] = value
                    clean = decode(
                        normalize_photo(encode(stored, image_format, exif=exif))
                    )
                    self.assertEqual(clean.size, (512, 256))
                    self.assert_colour(clean.getpixel((40, 40)), (255, 0, 0))
                    for corner in ((470, 40), (40, 215), (470, 215)):
                        self.assert_colour(clean.getpixel(corner), (255, 255, 255))

    def test_size_and_aspect_ratio(self):
        cases = {
            (4000, 4000): (512, 512),
            (4096, 3072): (512, 384),
            (1000, 3000): (171, 512),
            (513, 513): (512, 512),
            # Never enlarged.
            (512, 512): (512, 512),
            (300, 200): (300, 200),
            (1, 1): (1, 1),
            # Extreme shapes keep at least one pixel.
            (4096, 1): (512, 1),
        }
        for size, expected in cases.items():
            for image_format in ("JPEG", "PNG"):
                with self.subTest(size=size, image_format=image_format):
                    data = encode(Image.new("RGB", size, "navy"), image_format)
                    self.assertEqual(decode(normalize_photo(data)).size, expected)

    def test_nothing_is_cropped_or_shifted(self):
        # Odd sizes make the last strip and column incomplete.
        image = Image.new("RGB", (3001, 2003), "white")
        for box in ((0, 0), (2701, 0), (0, 1803), (2701, 1803)):
            image.paste("blue", (*box, box[0] + 300, box[1] + 200))
        clean = decode(normalize_photo(encode(image, "PNG")))
        self.assertEqual(clean.size, (512, 342))
        for corner in ((15, 10), (496, 10), (15, 331), (496, 331)):
            self.assert_colour(clean.getpixel(corner), (0, 0, 255), 10)
        self.assert_colour(clean.getpixel((256, 171)), (255, 255, 255))

    def test_transparency_becomes_white(self):
        rgba = Image.new("RGBA", (1200, 1200), (0, 0, 0, 0))
        rgba.paste((200, 0, 0, 255), (0, 0, 600, 1200))
        grey_alpha = Image.new("LA", (1200, 1200), (0, 0))
        grey_alpha.paste((100, 255), (0, 0, 600, 1200))
        palette = Image.new("P", (1200, 1200), 1)
        palette.putpalette([200, 0, 0, 0, 0, 0])
        palette.paste(0, (0, 0, 600, 1200))
        half = Image.new("RGBA", (1200, 1200), (0, 0, 0, 128))
        cases = {
            "rgba png": (encode(rgba, "PNG"), (200, 0, 0), (255,) * 3),
            "rgba webp": (encode(rgba, "WEBP", lossless=True), (200, 0, 0), (255,) * 3),
            "grey png": (encode(grey_alpha, "PNG"), (100,) * 3, (255,) * 3),
            "palette png": (
                encode(palette, "PNG", transparency=1),
                (200, 0, 0),
                (255,) * 3,
            ),
            "half transparent": (encode(half, "PNG"), (127,) * 3, (127,) * 3),
        }
        for label, (data, left, right) in cases.items():
            with self.subTest(label):
                clean = decode(normalize_photo(data))
                self.assertEqual(clean.mode, "RGB")
                self.assert_colour(clean.getpixel((100, 256)), left)
                self.assert_colour(clean.getpixel((400, 256)), right)

    def test_colours_are_kept(self):
        grey16 = Image.new("I;16", (600, 600), 32896)
        cases = {
            "rgb": (Image.new("RGB", (600, 600), (10, 120, 200)), (10, 120, 200)),
            "grey": (Image.new("L", (600, 600), 90), (90, 90, 90)),
            "16-bit grey": (grey16, (128, 128, 128)),
            "black and white": (Image.new("1", (600, 600), 1), (255, 255, 255)),
        }
        for label, (image, expected) in cases.items():
            with self.subTest(label):
                clean = decode(normalize_photo(encode(image, "PNG")))
                self.assert_colour(clean.getpixel((300, 300)), expected)

        cmyk = Image.new("CMYK", (600, 600), (0, 255, 255, 0))
        clean = decode(normalize_photo(encode(cmyk, "JPEG")))
        self.assert_colour(clean.getpixel((300, 300)), (255, 0, 0), 12)

    def test_other_colour_spaces_become_srgb(self):
        # A profile whose red and blue are swapped shows whether it is applied.
        srgb = bytearray(
            ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
        )
        red, blue = srgb.index(b"rXYZ", 128), srgb.index(b"bXYZ", 128)
        srgb[red : red + 4], srgb[blue : blue + 4] = b"bXYZ", b"rXYZ"
        image = Image.new("RGB", (700, 700), (220, 30, 30))
        for image_format in ("PNG", "JPEG"):
            with self.subTest(image_format):
                data = encode(image, image_format, icc_profile=bytes(srgb))
                got = decode(normalize_photo(data)).getpixel((300, 300))
                self.assertGreater(got[2], got[0] + 100, got)

    def test_unusable_colour_profiles_are_ignored(self):
        image = Image.new("RGB", (600, 600), (10, 120, 200))
        for label, profile in {
            "junk": b"not a profile" * 20,
            "too large": b"\x00" * (photos.MAX_ICC_BYTES + 1),
        }.items():
            with self.subTest(label):
                data = encode(image, "JPEG", quality=95, icc_profile=profile)
                clean = decode(normalize_photo(data))
                self.assert_colour(clean.getpixel((300, 300)), (10, 120, 200))

    def test_damaged_photos_are_refused_or_stored_as_valid_photos(self):
        # Decoders cannot notice all damage, but the result must be a real JPEG.
        source = Image.effect_noise((400, 300), 60).convert("RGB")
        chooser = random.Random(1)
        refused = 0
        for image_format in ("JPEG", "PNG", "WEBP"):
            original = encode(source, image_format)
            for _ in range(25):
                damaged = bytearray(original)
                start = chooser.randrange(16, len(damaged) - 32)
                damaged[start : start + 32] = chooser.randbytes(32)
                try:
                    data = normalize_photo(bytes(damaged))
                except InvalidPhoto:
                    refused += 1
                else:
                    self.assertTrue(is_normalized_photo(data))
        self.assertGreater(refused, 0)

    def test_normalized_photos_are_recognized(self):
        data = normalize_photo(encode(Image.new("RGB", (800, 600), "navy"), "JPEG"))
        self.assertTrue(is_normalized_photo(data))
        small = Image.new("RGB", (100, 100))
        for label, other in {
            "trailing data": data + b"x",
            "exif": encode(small, "JPEG", exif=private_exif()),
            "comment": encode(small, "JPEG", comment=b"hello"),
            "too large": encode(Image.new("RGB", (513, 10)), "JPEG"),
            "png": encode(small, "PNG"),
            "empty": b"",
        }.items():
            with self.subTest(label):
                self.assertFalse(is_normalized_photo(other))

    def test_names_are_random(self):
        names = {make_photo_file(b"").name for _ in range(5)}
        self.assertEqual(len(names), 5)
        self.assertTrue(all(map(is_generated_photo_name, names)))
        self.assertFalse(is_generated_photo_name("Ramesh_home.jpg"))


class HeavyJpegTests(SimpleTestCase):
    """JPEG types that need much more memory than their size suggests."""

    def assert_refused_before_decoding(self, data, message):
        with patch("PIL.ImageFile.ImageFile.load", side_effect=AssertionError) as load:
            with self.assertRaisesMessage(InvalidPhoto, message):
                normalize_photo(data)
        load.assert_not_called()

    def test_limits_of_progressive_photos(self):
        cases = (
            # subsampling, largest accepted, smallest refused, megapixels named
            ("4:4:4", 0, (3000, 3000), (3001, 3000), "9"),
            ("4:2:2", 1, (4000, 3375), (4000, 3376), "13.5"),
            ("cmyk", None, (3000, 2250), (3000, 2251), "6.75"),
        )
        for label, subsampling, accepted, refused, limit in cases:
            with self.subTest(label):
                clean = normalize_photo(progressive(accepted, subsampling))
                self.assertTrue(is_normalized_photo(clean))
                self.assert_refused_before_decoding(
                    progressive(refused, subsampling),
                    f"must not exceed {limit} megapixels",
                )

    def test_ordinary_photos_keep_the_16_megapixel_limit(self):
        full = Image.new("RGB", (4000, 4000), "navy")
        cases = {
            "progressive 4:2:0": progressive((4000, 4000), 2),
            "progressive grey": encode(full.convert("L"), "JPEG", progressive=True),
            "standard 4:4:4": encode(full, "JPEG", subsampling=0),
            "standard cmyk": encode(full.convert("CMYK"), "JPEG"),
        }
        for label, data in cases.items():
            with self.subTest(label):
                self.assertEqual(decode(normalize_photo(data)).size, (512, 512))

    def test_standard_photo_with_separate_channel_scans_is_limited_too(self):
        # The decoder decides from the first scan, so naming one channel there
        # is enough. The size check must not rely on the progressive marker.
        def split(size):
            data = encode(Image.new("RGB", size, "navy"), "JPEG", subsampling=0)
            start = data.index(b"\xff\xda")
            return data[:start] + b"\xff\xda\x00\x08\x01\x01\x00\x00\x3f\x00" + data[start:]

        self.assertEqual(photos._jpeg_coefficient_bytes_per_pixel(split((16, 16))), 6)
        self.assert_refused_before_decoding(
            split((3001, 3000)), "must not exceed 9 megapixels"
        )

    def test_picture_inside_the_metadata_is_not_mistaken_for_the_photo(self):
        # A camera's preview picture comes before the real frame header.
        preview = progressive((3001, 3000), 0)[:30_000]
        exif = Image.Exif()
        exif[0x010E] = preview.decode("latin-1")
        data = encode(Image.new("RGB", (800, 600), "navy"), "JPEG", exif=exif)
        self.assertEqual(photos._jpeg_coefficient_bytes_per_pixel(data), 0)
        self.assertEqual(decode(normalize_photo(data)).size, (512, 384))

    def test_malformed_headers_are_refused(self):
        data = progressive((64, 64), 0)
        frame = data.index(b"\xff\xc2")
        scan = data.index(b"\xff\xda")
        frame_end = frame + 2 + int.from_bytes(data[frame + 2 : frame + 4], "big")

        def changed(offset, value):
            return data[:offset] + bytes([value]) + data[offset + 1 :]

        cases = {
            "nothing after the start": data[:3],
            "ends before the frame": data[:frame],
            "ends inside the frame": data[: frame + 8],
            "ends before the scan": data[:scan],
            "no frame": data[:frame] + data[frame_end:],
            "two frames": data[:frame_end] + data[frame:],
            "no channels": changed(frame + 9, 0),
            "too many channels": changed(frame + 9, 200),
            "wrong channel count": changed(frame + 9, 1),
            "zero sampling": changed(frame + 11, 0),
            "excessive sampling": changed(frame + 11, 0xFF),
            "segment longer than the file": data[: scan + 2] + b"\xff\xff" + data[scan + 4 :],
            "segment length too short": data[: frame + 2] + b"\x00\x01" + data[frame + 4 :],
            "junk between segments": data[:frame] + b"junk" + data[frame:],
            "stuffed byte as a marker": data[:2] + b"\xff\x00\x00\x04ab" + data[2:],
            "end marker first": data[:2] + b"\xff\xd9" + data[2:],
        }
        for label, broken in cases.items():
            with self.subTest(label):
                self.assert_refused_before_decoding(broken, "not a valid image")

    def test_fill_bytes_before_a_marker_are_allowed(self):
        data = progressive((64, 64), 2)
        frame = data.index(b"\xff\xc2")
        padded = data[:frame] + b"\xff\xff\xff" + data[frame:]
        self.assertTrue(is_normalized_photo(normalize_photo(padded)))

    def test_every_size_and_type_a_phone_or_tool_writes_is_accepted(self):
        for size in ((4032, 3024), (3024, 4032), (3840, 2160), (4096, 1000), (1, 4096)):
            for is_progressive in (False, True):
                with self.subTest(size=size, progressive=is_progressive):
                    data = encode(
                        Image.new("RGB", size, "navy"), "JPEG", progressive=is_progressive
                    )
                    clean = decode(normalize_photo(data))
                    self.assertEqual(max(clean.size), 512)
                    self.assertAlmostEqual(
                        clean.width / 512, size[0] / max(size), delta=0.004
                    )


def hold_lock(folder, ready, seconds):
    tempfile.tempdir = folder
    with photo_decoding():
        ready.set()
        time.sleep(seconds)


def count_decodes(folder, now, highest, finished):
    tempfile.tempdir = folder

    def work():
        with photo_decoding():
            with now.get_lock():
                now.value += 1
                highest.value = max(highest.value, now.value)
            time.sleep(0.02)
            with now.get_lock():
                now.value -= 1
        with finished.get_lock():
            finished.value += 1

    threads = [threading.Thread(target=work) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()


@skipIf(photos.fcntl is None, "This platform has no lock shared by processes")
class DecodingLockTests(SimpleTestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name
        temporary = patch("tempfile.tempdir", self.folder)
        temporary.start()
        self.addCleanup(temporary.stop)
        # Spawned processes share nothing with this one, like Gunicorn workers.
        self.processes = multiprocessing.get_context("spawn")

    def start(self, target, *args):
        process = self.processes.Process(target=target, args=(self.folder, *args))
        process.start()
        self.addCleanup(process.join, 10)
        self.addCleanup(process.kill)
        return process

    def test_one_decode_at_a_time_across_processes_and_threads(self):
        now, highest, finished = (self.processes.Value("i", 0) for _ in range(3))
        workers = [
            self.start(count_decodes, now, highest, finished) for _ in range(2)
        ]
        for worker in workers:
            worker.join(60)
        self.assertEqual(finished.value, 8)
        self.assertEqual(highest.value, 1)

    def test_waiting_is_bounded_and_a_killed_holder_releases_the_lock(self):
        ready = self.processes.Event()
        holder = self.start(hold_lock, ready, 60)
        self.assertTrue(ready.wait(60))

        started = time.monotonic()
        with self.assertRaises(PhotoProcessingBusy), photo_decoding(timeout=0.3):
            self.fail("The lock was taken twice")
        waited = time.monotonic() - started
        self.assertGreaterEqual(waited, 0.3)
        self.assertLess(waited, 2)

        holder.kill()
        holder.join(10)
        with photo_decoding(timeout=1):
            pass

    def test_lock_is_released_after_a_refused_photo(self):
        with self.assertRaises(InvalidPhoto):
            normalize_photo(b"\x89PNG\r\n\x1a\n" + b"junk" * 20)
        with photo_decoding(timeout=0):
            pass

    def test_a_planted_link_is_not_followed(self):
        target = Path(self.folder) / "target"
        photos._lock_path().symlink_to(target)
        with self.assertRaises(OSError), photo_decoding():
            pass
        self.assertFalse(target.exists())


class PortableLockTests(SimpleTestCase):
    def test_threads_are_limited_where_file_locks_are_missing(self):
        with patch.object(photos, "fcntl", None), photo_decoding():
            with self.assertRaises(PhotoProcessingBusy), photo_decoding(timeout=0.1):
                self.fail("The lock was taken twice")
        with patch.object(photos, "fcntl", None), photo_decoding(timeout=0):
            pass


MEMORY_PROBE = """
import re, sys
from profiles.photos import normalize_photo
from PIL import Image, ImageCms, JpegImagePlugin, PngImagePlugin, WebPImagePlugin
data = open(sys.argv[1], "rb").read()
def status(key):
    return int(re.search(key + r":\\s+(\\d+)", open("/proc/self/status").read())[1])
before = status("VmRSS")
open("/proc/self/clear_refs", "w").write("5")
normalize_photo(data)
print((status("VmHWM") - before) // 1024)
"""


@skipUnless(sys.platform == "linux", "Reads Linux process memory counters")
class DecodingMemoryTests(SimpleTestCase):
    """The largest accepted photos, each in a fresh process."""

    LIMIT_MB = 80

    def test_peak_memory_at_the_limits(self):
        full = Image.new("RGB", (4000, 4000), "navy")
        webp = Image.new("RGB", (2000, 2000), "navy")
        cases = {
            "jpeg": encode(full, "JPEG"),
            "progressive 4:2:0 jpeg": encode(full, "JPEG", progressive=True),
            "progressive 4:2:2 jpeg": progressive((4090, 3300), 1),
            "progressive 4:4:4 jpeg": progressive((3464, 2598), 0),
            "progressive cmyk jpeg": progressive((3000, 2250), None),
            # Just too small to be decoded at half size.
            "unscaled cmyk jpeg": progressive((2047, 2047), None),
            # A wide photo is scaled by its long side.
            "wide cmyk jpeg": progressive((4096, 1647), None),
            "png": encode(full, "PNG", compress_level=1),
            "transparent png": encode(full.convert("RGBA"), "PNG", compress_level=1),
            "palette png": encode(full.convert("P"), "PNG", compress_level=1),
            "webp": encode(webp, "WEBP", method=0),
            "transparent webp": encode(webp.convert("RGBA"), "WEBP", method=0),
        }
        for label, data in cases.items():
            with self.subTest(label):
                self.assertLessEqual(self.peak_memory(data), self.LIMIT_MB)

    def peak_memory(self, data):
        with tempfile.NamedTemporaryFile() as file:
            file.write(data)
            file.flush()
            output = subprocess.run(
                [sys.executable, "-c", MEMORY_PROBE, file.name],
                cwd=settings.BASE_DIR,
                env={**os.environ, "PYTHONPATH": str(settings.BASE_DIR)},
                capture_output=True,
                text=True,
                check=True,
            ).stdout
        self.assertTrue(re.fullmatch(r"\d+\n", output), output)
        return int(output)
