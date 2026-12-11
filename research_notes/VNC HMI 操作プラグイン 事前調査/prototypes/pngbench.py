"""Stdlib-only PNG writer + pixel conversion benchmarks (no per-pixel Python loops)."""
import struct, zlib, time, sys

def png_bytes(w, h, rgb, level=6):
    """rgb: bytes/bytearray of length w*h*3 (RGB8)."""
    def chunk(t, data):
        return struct.pack(">I", len(data)) + t + data + struct.pack(">I", zlib.crc32(t + data) & 0xFFFFFFFF)
    stride = w * 3
    raw = b"".join(b"\x00" + rgb[y * stride:(y + 1) * stride] for y in range(h))  # filter type 0 per row
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)  # 8-bit, colour type 2 (RGB)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(raw, level)) + chunk(b"IEND", b"")

def bgrx_to_rgb(buf, n):
    """32bpp little-endian, shifts R=16,G=8,B=0 (bytes in memory: B,G,R,X) -> RGB."""
    out = bytearray(n * 3)
    out[0::3] = buf[2::4]
    out[1::3] = buf[1::4]
    out[2::3] = buf[0::4]
    return out

def downscale_nearest(rgb, w, h, k):
    """Integer factor k nearest-neighbour downscale using slicing only."""
    nw, nh = w // k, h // k
    stride = w * 3
    rows = []
    for y in range(0, nh * k, k):
        row = rgb[y * stride:(y * stride) + nw * k * 3]
        r = bytearray(nw * 3)
        r[0::3] = row[0::3 * k]; r[1::3] = row[1::3 * k]; r[2::3] = row[2::3 * k]
        rows.append(r)
    return nw, nh, b"".join(rows)

def crop(rgb, w, x, y, cw, ch):
    stride = w * 3
    return b"".join(rgb[(yy * stride) + x * 3:(yy * stride) + (x + cw) * 3] for yy in range(y, y + ch))

def grid_overlay(rgb, w, h, step=100, colour=b"\xff\x00\xff"):
    buf = bytearray(rgb)
    stride = w * 3
    hline = colour * w
    for y in range(0, h, step):            # horizontal lines: one slice assignment each
        buf[y * stride:(y + 1) * stride] = hline
    for x in range(0, w, step):            # vertical lines: strided slice assignment per channel
        for c in range(3):
            buf[x * 3 + c::stride] = bytes([colour[c]]) * h
    return buf

if __name__ == "__main__":
    import random
    for (w, h) in [(800, 480), (1024, 600), (1280, 800), (1920, 1080)]:
        n = w * h
        # synthetic HMI-like content: flat colours with some blocks (compresses like a real UI)
        row = bytearray()
        for x in range(w):
            row += bytes([(x // 64) * 20 % 256, 0x80, 0x30, 0])
        bgrx = bytes(row) * h
        t0 = time.perf_counter(); rgb = bgrx_to_rgb(bgrx, n); t1 = time.perf_counter()
        png = png_bytes(w, h, rgb); t2 = time.perf_counter()
        g = grid_overlay(rgb, w, h); t3 = time.perf_counter()
        nw, nh, small = downscale_nearest(rgb, w, h, 2); t4 = time.perf_counter()
        # naive per-pixel loop for comparison
        t5 = time.perf_counter()
        out = bytearray(n * 3)
        for i in range(n):
            out[i*3] = bgrx[i*4+2]; out[i*3+1] = bgrx[i*4+1]; out[i*3+2] = bgrx[i*4]
        t6 = time.perf_counter()
        assert out == rgb
        print(f"{w}x{h}: raw32={n*4/1e6:.2f}MB convert={1e3*(t1-t0):.1f}ms png(z6)={1e3*(t2-t1):.1f}ms "
              f"size={len(png)/1e3:.0f}kB grid={1e3*(t3-t2):.1f}ms down2x={1e3*(t4-t3):.1f}ms naive_loop={1e3*(t6-t5):.0f}ms")
    print(sys.version)
