"""エミュレータが使う文字のデータ（font_k14.txt）を作る（設計書の 9.4）。

X11 のフォント（Debian の xfonts-base）から、使う文字だけを書き出す。
- 全角の文字は k14.pcf.gz（14×14、JIS X 0208）から引く。Unicode の文字を ch.encode("euc_jp") で JIS の符号に直す。
- 半角の文字（ASCII）は 7x14.pcf.gz（7×14、ISO 10646-1）から引く。
書き出す文字は、エミュレータの TEXTS（画面に出す文字の全部）と、ASCII の 0x20〜0x7E である。

動かし方（Linux。フォントのある PC で）：
  python -B tests/emulator/make_font.py [出力のファイル]
出力のファイルを書かなければ、このファイルと同じフォルダの font_k14.txt に書く。
同じフォントからは、いつも1バイトも違わないファイルができる（test_font_file_is_reproducible）。
"""
import gzip
import struct
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from hmi_emulator import TEXTS  # noqa: E402  画面に出す文字の全部

FONT_DIR = Path("/usr/share/fonts/X11/misc")
FULL = "k14.pcf.gz"  # 全角
HALF = "7x14.pcf.gz"  # 半角
ROWS = 14  # 文字の高さ

HEADER = (
    "# hmi-vnc-kit のエミュレータが使う文字のデータ。tests/emulator/make_font.py で作った。手で直さない。\n"
    "# 出どころ：Debian の xfonts-base の k14.pcf.gz と 7x14.pcf.gz。上流は X.Org の font/misc-misc の k14 と 7x14。\n"
    "# 著作権の表示：Public domain font.  Share and enjoy.\n"
    "# 形：<Unicode の16進> <幅> <14 行の16進>。各行は、左の画素を上位のビットにして、4ビット単位に左に寄せる。\n"
)

# PCF の表の種類
PCF_ACCELERATORS = 1 << 1
PCF_METRICS = 1 << 2
PCF_BITMAPS = 1 << 3
PCF_BDF_ENCODINGS = 1 << 5
PCF_BDF_ACCELERATORS = 1 << 8


