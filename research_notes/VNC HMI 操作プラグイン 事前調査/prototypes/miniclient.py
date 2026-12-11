"""Prototype stdlib-only RFB client used to verify the research notes against real servers."""
import socket, struct, sys, time, zlib
sys.path.insert(0, __file__.rsplit("/", 1)[0])
from vncdes import vnc_auth_response

class RFBError(Exception):
    pass

class Client:
    def __init__(self, host, port, password=None, shared=True, encodings=(1, 0, -223, -224), timeout=10.0, log=print):
        self.log = log
        self.s = socket.create_connection((host, port), timeout=timeout)
        self.s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.buf = bytearray()
        ver = self.recv(12)
        self.server_version = ver
        if not ver.startswith(b"RFB ") or ver[7:8] != b"." or ver[11:12] != b"\n":
            raise RFBError(f"not an RFB server: {ver!r}")
        major, minor = int(ver[4:7]), int(ver[8:11])
        if (major, minor) >= (3, 8):
            mine = (3, 8)            # 3.889 (Apple), 4.000 (Intel AMT), 4.001/5.000 (RealVNC) -> speak 3.8
        elif (major, minor) == (3, 7):
            mine = (3, 7)
        else:
            mine = (3, 3)            # RFC 6143 App. A: anything else is 3.3
        self.version = mine
        self.s.sendall(b"RFB %03d.%03d\n" % mine)
        if mine == (3, 3):
            (sec,) = struct.unpack(">I", self.recv(4))
            if sec == 0:
                raise RFBError("connection failed: " + self.reason())
        else:
            (n,) = struct.unpack(">B", self.recv(1))
            if n == 0:
                raise RFBError("connection failed: " + self.reason())
            types = list(self.recv(n))
            self.offered = types
            if 1 in types and password is None:
                sec = 1
            elif 2 in types:
                sec = 2
            elif 1 in types:
                sec = 1
            else:
                raise RFBError(f"no supported security type in {types}")
            self.s.sendall(bytes([sec]))
        self.sec = sec
        if sec == 2:
            if password is None:
                raise RFBError("server requires VNC password")
            challenge = self.recv(16)
            self.s.sendall(vnc_auth_response(password, challenge))
        elif sec != 1:
            raise RFBError(f"server chose unsupported security type {sec}")
        if sec == 2 or mine == (3, 8):   # 3.3/3.7 + None: no SecurityResult
            (res,) = struct.unpack(">I", self.recv(4))
            if res != 0:
                msg = self.reason() if mine == (3, 8) else "(no reason in 3.3/3.7)"
                raise RFBError(f"authentication failed ({res}): {msg}")
        self.s.sendall(bytes([1 if shared else 0]))
        w, h, pf, nlen = struct.unpack(">HH16sI", self.recv(24))
        self.name = self.recv(nlen).decode("utf-8", "replace")
        self.w, self.h = w, h
        (self.bpp, self.depth, self.be, self.tc, self.rmax, self.gmax, self.bmax,
         self.rsh, self.gsh, self.bsh) = struct.unpack(">BBBBHHHBBB3x", pf)
        self.native_pf = pf
        self.fb = None
        if not (self.tc and self.bpp == 32 and self.rmax == self.gmax == self.bmax == 255):
            # ask for 32bpp little-endian true colour, R@16 G@8 B@0 (BGRX in memory)
            self.s.sendall(b"\x00\x00\x00\x00" + struct.pack(">BBBBHHHBBB3x", 32, 24, 0, 1, 255, 255, 255, 16, 8, 0))
            self.bpp, self.depth, self.be, self.tc, self.rmax, self.gmax, self.bmax, self.rsh, self.gsh, self.bsh = 32, 24, 0, 1, 255, 255, 255, 16, 8, 0
        self.s.sendall(struct.pack(">BxH", 2, len(encodings)) + b"".join(struct.pack(">i", e) for e in encodings))
        self.fb = bytearray(self.w * self.h * 4)

    def recv(self, n):
        while len(self.buf) < n:
            chunk = self.s.recv(max(65536, n - len(self.buf)))
            if not chunk:
                raise RFBError("server closed connection")
            self.buf += chunk
        out = bytes(self.buf[:n]); del self.buf[:n]
        return out

    def reason(self):
        (ln,) = struct.unpack(">I", self.recv(4))
        return self.recv(ln).decode("utf-8", "replace")

    def request(self, incremental, x=0, y=0, w=None, h=None):
        self.s.sendall(struct.pack(">BBHHHH", 3, 1 if incremental else 0, x, y, w or self.w, h or self.h))

    def read_message(self):
        """Read one server message; returns ('update', rects) / ('bell',) / ('cut', text) / ('colourmap',)"""
        (t,) = self.recv(1)
        if t == 0:
            (n,) = struct.unpack(">xH", self.recv(3))
            rects = []
            i = 0
            while i < n:
                x, y, w, h, enc = struct.unpack(">HHHHi", self.recv(12))
                if enc == 0:
                    data = self.recv(w * h * 4)
                    stride = self.w * 4
                    for row in range(h):
                        o = (y + row) * stride + x * 4
                        self.fb[o:o + w * 4] = data[row * w * 4:(row + 1) * w * 4]
                elif enc == 1:
                    sx, sy = struct.unpack(">HH", self.recv(4))
                    stride = self.w * 4
                    src = [bytes(self.fb[(sy + r) * stride + sx * 4:(sy + r) * stride + (sx + w) * 4]) for r in range(h)]
                    for r in range(h):
                        o = (y + r) * stride + x * 4
                        self.fb[o:o + w * 4] = src[r]
                elif enc == -224:   # LastRect
                    break
                elif enc == -223:   # DesktopSize
                    self.w, self.h = w, h
                    self.fb = bytearray(w * h * 4)
                elif enc == -239:   # Cursor: skip pixels + mask
                    self.recv(w * h * 4 + ((w + 7) // 8) * h)
                elif enc == -232:   # PointerPos: no payload
                    pass
                elif enc == -308:   # ExtendedDesktopSize
                    (ns,) = struct.unpack(">B3x", self.recv(4))
                    self.recv(16 * ns)
                    self.w, self.h = w, h
                    self.fb = bytearray(w * h * 4)
                else:
                    raise RFBError(f"unsupported encoding {enc}")
                rects.append((x, y, w, h, enc))
                i += 1
            return ("update", rects)
        if t == 1:
            first, n = struct.unpack(">xHH", self.recv(5)); self.recv(6 * n)
            return ("colourmap",)
        if t == 2:
            return ("bell",)
        if t == 3:
            (ln,) = struct.unpack(">3xi", self.recv(7))
            if ln < 0:      # Extended Clipboard pseudo-encoding uses negative length
                self.recv(-ln); return ("cut", None)
            return ("cut", self.recv(ln).decode("latin-1"))
        raise RFBError(f"unknown server message type {t}")

    def full_frame(self, timeout=10.0):
        """Non-incremental request; keep reading until every pixel has been covered."""
        covered = bytearray(self.w * self.h)  # 1 byte/pixel coverage mask; cheap via slices
        need = self.w * self.h
        self.request(False)
        deadline = time.monotonic() + timeout
        got = 0
        while got < need:
            if time.monotonic() > deadline:
                raise RFBError("timeout waiting for full frame")
            kind, *rest = self.read_message()
            if kind != "update":
                continue
            for (x, y, w, h, enc) in rest[0]:
                if enc in (0, 1):
                    for r in range(y, min(y + h, self.h)):
                        o = r * self.w
                        covered[o + x:o + x + w] = b"\x01" * w
            got = covered.count(1)
            if got < need:
                self.request(False)
        return self.fb

    def pointer(self, x, y, mask):
        self.s.sendall(struct.pack(">BBHH", 5, mask, x, y))

    def key(self, keysym, down):
        self.s.sendall(struct.pack(">BBxxI", 4, 1 if down else 0, keysym))

    def close(self):
        self.s.close()
