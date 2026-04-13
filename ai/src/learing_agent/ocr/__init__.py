"""OCR utilities for image text extraction."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from learing_agent.config import Settings


def extract_text_from_image(image_path: Path) -> str:
    """Extract text from image using OCR (Tesseract)."""
    try:
        from PIL import Image
        import pytesseract
        
        img = Image.open(image_path)
        text = pytesseract.image_to_string(img)
        return text.strip()
    except ImportError:
        # OCR modules not installed
        return f"[OCR not available for {image_path.name}]"
    except Exception as e:
        return f"[OCR error: {str(e)}]"


def ocr_health_check(settings: "Settings") -> dict[str, Any]:
    """Check if OCR (Tesseract + pytesseract) is available."""
    try:
        import pytesseract
        from PIL import Image
        
        return {
            "pytesseract_available": True,
            "pillow_available": True,
            "ocr_enabled": settings.ocr_enabled,
            "ocr_tesseract_cmd": str(settings.ocr_tesseract_cmd) if settings.ocr_tesseract_cmd else "auto",
            "message": "OCR dependencies are available",
        }
    except ImportError as e:
        return {
            "pytesseract_available": False,
            "pillow_available": False,
            "ocr_enabled": settings.ocr_enabled,
            "message": f"OCR modules not installed: {str(e)}",
        }


__all__ = ["extract_text_from_image", "ocr_health_check"]
