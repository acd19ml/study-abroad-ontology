"""OCR 适配（files.md 第 3 节、Q-239）：真实引擎（RapidOCR 小模型，随包自带，不联网），虚构样本。
清晰、分辨率够的图读出文字；分辨率不够的图判为读不准（返回 None），兜底链转下一步。"""
import io

import pytest

PIL = pytest.importorskip("PIL")
from PIL import Image, ImageDraw, ImageFont  # noqa: E402

from server.files import ocr  # noqa: E402

LINES = ["FICTIONAL SAMPLE NOT A REAL DOCUMENT", "Internship from 01/07/2025 to 31/08/2025", "Weekly reports 12 Rating 7.5"]


def image(width):
    size = width // 40
    img = Image.new("RGB", (width, width * 3 // 4), "white")
    d = ImageDraw.Draw(img)
    for i, line in enumerate(LINES):
        d.text((size, size * (2 + 3 * i)), line, fill="black", font=ImageFont.load_default(size=size))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def test_a_clear_image_is_read():
    text = ocr.RapidOcr().read(image(1600), "image/png")
    assert text is not None
    for word in ("FICTIONAL", "31/08/2025", "7.5"):
        assert word in text.replace(" ", "") or word in text


def test_an_image_below_the_resolution_floor_is_judged_unreliable():
    assert ocr.RapidOcr(min_side=1000).read(image(800), "image/png") is None
