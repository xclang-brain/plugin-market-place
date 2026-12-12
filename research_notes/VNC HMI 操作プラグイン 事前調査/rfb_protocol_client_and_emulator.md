# Minimum RFB (VNC) protocol for a stdlib-only Python VNC client and HMI-emulator server (as of 2026-12-11)

Scope note: this covers the wire protocol and how to implement it in Python with the standard library only, for (a) a one-shot client (connect → one operation → PNG → disconnect, classic VNC Authentication) and (b) a stdlib RFB server that emulates an HMI and logs input. Vendor-specific HMI products are covered only where they show protocol behaviour.

**About "[local test]" citations.** Some findings below come from experiments run for this note on 2026-12-11: Linux, Python 3.13.18, TigerVNC `Xvnc` 1.13.1 (Ubuntu package), x11vnc 0.9.16, vncdotool 2.0.0 (via `uvx`), plus prototype scripts written for this research (a 61-line pure-Python DES, a ~170-line stdlib client and a ~150-line stdlib server). They have no URL. They are labelled **[local test]**. The scripts are in the session scratchpad (`/tmp/claude-0/s/930215426302/scratchpad/code/`: `vncdes.py`, `miniclient.py`, `miniserver.py`, `pngbench.py`) and are not durable. The DES and PNG code that matters is reproduced inline below.

