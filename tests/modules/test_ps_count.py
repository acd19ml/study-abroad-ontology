"""ext.apply.count 稿件计数（rule.apply.count_algorithm，BR-40）：关键例子和每一条规则各一组用例。"""
import pytest

from server.ps.extensions.count import count


def test_key_example():
    assert count("My well-known interest, e.g. finance.") == (5, 37)


@pytest.mark.parametrize("text, words", [
    ("a b\tc\nd", 4),                       # 空格、制表符、换行切分
    ("a\u00a0b\u3000c", 3),                 # 不换行空格、全角空格也切分
    ("well-known e.g. (yes!)", 3),          # 连字符词、缩写、带标点的词各算一个
    ("我喜欢金融 and data", 3),               # 连续的中文算一个词
    ("", 0),
])
def test_words(text, words):
    assert count(text)[0] == words


@pytest.mark.parametrize("text, chars", [
    ("a b, c.", 7),                         # 含空格和标点
    ("ab\ncd", 5),                          # 换行算一个字符
    ("ab\r\ncd", 5),                        # Windows 换行也算一个
    ("  ab  \n", 2),                        # 首尾空白不计
    ("hi 😀", 4),                            # 表情看到一个算一个
    ("👍🏽", 1),                              # 带肤色的表情也是一个
])
def test_chars(text, chars):
    assert count(text)[1] == chars
