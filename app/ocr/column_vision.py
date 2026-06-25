import json
import logging
import os
import tempfile
from pathlib import Path

from PIL import Image

from .vision import extract_kv_from_response, get_full_ocr_response


logger = logging.getLogger(__name__)


def load_expected_columns():
    config_path = Path(__file__).resolve().parents[1] / "config" / "hardcoded_values.json"
    with config_path.open("r", encoding="utf-8") as f:
        raw_columns = json.load(f)
    return {
        int(column): {int(key) for key in keys}
        for column, keys in raw_columns.items()
    }


def make_column_boxes(width, height, column_count=10):
    top = int(os.getenv("OCR_COLUMN_TOP", "35"))
    bottom_ratio = float(os.getenv("OCR_COLUMN_BOTTOM_RATIO", "0.72"))
    side_pad = int(os.getenv("OCR_COLUMN_SIDE_PAD", "8"))
    bottom = int(height * bottom_ratio)
    column_width = width / column_count

    boxes = []
    for index in range(column_count):
        left = round(index * column_width)
        right = round((index + 1) * column_width)
        boxes.append((max(0, left + side_pad), top, min(width, right - side_pad), bottom))
    return boxes


def extract_kv_with_column_split(image_path, timeout=90.0):
    """
    Use full-image Google Vision OCR as the fast path. Only run extra column OCR
    for columns where the expected keys are missing from the full-image result.
    """
    full_response = get_full_ocr_response(image_path, timeout=timeout)
    merged = extract_kv_from_response(full_response)

    expected_columns = load_expected_columns()
    min_column_ratio = float(os.getenv("OCR_COLUMN_MIN_RATIO", "0.90"))
    full_skip_ratio = float(os.getenv("OCR_FULL_SKIP_COLUMN_RATIO", "0.95"))
    expected_total = sum(len(keys) for keys in expected_columns.values())
    full_found_total = sum(1 for keys in expected_columns.values() for key in keys if key in merged)
    full_ratio = full_found_total / expected_total if expected_total else 1.0

    if full_ratio >= full_skip_ratio:
        logger.info(
            "[OCR] Full-image OCR accepted for %s: %s/%s expected keys (%.1f%%). "
            "Skipping column OCR for speed.",
            image_path,
            full_found_total,
            expected_total,
            full_ratio * 100,
        )
        return merged

    image = Image.open(image_path).convert("RGB")
    boxes = make_column_boxes(image.width, image.height)

    accepted_by_column = {}
    with tempfile.TemporaryDirectory(prefix="clevguard_ocr_columns_") as tmp_dir:
        tmp_path = Path(tmp_dir)
        for column_index, box in enumerate(boxes, start=1):
            expected_keys = expected_columns.get(column_index, set())
            if not expected_keys:
                continue

            column_found = sum(1 for key in expected_keys if key in merged)
            column_ratio = column_found / len(expected_keys)
            if column_ratio >= min_column_ratio:
                continue

            crop_path = tmp_path / f"column_{column_index:02d}.png"
            image.crop(box).save(crop_path)

            try:
                response = get_full_ocr_response(str(crop_path), timeout=timeout)
                crop_kv = extract_kv_from_response(response)
            except Exception as exc:
                logger.warning(
                    "Column OCR failed for column %s on %s: %s",
                    column_index,
                    image_path,
                    exc,
                )
                continue

            accepted = {
                key: value
                for key, value in crop_kv.items()
                if key in expected_keys
            }
            if accepted:
                accepted_by_column[column_index] = len(accepted)
                merged.update(accepted)

    logger.info(
        "[OCR] Combined full-image and column OCR for %s: %s pairs, column accepts=%s",
        image_path,
        len(merged),
        accepted_by_column,
    )
    return merged