Primary references used throughout:
- RFC 6143 "The Remote Framebuffer Protocol", March 2011, Informational — [RFC 6143](https://www.rfc-editor.org/rfc/rfc6143)
- Community spec `rfbproto.rst` (latest commit 2026-11-12, "fix inverted sub-auth IDs for VeNCrypt SASL types") — [rfbproto](https://github.com/rfbproto/rfbproto/blob/master/rfbproto.rst)
- RFC 6143 errata — [errata list](https://errata.rfc-editor.org/rfc6143)

---

## 1. Handshake: ProtocolVersion, security negotiation, SecurityResult, ClientInit/shared, ServerInit

### Takeaway
The handshake is about 10 fixed-format reads and writes. The only real branching is on the version: 3.3 lets the server pick the security type and sends no failure reasons; 3.7+ lets the client choose from a list; 3.8 adds a reason string to SecurityResult failures. In the wild, servers announce 3.3/3.6/3.7/3.8/3.889/4.0/4.1/5.0. Reply `min(server, 3.8)` and map anything at or above 3.8 to 3.8, never replying higher than the server offered. Always send `shared=1`: with `shared=0` the server either kicks the HMI operator's own viewer or refuses you.

### Cited Findings

**Byte-level sequence (all integers big-endian):**
- Server→client: 12-byte ASCII `"RFB xxx.yyy\n"` (e.g. `52 46 42 20 30 30 33 2e 30 30 38 0a`). The client replies with the same format. "A client should never request a protocol version higher than that offered by the server." — [rfbproto §ProtocolVersion](https://github.com/rfbproto/rfbproto/blob/master/rfbproto.rst)
- Published versions are only 3.3, 3.7 and 3.8. "version 3.5 was wrongly reported by some clients, but this should be interpreted by all servers as 3.3". Adding encodings does not change the version. — [rfbproto](https://github.com/rfbproto/rfbproto/blob/master/rfbproto.rst)
- RFC 6143: "Other version numbers are reported by some servers and clients, but should be interpreted as 3.3 since they do not implement the different handshake in 3.7 or 3.8". "any unknown 3.x version must be treated as 3.3 … Future evolution of RFB will use 4.x version numbers." Appendix A: "Any version reported other than 3.7 or 3.8 should be treated as 3.3." — [RFC 6143 §6, §7.1.1, App. A](https://www.rfc-editor.org/rfc/rfc6143)
- **3.7+ security negotiation:** server sends `U8 n` then `n × U8` security types. The client answers with one `U8`. If `n == 0` the server follows with `U32 reason-length` + reason and closes. — [rfbproto §Security](https://github.com/rfbproto/rfbproto/blob/master/rfbproto.rst)
- **3.3 security:** the server decides and sends `U32 security-type`, which may only be 0, 1 or 2. 0 = failed, followed by the reason string. — [rfbproto §Security](https://github.com/rfbproto/rfbproto/blob/master/rfbproto.rst); [RFC 6143 App. A.1](https://www.rfc-editor.org/rfc/rfc6143)
- Security type numbers: 0 Invalid, 1 None, 2 VNC Authentication, 5/6/13 RSA-AES (RealVNC RA2 family), 16 Tight, 19 VeNCrypt, 20 SASL, 22 xvp, 30 Diffie-Hellman (Apple ARD), 113 MSLogonII, 129/130/133 RSA-AES-256. 31–35 are registered to Apple. — [rfbproto §Security](https://github.com/rfbproto/rfbproto/blob/master/rfbproto.rst)
- **SecurityResult:** `U32` status, 0 OK, 1 failed, 2 "failed, too many attempts" (only valid with Tight security). In 3.8+ a failure is followed by `U32 reason-length` + reason, then close. In 3.3/3.7 the server just closes. — [rfbproto §SecurityResult](https://github.com/rfbproto/rfbproto/blob/master/rfbproto.rst)
- With security type **None**, **3.3 and 3.7 servers send no SecurityResult** and go straight to initialisation. 3.8 does send it. — [rfbproto §None](https://github.com/rfbproto/rfbproto/blob/master/rfbproto.rst); [RFC 6143 App. A.1/A.2](https://www.rfc-editor.org/rfc/rfc6143)
- In 3.3 and 3.7 a VNC-auth failure gives a SecurityResult but no error message before close. — [RFC 6143 App. A](https://www.rfc-editor.org/rfc/rfc6143)
- **ClientInit:** 1 byte `shared-flag`. "non-zero (true) if the server should try to share the desktop by leaving other clients connected, zero (false) if it should give exclusive access to this client by disconnecting all other clients." — [RFC 6143 §7.3.1](https://www.rfc-editor.org/rfc/rfc6143)
- **ServerInit:** `U16 width, U16 height, 16-byte PIXEL_FORMAT, U32 name-length, name`. PIXEL_FORMAT = `U8 bits-per-pixel, U8 depth, U8 big-endian-flag, U8 true-colour-flag, U16 red-max, U16 green-max, U16 blue-max, U8 red-shift, U8 green-shift, U8 blue-shift, 3 padding`. bpp must be 8, 16 or 32. "some servers will send a depth that is identical to bits-per-pixel for historical reasons." — [rfbproto §ServerInit](https://github.com/rfbproto/rfbproto/blob/master/rfbproto.rst)
- Python `struct` formats that match: `">HH16sI"` for the ServerInit header and `">BBBBHHHBBB3x"` for PIXEL_FORMAT. vncdotool uses `unpack("!HH16sI", block)`. — [vncdotool rfb.py](https://github.com/sibson/vncdotool/blob/main/vncdotool/rfb.py)
- String encoding (desktop name, reasons, cut text) was historically undefined (Latin-1 or Windows code pages). New implementations should use UTF-8. "All clients and servers should be prepared to receive invalid UTF-8 sequences at all times." — [rfbproto §String Encodings](https://github.com/rfbproto/rfbproto/blob/master/rfbproto.rst)

**Version strings seen in the wild (and what mature clients reply):**
- noVNC maps `003.003` and `003.006` (UltraVNC) → 3.3, `003.007` → 3.7, and `003.008`, `003.889` (Apple Remote Desktop), `004.000` (Intel AMT KVM), `004.001` (RealVNC 4.6), `005.000` (RealVNC 5.3) → 3.8. `000.000` is an UltraVNC repeater. Any other version fails. — [noVNC core/rfb.js `_negotiateProtocolVersion`](https://github.com/novnc/noVNC/blob/master/core/rfb.js)
- vncdotool 2.x uses the same table: `SUPPORTED_SERVER_VERSIONS = {(3,3),(3,7),(3,8),(3,889) Apple Remote Desktop,(4,0) Intel AMT KVM,(4,1) RealVNC 4.6,(5,0) RealVNC 5.3}`. It picks the highest supported version ≤ the server's and caps at `MAX_CLIENT_VERSION = (3,8)`. — [vncdotool rfb.py](https://github.com/sibson/vncdotool/blob/main/vncdotool/rfb.py)
- Conflicting older report (2008): "AppleVNCServer advertises RFB 003.889, which would indicate that it speaks RFB 3.8, but really only speaks some variant of RFB 3.3". xvnc4viewer's rule was <3.3 close, 3.3–<3.8 → 3.3, ≥3.8 → 3.8. — [gtk-vnc-list, April 2008](https://lists.gnome.org/archives/gtk-vnc-list/2008-April/msg00008.html). vncdotool's 2026 CI does connect to current macOS Screen Sharing (auth = ARD DH type 30). — [vncdotool server-compatibility-plan.md](https://github.com/sibson/vncdotool/blob/main/specs/server-compatibility-plan.md)
- **The Qt VNC platform plugin** (`-platform vnc`, used by embedded Qt HMIs) always sends `"RFB 003.003\n"` and offers only None (writes `htonl(1)`). It moves on to `Init` only when the client replied 3.3. If the client replies `003.008` or `003.007`, the state machine sends nothing more and the session stalls. — [qtbase qvncclient.cpp](https://github.com/qt/qtbase/blob/dev/src/plugins/platforms/vnc/qvncclient.cpp)
- asyncvnc always writes `b'RFB 003.008\n'` whatever the server sent. It would therefore stall against a 3.3-only server such as the Qt plugin above. — [asyncvnc.py](https://github.com/barneygale/asyncvnc/blob/main/asyncvnc.py)
- Example failure reasons: TigerVNC 1.13.1 (3.8, wrong password) sends SecurityResult=1 + reason `"Authentication failure"` **[local test]**. TightVNC on Windows refuses with "Sorry, loopback connections are not enabled" when loopback is off. — [vncdotool tests/servers/tightvnc/README.md](https://github.com/sibson/vncdotool/blob/main/tests/servers/tightvnc/README.md)
- Offered security lists observed: TigerVNC `-SecurityTypes VncAuth` → `[2]`, `-SecurityTypes None` → `[1]`, x11vnc `-nopw` → `[1]` **[local test]**. Replying `RFB 003.003` to TigerVNC with VncAuth makes the server choose type 2 (U32) and auth succeeds. With x11vnc in 3.3 + None, no SecurityResult was sent **[local test]**.
- Real servers offer other types too: one server offered `(19, 129, 5)` (VeNCrypt + RA2); macOS demands ARD DH type 30 ("legacy VNC-password path is confirmed dead on modern macOS"); UltraVNC "refuses all connections until a password is set". — [vncdotool server-compatibility-plan.md](https://github.com/sibson/vncdotool/blob/main/specs/server-compatibility-plan.md)
- Tight security (16): the community spec defines the tunnel and auth capability exchange (`U32` counts, 16-byte CAPABILITY = `S32 code, 4-byte vendor, 8-byte signature`; auth code 2 `"STDV" "VNCAUTH_"` then continues as VNC auth). When Tight security is active, **ServerInit is extended** by `U16 nServerMsgs, U16 nClientMsgs, U16 nEncodings, U16 pad` + 16 bytes each. — [rfbproto §Tight Security Type, §ServerInit](https://github.com/rfbproto/rfbproto/blob/master/rfbproto.rst)
- Conflict on whether TightVNC *requires* type 16: vncdotool's plan says Tight auth type 16 "TightVNC requires before falling back to VNC auth" — [server-compatibility-plan.md](https://github.com/sibson/vncdotool/blob/main/specs/server-compatibility-plan.md). Yet vncdotool's security handlers are only `none`, `vncauth`, `vencrypt` and `ard` (`vncdotool/security/`), and its Windows CI does run against TightVNC 2.x. — [tests/servers/tightvnc/README.md](https://github.com/sibson/vncdotool/blob/main/tests/servers/tightvnc/README.md)

**Shared-flag behaviour in real servers:**
- TigerVNC: `AlwaysShared` (default off) treats every connection as shared. `NeverShared` (default off). `DisconnectClients` "Disconnect existing clients if an incoming connection is non-shared. Default is on. If DisconnectClients is false, then a new non-shared connection will be refused while there is a client active." — [TigerVNC Xvnc.man](https://github.com/TigerVNC/tigervnc/blob/master/unix/xserver/hw/vnc/Xvnc.man); code in [VNCSConnectionST.cxx](https://github.com/TigerVNC/tigervnc/blob/master/common/rfb/VNCSConnectionST.cxx)
- LibVNCServer: if `neverShared || (!alwaysShared && !ci.shared)`, then with `dontDisconnect` the *new* client is refused ("-dontdisconnect: Not shared & existing client … refusing new client"); otherwise every other client is closed ("Not shared - closing connection to client"). — [libvncserver rfbserver.c](https://github.com/LibVNC/libvncserver/blob/master/src/libvncserver/rfbserver.c)
- x11vnc: `-shared` "VNC display is shared, i.e. more than one viewer can connect at the same time (default off)". Options also include `-alwaysshared`, `-nevershared` and `-dontdisconnect` ("refuse new connection instead"). — [x11vnc help.c](https://github.com/LibVNC/x11vnc/blob/master/src/help.c)
- **[local test]** TigerVNC 1.13.1 defaults: A(shared=1) then B(shared=1) → both alive. A(shared=1) then B(shared=0) → **A disconnected**, B alive. x11vnc 0.9.16 without `-shared`: a second client B is **refused** with either flag value, and A stays.
- Qt VNC plugin reads the shared byte and ignores it. — [qvncclient.cpp](https://github.com/qt/qtbase/blob/dev/src/plugins/platforms/vnc/qvncclient.cpp)
- noVNC defaults to `shared = true`. — [noVNC rfb.js](https://github.com/novnc/noVNC/blob/master/core/rfb.js). vncdotool's low-level `RFBFactory(shared=False)` defaults to *exclusive*, but its high-level `VNCDoToolFactory` sets `shared = True`. — [rfb.py](https://github.com/sibson/vncdotool/blob/main/vncdotool/rfb.py), [client.py](https://github.com/sibson/vncdotool/blob/main/vncdotool/client.py)

### Inferences
- Recommended client version rule: parse `major, minor`. If `(major,minor) >= (3,8)` reply `003.008`; if `== (3,7)` reply `003.007`; otherwise reply `003.003`. This satisfies RFC 6143 for 3.3/3.5/3.6, matches noVNC/vncdotool for 3.889/4.x/5.x, and never replies higher than offered. It is the version logic validated in the [local test] client against TigerVNC (3.8 and forced 3.3) and x11vnc.
- On an HMI touch panel the operator's local session is not a VNC client, but a supervisor PC or panel-to-panel viewer might be. `shared=0` would kick that viewer (TigerVNC/LibVNCServer default behaviour), so always send `shared=1`. On single-client servers (x11vnc default, many embedded servers), the agent's connection will be **refused** while another viewer is attached. Report this as a distinct error ("server busy / not shared"), not as an auth failure. It shows up as a TCP close right after ClientInit or a reason string.
- Security choice for this plugin: prefer 2 (VNC auth) when a password is configured, accept 1 (None) if offered, and fail with a clear message listing the offered types otherwise (e.g. "server offers [30] (Apple ARD) / [5,6,13] (RealVNC RA2) / [19] (VeNCrypt) — not supported"). Implementing Tight security (16) is cheap (about 40 lines plus parsing the extended ServerInit) if a target HMI offers only 16.
- Decode reason strings and desktop names with `utf-8` and `errors="replace"`, falling back to latin-1. Never let a bad byte break the parser.

### Gaps
- No primary source found listing what specific industrial HMI VNC servers (Siemens Sm@rtServer, Pro-face, Weintek, Beijer, Omron, etc.) announce as ProtocolVersion or security types. The adjacent HMI-vendor research should capture a real `RFB xxx.yyy` and the security list from the target panel. A 3-line probe script can print them.
- Whether TightVNC 2.x offers type 2 alongside 16 by default could not be confirmed from TightVNC primary sources here (TightVNC source not fetched).

---

## 2. VNC Authentication (DES) in pure Python: algorithm, key quirks, code size, speed, test vectors, licences

### Takeaway
The response is `DES-ECB(key = bit-reversed(password[:8] padded with NUL), challenge[0:8]) || DES-ECB(same key, challenge[8:16])`. A clean-room pure-Python single-block DES is about 60 lines (tables + roughly 25 lines of logic). It runs in about 0.5 ms per 16-byte challenge, so performance does not matter. It was verified against `cryptography`/OpenSSL on 2000 random vectors and against a live TigerVNC server. Write it from the FIPS 46-3 tables (public standard) rather than copying a licensed port.

### Cited Findings
- RFC 6143 §7.2.2: the server sends a 16-byte random challenge. "To form the key, the password is truncated to eight characters, or padded with null bytes on the right." The client returns a 16-byte response, then SecurityResult follows. The RFC adds that VNC auth "is known to be cryptographically weak". — [RFC 6143](https://www.rfc-editor.org/rfc/rfc6143)
- RFC 6143 omits the bit-reversal. **Erratum 4951 (Verified, Technical, §7.2.2)** adds "then the bits of each byte of the key are reversed". — [RFC 6143 errata](https://errata.rfc-editor.org/rfc6143)
- rfbproto: "The lowest bit of each byte is considered the first bit and the highest discarded as parity. This is the reverse order of most implementations of DES so the key may require adjustment … Each 8 bytes of the challenge is encrypted independently (i.e. ECB mode)". — [rfbproto §VNC Authentication](https://github.com/rfbproto/rfbproto/blob/master/rfbproto.rst)
- The C reference (`d3des.c`) is "D3DES (V5.09) by Richard Outerbridge" ("A portable, public domain, version of the Data Encryption Standard"). AT&T's VNC changes reversed the `bytebit[]` array "so that the most significant bit in each byte of the key is ignored". Those changes are "Copyright (C) 1999 AT&T Laboratories Cambridge". — [libvncserver src/common/d3des.c](https://github.com/LibVNC/libvncserver/blob/master/src/common/d3des.c)
- vncdotool 2.x: `_vnc_des()` pads/truncates with `f"{password:\0<8.8}"`, encodes **ASCII** (comment: encoding "unspecified" per RFC 6143 §7.2.2) and bit-reverses each byte. `des_encrypt()` uses `cryptography`'s `TripleDES(key * 3)` in ECB (3DES with K1=K2=K3 equals single DES). — [vncdotool rfb.py](https://github.com/sibson/vncdotool/blob/main/vncdotool/rfb.py)
- asyncvnc does the same with `password.encode('ascii')[:8].ljust(8, b'\x00')`, a string-based bit reversal and `cryptography` `TripleDES`. — [asyncvnc.py](https://github.com/barneygale/asyncvnc/blob/main/asyncvnc.py)
- noVNC's DES (`core/crypto/des.js`, 330 lines including licence header) is "Ported from Flashlight VNC ActionScript". It is derived from Acme.Crypto (© 1996 Jef Poskanzer, BSD-style 2-clause), Widget Workshop (© 1996, permission notice must be kept) and AT&T 1999 changes. noVNC core is MPL-2.0. — [noVNC des.js](https://github.com/novnc/noVNC/blob/master/core/crypto/des.js), [noVNC LICENSE.txt](https://github.com/novnc/noVNC/blob/master/LICENSE.txt)
- pyDes 2.0.1 (uploaded 2016-05-06) is a pure-Python DES/3DES, 852 lines. Its PyPI JSON `license` field says "Public Domain", but the sdist's `LICENSE.txt` and `PKG-INFO` say **MIT** ("Copyright (c) 2005-2012 Todd Whiteman"). — [PyPI pyDes](https://pypi.org/project/pyDes/) (sdist inspected)
- The classic VNC **password-file** obfuscation uses the fixed key `{23,82,107,6,35,78,88,7}` ("vncauth.c key, bit-reversed"). UltraVNC's `ultravnc.ini passwd=` and TightVNC's registry store use it. — [vncdotool server-compatibility-plan.md](https://github.com/sibson/vncdotool/blob/main/specs/server-compatibility-plan.md), [tests/servers/tightvnc/README.md](https://github.com/sibson/vncdotool/blob/main/tests/servers/tightvnc/README.md)

**[local test] verification of the pure-Python DES below:**
- Classic DES vector: key `133457799BBCDFF1`, plaintext `0123456789ABCDEF` → `85e813540f0ab405` (matches).
- 0 mismatches against `cryptography` 50.0.1 (`TripleDES(k*3)`, ECB) on 2000 random key/block pairs.
- About 0.48 ms per full VNC auth response (two blocks plus key schedule each time) on CPython 3.13.
- Authenticated successfully against TigerVNC Xvnc 1.13.1 (`-SecurityTypes VncAuth`, password `password`), in both 3.8 and 3.3 mode. A wrong password gave SecurityResult 1 + `"Authentication failure"`.
- The fixed passwd-file key bit-reversed is `e84ad660c4721ae0`. `DES(e84ad660c4721ae0, "password")` = `dbd83cfd727a1458`, which is byte-identical to `echo password | vncpasswd -f` (TigerVNC 1.13.1).
- VNC auth test vectors (bit-reversed key, ECB, 2 blocks), cross-checked with `cryptography`:

| password | challenge (hex) | response (hex) |
|---|---|---|
| `password` | `000102030405060708090a0b0c0d0e0f` | `b866924125c8eebb9debc1db61c538e2` |
| `secret` | `00000000000000000000000000000000` | `9613a23f1dcac5419613a23f1dcac541` |
| `12345678` | `00112233445566778899aabbccddeeff` | `8b9603ea1b649430d595c4247bd2bb95` |
| `longpassword` (→`longpass`) | `00112233445566778899aabbccddeeff` | `1dd2c4ffbc6e6d89537b582804b2446d` |
| `` (empty → 8×NUL) | `00000000000000000000000000000000` | `8ca64de9c1b123a78ca64de9c1b123a7` |

### Verified snippet (clean-room, written for this note from the FIPS 46-3 tables; MIT-compatible)
```python
# Tables from FIPS 46-3 (https://csrc.nist.gov/pubs/fips/46-3/final)
_IP=[58,50,42,34,26,18,10,2,60,52,44,36,28,20,12,4,62,54,46,38,30,22,14,6,64,56,48,40,32,24,16,8,
     57,49,41,33,25,17,9,1,59,51,43,35,27,19,11,3,61,53,45,37,29,21,13,5,63,55,47,39,31,23,15,7]
_FP=[40,8,48,16,56,24,64,32,39,7,47,15,55,23,63,31,38,6,46,14,54,22,62,30,37,5,45,13,53,21,61,29,
     36,4,44,12,52,20,60,28,35,3,43,11,51,19,59,27,34,2,42,10,50,18,58,26,33,1,41,9,49,17,57,25]
_E=[32,1,2,3,4,5,4,5,6,7,8,9,8,9,10,11,12,13,12,13,14,15,16,17,16,17,18,19,20,21,20,21,22,23,24,25,
    24,25,26,27,28,29,28,29,30,31,32,1]
_P=[16,7,20,21,29,12,28,17,1,15,23,26,5,18,31,10,2,8,24,14,32,27,3,9,19,13,30,6,22,11,4,25]
_PC1=[57,49,41,33,25,17,9,1,58,50,42,34,26,18,10,2,59,51,43,35,27,19,11,3,60,52,44,36,
      63,55,47,39,31,23,15,7,62,54,46,38,30,22,14,6,61,53,45,37,29,21,13,5,28,20,12,4]
_PC2=[14,17,11,24,1,5,3,28,15,6,21,10,23,19,12,4,26,8,16,7,27,20,13,2,
      41,52,31,37,47,55,30,40,51,45,33,48,44,49,39,56,34,53,46,42,50,36,29,32]
_SHIFTS=[1,1,2,2,2,2,2,2,1,2,2,2,2,2,2,1]
_S=[[14,4,13,1,2,15,11,8,3,10,6,12,5,9,0,7,0,15,7,4,14,2,13,1,10,6,12,11,9,5,3,8,
     4,1,14,8,13,6,2,11,15,12,9,7,3,10,5,0,15,12,8,2,4,9,1,7,5,11,3,14,10,0,6,13],
    [15,1,8,14,6,11,3,4,9,7,2,13,12,0,5,10,3,13,4,7,15,2,8,14,12,0,1,10,6,9,11,5,
     0,14,7,11,10,4,13,1,5,8,12,6,9,3,2,15,13,8,10,1,3,15,4,2,11,6,7,12,0,5,14,9],
    [10,0,9,14,6,3,15,5,1,13,12,7,11,4,2,8,13,7,0,9,3,4,6,10,2,8,5,14,12,11,15,1,
     13,6,4,9,8,15,3,0,11,1,2,12,5,10,14,7,1,10,13,0,6,9,8,7,4,15,14,3,11,5,2,12],
    [7,13,14,3,0,6,9,10,1,2,8,5,11,12,4,15,13,8,11,5,6,15,0,3,4,7,2,12,1,10,14,9,
     10,6,9,0,12,11,7,13,15,1,3,14,5,2,8,4,3,15,0,6,10,1,13,8,9,4,5,11,12,7,2,14],
    [2,12,4,1,7,10,11,6,8,5,3,15,13,0,14,9,14,11,2,12,4,7,13,1,5,0,15,10,3,9,8,6,
     4,2,1,11,10,13,7,8,15,9,12,5,6,3,0,14,11,8,12,7,1,14,2,13,6,15,0,9,10,4,5,3],
    [12,1,10,15,9,2,6,8,0,13,3,4,14,7,5,11,10,15,4,2,7,12,9,5,6,1,13,14,0,11,3,8,
     9,14,15,5,2,8,12,3,7,0,4,10,1,13,11,6,4,3,2,12,9,5,15,10,11,14,1,7,6,0,8,13],
    [4,11,2,14,15,0,8,13,3,12,9,7,5,10,6,1,13,0,11,7,4,9,1,10,14,3,5,12,2,15,8,6,
     1,4,11,13,12,3,7,14,10,15,6,8,0,5,9,2,6,11,13,8,1,4,10,7,9,5,0,15,14,2,3,12],
    [13,2,8,4,6,15,11,1,10,9,3,14,5,0,12,7,1,15,13,8,10,3,7,4,12,5,6,11,0,14,9,2,
     7,11,4,1,9,12,14,2,0,6,10,13,15,3,5,8,2,1,14,7,4,10,8,13,15,12,9,0,3,5,6,11]]

def _perm(v, table, nbits):
    out = 0
    for pos in table:
        out = (out << 1) | ((v >> (nbits - pos)) & 1)
    return out

def des_encrypt_block(key8: bytes, block8: bytes) -> bytes:
    k = _perm(int.from_bytes(key8, "big"), _PC1, 64)
    c, d = k >> 28, k & 0xFFFFFFF
    subkeys = []
    for s in _SHIFTS:
        c = ((c << s) | (c >> (28 - s))) & 0xFFFFFFF
        d = ((d << s) | (d >> (28 - s))) & 0xFFFFFFF
        subkeys.append(_perm((c << 28) | d, _PC2, 56))
    v = _perm(int.from_bytes(block8, "big"), _IP, 64)
    l, r = v >> 32, v & 0xFFFFFFFF
    for sk in subkeys:
        x = _perm(r, _E, 32) ^ sk
        f = 0
        for i in range(8):
            six = (x >> (42 - 6 * i)) & 0x3F
            row = ((six & 0x20) >> 4) | (six & 1)
            f = (f << 4) | _S[i][row * 16 + ((six >> 1) & 0xF)]
        l, r = r, l ^ _perm(f, _P, 32)
    return _perm((r << 32) | l, _FP, 64).to_bytes(8, "big")

def vnc_auth_response(password: str, challenge: bytes) -> bytes:
    key = password.encode("latin-1", "replace")[:8].ljust(8, b"\0")
    key = bytes(int(f"{b:08b}"[::-1], 2) for b in key)   # reverse bit order in each key byte
    return des_encrypt_block(key, challenge[:8]) + des_encrypt_block(key, challenge[8:16])
```

### Inferences
- Speed is irrelevant: one challenge per connection at about 0.5 ms, against network RTTs in the milliseconds.
- Licensing: the snippet above is original code over public-standard tables, so it is safe for an MIT repo. pyDes is also MIT-compatible (MIT or public domain, depending on which metadata you trust), but at 852 lines it is overkill. Do **not** copy noVNC's `des.js` without its three notices, and do not copy asyncvnc (GPL-3.0).
- Password text encoding is unspecified. Use latin-1 (identical to ASCII for ASCII passwords) and warn if the password has characters outside latin-1 or is longer than 8 bytes, because the server silently uses only the first 8 bytes.
- Emulator side: generate the challenge with `os.urandom(16)` (or `secrets.token_bytes(16)`), compute `vnc_auth_response(pw, challenge)` and compare with `hmac.compare_digest`. On mismatch send `U32 1` + (3.8 only) `U32 len + "Authentication failed"`, then close. The [local test] emulator prototype did exactly this and vncdotool 2.0.0 authenticated against it.
- Put the table above in the test suite as the regression test for the DES function.

### Gaps
- No authoritative statement on how real servers encode non-ASCII passwords (UTF-8 vs Latin-1 vs code page). Avoid non-ASCII HMI passwords.

---

## 3. SetPixelFormat, SetEncodings, encodings choice, Raw bandwidth, ZRLE/Tight

### Takeaway
The most robust client policy is **not** to send SetPixelFormat when the server's native format is true-colour 32bpp (the common case: BGRX, depth 24, little-endian). Decode it directly. Send SetPixelFormat (32bpp LE, R@16 G@8 B@0) only if the native format is colour-mapped or unreadable. That avoids servers that silently ignore SetPixelFormat. Request only `[CopyRect(1), Raw(0), DesktopSize(-223), LastRect(-224)]` plus optionally `Cursor(-239)`. Raw + CopyRect is fully adequate on a LAN: a 1920×1080 32bpp frame is 8.3 MB, about 66 ms at 1 Gbit/s and about 0.66 s at 100 Mbit/s. ZRLE (stdlib zlib) is only worth it on slow links. Tight's JPEG mode is avoided simply by not requesting JPEG quality.

### Cited Findings
- **SetPixelFormat** = `U8 0, 3 pad, 16-byte PIXEL_FORMAT` (20 bytes). Without it the server uses the ServerInit format. A colour-mapped format empties the colour map. "a client must not have an outstanding FramebufferUpdateRequest when it sends SetPixelFormat". — [rfbproto §SetPixelFormat](https://github.com/rfbproto/rfbproto/blob/master/rfbproto.rst)
- **SetEncodings** = `U8 2, 1 pad, U16 n, n × S32`. Order is a preference hint the server may ignore. "Pixel data may always be sent in raw encoding even if not specified explicitly here." Pseudo-encodings declare extension support, and the client must assume no support until confirmed. — [rfbproto §SetEncodings](https://github.com/rfbproto/rfbproto/blob/master/rfbproto.rst)
- **Raw**: `width*height*bytesPerPixel` pixels, scanline order. "All RFB clients must be able to cope with pixel data in this raw encoding, and RFB servers should only produce raw encoding unless the client specifically asks for some other encoding type." **CopyRect**: `U16 src-x, U16 src-y`. — [rfbproto §Raw, §CopyRect](https://github.com/rfbproto/rfbproto/blob/master/rfbproto.rst)
- Encoding numbers: 0 Raw, 1 CopyRect, 2 RRE, 4 CoRRE, 5 Hextile, 6 zlib, 7 Tight, 8 zlibhex, 16 ZRLE, 21 JPEG, 50 Open H.264, −260 Tight PNG. Pseudo: −23..−32 JPEG quality, −223 DesktopSize, −224 LastRect, −239 Cursor, −240 X Cursor, −247..−256 compression level, −307 DesktopName, −308 ExtendedDesktopSize, −312 Fence, −313 ContinuousUpdates, −314 Cursor With Alpha, 0xc0a1e5ce Extended Clipboard. — [rfbproto §Encodings](https://github.com/rfbproto/rfbproto/blob/master/rfbproto.rst)
- **Servers ignoring SetPixelFormat:** vncdotool issues #90 and #275 are "servers that keep sending native after being asked otherwise". "Nothing detects a server ignoring the request: the protocol offers no way." vncdotool 2.0's policy: send nothing if the native format can be decoded, else request `rgbx8888`. — [vncdotool specs/pixel-format.md](https://github.com/sibson/vncdotool/blob/main/specs/pixel-format.md)
- **Native formats measured** by vncdotool: TigerVNC, x11vnc, UltraVNC and macOS Screen Sharing all send "32 bpp, depth 24, LE, max 255, shifts 16/8/0" (BGRX in memory). libvncserver-example sends 32 bpp **depth 32**, shifts 0/8/16 (RGBX). vncev is 8 bpp colour-mapped. "Every server anyone runs sends BGRX at 32 bpp, depth 24, little-endian". — [specs/pixel-format.md](https://github.com/sibson/vncdotool/blob/main/specs/pixel-format.md). **[local test]** TigerVNC 1.13.1 ServerInit: 32 bpp, depth 24, LE, shifts 16/8/0.
- The Qt VNC plugin disconnects a client that requests a non-true-colour format ("Can only handle true color clients"). Its encoder list is Raw, CopyRect, RRE, CoRRE, Hextile, ZRLE, Cursor, DesktopSize, and it falls back to Raw. — [qvncclient.cpp](https://github.com/qt/qtbase/blob/dev/src/plugins/platforms/vnc/qvncclient.cpp)
- TigerVNC's encoder emits Raw, RRE, Hextile, JPEG, ZRLE and Tight (no zlib-6). — [TigerVNC EncodeManager.cxx](https://github.com/TigerVNC/tigervnc/blob/master/common/rfb/EncodeManager.cxx). "tigervnc answers a CoRRE request with Raw". — [vncdotool specs/default-encodings.md](https://github.com/sibson/vncdotool/blob/main/specs/default-encodings.md). LibVNCServer supports Hextile, Zlib, ZRLE and Tight among others. — [libvncserver rfbserver.c](https://github.com/LibVNC/libvncserver/blob/master/src/libvncserver/rfbserver.c)
- TigerVNC splits updates into sub-rectangles of at most `SubRectMaxArea = 65536` pixels. — [EncodeManager.cxx](https://github.com/TigerVNC/tigervnc/blob/master/common/rfb/EncodeManager.cxx). **[local test]**: a non-incremental 1280×800 Raw request to TigerVNC arrived as 16 rects of 1280×51 (+ remainder). x11vnc sent one 1920×1080 rect.
- **[local test]** Neither TigerVNC 1.13.1 nor x11vnc 0.9.16 required SetEncodings: with no SetEncodings sent, a non-incremental request was answered in Raw.
- **[local test]** Full 32bpp Raw frame over loopback (Python prototype, includes copying into the framebuffer): TigerVNC 1280×800 = 6.0 ms, TigerVNC 1920×1080 = 6.9 ms, x11vnc 1920×1080 = 28.5 ms.
- **Encoding cost measurements** (vncdotool, eight scenes from TigerVNC 1.12.0, bgrx8888): wire bytes vs Raw: Raw 1.000×, RRE 0.458×, Hextile 0.350×, ZRLE 0.238×, Tight 0.238×. Decode time vs Raw: Hextile 11.4×, ZRLE 53.9×, Tight 2.5× (vncdotool's implementation). "JPEG buys nothing on this catalogue and costs exactness". — [specs/default-encodings.md](https://github.com/sibson/vncdotool/blob/main/specs/default-encodings.md)
- **ZRLE**: `U32 length` + zlib data; **one zlib stream per connection** (decode strictly in order). 64×64 tiles. Subencodings: 0 raw CPIXELs, 1 solid, 2–16 packed palette, 128 plain RLE, 130–255 palette RLE. Run length = 1 + sum of bytes, continuing while byte == 255. CPIXEL is 3 bytes when 32 bpp, true colour and depth ≤ 24 with the colour bits in the low or high 3 bytes. — [rfbproto §ZRLE](https://github.com/rfbproto/rfbproto/blob/master/rfbproto.rst). Pitfall: libvncserver-example declares depth 32 but still narrows CPIXELs to 3 bytes. vncdotool now decides 3-byte eligibility from shifts, not depth. — [specs/cpixel-depth-quirk.md](https://github.com/sibson/vncdotool/blob/main/specs/cpixel-depth-quirk.md)
- **zlib (6)**: `U32 length` + zlib data that decompresses to Raw, with a single stream per connection. — [rfbproto §zlib](https://github.com/rfbproto/rfbproto/blob/master/rfbproto.rst)
- **Tight & JPEG**: Tight has BasicCompression (zlib, 4 resettable streams, copy/palette/gradient filters), FillCompression and JpegCompression. Max rect width 2048. "If the JPEG quality level is not specified, **JpegCompression is not used** in the Tight Encoding." There is also a "Tight Encoding Without Zlib" pseudo-encoding (−317). — [rfbproto §Tight, §JPEG Quality Level](https://github.com/rfbproto/rfbproto/blob/master/rfbproto.rst)
- asyncvnc (a simple client) requests only zlib (`SetEncodings` with the single encoding 6) and decodes Raw or zlib. Its native-format detection covers 32-bpp layouts only, and it sends SetPixelFormat to RGBA otherwise. — [asyncvnc.py](https://github.com/barneygale/asyncvnc/blob/main/asyncvnc.py)

**Raw bandwidth (arithmetic: w × h × 4 bytes; 1 Gbit/s ≈ 125 MB/s, 100 Mbit/s ≈ 12.5 MB/s, ignoring TCP overhead):**

| Resolution | 32bpp frame | @1 Gbit/s | @100 Mbit/s | @10 Mbit/s | 16bpp frame |
|---|---|---|---|---|---|
| 800×480 | 1.54 MB | ~12 ms | ~123 ms | ~1.2 s | 0.77 MB |
| 1024×600 | 2.46 MB | ~20 ms | ~197 ms | ~2.0 s | 1.23 MB |
| 1280×800 | 4.10 MB | ~33 ms | ~328 ms | ~3.3 s | 2.05 MB |
| 1920×1080 | 8.29 MB | ~66 ms | ~664 ms | ~6.6 s | 4.15 MB |

### Inferences
- **Minimal robust client policy:**
  1. Decode the ServerInit format generically for true-colour 8/16/32 bpp using shifts and maxes, with fast paths for 32bpp LE BGRX/RGBX (byte slicing) and 16bpp (translate tables, see §8).
  2. Send SetPixelFormat (`20 bytes: 00 000000 | 20 18 00 01 00ff 00ff 00ff 10 08 00 000000`) only if the native format is colour-mapped, big-endian 32bpp with odd shifts, or otherwise unhandled. Send it **before** the first FramebufferUpdateRequest.
  3. SetEncodings `[1, 0, -223, -224]`, adding `-239` (Cursor) if a cursor-free capture is wanted (§4). Do not request JPEG quality (−23..−32), Tight (7), ZRLE (16) or Extended Clipboard unless decoders exist. Then the server may only send Raw/CopyRect plus the requested pseudo-rects.
  4. Implement CopyRect: about 10 lines, copying from the client framebuffer with row copies (copy source rows first in case of overlap). Per the spec it never appears in a non-incremental answer, but it can appear in incremental "wait" loops.
- HMIs are typically 800×480 to 1280×800. On a plant LAN (100 Mbit/s – 1 Gbit/s) a full Raw frame costs 0.01–0.33 s, well under the per-call overhead of a process start and handshake. ZRLE (about 150–250 lines of Python, zlib only) is worth adding later only for remote sites over VPN or cellular (≲10 Mbit/s), and its per-tile Python loop will cost tens to hundreds of ms per full frame. zlib-6 is about 5 lines to decode but TigerVNC does not emit it.
- Tight without JPEG is stdlib-decodable (zlib + palette/gradient filters) but much more code than ZRLE. JPEG decode is not feasible in the stdlib, so never advertise JPEG quality levels.
- If an embedded server's native format is 16bpp (common on older panels), keeping it native halves the bandwidth, and conversion is about 27 ms per 1080p frame in pure Python (§8). There is no need to force 32bpp.

### Gaps
- No source found naming a server that **refuses** Raw. The spec makes Raw mandatory and none of the tested servers did. No source found for servers that **disconnect** when no SetEncodings is sent (TigerVNC and x11vnc did not [local test]). Recommend always sending SetEncodings anyway.
- No measured pure-Python ZRLE decode times on HMI-like screens were found. vncdotool's 53.9× figure is for its own implementation, which moved some palette work to C (#460).

---

## 4. FramebufferUpdateRequest semantics, "complete frame", wait-stable / wait-change, DesktopSize/ExtendedDesktopSize, cursor

### Takeaway
RFB has no "frame complete" marker. For a screenshot, send a non-incremental request for the full screen and keep reading FramebufferUpdates until a coverage mask shows every pixel painted. Re-request non-incrementally while coverage still grows, because UltraVNC and TightVNC answer partially and Windows servers may send a cursor-only update first. For "wait until stable", keep exactly one incremental request outstanding at all times. Restart a quiet-timer whenever an update actually changes pixels in the region of interest, return after N ms of quiet, and enforce an overall timeout. Request `-239` (Cursor) if captures must not contain a server-drawn pointer.

### Cited Findings
- **FramebufferUpdateRequest** = `U8 3, U8 incremental, U16 x, U16 y, U16 w, U16 h` (10 bytes). With incremental = 0 the server sends "the entire contents of the specified area as soon as possible. The area will not be updated using the CopyRect encoding." With incremental = 1 an update comes only "If and when there are changes … there may be an indefinite period". "a single FramebufferUpdate may be sent in reply to several FramebufferUpdateRequests". Requests partly outside the framebuffer must be cropped. — [rfbproto §FramebufferUpdateRequest](https://github.com/rfbproto/rfbproto/blob/master/rfbproto.rst)
- **FramebufferUpdate** = `U8 0, 1 pad, U16 n-rects`, then per rect `U16 x, U16 y, U16 w, U16 h, S32 encoding` + data. "a client that has more than one FramebufferUpdateRequest pending at any given time cannot be sure that it has received all framebuffer updates." — [rfbproto §FramebufferUpdate](https://github.com/rfbproto/rfbproto/blob/master/rfbproto.rst)
- **LastRect (−224)**: if requested, the server may announce 65535 rects and terminate with a LastRect rect (no payload). — [rfbproto §LastRect](https://github.com/rfbproto/rfbproto/blob/master/rfbproto.rst). LibVNCServer sets `nUpdateRegionRects = 0xFFFF` when it cannot pre-count Tight/TightPNG rects. — [libvncserver rfbserver.c](https://github.com/LibVNC/libvncserver/blob/master/src/libvncserver/rfbserver.c)
- vncdotool 2.0.0 (2026-12-10) changelog:
  - "a server that answers a full-screen framebuffer update request with only part of the framebuffer, UltraVNC among them … A non-incremental refresh now waits until the rectangles it has been sent cover the screen, re-asking for as long as each answer covers more of it than the last". "TightVNC's own capture can dribble content across three or more such answers under load".
  - "a server that answers the first framebuffer update request with pseudo-encoding rectangles alone, as TigerVNC and TightVNC on Windows do by sending a cursor shape ahead of any screen content".
  - [vncdotool CHANGELOG.md](https://github.com/sibson/vncdotool/blob/main/CHANGELOG.md); implementation `_FullScreenReceived` (coverage mask, retry while unpainted area shrinks) in [client.py](https://github.com/sibson/vncdotool/blob/main/vncdotool/client.py)
- **Stability waiting** (vncdotool `stable SECONDS [FUZZ]`):
  - "Minimum runtime is always SECONDS. Absence of change cannot be observed early" and "There is no upper bound", so a timeout is needed.
  - "The window is only valid while an incremental FramebufferUpdateRequest is pending throughout it. Re-arm on every commit".
  - With no baseline the first request is non-incremental.
  - Pixel comparison is used rather than counting updates because "A Tight server re-encoding a region whose pixels did not meaningfully change keeps the wire busy".
  - A region variant (`rstable`) exists because "A server painting a clock or a blinking cursor never satisfies a whole-screen window".
  - Deliberately no "quietest window seen" fallback: fail loudly instead.
  - [specs/screen-stability.md](https://github.com/sibson/vncdotool/blob/main/specs/screen-stability.md)
- **[local test]** After a full frame, an incremental request on an unchanging screen got **no FramebufferUpdate within 1.5 s** from either TigerVNC 1.13.1 or x11vnc 0.9.16.
- **DesktopSize (−223)**: pseudo-rect where w/h = new size, with no data. The client should assume the framebuffer content is undefined (or send the next request non-incremental). Servers should send it only on real changes, put no pixel rects in the same update, and "Some early client implementations require the DesktopSize pseudo-rectangle to be the very last rectangle". — [rfbproto §DesktopSize](https://github.com/rfbproto/rfbproto/blob/master/rfbproto.rst)
- **ExtendedDesktopSize (−308)**:
  - If requested, "The server must send an ExtendedDesktopSize rectangle in response to a FramebufferUpdateRequest with incremental set to zero", and "a client must not respond to an ExtendedDesktopSize rectangle by sending a FramebufferUpdateRequest with incremental set to zero … infinite loop".
  - x = reason (0 server, 1 this client, 2 other client), y = status. The payload is `U8 number-of-screens, 3 pad` + 16 bytes per screen (`U32 id, U16 x, U16 y, U16 w, U16 h, U32 flags`).
  - An update containing it must contain no framebuffer changes.
  - [rfbproto §ExtendedDesktopSize](https://github.com/rfbproto/rfbproto/blob/master/rfbproto.rst)
- **Cursor (−239)**: hotspot in x/y, then `w*h*bytesPerPixel` pixels + `floor((w+7)/8)*h` bitmask bytes. — [rfbproto §Cursor](https://github.com/rfbproto/rfbproto/blob/master/rfbproto.rst). Whether the server stops drawing the pointer into the framebuffer is not mandated: RFC/rfbproto say only that the client "is declaring that it is capable of drawing a mouse cursor locally". — [vncdotool specs/cursor.md](https://github.com/sibson/vncdotool/blob/main/specs/cursor.md)
- Measured server behaviour (vncdotool `specs/cursor.md`):
  - TigerVNC, QEMU, Selenoid: pointer not painted into the framebuffer.
  - wayvnc paints it ~70 ms after a move.
  - **x11vnc (18×18) and libvncserver-example (32×32) paint it and stop when −239 is offered.**
  - **UltraVNC** paints it and stops "usually, if −232 was offered too — not reliably".
  - **TightVNC and TigerVNC WinVNC** paint it and stop "only when this client moved the pointer".
  - "On Windows it never is [absent]: GDI screen capture excludes the hardware cursor, so every Windows server composites it in deliberately".
  - PointerPos −232 carries position only (bare 12-byte header).
  - [specs/cursor.md](https://github.com/sibson/vncdotool/blob/main/specs/cursor.md)
- vncdotool 2.0 defaults to offering −239 and −232 and discarding the shape, so captures have "no pointer, on any server". — [specs/cursor.md](https://github.com/sibson/vncdotool/blob/main/specs/cursor.md), [client.py `vncConnectionMade`](https://github.com/sibson/vncdotool/blob/main/vncdotool/client.py)
- ContinuousUpdates/Fence are not in RFC 6143. Fence "is a barrier, not an idle detector". — [specs/screen-stability.md](https://github.com/sibson/vncdotool/blob/main/specs/screen-stability.md)

### Inferences
- **Screenshot algorithm (one-shot client):**
  ```
  send SetEncodings (+ SetPixelFormat if needed); send FBUR(incremental=0, full screen)
  covered = bytearray(w*h)   # 1 byte/pixel; mark with slice assignment per rect row
  loop: read message; for each Raw/CopyRect rect: blit + mark covered
        (Cursor/PointerPos/DesktopName/LastRect: parse & ignore; DesktopSize/ExtDesktopSize: reallocate fb+mask,
         then send FBUR(incremental=0) only for DesktopSize, never in reply to ExtendedDesktopSize)
        after each FramebufferUpdate: if covered.count(1)==w*h -> done
                                      elif coverage grew -> send another FBUR(0) ; else give up after N tries / timeout
  ```
  `covered.count(1)` runs in C, about 1.9 ms per call for a 1920×1080 mask [local test]. The [local test] client used this approach successfully against TigerVNC (16 rects) and x11vnc.
- **wait-stable(quiet_ms, timeout, region=None):** after the initial full frame, send FBUR(incremental=1) and keep exactly one outstanding (re-send right after each FramebufferUpdate is consumed). Use `socket.settimeout(remaining_quiet)`. On each update, compare the affected region's bytes against the previous frame (a bytes slice compare per row) and reset the quiet timer only on a real difference inside `region`. Return when the quiet timer expires, and fail at `timeout`. Let the caller exclude blinking alarm lamps or clocks with a region or exclusion mask.
- **wait-change(timeout, region):** take a baseline, keep one incremental request outstanding, return on the first update that changes pixels in the region. Optionally follow with wait-stable so the PNG is not mid-transition.
- For an HMI agent, request −239 (and −232) so screenshots are cursor-free on servers that composite the pointer. Parse but discard the cursor payload: `w*h*bpp + ((w+7)//8)*h` bytes. Do not depend on it, because Windows-based panels may still paint a pointer.
- Request −223 (DesktopSize) so a screen-mode change does not kill the connection. Skip −308 unless needed: it forces an extra pseudo-rect on every non-incremental request and adds loop-avoidance rules.

### Gaps
- No data found on how often industrial HMI VNC servers answer non-incremental requests only partially. The coverage-mask loop handles it regardless.
- Behaviour of HMI servers that send periodic no-op updates (which would defeat "no updates for N ms" detection unless pixels are compared) is unknown. vncdotool lists it as an open question.

---

## 5. PointerEvent: masks, tap/click, drag, long-press, touch-panel interpretation

### Takeaway
PointerEvent is 6 bytes: `05 | mask | x | y`. A tap is three events at the same coordinates in one connection: move (mask 0) → press (mask 1) → release (mask 0). Many clients send press and release back-to-back. For HMIs, add a short hold (about 50–150 ms, configurable) and release before disconnecting. Coordinates must be sent explicitly on every event because pointer state does not survive across connections.

### Cited Findings
- `U8 5, U8 button-mask, U16 x, U16 y`. Bits 0–7 = buttons 1–8: 0 left, 1 middle, 2 right, 3 wheel up, 4 wheel down, 5 wheel left, 6 wheel right, 7 back. "each step of the wheel is represented by a press and release of a certain button". An ExtendedMouseButtons extension reuses bit 7 as a marker, only after negotiation. — [rfbproto §PointerEvent](https://github.com/rfbproto/rfbproto/blob/master/rfbproto.rst)
- vncdotool: `mousePress` = `mouseDown` + `mouseUp` with no delay between them, each sending `pointerEvent(self.x, self.y, buttonmask)`. `mouseMove` sends the position with the current mask. `mouseDrag` steps the pointer with `pause(0.2)` per step. — [client.py](https://github.com/sibson/vncdotool/blob/main/vncdotool/client.py)
- **[local test]** The stdlib emulator logged vncdotool 2.0.0's `move 150 120 click 1` as: pointer mask 0 at (150,120) → ~41 ms → mask 1 → ~0.1 ms → mask 0. vncdotool's SetEncodings was `[7, 16, 5, 0, -239, -232, -223, -308, -224, -258]`.
- One-shot pitfall documented by vncdotool: "the CLI reconnects on every invocation, so pointer state … are all paid for again each step, and a `click` issued in a later invocation than its `move` lands at (0, 0)". — [vncdotool specs/agent-friendly.md](https://github.com/sibson/vncdotool/blob/main/specs/agent-friendly.md)
- **Qt VNC plugin** (embedded Qt HMIs):
  - Each PointerEvent becomes a Qt mouse event at the event's own x/y.
  - Press vs release is inferred by comparing the new mask with a `static int buttonState`: greater means `MouseButtonPress`, smaller means `MouseButtonRelease`, equal means `MouseMove`. The state is static, so it is shared across clients.
  - Only bits 0–2 are mapped (left/middle/right). Wheel bits are ignored.
  - [qvncclient.cpp](https://github.com/qt/qtbase/blob/dev/src/plugins/platforms/vnc/qvncclient.cpp), [qvnc.cpp `QRfbPointerEvent::read`](https://github.com/qt/qtbase/blob/dev/src/plugins/platforms/vnc/qvnc.cpp)
- Example of HMI-runtime touch semantics (Siemens WinCC OA, local touch, not VNC-specific): touch gestures are "mapped to the corresponding mouse event"; a long tap triggers a right-click after the finger stays down "for 700 milliseconds"; "there is an internal 200msec delay before any event is triggered". — [WinCC OA Touch Support](https://www.winccoa.com/documentation/WinCCOA/latest/en_US/Referenz_VISION/Referenz_VISION-151.html)
- Agent-facing screenshots are often downscaled. The model's coordinates must then be mapped back to server pixels. RFB has "no portable server-side scaling (UltraVNC's SetScale is one server's)". — [specs/agent-friendly.md](https://github.com/sibson/vncdotool/blob/main/specs/agent-friendly.md)

### Inferences
- **Tap:** `pointer(x,y,0)`; sleep ~20–50 ms; `pointer(x,y,1)`; sleep `hold_ms` (default ~100 ms); `pointer(x,y,0)`; then optionally wait-stable. The initial move matters for servers or toolkits that synthesise enter or hover before press, and costs nothing.
- **Long-press:** the same sequence with `hold_ms` = 1000–3000 (HMI-specific). The server keeps the pressed state, so no repeated events are needed.
- **Drag/swipe:** press at the start point, then send moves with mask 1 at ~10–20 px or ~15–30 ms steps, then release at the end point. Some HMI widgets (sliders) need intermediate moves rather than a jump.
- **Safety:** in a `finally:` block, send `pointer(x,y,0)` (and key-ups) before closing, so a crash never leaves a button "held". Release-on-disconnect behaviour is not specified by RFB. Use `TCP_NODELAY` so the timing of small input messages is preserved.
- Injected VNC input is mouse input. Touch-only runtime behaviour such as long-press = right-click may or may not apply to injected mouse events. The emulator should model a configurable "long-press threshold" so tests can cover both.

### Gaps
- No primary vendor documentation found on minimum press duration or debounce for specific HMI VNC servers (Sm@rtServer, Pro-face, Weintek…). Defer to the HMI-vendor research. A Qt bug about Slider/Toggle release via VNC (QTBUG-110818) showed up in search, but the tracker page could not be read from this environment.

---

## 6. KeyEvent and X11 keysyms (ASCII, specials, modifiers, Japanese)

### Takeaway
KeyEvent is 8 bytes: `04 | down | 00 00 | U32 keysym`. For printable Latin-1 the keysym equals the code point. Specials are in the 0xFF00 range. Non-Latin-1 characters use `0x01000000 + codepoint`, but server support is inconsistent: TigerVNC/Xvnc yes, UltraVNC only with "EnableUnicodeInput", TigerVNC WinVNC and the Qt VNC plugin drop them. For Japanese text on an HMI, plan to tap the HMI's own on-screen keyboard rather than rely on keysyms.

### Cited Findings
- `U8 4, U8 down-flag, 2 pad, U32 key`. Clients handle auto-repeat and send only repeated "down" events for a held key. — [rfbproto §KeyEvent](https://github.com/rfbproto/rfbproto/blob/master/rfbproto.rst)
- Common keysyms: BackSpace 0xff08, Tab 0xff09, Return/Enter 0xff0d, Escape 0xff1b, Insert 0xff63, Delete 0xffff, Home 0xff50, End 0xff57, Page Up 0xff55, Page Down 0xff56, Left 0xff51, Up 0xff52, Right 0xff53, Down 0xff54, F1 0xffbe … F12 0xffc9, Shift L/R 0xffe1/0xffe2, Control L/R 0xffe3/0xffe4, Meta L/R 0xffe7/0xffe8, Alt L/R 0xffe9/0xffea. — [rfbproto §KeyEvent](https://github.com/rfbproto/rfbproto/blob/master/rfbproto.rst)
- Interpretation rules:
  - Shift state is only a hint, so servers may fake Shift.
  - Upper and lower case keysyms are significant.
  - Servers should ignore lock keysyms.
  - Ctrl/Alt modify: "there are no keysyms for ASCII control characters such as ctrl-a; these should be generated by viewers sending a Control press followed by an 'a' press".
  - Shift+Tab is preferred over ISO_Left_Tab.
  - [rfbproto](https://github.com/rfbproto/rfbproto/blob/master/rfbproto.rst); [RFC 6143 §7.5.4](https://www.rfc-editor.org/rfc/rfc6143)
- Unicode: "Modern versions of the X Window System handle keysyms for Unicode characters, consisting of the Unicode character with the hex 1000000 bit set. For maximum compatibility, if a key has both a Unicode and a legacy encoding, clients should send the legacy encoding." — [RFC 6143 §7.5.4](https://www.rfc-editor.org/rfc/rfc6143)
- vncdotool's `_char_keysym`: code point ≤ 0xFF → itself, else `0x01000000 + codepoint`. `keyPress` presses all keys of a combo in order and releases them in reverse. — [client.py](https://github.com/sibson/vncdotool/blob/main/vncdotool/client.py)
- **Server support for Unicode keysyms:**
  - TigerVNC Xvnc adds unknown keysyms to a free keycode at runtime (`vncAddKeysym`, log "Added unknown keysym"). — [vncInput.c](https://github.com/TigerVNC/tigervnc/blob/master/unix/xserver/hw/vnc/vncInput.c)
  - TigerVNC's Windows server logs "Ignoring unknown keysym" and "Ignoring unrecognised Latin-1 keysym". — [win/rfb_win32/SInput.cxx](https://github.com/TigerVNC/tigervnc/blob/master/win/rfb_win32/SInput.cxx)
  - UltraVNC converts `keysym & 0x01000000` to UTF-16 and injects with `KEYEVENTF_UNICODE` only when the per-client `unicode` flag is set from the server setting `EnableUnicodeInput` (there is also a separate `EnableJapInput`). — [vnckeymap.cpp](https://github.com/ultravnc/UltraVNC/blob/main/winvnc/winvnc/vnckeymap.cpp), [vncserver.cpp](https://github.com/ultravnc/UltraVNC/blob/main/winvnc/winvnc/vncserver.cpp)
  - The Qt VNC plugin maps keysyms through a fixed table. Anything not in it and > 0xFF yields no key (`unicode = key` only `if (key <= 0xff)`). — [qvnc.cpp `QRfbKeyEvent::read`](https://github.com/qt/qtbase/blob/dev/src/plugins/platforms/vnc/qvnc.cpp)
- **[local test]** The stdlib emulator received `0x01003042` (U+3042 'あ') as a normal KeyEvent. Transport is never the issue; server-side interpretation is.
- vncdotool's plan lists "QEMU keysym gaps for symbol characters (#269)" and a keysym audit across layouts as open work. — [server-compatibility-plan.md](https://github.com/sibson/vncdotool/blob/main/specs/server-compatibility-plan.md)
- noVNC ships a keysym table (`core/input/keysymdef.js`, MPL-2.0) as a readable mapping reference. — [noVNC keysymdef.js](https://github.com/novnc/noVNC/blob/master/core/input/keysymdef.js)

### Inferences
- **Client API:**
  - `type "text"`: for each char, cp ≤ 0xFF → keysym = cp, else 0x01000000+cp; `\n` → Return 0xff0d, `\t` → Tab 0xff09; send down then up, with a ~10–30 ms gap per key for slow HMIs.
  - `key "ctrl+alt+Delete"`: a name table of about 40 entries (BackSpace, Tab, Return, Escape, Delete, Home/End/PgUp/PgDn, arrows, F1–F12, Shift/Control/Alt/Meta/Super, space); press in order, release in reverse.
  - For uppercase letters just send the uppercase keysym. Servers fake Shift.
- **Japanese:** sending `0x01000000+cp` is legal and harmless, but expect it to be dropped by many embedded servers. Robust paths: (a) tap the HMI's soft keyboard via screenshots; (b) half-width katakana via legacy kana keysyms (X11 `keysymdef.h` 0x04a1–0x04df) only where the server's keymap includes them — not verified here; (c) Extended Clipboard (UTF-8, zlib-compressed, capability-negotiated) only where the server supports it and the HMI field accepts paste. Probably rare on HMIs.
- Emulator: log the raw keysym and down flag, plus a decoded character (keysym ≤ 0xFF → chr, 0x01xxxxxx → chr(k & 0xFFFFFF), else a name) for test assertions.

### Gaps
- No primary source on Unicode keysym handling in RealVNC Server or in industrial HMI VNC servers. Must be probed on the target panel.

---

## 7. Other server→client messages a minimal client must parse or skip; client→server ClientCutText

### Takeaway
A minimal client must understand message types 0–3 (FramebufferUpdate, SetColourMapEntries, Bell, ServerCutText). Anything else can only appear after the client opted into an extension. An unknown type cannot be skipped because messages are not length-prefixed, so the client must drop the connection with a clear error.

### Cited Findings
- Server→client types every client must support: 0 FramebufferUpdate, 1 SetColourMapEntries, 2 Bell, 3 ServerCutText. Optional types (150 EndOfContinuousUpdates, 248 ServerFence, 250 xvp, 255 QEMU…) may be sent only after "extension-specific confirmation from the client; usually a request for a given pseudo-encoding". — [rfbproto §Server to Client Messages](https://github.com/rfbproto/rfbproto/blob/master/rfbproto.rst)
- **SetColourMapEntries:** `U8 1, 1 pad, U16 first-colour, U16 n`, then `n × (U16 r, U16 g, U16 b)`, i.e. 5 + 6n bytes after the type byte. **Bell:** `U8 2` only. **ServerCutText:** `U8 3, 3 pad, U32 length, text` (ISO 8859-1, LF line ends). — [rfbproto](https://github.com/rfbproto/rfbproto/blob/master/rfbproto.rst)
- **ClientCutText** (client→server): `U8 6, 3 pad, U32 length, Latin-1 text`. With Extended Clipboard (0xc0a1e5ce) negotiated, *length* becomes **signed**, and a negative value means an extended-format message of `abs(length)` bytes. — [rfbproto §ClientCutText, §Extended Clipboard](https://github.com/rfbproto/rfbproto/blob/master/rfbproto.rst)
- vncdotool suspected its own hangs (#322) came from parsing ServerCutText length as unsigned while "TigerVNC's Extended Clipboard sends a *negative* length". — [server-compatibility-plan.md](https://github.com/sibson/vncdotool/blob/main/specs/server-compatibility-plan.md)
- Client→server types all servers must support: 0 SetPixelFormat, 2 SetEncodings, 3 FramebufferUpdateRequest, 4 KeyEvent, 5 PointerEvent, 6 ClientCutText. Optional types require prior confirmation. — [rfbproto §Client to Server Messages](https://github.com/rfbproto/rfbproto/blob/master/rfbproto.rst)
- Pseudo-rect payload sizes a client may meet if it requested them: LastRect 0; DesktopSize 0; PointerPos (−232) 0; Cursor `w*h*bpp + ((w+7)//8)*h`; ExtendedDesktopSize `4 + 16*n`; DesktopName (−307) `U32 len + name`. — [rfbproto §Pseudo-encodings](https://github.com/rfbproto/rfbproto/blob/master/rfbproto.rst); vncdotool [specs/cursor.md](https://github.com/sibson/vncdotool/blob/main/specs/cursor.md)

### Inferences
- Parse ServerCutText length as signed (`">3xi"`). If negative, skip `-length` bytes. Defensive even without requesting Extended Clipboard.
- Bell from an HMI can be logged as an "alarm beep" event (useful to the agent).
- The client must handle SetColourMapEntries even when it requested true colour, but it only matters if it requested or accepted a colour-mapped format. Store the map and convert 8-bit indices with `bytes.translate` per channel.
- Guard sizes: cap the reason or cut-text length (e.g. ≤ 1 MB) and the rect area (≤ framebuffer) to avoid a hostile or buggy server forcing huge reads. vncdotool caps `MAX_MESSAGE_PAYLOAD = 1 << 20` — [rfb.py](https://github.com/sibson/vncdotool/blob/main/vncdotool/rfb.py).

### Gaps
- None material.

---

## 8. PNG writing and image ops with zlib + struct only; performance tricks

### Takeaway
A correct RGB PNG writer is about 10 lines (signature, IHDR, one IDAT of `zlib.compress(b''.join(b'\x00'+row ...))`, IEND, CRC via `zlib.crc32`). All pixel work must use bytes/bytearray slicing and `bytes.translate`, never per-pixel Python loops. BGRX→RGB for 1920×1080 takes about 10 ms with slicing versus about 700 ms with a per-pixel loop. PNG encoding takes about 35 ms. Downscale by integer factors, crop, and draw grid overlays with slice assignment, all in milliseconds.

### Cited Findings
- PNG (W3C Recommendation, Third Edition, **24 June 2025**):
  - Signature `89 50 4E 47 0D 0A 1A 0A`.
  - IHDR = width (4), height (4), bit depth (1), colour type (1), compression (only 0), filter method (only 0), interlace (0 none / 1 Adam7).
  - Each chunk = `U32 length, 4-byte type, data, U32 CRC`, with the CRC over type + data (not length).
  - Each scanline is preceded by a filter-type byte that is fed to compression.
  - "The concatenation of the contents of all the IDAT chunks makes up a zlib datastream", so a single IDAT is valid.
  - [PNG 3rd Ed.](https://www.w3.org/TR/png-3/)
- **[local test]** benchmarks (CPython 3.13.18, Linux; synthetic flat-colour HMI-like content):

| Size | BGRX→RGB (slicing) | PNG encode (zlib 6) | PNG size | grid overlay | 2× downscale | naive per-pixel loop |
|---|---|---|---|---|---|---|
| 800×480 | 2.7 ms | 6.7 ms | 9 kB | 0.4 ms | 0.5 ms | 114 ms |
| 1024×600 | 3.5 ms | 10.5 ms | 17 kB | 0.3 ms | 0.8 ms | 226 ms |
| 1280×800 | 5.5 ms | 17.3 ms | 28 kB | 1.2 ms | 0.8 ms | 441 ms |
| 1920×1080 | 10.4 ms | 35.3 ms | 56 kB | 3.4 ms | 1.8 ms | 703 ms |

- **[local test]** RGB565 (LE) → RGB888 for 1920×1080 without per-pixel loops took 27 ms, verified against a naive decoder. Method: split hi/lo bytes by slicing, map R/B with `bytes.translate`, and build G as `(int.from_bytes(hi.translate(tGh)) | int.from_bytes(lo.translate(tGl))).to_bytes(n)` (the bit fields are disjoint, so a big-int OR combines them in C).
- **[local test]** The PNG output decoded identically in Pillow (used only as a test oracle).

### Verified snippet
```python
import struct, zlib
def png_bytes(w, h, rgb, level=6):                      # rgb: w*h*3 bytes
    def chunk(t, d): return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    s = w * 3
    raw = b"".join(b"\x00" + rgb[y*s:(y+1)*s] for y in range(h))     # filter 0 per row
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, level)) + chunk(b"IEND", b""))

def bgrx_to_rgb(buf, n):            # 32bpp LE, R@16 G@8 B@0 -> RGB
    out = bytearray(n * 3); out[0::3] = buf[2::4]; out[1::3] = buf[1::4]; out[2::3] = buf[0::4]; return out

def downscale_int(rgb, w, h, k):    # nearest neighbour, integer factor
    nw, nh, s, rows = w // k, h // k, w * 3, []
    for y in range(0, nh * k, k):
        row = rgb[y*s : y*s + nw*k*3]; r = bytearray(nw * 3)
        r[0::3] = row[0::3*k]; r[1::3] = row[1::3*k]; r[2::3] = row[2::3*k]; rows.append(r)
    return nw, nh, b"".join(rows)

def grid(rgb, w, h, step=100, c=b"\xff\x00\xff"):
    b, s = bytearray(rgb), w * 3
    for y in range(0, h, step): b[y*s:(y+1)*s] = c * w                   # horizontal line
    for x in range(0, w, step):
        for i in range(3): b[x*3+i::s] = bytes([c[i]]) * h               # vertical line, strided slice
    return b
```

### Inferences
- Crop = `b"".join(rgb[(y*w+x)*3:(y*w+x+cw)*3] for y in range(y0, y0+ch))`. Non-integer scaling: precompute a column index list once, and per output row build the row with slicing of a source row (or downscale by the nearest integer factor and accept slightly different sizes). Coordinate mapping for the agent is `server = round(img * scale)`.
- Grid labels can be drawn with the same bitmap-font blitter as the emulator (§9). Use about 1 label per gridline intersection, which is a few hundred small blits and negligible time.
- zlib level 1–3 roughly halves encode time with slightly larger files. Level 6 is fine at these sizes. For PNG fidelity keep 8-bit RGB (colour type 2). Grey or palette PNGs are unnecessary.
- Python per-pixel loops are 50–70× slower here. Any operation that cannot be expressed as slices or translate (e.g. alpha blending a cursor) should be restricted to small areas.

### Gaps
- Real HMI screenshots (gradients, photos, anti-aliased fonts) compress less than the synthetic test. PNG encode times may be about 2× higher. Not measured on real panel captures.

---

## 9. The HMI emulator: minimal stdlib RFB server design, auth, concurrency, fonts

### Takeaway
A stdlib RFB server that serves Raw only is about 150 lines on `socketserver.ThreadingTCPServer`:
- handshake (3.3/3.7/3.8, None or VNC auth)
- ServerInit (32bpp BGRX)
- a message loop for types 0/2/3/4/5/6
- a per-client "pending incremental request" served when the scene's change counter moves

It interoperated with vncdotool 2.0.0 out of the box [local test]. Render text with public-domain bitmap fonts: font8x8, which includes hiragana, and X.org misc-misc, whose `12x13ja.bdf` contains about 19k glyphs including kanji. Scale by integer pixel replication.

### Cited Findings
- Server duties per spec:
  - Send ProtocolVersion first. Accept client replies of 3.3/3.7/3.8 ("3.5 … should be interpreted by all servers as 3.3").
  - 3.7+: send the security list. 3.3: send a `U32` type.
  - SecurityResult (with a reason in 3.8 on failure). For None, 3.8 needs SecurityResult and 3.3/3.7 do not.
  - Read ClientInit, then send ServerInit.
  - Must support client messages 0, 2, 3, 4, 5, 6. Should "only produce raw encoding unless the client specifically asks for some other encoding".
  - Requests partly outside the framebuffer must be cropped.
  - [rfbproto](https://github.com/rfbproto/rfbproto/blob/master/rfbproto.rst); [RFC 6143](https://www.rfc-editor.org/rfc/rfc6143)
- The Qt VNC plugin is a real-world "minimal" server design: it always offers 3.3 + None, handles SetPixelFormat, SetEncodings, FBUR, Key, Pointer and ClientCutText, marks the area dirty on a non-incremental request, sets `m_wantUpdate`, and sends when dirty. — [qvncclient.cpp](https://github.com/qt/qtbase/blob/dev/src/plugins/platforms/vnc/qvncclient.cpp) (Qt is LGPL/GPL/commercial; reference only, do not copy)
- **[local test]** prototype emulator `miniserver.py` (about 150 lines, stdlib only):
  - `ThreadingTCPServer(daemon_threads=True, allow_reuse_address=True)`.
  - Per client: handshake → VNC auth (`os.urandom(16)` challenge, verified with the DES above) → ServerInit 800×480 BGRX → loop with `socket.settimeout(0.05)`.
  - On each timeout or message it checks `pending_incremental and sent_serial != scene.serial`, then sends one Raw rect of the requested area.
  - Input events are appended to a JSONL log with timestamps.
  - Results: the prototype client authenticated, got a full frame, tapped a "button" and received the changed frame. A wrong password got SecurityResult 1 + reason. **vncdotool 2.0.0** (`vncdo -s 127.0.0.1::5950 -p … move 150 120 click 1 capture`) connected, authenticated, clicked and wrote an 800×480 PNG whose button pixel had changed colour.
- vncpy (itsvic-dev): "a tiny implementation of RFC 6143 (RFB) version 3.8, which just sends a static image". It uses `socketserver`, supports raw and zlib (6, `compressobj` + `Z_FULL_FLUSH`), "does not support 3.3 and 3.7 clients", needs Pillow to load the image, and the repo has **no licence file** (last commit 2024-06-06). — [vncpy](https://github.com/itsvic-dev/vncpy)
- nug-server: asyncio RFB server for a KVM switch. Licence GPLv3; depends on `opencv-python-headless` and `zeroconf`; last commit 2022-05-04. — [nug-server](https://github.com/sibyx/nug-server)
- pyvncs 0.0.5 (2024-04-08) depends on pyDes, pynput, numpy, Pillow-PIL, elevate and pyautogui, so it is not stdlib. — [PyPI pyvncs](https://pypi.org/project/pyvncs/)
- vncdotool has no Python server. Its tests run against real servers (TigerVNC, x11vnc, wayvnc, QEMU, LibVNCServer examples, KasmVNC, UltraVNC/TightVNC/TigerVNC-Windows, macOS) and use event sinks (a `vncev` container, `xev`-style logs) to verify input. — [server-compatibility-plan.md](https://github.com/sibson/vncdotool/blob/main/specs/server-compatibility-plan.md)
- **font8x8** (Daniel Hepper): "License: Public Domain". 8 bytes per glyph, row-wise. "The least significant bit of each byte corresponds to the first pixel in a row". Files include `font8x8_basic.h` (U+0000–007F), `font8x8_latin.h`, `font8x8_box.h`, `font8x8_block.h`, `font8x8_greek.h` and **`font8x8_hiragana.h`**. Last commit 2019-07-08. — [font8x8 README](https://github.com/dhepper/font8x8)
- X.org **misc-misc** bitmap fonts: COPYING says "Public domain font. Share and enjoy." `5x7.bdf` is `-Misc-Fixed-Medium-R-Normal--7-70-75-75-C-50-ISO10646-1`. **`12x13ja.bdf`** (ISO10646-1, `CHARS 19208`) and `18x18ja.bdf` (19168 chars) carry `COPYRIGHT "Public domain font. Share and enjoy."`. — [xorg/font/misc-misc](https://gitlab.freedesktop.org/xorg/font/misc-misc)

### Inferences
- **Recommended emulator architecture** (all stdlib, Windows + Linux):
  - `ThreadingTCPServer` with one thread per client. Avoid `ForkingTCPServer`, which is POSIX-only.
  - Run it in-process for pytest (`serve_forever()` in a daemon thread, `shutdown()` in teardown) or as `uv run --no-project emulator.py --port 5900 --password … --scenario …`. asyncio also works, but threads keep the HMI state machine simple and blocking `recv` exact-reads easy.
  - Shared `Scene` object holding: a BGRX `bytearray` framebuffer; a monotonically increasing `serial` (or dirty-rect list); a `threading.Lock`; an HMI state machine (screens, buttons, numeric displays, alarms); and an append-only event log (JSONL: timestamp, client id, type, x, y, mask, keysym, down, decoded char, hit widget, resulting action).
  - Per client: an exact-read helper (`recv` until n bytes); `pending` request; `sent_serial`. A 20–50 ms socket timeout gives a poll loop to push updates, or use a `threading.Condition` that the scene notifies on change. **All writes to a client socket happen on that client's own thread.**
  - Updates: on a non-incremental request send the requested area immediately. On an incremental request send only if `serial` changed (optionally only dirty rects), else keep it pending. Raw only.
  - Optionally split into ≤ 64K-pixel rects like TigerVNC, to exercise the client's multi-rect path. Optionally a "partial answer" mode and a "cursor-only first update" mode, to reproduce the UltraVNC/TightVNC/Windows quirks in CI.
  - SetPixelFormat: support at least 32bpp true colour with arbitrary shifts and endianness, plus 16bpp (convert from BGRX with slicing and translate), so real viewers (noVNC, TigerVNC vncviewer, RealVNC Viewer) can be used for manual debugging. Reject colour-mapped formats by closing (as Qt does).
  - SetEncodings: just record. Honour −223 if the emulator supports a resolution switch (send DesktopSize alone, as the last rect, only on real changes).
  - Unknown message type: log and close (cannot resync).
  - Configurable knobs for tests: protocol version offered (3.3/3.7/3.8/3.889/4.001), security types offered, auth failure reason text, shared policy (always / never / refuse-when-busy / kick-others), long-press threshold, artificial update latency, periodic animation (blinking alarm) to test wait-stable regions.
- **Ground truth for tests:** the emulator's event log plus its scene state (current screen id, widget values) let tests assert "agent tapped button X at screen Y" without pixel heuristics. Expose the log over a side channel (file path or a tiny HTTP/JSON endpoint via `http.server`), not over RFB.
- **Text rendering:**
  - Embed font8x8 basic and hiragana as Python byte tables. They are public domain, so attribution is courtesy only.
  - Blit glyph `g` at scale `s` by building each output row as `bytes` (`fg*s` or `bg*s` per bit) and slice-assigning it `s` times. That is fast enough for HMI labels.
  - For kanji labels, pre-extract only the needed glyphs from `12x13ja.bdf` at development time (BDF is plain text: `ENCODING`, `BBX`, `BITMAP` hex rows, MSB-first) into an embedded dict. The whole BDF is about 2.9 MB, so do not ship it.
  - Integer scaling ×2/×3 gives 16–39 px text, which suits HMI numeric displays. 7-segment-style digits can be drawn with plain rectangles.

### Gaps
- No existing permissively-licensed, stdlib-only Python RFB server was found. vncpy has no licence and needs Pillow; others are GPL or have heavy dependencies. Writing it from scratch is the practical route, and is small.
- The emulator's compatibility with TigerVNC vncviewer, noVNC and RealVNC Viewer was not tested here (only the prototype client and vncdotool 2.0.0 were).

---

## 10. Existing Python client implementations: licences, dependencies, what to learn

### Takeaway
No existing Python VNC client is stdlib-only:
- vncdotool 2.0.0: MIT, but needs Twisted, Pillow, cryptography and autobahn.
- asyncvnc: GPL-3.0, needs numpy, cryptography and keysymdef.
- python-vnc-viewer: Twisted + pygame, unmaintained.

The valuable part is vncdotool's design specs (2026), which document real-server quirks and agent-oriented behaviour. Reimplement the ideas; copy code only from MIT sources and keep their notices.

### Cited Findings
- **vncdotool 2.0.0**:
  - Released 2026-12-10 (changelog); PyPI upload 2026-12-11.
  - `license = "MIT"` (LICENSE.txt "Copyright (c) 2010 Marc Sibson"). `requires-python >= 3.11`. Dependencies: `Twisted[tls]`, `Pillow`, `cryptography>=43`, `autobahn`.
  - Earlier: 1.2.0 (2023) imported `Cryptodome` (pycryptodomex). 2.x uses `cryptography`'s `TripleDES` for VNC auth.
  - [PyPI vncdotool](https://pypi.org/project/vncdotool/), [pyproject.toml](https://github.com/sibson/vncdotool/blob/main/pyproject.toml), [CHANGELOG.md](https://github.com/sibson/vncdotool/blob/main/CHANGELOG.md), [rfb.py](https://github.com/sibson/vncdotool/blob/main/vncdotool/rfb.py)
- vncdotool's protocol surface:
  - Versions 3.3/3.7/3.8 plus the quirks 3.889/4.0/4.1/5.0.
  - Security None, VNC, VeNCrypt, ARD DH(30).
  - Encodings Raw, CopyRect, RRE, CoRRE, Hextile, ZRLE (Tight was added later per default-encodings.md).
  - Pseudo-encodings Cursor, DesktopSize, LastRect, QEMU Extended Key.
  - Its default encoding preference is Tight, ZRLE, Hextile, Raw, with CopyRect deliberately left out "pending measurement".
  - [server-compatibility-plan.md](https://github.com/sibson/vncdotool/blob/main/specs/server-compatibility-plan.md), [default-encodings.md](https://github.com/sibson/vncdotool/blob/main/specs/default-encodings.md)
- vncdotool's agent-facing design notes (2026):
  - Per-invocation reconnect loses pointer state.
  - Screenshots for models should be downscaled with coordinates mapped back. They cite Anthropic computer-use guidance (checked 2026-12-10): older models ≤1568 px long edge / ~1.15 MP; Claude 4.7+ ≤2576 px long edge; recommended desktop sizes 1024×768 or 1280×720, nothing above 1920×1080. The API "rejects an oversized computer-use screenshot rather than shrinking it".
  - These are secondary citations of vendor docs.
  - [specs/agent-friendly.md](https://github.com/sibson/vncdotool/blob/main/specs/agent-friendly.md)
- **asyncvnc 1.3.0** (2023-02-26): licence GPL (LICENSE = GNU GPL v3). Requires `cryptography`, `keysymdef`, `numpy`. Behaviour: always replies 3.8, supports security 33 (Apple), 1, 2, requests only zlib, decodes Raw/zlib into a numpy RGBA array. — [PyPI asyncvnc](https://pypi.org/project/asyncvnc/), [asyncvnc.py](https://github.com/barneygale/asyncvnc/blob/main/asyncvnc.py)
- **python-vnc-viewer** (techtonik): Twisted + pygame, bundles `pyDes.py`, last commit 2015-08-29. — [python-vnc-viewer](https://github.com/techtonik/python-vnc-viewer)
- No PyPI packages exist named `python-vnc-client` or `vnc` (PyPI JSON 404 on 2026-12-11). — [PyPI](https://pypi.org/)
- **noVNC** (JavaScript, MPL-2.0 core) is the most readable full client: `core/rfb.js` (version table, `_sendEncodings`, pseudo-encoding handling) plus `core/decoders/*`. — [noVNC rfb.js](https://github.com/novnc/noVNC/blob/master/core/rfb.js), [LICENSE.txt](https://github.com/novnc/noVNC/blob/master/LICENSE.txt)

### Inferences
- Lessons to adopt:
  1. A version table with a cap at 3.8, never replying higher than the server.
  2. Coverage-mask "full frame" logic with retry.
  3. A stability wait that keeps one incremental request outstanding and compares pixels.
  4. Request Cursor/PointerPos for pointer-free captures.
  5. Do not send SetPixelFormat unless needed.
  6. Signed ServerCutText length.
  7. Fail loudly with timeouts and clear errors (vncdotool's biggest historical bug class was hangs).
  8. For agents, put move+press+release in one connection with explicit coordinates.
- Licence plan: our own stdlib code (MIT). Optional borrowing from vncdotool (MIT, keep the notice). Avoid asyncvnc (GPL) and Qt (LGPL/GPL). noVNC (MPL-2.0) is file-level copyleft, so reading it is fine but copying code means keeping those files MPL.

### Gaps
- vncdotool's `README.md` and `docs/` were not reviewed in depth. Its GitHub issue tracker (e.g. #90, #275, #322) could not be reached from this environment (the GitHub API was blocked; raw files and `git clone` worked).

---

## 11. Interoperability pitfalls checklist (client and emulator)

### Takeaway
Most real-world breakage comes from version and auth negotiation, partial or odd first updates, pixel-format assumptions and hangs. A defensive client with strict timeouts, a coverage mask and a conservative encodings list avoids nearly all of it.

### Cited Findings
- **Replying a higher version than offered** stalls the Qt VNC plugin (3.3-only, progresses only on a 3.3 reply). — [qvncclient.cpp](https://github.com/qt/qtbase/blob/dev/src/plugins/platforms/vnc/qvncclient.cpp). RFC: unknown 3.x → 3.3 — [RFC 6143](https://www.rfc-editor.org/rfc/rfc6143). noVNC rejects unknown versions outright — [rfb.js](https://github.com/novnc/noVNC/blob/master/core/rfb.js).
- **3.3 servers choose the security type unilaterally** (U32 0/1/2). The client cannot choose. — [rfbproto](https://github.com/rfbproto/rfbproto/blob/master/rfbproto.rst)
- **No SecurityResult after None in 3.3/3.7.** Reading 4 bytes there desynchronises the stream (the client would eat ServerInit bytes). — [RFC 6143 App. A](https://www.rfc-editor.org/rfc/rfc6143)
- **Shared=0 kicks other viewers** (TigerVNC default `DisconnectClients=on`, LibVNCServer without `dontDisconnect`). **Single-client servers refuse a second connection** (x11vnc default; LibVNCServer/TigerVNC with dontDisconnect/DisconnectClients=0). — [Xvnc.man](https://github.com/TigerVNC/tigervnc/blob/master/unix/xserver/hw/vnc/Xvnc.man), [rfbserver.c](https://github.com/LibVNC/libvncserver/blob/master/src/libvncserver/rfbserver.c), [x11vnc help.c](https://github.com/LibVNC/x11vnc/blob/master/src/help.c); **[local test]**
- **Partial answers to full-screen requests** (UltraVNC; TightVNC dribbling over ≥3 answers) and **pseudo-rect-only first answers** (TigerVNC/TightVNC on Windows sending a cursor shape first). — [vncdotool CHANGELOG 2.0.0](https://github.com/sibson/vncdotool/blob/main/CHANGELOG.md)
- **0xFFFF rect count + LastRect**: only if LastRect was requested (LibVNCServer does this for Tight). — [rfbproto](https://github.com/rfbproto/rfbproto/blob/master/rfbproto.rst), [rfbserver.c](https://github.com/LibVNC/libvncserver/blob/master/src/libvncserver/rfbserver.c)
- **Many rects per update** (TigerVNC ≤65536-pixel sub-rects). — [EncodeManager.cxx](https://github.com/TigerVNC/tigervnc/blob/master/common/rfb/EncodeManager.cxx); **[local test]**
- **Servers ignoring SetPixelFormat** (#90, #275) and **depth == bpp lies** (libvncserver-example depth 32). — [pixel-format.md](https://github.com/sibson/vncdotool/blob/main/specs/pixel-format.md), [cpixel-depth-quirk.md](https://github.com/sibson/vncdotool/blob/main/specs/cpixel-depth-quirk.md)
- **SetPixelFormat while a request is outstanding** makes the next update ambiguous. — [rfbproto](https://github.com/rfbproto/rfbproto/blob/master/rfbproto.rst)
- **DesktopSize loops**: servers must only send it on real change. Clients must not answer ExtendedDesktopSize with a non-incremental request. — [rfbproto](https://github.com/rfbproto/rfbproto/blob/master/rfbproto.rst)
- **Signed cut-text length** with Extended Clipboard (TigerVNC). — [rfbproto](https://github.com/rfbproto/rfbproto/blob/master/rfbproto.rst), [server-compatibility-plan.md](https://github.com/sibson/vncdotool/blob/main/specs/server-compatibility-plan.md)
- **Hangs instead of errors** were the most-reported vncdotool failure class (#322, #284, #262, #146). The planned fix is negotiation timeouts and structured exceptions. — [server-compatibility-plan.md](https://github.com/sibson/vncdotool/blob/main/specs/server-compatibility-plan.md)
- **Unsupported security types** in the wild: RA2 (5/129), VeNCrypt (19), Apple ARD (30), Tight (16), UltraVNC MS-Logon (113). — [server-compatibility-plan.md](https://github.com/sibson/vncdotool/blob/main/specs/server-compatibility-plan.md), [rfbproto](https://github.com/rfbproto/rfbproto/blob/master/rfbproto.rst)
- **Pointer drawn into the framebuffer** on Windows servers and x11vnc/libvncserver unless Cursor is negotiated (and sometimes even then). — [cursor.md](https://github.com/sibson/vncdotool/blob/main/specs/cursor.md)
- **Qt VNC plugin quirks**: a static button state shared across clients; wheel ignored; keysyms > 0xFF dropped; colour-mapped pixel formats cause a disconnect; shared flag ignored. — [qvncclient.cpp](https://github.com/qt/qtbase/blob/dev/src/plugins/platforms/vnc/qvncclient.cpp), [qvnc.cpp](https://github.com/qt/qtbase/blob/dev/src/plugins/platforms/vnc/qvnc.cpp)

### Inferences
- **Client hardening list:**
  - Connect timeout and per-read timeout (e.g. 10 s), plus an overall operation deadline.
  - Exact-read helper. For large Raw rects, `recv_into` a preallocated `memoryview` to avoid repeated buffer copying.
  - `TCP_NODELAY`.
  - Version logic as in §1, and a SecurityResult branch per version.
  - `shared=1`.
  - SetPixelFormat only if needed, and before the first request.
  - SetEncodings `[1,0,-223,-224(,-239,-232)]`.
  - Coverage-mask full frame with bounded retries.
  - Parse all types 0–3 plus all requested pseudo-rects; signed cut-text length.
  - Error on unknown message or encoding, with the number in the message.
  - In `finally`: release buttons and keys, then close.
  - Map every failure to a distinct, agent-readable error: `connect_refused`, `not_rfb`, `unsupported_security(types)`, `auth_failed(reason)`, `server_busy_or_not_shared`, `timeout(stage)`, `protocol_error(detail)`.
- **Emulator test modes** should deliberately reproduce: 3.3-only offer, 3.889/4.001/5.000 version strings, None vs VNC auth, a refusal with a reason (`n=0`), a "busy" refusal, partial answers, multi-rect answers, a cursor-only first update, a 16bpp native format, a DesktopSize change, Bell and ServerCutText messages, and a blinking region for wait-stable. This turns the pitfalls above into CI regression tests for the client.

### Gaps
- No source quantifies how common each quirk is among industrial HMI VNC servers specifically. The list above comes from desktop and VM servers plus the Qt embedded plugin.
