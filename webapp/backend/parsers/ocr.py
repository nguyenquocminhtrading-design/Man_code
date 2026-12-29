"""Local OCR helpers for scanned export documents."""
from __future__ import annotations

import os
import shutil
from functools import lru_cache
from pathlib import Path
from typing import Any

import pytesseract
from PIL import Image, ImageOps
from pytesseract import Output


class OCRUnavailableError(RuntimeError):
    """Raised when the local Tesseract engine or requested language data is missing."""


@lru_cache(maxsize=1)
def _configure_tesseract() -> str:
    configured_path = os.environ.get("DOF_TESSERACT_CMD")
    candidates = [configured_path] if configured_path else []
    if not configured_path:
        discovered = shutil.which("tesseract")
        if discovered:
            candidates.append(discovered)
        candidates.extend(
            [
                r"C:\Program Files\Tesseract-OCR\tesseract.exe",
                r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
                str(Path.home() / "AppData" / "Local" / "Programs" / "Tesseract-OCR" / "tesseract.exe"),
            ]
        )

    executable = next((path for path in candidates if path and Path(path).is_file()), None)
    if not executable:
        raise OCRUnavailableError(
            "Tesseract OCR chưa được cài hoặc chưa có trong PATH. "
            "Cài Tesseract và đặt DOF_TESSERACT_CMD nếu cần."
        )

    pytesseract.pytesseract.tesseract_cmd = executable
    try:
        languages = set(pytesseract.get_languages(config=""))
    except pytesseract.TesseractNotFoundError as exc:
        raise OCRUnavailableError("Tesseract OCR không chạy được từ đường dẫn đã cấu hình.") from exc
    except pytesseract.TesseractError as exc:
        raise OCRUnavailableError(f"Không đọc được language data của Tesseract: {exc}") from exc
    requested_languages = [
        language.strip()
        for language in os.environ.get("DOF_OCR_LANG", "eng").split("+")
        if language.strip()
    ]
    missing_languages = [language for language in requested_languages if language not in languages]
    if missing_languages:
        raise OCRUnavailableError(
            "Thiếu dữ liệu ngôn ngữ Tesseract: "
            + ", ".join(missing_languages)
            + ". Cài traineddata tương ứng hoặc cấu hình DOF_OCR_LANG."
        )
    return "+".join(requested_languages)


def _ocr_pass(
    image: Image.Image, dpi: int, language: str, psm: int = 6
) -> tuple[str, float]:
    try:
        result: dict[str, Any] = pytesseract.image_to_data(
            image,
            lang=language,
            config=f"--dpi {dpi} --psm {psm}",
            output_type=Output.DICT,
        )
    except pytesseract.TesseractNotFoundError as exc:
        raise OCRUnavailableError("Không khởi chạy được Tesseract OCR.") from exc
    except pytesseract.TesseractError as exc:
        raise OCRUnavailableError(f"Tesseract OCR gặp lỗi: {exc}") from exc
    lines: dict[tuple[str, str, str, str], list[str]] = {}
    confidences: list[float] = []
    for index, word in enumerate(result["text"]):
        token = str(word).strip()
        if not token:
            continue
        line_key = (
            str(result["page_num"][index]),
            str(result["block_num"][index]),
            str(result["par_num"][index]),
            str(result["line_num"][index]),
        )
        lines.setdefault(line_key, []).append(token)
        try:
            confidence = float(result["conf"][index])
        except (TypeError, ValueError):
            continue
        if confidence >= 0:
            confidences.append(confidence)

    text = "\n".join(" ".join(words) for words in lines.values())
    confidence = sum(confidences) / len(confidences) if confidences else 0.0
    return text, confidence


def _at_dpi(
    image: Image.Image, dpi: int, source_dpi_override: float | None = None
) -> Image.Image:
    source = ImageOps.exif_transpose(image).convert("RGB")
    if source_dpi_override is not None and source_dpi_override > 0:
        source_dpi = float(source_dpi_override)
    else:
        image_dpi = source.info.get("dpi", (300, 300))
        try:
            source_dpi = float(image_dpi[0]) if image_dpi else 300.0
        except (TypeError, ValueError, IndexError):
            source_dpi = 300.0
        if source_dpi <= 0:
            source_dpi = 300.0

    scale = dpi / source_dpi
    if scale <= 1.0 or scale > 2.0:
        return source
    width = max(1, round(source.width * scale))
    height = max(1, round(source.height * scale))
    return source.resize((width, height), Image.Resampling.LANCZOS)


def ocr_image(
    image: Image.Image,
    retry_dpi: bool = True,
    psm: int = 6,
    source_dpi: float | None = None,
) -> tuple[str, int, float]:
    language = _configure_tesseract()
    source = ImageOps.exif_transpose(image).convert("RGB")
    text, confidence = _ocr_pass(
        _at_dpi(source, 300, source_dpi), 300, language, psm
    )
    has_low_confidence = len("".join(text.split())) < 20 or confidence < 62.0
    if retry_dpi and has_low_confidence:
        retry_text, retry_confidence = _ocr_pass(
            _at_dpi(source, 350, source_dpi), 350, language, psm
        )
        if len("".join(retry_text.split())) > len("".join(text.split())) or retry_confidence > confidence:
            text, confidence = retry_text, retry_confidence
            return text, 350, confidence
        return text, 300, confidence
    return text, 300, confidence


def ocr_image_layout(
    image: Image.Image, dpi: int = 350, psm: int = 4
) -> tuple[str, float]:
    """OCR an image that is already rendered at ``dpi`` (no resampling)."""
    language = _configure_tesseract()
    source = ImageOps.exif_transpose(image).convert("RGB")
    return _ocr_pass(source, dpi, language, psm)


def ocr_image_boxes(
    image: Image.Image,
    dpi: int = 350,
    psm: int = 4,
    source_dpi: float | None = None,
) -> dict[str, Any]:
    """Run local OCR and return normalized word boxes grouped into lines."""
    language = _configure_tesseract()
    prepared = _at_dpi(image, dpi, source_dpi)
    result: dict[str, Any] = pytesseract.image_to_data(
        prepared,
        lang=language,
        config=f"--dpi {dpi} --psm {psm}",
        output_type=Output.DICT,
    )
    width = max(1, prepared.width)
    height = max(1, prepared.height)
    grouped: dict[tuple[int, int, int, int], list[dict[str, Any]]] = {}
    for index, raw_word in enumerate(result["text"]):
        token = str(raw_word).strip()
        if not token:
            continue
        try:
            confidence = float(result["conf"][index])
        except (TypeError, ValueError):
            confidence = -1.0
        if confidence < 0:
            continue
        left = float(result["left"][index] or 0)
        top = float(result["top"][index] or 0)
        word_width = float(result["width"][index] or 0)
        word_height = float(result["height"][index] or 0)
        if word_width <= 0 or word_height <= 0:
            continue
        key = (
            int(result["page_num"][index]),
            int(result["block_num"][index]),
            int(result["par_num"][index]),
            int(result["line_num"][index]),
        )
        grouped.setdefault(key, []).append(
            {
                "text": token,
                "x0": round(max(0.0, left / width), 5),
                "y0": round(max(0.0, top / height), 5),
                "x1": round(min(1.0, (left + word_width) / width), 5),
                "y1": round(min(1.0, (top + word_height) / height), 5),
            }
        )
    lines = [
        {
            "text": " ".join(word["text"] for word in words),
            "words": words,
        }
        for words in grouped.values()
        if words
    ]
    return {
        "width": width,
        "height": height,
        "lines": lines,
    }
