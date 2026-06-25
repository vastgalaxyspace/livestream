import base64
import os
from io import BytesIO
from PIL import Image, ImageEnhance, ImageFilter, ImageOps


MIN_OCR_WIDTH = int(os.getenv("MIN_OCR_WIDTH", "2200"))
MIN_OCR_HEIGHT = int(os.getenv("MIN_OCR_HEIGHT", "1400"))
MAX_OCR_UPSCALE = float(os.getenv("MAX_OCR_UPSCALE", "4.0"))
MIN_CAPTURE_WIDTH = 300
MIN_CAPTURE_HEIGHT = 200
OCR_AUTOCONTRAST_CUTOFF = float(os.getenv("OCR_AUTOCONTRAST_CUTOFF", "1"))
OCR_CONTRAST = float(os.getenv("OCR_CONTRAST", "1.16"))
OCR_SHARPNESS = float(os.getenv("OCR_SHARPNESS", "1.08"))
OCR_UNSHARP_RADIUS = float(os.getenv("OCR_UNSHARP_RADIUS", "1.1"))
OCR_UNSHARP_PERCENT = int(os.getenv("OCR_UNSHARP_PERCENT", "160"))
OCR_UNSHARP_THRESHOLD = int(os.getenv("OCR_UNSHARP_THRESHOLD", "2"))


def _lanczos_filter():
    return getattr(getattr(Image, "Resampling", Image), "LANCZOS")

def decode_base64_image(base64_str: str) -> Image.Image:
    """Decode a base64 image string (without data:image/...;base64, prefix) to a PIL Image."""
    print("image_utils.py decode_base64_image")
    image_data = base64.b64decode(base64_str)
    return Image.open(BytesIO(image_data))

def save_image(image: Image.Image, path: str) -> None:
    """Save a PIL Image to disk at the given path."""
    image.save(path) 


def is_too_small_for_ocr(image: Image.Image) -> bool:
    """Return True for placeholder/thumbnail captures that should not be posted."""
    return image.width < MIN_CAPTURE_WIDTH or image.height < MIN_CAPTURE_HEIGHT


def prepare_image_for_ocr(image: Image.Image) -> Image.Image:
    """Upscale and sharpen screenshots before OCR while keeping the source readable."""
    if image.mode != "RGB":
        image = image.convert("RGB")
    else:
        image = image.copy()

    width, height = image.size
    if width <= 0 or height <= 0:
        return image

    scale = max(MIN_OCR_WIDTH / width, MIN_OCR_HEIGHT / height, 1.0)
    scale = min(scale, MAX_OCR_UPSCALE)
    if scale > 1.0:
        new_size = (round(width * scale), round(height * scale))
        image = image.resize(new_size, _lanczos_filter())

    image = ImageOps.autocontrast(image, cutoff=OCR_AUTOCONTRAST_CUTOFF)
    image = ImageEnhance.Contrast(image).enhance(OCR_CONTRAST)
    image = ImageEnhance.Sharpness(image).enhance(OCR_SHARPNESS)
    image = image.filter(
        ImageFilter.UnsharpMask(
            radius=OCR_UNSHARP_RADIUS,
            percent=OCR_UNSHARP_PERCENT,
            threshold=OCR_UNSHARP_THRESHOLD,
        )
    )
    return image
