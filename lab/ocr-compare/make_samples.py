"""生成虚构的 OCR 比较样本（非真实人物、非真实成绩单）。每份样本：图片 + 期望全文（.txt）+ 关键数字（.keys）。
用法：uv run python lab/ocr-compare/make_samples.py"""
import random
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

OUT = Path(__file__).with_name("samples")
CN = "/System/Library/Fonts/STHeiti Medium.ttc"
EN = "/System/Library/Fonts/Helvetica.ttc"
random.seed(7)


def render(lines, font=CN, size=30, width=1400, pad=60, gap=18, cols=None):
    f = ImageFont.truetype(font, size)
    h = pad * 2 + len(lines) * (size + gap)
    img = Image.new("RGB", (width, h), "white")
    d = ImageDraw.Draw(img)
    y = pad
    for line in lines:
        if cols and "\t" in line:  # 表格：按列位置画，并画格线
            for x, cell in zip(cols, line.split("\t")):
                d.text((pad + x, y), cell, fill="black", font=f)
            d.line((pad - 10, y - gap // 2, width - pad, y - gap // 2), fill="gray", width=2)
        else:
            d.text((pad, y), line, fill="black", font=f)
        y += size + gap
    return img


def photo(img, angle=3.0, blur=1.0, quality=55):
    """模拟手机斜拍：旋转、光照不匀、模糊、噪点、JPEG 压缩。"""
    img = img.rotate(angle, expand=True, fillcolor=(235, 230, 220), resample=Image.BICUBIC)
    w, h = img.size
    # 光照不匀：左上亮、右下暗（亮度乘 0.75～1.0）
    shade = Image.linear_gradient("L").rotate(-45, expand=False).resize((w, h)).point(lambda v: 255 - v // 4)
    img = Image.composite(img, Image.new("RGB", (w, h), (0, 0, 0)), shade)
    img = img.filter(ImageFilter.GaussianBlur(blur))
    px = img.load()
    for _ in range(w * h // 40):
        x, y = random.randrange(w), random.randrange(h)
        v = random.randint(-40, 40)
        r, g, b = px[x, y]
        px[x, y] = (max(0, min(255, r + v)), max(0, min(255, g + v)), max(0, min(255, b + v)))
    return img, quality


def flat(path):
    """透明底的 PNG 铺到白底上（直接转 RGB 透明处会变黑）。"""
    im = Image.open(path).convert("RGBA")
    return Image.alpha_composite(Image.new("RGBA", im.size, "white"), im).convert("RGB")


def save(name, img, text, keys, quality=None):
    if quality:
        img.save(OUT / f"{name}.jpg", quality=quality)
    else:
        img.save(OUT / f"{name}.png")
    (OUT / f"{name}.txt").write_text(text, encoding="utf-8")
    (OUT / f"{name}.keys").write_text("\n".join(keys) + "\n", encoding="utf-8")


# 1. 已有的两份扫描件补关键数字
(OUT / "scan_cn.keys").write_text("1500\n3000\nPython\nPremiere\n", encoding="utf-8")
(OUT / "scan_en.keys").write_text("7.5\n7.5\n8.0\n6.5\n7.0\n14/MAR/2026\n28/MAR/2026\n", encoding="utf-8")  # 7.5 出现两次（听力、总分），按次数计

# 2. 表格版成绩单（虚构）
rows = ["虚构样本：非真实成绩单", "",
        "科目\t成绩\t日期", "Listening\t7.5\t2026-03-14", "Reading\t8.0\t2026-03-14", "Writing\t6.5\t2026-03-14",
        "Speaking\t7.0\t2026-03-15", "Overall\t7.5\t2026-03-28"]
text = "\n".join(r.replace("\t", " ") for r in rows)
save("table_score", render(rows, cols=[0, 420, 760]), text, ["7.5", "8.0", "6.5", "7.0", "2026-03-14", "2026-03-15", "2026-03-28"])

# 3. 手机斜拍的中文背景材料
img, q = photo(flat(OUT / "scan_cn.png"), angle=3.5)
save("photo_cn", img, (OUT / "scan_cn.txt").read_text(encoding="utf-8"), ["1500", "3000", "Python", "Premiere"], q)

# 4. 手机斜拍的英文成绩单
img, q = photo(flat(OUT / "scan_en.png"), angle=-2.5, blur=1.2)
save("photo_en", img, (OUT / "scan_en.txt").read_text(encoding="utf-8"), ["7.5", "7.5", "8.0", "6.5", "7.0", "14/MAR/2026", "28/MAR/2026"], q)

# 3b. 同样内容的高清扫描（约 150 dpi；上面两份只有 612×792，相当于 72 dpi）
cn_lines = (OUT / "scan_cn.txt").read_text(encoding="utf-8").split("\n")
save("hires_cn", render(cn_lines, size=30, width=1400), "\n".join(cn_lines), ["1500", "3000", "Python", "Premiere"])
en_lines = (OUT / "scan_en.txt").read_text(encoding="utf-8").split("\n")
hi_en = render(en_lines, font=EN, size=30, width=1500)
save("hires_en", hi_en, "\n".join(en_lines), ["7.5", "7.5", "8.0", "6.5", "7.0", "14/MAR/2026", "28/MAR/2026"])
img, q = photo(render(en_lines, font=EN, size=30, width=1500), angle=-2.5, blur=1.2)
save("hires_photo_en", img, "\n".join(en_lines), ["7.5", "7.5", "8.0", "6.5", "7.0", "14/MAR/2026", "28/MAR/2026"], q)

# 5. 获奖证书（中文，数字与日期）
cert = ["荣 誉 证 书", "", "虚构样本，非真实证书",
        "授予 某某同学 2025 年全国大学生数学建模竞赛", "省级 二等奖", "证书编号：MCM-2025-0417", "二〇二五年十一月二十日 / 2025.11.20"]
save("cert_cn", render(cert, size=34), "\n".join(cert), ["2025", "MCM-2025-0417", "2025.11.20"])

# 6. 中英混排的实习证明
intern = ["实习证明 Internship Certificate（虚构样本）",
          "兹证明该同学于 2025年7月1日 至 2025年8月31日 在本公司市场部实习，",
          "期间参与 3 个品牌项目，使用 Excel、Tableau 完成 12 份周报。",
          "This is to certify the intern worked 40 hours per week, rating: A-.",
          "联系电话：010-0000-0000"]
save("intern_mixed", render(intern, size=28, width=1600), "\n".join(intern),
     ["2025年7月1日", "2025年8月31日", "3", "12", "40", "A-", "Tableau"])
print("ok", sorted(p.name for p in OUT.iterdir()))
