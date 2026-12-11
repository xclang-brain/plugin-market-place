"""Prototype stdlib-only RFB server (emulator core) used to verify the research notes."""
import json, os, socket, socketserver, struct, sys, threading, time
sys.path.insert(0, __file__.rsplit("/", 1)[0])
from vncdes import vnc_auth_response

W, H = 800, 480
PASSWORD = os.environ.get("EMU_PASSWORD")          # None -> security type 1 (None)
PF = struct.pack(">BBBBHHHBBB3x", 32, 24, 0, 1, 255, 255, 255, 16, 8, 0)  # BGRX in memory

class Screen:
    def __init__(self):
        self.lock = threading.Lock()
        self.fb = bytearray(W * H * 4)
        self.serial = 0                     # bumps on every change
        self.events = []
        self.fill(0, 0, W, H, (40, 40, 40))
        self.fill(100, 100, 200, 80, (0, 120, 255))   # a "button"
    def fill(self, x, y, w, h, rgb):
        px = bytes((rgb[2], rgb[1], rgb[0], 0)) * w
        with self.lock:
            for r in range(y, y + h):
                o = (r * W + x) * 4
                self.fb[o:o + w * 4] = px
            self.serial += 1
    def log(self, **ev):
        ev["t"] = time.time()
        self.events.append(ev)
        print(json.dumps(ev), flush=True)

SCREEN = Screen()

class Handler(socketserver.BaseRequestHandler):
    def recv(self, n):
        b = bytearray()
        while len(b) < n:
            c = self.request.recv(n - len(b))
            if not c:
                raise ConnectionError("client closed")
            b += c
        return bytes(b)

    def handle(self):
        s = self.request
        s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        s.sendall(b"RFB 003.008\n")
        v = self.recv(12)
        minor = {b"RFB 003.008\n": 8, b"RFB 003.007\n": 7}.get(v, 3)
        sec = 2 if PASSWORD else 1
        if minor >= 7:
            s.sendall(bytes([1, sec]))
            if self.recv(1)[0] != sec:
                return
        else:
            s.sendall(struct.pack(">I", sec))
        if sec == 2:
            challenge = os.urandom(16)
            s.sendall(challenge)
            ok = self.recv(16) == vnc_auth_response(PASSWORD, challenge)
            if not ok:
                reason = b"Authentication failed"
                s.sendall(struct.pack(">I", 1) + (struct.pack(">I", len(reason)) + reason if minor == 8 else b""))
                SCREEN.log(type="auth_fail", peer=self.client_address[0])
                return
            s.sendall(struct.pack(">I", 0))
        elif minor == 8:
            s.sendall(struct.pack(">I", 0))          # SecurityResult also for None in 3.8
        shared = self.recv(1)[0]
        name = b"HMI emulator"
        s.sendall(struct.pack(">HH", W, H) + PF + struct.pack(">I", len(name)) + name)
        SCREEN.log(type="connect", version=minor, shared=shared)
        pending = None            # (x, y, w, h) of an outstanding incremental request
        sent_serial = -1
        s.settimeout(0.05)
        while True:
            try:
                t = s.recv(1)
                if not t:
                    break
                t = t[0]
                s.settimeout(None)
                if t == 0:        # SetPixelFormat
                    pf = self.recv(19)[3:]
                    SCREEN.log(type="set_pixel_format", pf=pf.hex())
                    if pf[:4] != PF[:4] or pf[10:13] != PF[10:13]:
                        break     # prototype: only accept native format
                elif t == 2:      # SetEncodings
                    (n,) = struct.unpack(">xH", self.recv(3))
                    encs = struct.unpack(">%di" % n, self.recv(4 * n))
                    SCREEN.log(type="set_encodings", encodings=list(encs))
                elif t == 3:      # FramebufferUpdateRequest
                    inc, x, y, w, h = struct.unpack(">BHHHH", self.recv(9))
                    if inc and sent_serial == SCREEN.serial:
                        pending = (x, y, w, h)
                    else:
                        sent_serial = self.send_update(x, y, w, h); pending = None
                elif t == 4:      # KeyEvent
                    down, key = struct.unpack(">B2xI", self.recv(7))
                    SCREEN.log(type="key", down=down, keysym=key)
                elif t == 5:      # PointerEvent
                    mask, x, y = struct.unpack(">BHH", self.recv(5))
                    SCREEN.log(type="pointer", mask=mask, x=x, y=y)
                    if mask & 1 and 100 <= x < 300 and 100 <= y < 180:
                        SCREEN.fill(100, 100, 200, 80, (255, 60, 0))
                elif t == 6:      # ClientCutText
                    (ln,) = struct.unpack(">3xI", self.recv(7))
                    SCREEN.log(type="cut_text", text=self.recv(ln).decode("latin-1"))
                else:
                    SCREEN.log(type="unknown_message", msg=t)
                    break         # cannot skip: length unknown
                s.settimeout(0.05)
            except socket.timeout:
                pass
            if pending and sent_serial != SCREEN.serial:
                sent_serial = self.send_update(*pending); pending = None

    def send_update(self, x, y, w, h):
        x, y = min(x, W), min(y, H)
        w, h = min(w, W - x), min(h, H - y)
        with SCREEN.lock:
            serial = SCREEN.serial
            rows = [bytes(SCREEN.fb[((y + r) * W + x) * 4:((y + r) * W + x + w) * 4]) for r in range(h)]
        self.request.sendall(struct.pack(">BxHHHHHi", 0, 1, x, y, w, h, 0) + b"".join(rows))
        return serial

class Server(socketserver.ThreadingTCPServer):
    daemon_threads = True
    allow_reuse_address = True

if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 5950
    with Server(("127.0.0.1", port), Handler) as srv:
        srv.serve_forever()
