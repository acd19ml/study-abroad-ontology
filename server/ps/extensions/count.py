"""ext.apply.count 稿件计数（C 类扩展点），实现 rule.apply.count_algorithm（BR-40、Q-178）。
输入正文，输出 (词数, 字符数)。出错时由上传活动失败回滚、提示重试（模型 on_failure）。"""
import unicodedata

_ZWJ = "\u200d"


def _joins(ch: str) -> bool:
    """附着在前一个字符上、看起来不算一个新字符的码位：组合附加符号、变体选择符、肤色修饰、零宽连接。"""
    cp = ord(ch)
    return (unicodedata.category(ch) in ("Mn", "Me") or 0xFE00 <= cp <= 0xFE0F or 0x1F3FB <= cp <= 0x1F3FF
            or 0xE0020 <= cp <= 0xE007F or ch == _ZWJ)


def _visible_chars(text: str) -> int:
    n, after_zwj = 0, False
    for ch in text:
        if after_zwj:
            after_zwj = ch == _ZWJ
            continue
        if n and _joins(ch):
            after_zwj = ch == _ZWJ
            continue
        n += 1
    return n


def count(text: str) -> tuple[int, int]:
    # 词：按空白切分（str.split 含不换行空格、全角空格），连续的非空白字符算一个词
    words = len(text.split())
    # 字符：首尾空白不计；Windows 换行算一个；看到一个算一个
    chars = _visible_chars(text.strip().replace("\r\n", "\n"))
    return words, chars
