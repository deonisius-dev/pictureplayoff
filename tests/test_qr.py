"""The built-in QR encoder used for the join screen."""

import re

import pytest

from pictureplayoff.qr import QrCode, qr_svg


@pytest.mark.parametrize("text", ["http://192.168.1.20:8000/r/ABCD", "x", "http://example.local:8000/" + "a" * 120])
def test_qr_has_a_valid_shape(text):
    code = QrCode(text)
    assert 1 <= code.version <= 40
    assert code.size == code.version * 4 + 17
    svg = code.to_svg()
    assert svg.startswith("<svg") and "</svg>" in svg
    assert qr_svg(text).startswith("<svg")


def test_qr_finder_patterns_are_in_the_corners():
    code = QrCode("http://10.0.0.5:8000/r/WXYZ")
    n = code.size
    for x0, y0 in ((0, 0), (n - 7, 0), (0, n - 7)):
        assert all(code.modules[y0][x0 + i] for i in range(7)), "top edge of a finder pattern"
        assert not code.modules[y0 + 1][x0 + 1], "white ring inside the finder pattern"
        assert code.modules[y0 + 3][x0 + 3], "dark centre of the finder pattern"


def test_qr_decodes_with_opencv():
    cv2 = pytest.importorskip("cv2")
    np = pytest.importorskip("numpy")
    text = "http://192.168.1.20:8000/r/ABCD"
    code = QrCode(text)
    scale, border = 8, 4
    size = (code.size + border * 2) * scale
    image = np.full((size, size), 255, dtype=np.uint8)
    for y, row in enumerate(code.modules):
        for x, dark in enumerate(row):
            if dark:
                top, left = (y + border) * scale, (x + border) * scale
                image[top:top + scale, left:left + scale] = 0
    decoded, _, _ = cv2.QRCodeDetector().detectAndDecode(image)
    assert decoded == text


def test_terminal_output_is_printable():
    lines = QrCode("http://x/r/AAAA").to_terminal().splitlines()
    assert len(lines) > 5
    assert all(re.search(r"\x1b\[", line) for line in lines)
