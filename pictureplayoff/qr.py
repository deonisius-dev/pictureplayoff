"""A compact QR code encoder (byte mode) with SVG and terminal output.

PicturePlayoff shows a QR code so phones can join with one scan. The
encoder follows the structure of Project Nayuki's reference implementation
(MIT license) and supports every version (1-40) and error-correction level.
"""

from __future__ import annotations

from collections.abc import Callable

# Error correction levels: (ordinal, format bits)
ECL = {"L": (0, 1), "M": (1, 0), "Q": (2, 3), "H": (3, 2)}

ECC_CODEWORDS_PER_BLOCK = (
    # Version: (index 0 is padding)
    (-1, 7, 10, 15, 20, 26, 18, 20, 24, 30, 18, 20, 24, 26, 30, 22, 24, 28, 30, 28, 28, 28, 28, 30, 30, 26, 28, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30),  # noqa: E501 L
    (-1, 10, 16, 26, 18, 24, 16, 18, 22, 22, 26, 30, 22, 22, 24, 24, 28, 28, 26, 26, 26, 26, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28),  # noqa: E501 M
    (-1, 13, 22, 18, 26, 18, 24, 18, 22, 20, 24, 28, 26, 24, 20, 30, 24, 28, 28, 26, 30, 28, 30, 30, 30, 30, 28, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30),  # noqa: E501 Q
    (-1, 17, 28, 22, 16, 22, 28, 26, 26, 24, 28, 24, 28, 22, 24, 24, 30, 28, 28, 26, 28, 30, 24, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30),  # noqa: E501 H
)

NUM_ERROR_CORRECTION_BLOCKS = (
    (-1, 1, 1, 1, 1, 1, 2, 2, 2, 2, 4, 4, 4, 4, 4, 6, 6, 6, 6, 7, 8, 8, 9, 9, 10, 12, 12, 12, 13, 14, 15, 16, 17, 18, 19, 19, 20, 21, 22, 24, 25),  # noqa: E501 L
    (-1, 1, 1, 1, 2, 2, 4, 4, 4, 5, 5, 5, 8, 9, 9, 10, 10, 11, 13, 14, 16, 17, 17, 18, 20, 21, 23, 25, 26, 28, 29, 31, 33, 35, 37, 38, 40, 43, 45, 47, 49),  # noqa: E501 M
    (-1, 1, 1, 2, 2, 4, 4, 6, 6, 8, 8, 8, 10, 12, 16, 12, 17, 16, 18, 21, 20, 23, 23, 25, 27, 29, 34, 34, 35, 38, 40, 43, 45, 48, 51, 53, 56, 59, 62, 65, 68),  # noqa: E501 Q
    (-1, 1, 1, 2, 4, 4, 4, 5, 6, 8, 8, 11, 11, 16, 16, 18, 16, 19, 21, 25, 25, 25, 34, 30, 32, 35, 37, 40, 42, 45, 48, 51, 54, 57, 60, 63, 66, 70, 74, 77, 81),  # noqa: E501 H
)

PENALTY_N1, PENALTY_N2, PENALTY_N3, PENALTY_N4 = 3, 3, 40, 10

