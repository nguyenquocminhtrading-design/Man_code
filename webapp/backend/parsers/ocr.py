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


def _ocr_pass(image: Image.Image, dpi: int, language: str) -> tuple[str, float]:
    try:
        result: dict[str, Any] = pytesseract.image_to_data(
            image,
            lang=language,
            config=f"--dpi {dpi} --psm 6",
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


def _at_dpi(image: Image.Image, dpi: int) -> Image.Image:
    source = ImageOps.exif_transpose(image).convert("RGB")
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


def ocr_image(image: Image.Image, retry_dpi: bool = True) -> tuple[str, int, float]:
    language = _configure_tesseract()
    source = ImageOps.exif_transpose(image).convert("RGB")
    text, confidence = _ocr_pass(_at_dpi(source, 300), 300, language)
    has_low_confidence = len("".join(text.split())) < 20 or confidence < 40.0
    if retry_dpi and has_low_confidence:
        retry_text, retry_confidence = _ocr_pass(_at_dpi(source, 350), 350, language)
        if len("".join(retry_text.split())) > len("".join(text.split())) or retry_confidence > confidence:
            text, confidence = retry_text, retry_confidence
            return text, 350, confidence
        return text, 300, confidence
    return text, 300, confidence