class Pcf:
    """PCF のフォントを読む。使う表（寸法、ビットマップ、符号、アクセラレータ）だけを読む。"""

    def __init__(self, path):
        data = gzip.decompress(Path(path).read_bytes())
        if data[:4] != b"\x01fcp":
            raise ValueError("PCF のフォントではありません：%s" % path)
        count = struct.unpack_from("<i", data, 4)[0]
        tables = {}
        for i in range(count):
            kind, fmt, _size, offset = struct.unpack_from("<iiii", data, 8 + 16 * i)
            tables[kind] = (fmt, offset)
        self.data = data
        self.tables = tables
        self.ascent, self.descent = self._accelerators()
        self.metrics = self._metrics()
        self.bitmaps, self.bitmap_format = self._bitmaps()
        self.encoding = self._encodings()

    def _table(self, kind):
        fmt, offset = self.tables[kind]
        if struct.unpack_from("<i", self.data, offset)[0] != fmt:
            raise ValueError("PCF の表の形式が合いません")
        order = ">" if fmt & 4 else "<"  # バイトの並び（上位が先か）
        return fmt, offset + 4, order

    def _accelerators(self):
        kind = PCF_BDF_ACCELERATORS if PCF_BDF_ACCELERATORS in self.tables else PCF_ACCELERATORS
        _fmt, pos, order = self._table(kind)
        ascent, descent = struct.unpack_from(order + "ii", self.data, pos + 8)
        return ascent, descent

    def _metrics(self):
        fmt, pos, order = self._table(PCF_METRICS)
        metrics = []
        if fmt & 0x100:  # 圧縮した形（1つ5バイト）
            count = struct.unpack_from(order + "h", self.data, pos)[0]
            for i in range(count):
                values = self.data[pos + 2 + 5 * i:pos + 7 + 5 * i]
                metrics.append(tuple(v - 0x80 for v in values))
        else:
            count = struct.unpack_from(order + "i", self.data, pos)[0]
            for i in range(count):
                metrics.append(struct.unpack_from(order + "hhhhh", self.data, pos + 4 + 12 * i))
        return metrics  # (左の余白, 右の端, 幅, 上の高さ, 下の高さ)

    def _bitmaps(self):
        fmt, pos, order = self._table(PCF_BITMAPS)
        if not (fmt & 4 and fmt & 8):
            raise ValueError("バイトとビットが上位から並ぶ形だけを読みます")
        count = struct.unpack_from(order + "i", self.data, pos)[0]
        offsets = struct.unpack_from(order + "%di" % count, self.data, pos + 4)
        sizes = struct.unpack_from(order + "4i", self.data, pos + 4 + 4 * count)
        start = pos + 4 + 4 * count + 16
        data = self.data[start:start + sizes[fmt & 3]]
        return offsets, (fmt, data)

    def _encodings(self):
        _fmt, pos, order = self._table(PCF_BDF_ENCODINGS)
        min2, max2, min1, max1, _default = struct.unpack_from(order + "hhhhh", self.data, pos)
        count = (max2 - min2 + 1) * (max1 - min1 + 1)
        indices = struct.unpack_from(order + "%dH" % count, self.data, pos + 10)
        return min2, max2, min1, max1, indices

    def glyph(self, byte1, byte2):
        """符号 (byte1, byte2) の文字を、(幅, 14 行の整数) で返す。各行の整数は、左の画素が上位のビットである。"""
        min2, max2, min1, max1, indices = self.encoding
        if not (min1 <= byte1 <= max1 and min2 <= byte2 <= max2):
            raise KeyError((byte1, byte2))
        index = indices[(byte1 - min1) * (max2 - min2 + 1) + (byte2 - min2)]
        if index == 0xFFFF:
            raise KeyError((byte1, byte2))
        left, right, width, ascent, descent = self.metrics[index]
        fmt, data = self.bitmap_format
        pad = 1 << (fmt & 3)
        ink = right - left
        stride = ((ink + 7) // 8 + pad - 1) // pad * pad
        if self.ascent + self.descent != ROWS:
            raise ValueError("文字の高さが %d ではありません" % ROWS)
        rows = [0] * ROWS
        offset = self.bitmaps[index]
        for r in range(ascent + descent):
            y = self.ascent - ascent + r
            line = int.from_bytes(data[offset + r * stride:offset + (r + 1) * stride], "big")
            line >>= stride * 8 - ink  # 左に寄せたビットを、ink ビットの整数にする
            for i in range(ink):
                x = left + i
                if (line >> (ink - 1 - i)) & 1 and 0 <= x < width and 0 <= y < ROWS:
                    rows[y] |= 1 << (width - 1 - x)
        return width, rows


def characters():
    """書き出す文字：TEXTS の文字と、ASCII の 0x20〜0x7E。"""
    chars = set(chr(c) for c in range(0x20, 0x7F))
    for text in TEXTS:
        chars.update(text)
    return sorted(chars)


def make(font_dir=FONT_DIR):
    """font_k14.txt の中身（文字列）を作る。"""
    full = Pcf(Path(font_dir) / FULL)
    half = Pcf(Path(font_dir) / HALF)
    lines = [HEADER]
    for ch in characters():
        code = ord(ch)
        if code < 0x80:
            width, rows = half.glyph(code >> 8, code & 0xFF)
        else:
            euc = ch.encode("euc_jp")
            if len(euc) != 2:
                raise ValueError("全角の文字ではありません：%r" % ch)
            width, rows = full.glyph(euc[0] - 0x80, euc[1] - 0x80)
        digits = (width + 3) // 4
        data = "".join("%0*x" % (digits, row << (digits * 4 - width)) for row in rows)
        lines.append("%04x %d %s\n" % (code, width, data))
    return "".join(lines)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    out = Path(argv[0]) if argv else HERE / "font_k14.txt"
    text = make()
    with open(out, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