MASKS: tuple[Callable[[int, int], bool], ...] = (
    lambda x, y: (x + y) % 2 == 0,
    lambda x, y: y % 2 == 0,
    lambda x, y: x % 3 == 0,
    lambda x, y: (x + y) % 3 == 0,
    lambda x, y: (x // 3 + y // 2) % 2 == 0,
    lambda x, y: x * y % 2 + x * y % 3 == 0,
    lambda x, y: (x * y % 2 + x * y % 3) % 2 == 0,
    lambda x, y: ((x + y) % 2 + x * y % 3) % 2 == 0,
)


def _bit(value: int, index: int) -> bool:
    return ((value >> index) & 1) != 0


def _num_raw_data_modules(ver: int) -> int:
    result = (16 * ver + 128) * ver + 64
    if ver >= 2:
        num_align = ver // 7 + 2
        result -= (25 * num_align - 10) * num_align - 55
        if ver >= 7:
            result -= 36
    return result


def _num_data_codewords(ver: int, ecl: str) -> int:
    ordinal = ECL[ecl][0]
    return _num_raw_data_modules(ver) // 8 - ECC_CODEWORDS_PER_BLOCK[ordinal][ver] * NUM_ERROR_CORRECTION_BLOCKS[ordinal][ver]


def _rs_multiply(x: int, y: int) -> int:
    z = 0
    for i in reversed(range(8)):
        z = (z << 1) ^ ((z >> 7) * 0x11D)
        z ^= ((y >> i) & 1) * x
    return z


def _rs_divisor(degree: int) -> list[int]:
    result = [0] * (degree - 1) + [1]
    root = 1
    for _ in range(degree):
        for j in range(degree):
            result[j] = _rs_multiply(result[j], root)
            if j + 1 < degree:
                result[j] ^= result[j + 1]
        root = _rs_multiply(root, 0x02)
    return result


def _rs_remainder(data: list[int], divisor: list[int]) -> list[int]:
    result = [0] * len(divisor)
    for byte in data:
        factor = byte ^ result.pop(0)
        result.append(0)
        for index, coefficient in enumerate(divisor):
            result[index] ^= _rs_multiply(coefficient, factor)
    return result


class QrCode:
    def __init__(self, text: str, ecl: str = "M", min_version: int = 1):
        data = text.encode("utf-8")
        version = None
        for ver in range(max(1, min_version), 41):
            count_bits = 8 if ver <= 9 else 16
            needed_bits = 4 + count_bits + len(data) * 8
            if needed_bits <= _num_data_codewords(ver, ecl) * 8:
                version = ver
                break
        if version is None:
            raise ValueError("Text is too long for a QR code.")
        self.version = version
        self.ecl = ecl
        self.size = version * 4 + 17
        self.modules = [[False] * self.size for _ in range(self.size)]
        self._function = [[False] * self.size for _ in range(self.size)]

        # Data bits: byte mode indicator, character count, payload, terminator, padding.
        bits: list[int] = []

        def append(value: int, length: int) -> None:
            for i in reversed(range(length)):
                bits.append((value >> i) & 1)

        append(0b0100, 4)
        append(len(data), 8 if version <= 9 else 16)
        for byte in data:
            append(byte, 8)
        capacity = _num_data_codewords(version, ecl) * 8
        append(0, min(4, capacity - len(bits)))
        append(0, (8 - len(bits) % 8) % 8)
        pad = 0xEC
        while len(bits) < capacity:
            append(pad, 8)
            pad ^= 0xEC ^ 0x11
        codewords = [0] * (len(bits) // 8)
        for index, bit in enumerate(bits):
            codewords[index >> 3] |= bit << (7 - (index & 7))

        self._draw_function_patterns()
        self._draw_codewords(self._add_ecc_and_interleave(codewords))
        self.mask = self._choose_mask()

    # ------------------------------------------------------------ structure
    def _set_function(self, x: int, y: int, dark: bool) -> None:
        self.modules[y][x] = dark
        self._function[y][x] = True

    def _draw_function_patterns(self) -> None:
        size = self.size
        for i in range(size):
            self._set_function(6, i, i % 2 == 0)
            self._set_function(i, 6, i % 2 == 0)
        self._draw_finder(3, 3)
        self._draw_finder(size - 4, 3)
        self._draw_finder(3, size - 4)
        positions = self._alignment_positions()
        count = len(positions)
        for i in range(count):
            for j in range(count):
                if (i == 0 and j == 0) or (i == 0 and j == count - 1) or (i == count - 1 and j == 0):
                    continue
                self._draw_alignment(positions[i], positions[j])
        self._draw_format_bits(0)
        self._draw_version()

    def _draw_finder(self, x: int, y: int) -> None:
        for dy in range(-4, 5):
            for dx in range(-4, 5):
                xx, yy = x + dx, y + dy
                if 0 <= xx < self.size and 0 <= yy < self.size:
                    self._set_function(xx, yy, max(abs(dx), abs(dy)) not in (2, 4))

    def _draw_alignment(self, x: int, y: int) -> None:
        for dy in range(-2, 3):
            for dx in range(-2, 3):
                self._set_function(x + dx, y + dy, max(abs(dx), abs(dy)) != 1)

    def _alignment_positions(self) -> list[int]:
        ver = self.version
        if ver == 1:
            return []
        num_align = ver // 7 + 2
        step = 26 if ver == 32 else (ver * 4 + num_align * 2 + 1) // (num_align * 2 - 2) * 2
        result = [self.size - 7 - i * step for i in range(num_align - 1)] + [6]
        return list(reversed(result))

    def _draw_format_bits(self, mask: int) -> None:
        data = ECL[self.ecl][1] << 3 | mask
        rem = data
        for _ in range(10):
            rem = (rem << 1) ^ ((rem >> 9) * 0x537)
        bits = (data << 10 | rem) ^ 0x5412
        for i in range(0, 6):
            self._set_function(8, i, _bit(bits, i))
        self._set_function(8, 7, _bit(bits, 6))
        self._set_function(8, 8, _bit(bits, 7))
        self._set_function(7, 8, _bit(bits, 8))
        for i in range(9, 15):
            self._set_function(14 - i, 8, _bit(bits, i))
        for i in range(0, 8):
            self._set_function(self.size - 1 - i, 8, _bit(bits, i))
        for i in range(8, 15):
            self._set_function(8, self.size - 15 + i, _bit(bits, i))
        self._set_function(8, self.size - 8, True)

    def _draw_version(self) -> None:
        if self.version < 7:
            return
        rem = self.version
        for _ in range(12):
            rem = (rem << 1) ^ ((rem >> 11) * 0x1F25)
        bits = self.version << 12 | rem
        for i in range(18):
            bit = _bit(bits, i)
            a = self.size - 11 + i % 3
            b = i // 3
            self._set_function(a, b, bit)
            self._set_function(b, a, bit)

    def _add_ecc_and_interleave(self, data: list[int]) -> list[int]:
        ordinal = ECL[self.ecl][0]
        ver = self.version
        num_blocks = NUM_ERROR_CORRECTION_BLOCKS[ordinal][ver]
        block_ecc_len = ECC_CODEWORDS_PER_BLOCK[ordinal][ver]
        raw_codewords = _num_raw_data_modules(ver) // 8
        num_short_blocks = num_blocks - raw_codewords % num_blocks
        short_block_len = raw_codewords // num_blocks
        divisor = _rs_divisor(block_ecc_len)
        blocks = []
        k = 0
        for i in range(num_blocks):
            length = short_block_len - block_ecc_len + (0 if i < num_short_blocks else 1)
            block = data[k : k + length]
            k += length
            ecc = _rs_remainder(block, divisor)
            if i < num_short_blocks:
                block.append(0)
            blocks.append(block + ecc)
        result = []
        for i in range(len(blocks[0])):
            for j, block in enumerate(blocks):
                if i != short_block_len - block_ecc_len or j >= num_short_blocks:
                    result.append(block[i])
        return result

    def _draw_codewords(self, data: list[int]) -> None:
        index = 0
        size = self.size
        right = size - 1
        while right >= 1:
            if right == 6:
                right = 5
            for vert in range(size):
                for j in range(2):
                    x = right - j
                    upward = ((right + 1) & 2) == 0
                    y = size - 1 - vert if upward else vert
                    if not self._function[y][x] and index < len(data) * 8:
                        self.modules[y][x] = _bit(data[index >> 3], 7 - (index & 7))
                        index += 1
            right -= 2

    def _apply_mask(self, mask: int) -> None:
        predicate = MASKS[mask]
        for y in range(self.size):
            for x in range(self.size):
                if not self._function[y][x] and predicate(x, y):
                    self.modules[y][x] = not self.modules[y][x]

    def _choose_mask(self) -> int:
        best_mask, best_penalty = 0, None
        for mask in range(8):
            self._apply_mask(mask)
            self._draw_format_bits(mask)
            penalty = self._penalty()
            if best_penalty is None or penalty < best_penalty:
                best_mask, best_penalty = mask, penalty
            self._apply_mask(mask)  # undo (XOR)
        self._apply_mask(best_mask)
        self._draw_format_bits(best_mask)
        return best_mask

    def _penalty(self) -> int:
        size = self.size
        modules = self.modules
        result = 0
        lines = [modules[y] for y in range(size)] + [[modules[y][x] for y in range(size)] for x in range(size)]
        finder_a = [True, False, True, True, True, False, True, False, False, False, False]
        finder_b = list(reversed(finder_a))
        for line in lines:
            run_color = line[0]
            run = 1
            for x in range(1, size):
                if line[x] == run_color:
                    run += 1
                    if run == 5:
                        result += PENALTY_N1
                    elif run > 5:
                        result += 1
                else:
                    run_color = line[x]
                    run = 1
            for x in range(size - 10):
                window = line[x : x + 11]
                if window == finder_a or window == finder_b:
                    result += PENALTY_N3
        for y in range(size - 1):
            for x in range(size - 1):
                color = modules[y][x]
                if color == modules[y][x + 1] == modules[y + 1][x] == modules[y + 1][x + 1]:
                    result += PENALTY_N2
        dark = sum(row.count(True) for row in modules)
        total = size * size
        k = (abs(dark * 20 - total * 10) + total - 1) // total - 1
        result += k * PENALTY_N4
        return result

    # ---------------------------------------------------------------- output
    def to_svg(self, border: int = 3, dark: str = "#000", light: str = "#fff") -> str:
        size = self.size + border * 2
        parts = []
        for y in range(self.size):
            for x in range(self.size):
                if self.modules[y][x]:
                    parts.append(f"M{x + border},{y + border}h1v1h-1z")
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {size} {size}" shape-rendering="crispEdges">'
            f'<rect width="100%" height="100%" fill="{light}"/>'
            f'<path d="{"".join(parts)}" fill="{dark}"/></svg>'
        )

    def to_terminal(self, border: int = 2) -> str:
        """Render with half blocks, forcing black-on-white so dark terminals scan fine."""
        size = self.size + border * 2

        def dark(x: int, y: int) -> bool:
            xx, yy = x - border, y - border
            return 0 <= xx < self.size and 0 <= yy < self.size and self.modules[yy][xx]

        lines = []
        for y in range(0, size, 2):
            row = []
            for x in range(size):
                top, bottom = dark(x, y), dark(x, y + 1) if y + 1 < size else False
                row.append({(False, False): " ", (True, False): "▀", (False, True): "▄", (True, True): "█"}[(top, bottom)])
            lines.append("\x1b[30;47m" + "".join(row) + "\x1b[0m")
        return "\n".join(lines)


def qr_svg(text: str, **kwargs) -> str:
    return QrCode(text, ecl="M").to_svg(**kwargs)
