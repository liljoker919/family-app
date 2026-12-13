"""#433 — turning an upload into a screensaver photo.

Every upload is decoded and re-encoded as a plain JPEG, rotated upright and
scaled down. Re-encoding drops EXIF and other metadata, so a photo's GPS
location (often the family's home) and camera details are never stored.
"""

import io

from django.core.files.base import ContentFile
from PIL import Image, ImageOps, UnidentifiedImageError

MAX_PHOTOS = 200  # per family, Family plan
MAX_UPLOAD_BYTES = 15 * 1024 * 1024
MAX_PIXELS = 60_000_000  # refuse decompression bombs before decoding
FULL_SIDE = 1920
THUMB_SIDE = 480
ACCEPTED = "JPEG, PNG, WebP or GIF"


class PhotoError(Exception):
    """Shown to the parent: why one file wasn't added."""


def _jpeg(img, side):
    copy = img.copy()
    copy.thumbnail((side, side), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    copy.save(buf, "JPEG", quality=85, optimize=True, progressive=True)
    return buf.getvalue(), copy.size


def process(upload):
    """(full_jpeg, thumb_jpeg, (width, height)) or PhotoError."""
    name = getattr(upload, "name", "photo")
    if upload.size > MAX_UPLOAD_BYTES:
        raise PhotoError(f"{name} is over {MAX_UPLOAD_BYTES // (1024 * 1024)} MB.")
    try:
        img = Image.open(upload)
        if img.width * img.height > MAX_PIXELS:
            raise PhotoError(f"{name} is too large an image.")
        img.load()
    except PhotoError:
        raise
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError) as exc:
        raise PhotoError(f"{name} isn't a photo we can read. Use {ACCEPTED}.") from exc

    img = ImageOps.exif_transpose(img)
    if img.mode in ("RGBA", "LA", "P"):
        img = img.convert("RGBA")
        background = Image.new("RGB", img.size, (255, 255, 255))
        background.paste(img, mask=img.getchannel("A"))
        img = background
    else:
        img = img.convert("RGB")

    full, size = _jpeg(img, FULL_SIDE)
    thumb, _ = _jpeg(img, THUMB_SIDE)
    return full, thumb, size


def save_photo(account, upload, user):
    from .models import Photo  # noqa: PLC0415

    full, thumb, (width, height) = process(upload)
    photo = Photo(account=account, width=width, height=height, uploaded_by=user)
    photo.image.save("photo.jpg", ContentFile(full), save=False)
    photo.thumbnail.save("thumb.jpg", ContentFile(thumb), save=False)
    photo.save()
    return photo
