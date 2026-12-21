"""OCR 适配（files.md 第 3 节、Q-239）：真实引擎（RapidOCR 小模型，随包自带，不联网），虚构样本。
清晰的图读出文字；字太小（检测到的行高中位数不足门槛，低分辨率扫描件即如此）判为读不准（返回 None），兜底链转下一步。
页面尺寸不作门槛：只有几行字的宽条图片短边很小，字却清楚。"""
import io

import pytest

PIL = pytest.importorskip("PIL")
from PIL import Image, ImageDraw, ImageFont  # noqa: E402

from server.files import ocr  # noqa: E402

LINES = ["FICTIONAL SAMPLE NOT A REAL DOCUMENT", "Internship from 01/07/2025 to 31/08/2025", "Weekly reports 12 Rating 7.5"]


def image(width, height=None):
    size = width // 40
    img = Image.new("RGB", (width, height or width * 3 // 4), "white")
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


def test_a_short_wide_image_with_clear_text_is_read():
    assert ocr.RapidOcr().read(image(1600, 400), "image/png") is not None


def test_text_too_small_is_judged_unreliable():
    assert ocr.RapidOcr(min_text_px=24).read(image(640), "image/png") is None
