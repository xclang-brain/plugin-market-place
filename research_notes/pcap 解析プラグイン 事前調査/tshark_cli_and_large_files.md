# tshark CLI and companion tools for staged offline pcap analysis by an AI agent (as of 2026-12-07)

Legend used throughout:
- **[V]** = verified by running in this session: TShark/capinfos/editcap/mergecap/reordercap **4.2.2** (Ubuntu 24.04 package `4.2.2-1.1build3`), tcpdump 4.99.4 / libpcap 1.10.4, Linux x86-64, 4 cores. Test files: Wireshark sample `http.cap` (43 packets), Wireshark test-suite captures `tls12-dsb.pcapng`, `sip.pcapng`, `dhcp.pcap`, plus a **synthetic** 148 MB / 258,000-packet pcap made by replicating `http.cap` 6,000 times with distinct client IPs (12,000 TCP conversations). Numbers from the synthetic file are single runs, not benchmarks.
- **[D]** = from documentation / release notes fetched this session (URL given). Pages were summarized by a fetch tool, so short quotes may be trimmed; re-check exact wording before quoting in user-facing docs.
- **[U]** = unverified (from the researcher's prior knowledge, or a search snippet only). Treat as a lead, not a fact.

Version landscape (Dec 2026): Wireshark **5.0.0 was released 2026-12-02** [D: https://www.wireshark.org/news/20261202.html (search listing), https://www.wireshark.org/docs/relnotes/wireshark-5.0.0.html]; 4.6.0 was released 2025-10-08 [D: https://www.wireshark.org/docs/relnotes/wireshark-4.6.0.html]; Homebrew's `wireshark` formula is already at 5.0.0 [D: https://formulae.brew.sh/formula/wireshark]; Ubuntu 24.04 LTS still ships 4.2.2 [V]. Nothing in this note was run on 4.4, 4.6 or 5.0.

---

## Stage 1 (overview): capinfos and `tshark -q -z` statistics — what they give, size behaviour, how to cap

### Takeaway
`capinfos` is near-instant and constant-size (it does not dissect), so it should always be the first call; `tshark -q -z io,phs`, `io,stat`, `expert`, `http,tree`, `dns,tree`, `sip,stat` are compact (size depends on protocol/category count, not packet count), while `conv,*`, `endpoints,*`, `*_hosts,tree`, `dests,tree`, `http_req,tree`, `flow,*` and `follow,*` grow with the number of flows/hosts/packets and must be capped in the script (tshark has no built-in top-N/limit for them).

### Cited Findings

**capinfos**
- [V] `capinfos FILE` long report (26 lines for a 1-interface pcap): file type, encapsulation, timestamp precision, snaplen, packet count, file size, data size, duration, first/last packet time, byte/bit rate, avg packet size/rate, SHA256, SHA1, strict time order, per-interface info. Default output uses **human units** ("25 kB") and local-time timestamps.
- [V] `capinfos -M FILE` = "display machine-readable values in long reports": exact numbers, no unit scaling. `-S` prints start/end as epoch seconds (`First packet time: 1084443427.311224`). Selectors: `-t` type, `-E` encap, `-I` interfaces, `-F` extra info, `-H` hashes, `-k` capture comment, `-p` packet comments, `-c` count, `-s` file size, `-d` data size, `-l` snaplen, `-u` duration, `-a` start, `-e` end, `-o` chronological status, `-y`/`-i` byte/bit rate, `-z` avg packet size, `-x` avg packet rate, `-n` number of resolved addresses, `-D` number of decryption secrets. (`capinfos -h` on 4.2.2.)
- [V] `capinfos -T` = table report (one row per file). Options: `-R` header (default) / `-r` no header; `-B` TAB separator (default) / `-m` comma / `-b` space; `-N` no quotes (default) / `-q` single / `-Q` double quotes. `capinfos -T -m -Q a.pcap b.pcap` printed the **header once per file** in 4.2.2 (header, row, header, row) — parse defensively. Column names verified: `"File name","File type","File encapsulation","File time precision","Packet size limit","Packet size limit min (inferred)","Packet size limit max (inferred)","Number of packets","File size (bytes)","Data size (bytes)","Capture duration (seconds)","Start time","End time","Data byte rate (bytes/sec)","Data bit rate (bits/sec)","Average packet size (bytes)","Average packet rate (packets/sec)","SHA256","SHA1","Strict time order","Capture hardware","Capture oper-sys","Capture application","Capture comment"`. Table mode values are already machine-readable (`25803`, `30.393704`).
- [V] Speed: full `capinfos` on the 148 MB / 258k-packet file took 0.2 s at 13 MB RSS (includes hashing); `capinfos -c` 0.0 s. It must still read every record, so multi-GB files cost I/O time; skipping hashes (choose explicit selectors without `-H`) avoids the SHA pass.
- [V] capinfos reads gzip-compressed captures directly (`capinfos -c h.pcap.gz` worked).
- [V] On a truncated file capinfos prints to stderr `capinfos: An error occurred after reading 30 packets from "trunc.pcap".` / `The file "trunc.pcap" appears to have been cut short in the middle of a packet.` / `(will continue anyway, checksums might be incorrect)`, still prints the report, exits **1**.
- Recommended stage-0 command: either `capinfos -T -m -Q FILE` (CSV table; values already exact) or `capinfos -M -S -c -u -a -e -s -d -l -E -t -o FILE` (key: value lines; `-M` only affects the long report). [V: `-T -m -Q` and `-M -c -u -a -e -S` were run; the longer selector list was not run as one command]
- Man page: https://www.wireshark.org/docs/man-pages/capinfos.html [not fetched this session; options above are from `capinfos -h` [V]].

**tshark -z general**
- [V] `tshark -z help` lists available stats (176 entries on 4.2.2). The list goes to **stderr, not stdout** (stdout was empty; 178 lines on stderr), prefixed `tshark: The available statistics for the "-z" option are:` — scripts must capture stderr to read it. An invalid `-z` name prints the whole list and exits **1**.
- [D] `-q` when reading a file suppresses per-packet output so only `-z` statistics appear — https://www.wireshark.org/docs/man-pages/tshark.html
- [V] Several `-z` can be combined in one pass (`-z http,stat -z io,phs` produced both blocks) — one dissection pass for many stats is the main cost saver.
- [V] Almost every stat accepts a trailing display filter (`-z conv,ip,tcp.port==80`, `-z io,phs,FILTER`, `-z expert,note,tcp`), which is the only built-in way to shrink them. A top-level `-Y` does **not** reliably restrict taps in older versions [U]; put the filter inside `-z`.
- [V] No `-z` stat named `tls`/`ssl` exists in 4.2.2 (`-z help` has `follow,tls` only). TLS overview must be built from fields: `tshark -n -r F -Y "tls.handshake.type==1" -T fields -e frame.number -e ip.dst -e tcp.dstport -e tls.handshake.extensions_server_name -e tls.handshake.version -e tls.handshake.ja3` (returned SNI `example.com`, version `0x0303`, JA3 hash on the test file), and `-Y tls.alert_message` for alerts.

**Per-stat behaviour (all [V] on 4.2.2 unless noted; syntax lines [D] from https://www.wireshark.org/docs/man-pages/tshark.html)**

| Stat | Syntax | Output / size behaviour | Capping |
|---|---|---|---|
| Protocol hierarchy | `-z io,phs[,filter]` | Indented tree `proto frames:N bytes:N`. 863 B on 258k packets. Size ∝ number of distinct protocol paths. | Rarely needed. Safe default. |
| I/O stat | `-z io,stat,interval[,filter][,filter]…` | ASCII box table; one row per interval. `interval=0` → single row over whole file (576 B). Extra columns per filter; aggregates `COUNT(field)filter`, `SUM`, `MIN`, `MAX`, `AVG`, `LOAD`, and [D] `FRAMES`/`BYTES`. Example verified: `-z "io,stat,10,tcp.analysis.retransmission,COUNT(frame)frame"`. | Rows = duration/interval → script must pick interval = duration / ~20–60 using capinfos duration. |
| Conversations | `-z conv,TYPE[,filter]` TYPE ∈ eth, ip, ipv6, tcp, udp, sctp, mptcp, wlan, … | One line per conversation: `A <-> B`, frames/bytes each direction, total, relative start, duration. 12,006 lines / 1.75 MB for 12k TCP conversations; `conv,ip` 18,006 lines / 2.4 MB (synthetic file). Bytes printed as **human units ("19 kB", "1351 bytes")** in 4.2.2. | No top-N option. Script must parse, sort by bytes/frames, keep top N, append "N more omitted". Or pre-filter inside `-z`. |
| Endpoints | `-z endpoints,TYPE[,filter]` | One line per endpoint: packets, bytes, Tx/Rx packets/bytes (exact integers in 4.2.2). 6,008 lines / 630 KB for 6k hosts. | Same as conv. |
| Expert | `-z expert[,error\|,warn\|,note\|,chat\|,comment][,filter]` | Grouped by severity, **aggregated by message** (`Frequency Group Protocol Summary`). 19 lines / 1.3 KB on 258k packets. Severity argument is a minimum level; `expert,warn` printed nothing on a file with only notes/chats. Chat level includes one line per distinct HTTP request line / per distinct SYN port, so chat can grow with URL diversity. | Use `expert,note` (drops chat) by default; truncate Summary column (URLs can be long). No frame numbers in output — drill down with `-Y "_ws.expert.severity >= ..."`-style field queries [U for exact field usage] or `tcp.analysis.flags`. |
| HTTP | `-z http,stat` | Status-code and method counters, ~8 lines. | Safe. |
| | `-z http,tree` | stats_tree: status classes/codes, methods. ~16 lines. | Safe. |
| | `-z http_req,tree` | Host → URI tree. **Line width is padded to the longest URI** (one long ad URL made every line ~200 chars); one line per distinct host+URI → explodes on real web traffic. | Cap lines, strip trailing spaces, truncate URI. Prefer own aggregation from `-T fields -e http.host -e http.request.uri`. |
| | `-z http_srv,tree` | Requests by server address/host and responses by server; one block per server. | Cap lines. |
| | `-z http2,tree` [D] | "HTTP/2 packet distribution. Displayed values are the frame types." | Safe. |
| DNS | `-z dns,tree` | rcode / opcode / QR / query type / class counts, payload size, qname length, label stats, response stats, request-response time; ~30 lines; 4.7 KB on 12k DNS packets. Does **not** list query names. | Safe. Top-N names must come from `-T fields -e dns.qry.name`. |
| SIP | `-z sip,stat[,filter]` | Message count, resent count, status code and method counters, setup time. ~17 lines. | Safe. |
| RTP | `-z rtp,streams` | One wide line per RTP stream (start/end, src/dst, SSRC, payload, pkts, lost, delta/jitter min/mean/max, Problems?). Prints only header when no RTP. | ∝ stream count; cap. RTP on dynamic ports is only detected if signalling (SIP/SDP) is in the capture or `-d udp.port==N,rtp` / heuristic `rtp_udp` is enabled [U]. |
| SMB | `-z smb,srt[,filter]`, `-z smb2,srt` | Per-command SRT tables (Calls, Min/Max/Avg/Sum SRT). Fixed set of tables; prints headers even with no SMB. | Safe. |
| Flow | `-z flow,NAME,MODE[,filter]` NAME ∈ any, icmp, icmpv6, tcp, lbm_uim; MODE standard\|network | ASCII ladder diagram, **≥2 lines per packet**: 546,001 lines / **646 MB** on the 258k-packet file. | Never run unfiltered. Always pass a filter (`flow,tcp,network,tcp.stream==N`) and still pipe through a line cap. |
| Follow | `-z follow,PROT,MODE,FILTER[,RANGE]` PROT ∈ tcp, udp, tls, http, http2, quic, sip, dccp, websocket (4.2.2 list); MODE ∈ ascii, ebcdic, hex, raw, utf-8, yaml (+ carray per current man page [D]); FILTER = stream index or `ip:port,ip:port` | Full reassembled payload of one stream: header (`Follow: tcp,ascii`, `Filter: tcp.stream eq 1`, `Node 0/1`), then chunks; in ascii mode each chunk is preceded by its byte length, server→client chunks are tab-indented. Non-printables become `.`. Size = stream payload size (unbounded). `yaml` mode gives per-packet `packet:` (frame number), `peer`, `timestamp`, base64 `data`. | RANGE limits chunks [D: "optionally specifies which 'chunks' of the stream should be displayed"]; verified `follow,tcp,hex,0,1` printed only the first chunk. Script should additionally cap bytes. `follow,http` shows de-chunked/decompressed HTTP [U]. |
| Other compact trees | `-z plen,tree`, `-z ptype,tree`, `-z ip_ttl,tree`, `-z icmp,srt`, `-z dhcp,stat`, `-z credentials`, `-z hosts` | `plen,tree`: 11 fixed buckets. `ptype,tree`: per IP protocol. `credentials`: table of cleartext usernames (Packet, Protocol, Username, Info). `hosts`: hosts-file dump of names learned from DNS in the capture. | Safe except `hosts` (∝ names). |
| Host/port trees | `-z ip_hosts,tree`, `-z ip_srcdst,tree`, `-z dests,tree` (+ `ipv6_*`) | One line per address (and per port for `dests`). `ip_hosts,tree` 6,011 lines / 775 KB; `dests,tree` 36,017 lines / 4.9 MB (synthetic). | Cap; stats_tree output is already sorted by count descending by default (`statistics.st_sort_defcolflag: Item count`, `st_sort_defdescending: TRUE` in 4.2.2 `-G currentprefs`), so `head -N` yields top-N for the top level, but nested children make naive `head` lossy. |

- [V] stats_tree outputs (`*,tree`) carry wide fixed columns (`Count Average Min Val Max Val Rate (ms) Percent Burst Rate Burst Start`), mostly empty → ~130+ chars per line; scripts should re-emit only `item, count, percent`. Burst columns are controlled by prefs `statistics.st_enable_burstinfo` (seen in `-G currentprefs`).
- [D] 4.6 added `-o statistics.output_format` to control the output format of some stats taps, and the preference `conv.machine_readable` controls exact byte counts in `-z conv` / `-z endpoints` — https://www.wireshark.org/docs/relnotes/wireshark-4.6.0.html. (4.2.2 has neither pref [V: absent from `-G currentprefs`].)
- [D] 5.0 adds `-z imsi`, `-z conv,udx`, `-z endpoints,udx` — https://www.wireshark.org/docs/relnotes/wireshark-5.0.0.html

### Inferences
- A good "overview bundle" in one dissection pass: `tshark -n -r F -q -z io,phs -z io,stat,<duration/30> -z expert,note -z conv,ip -z conv,tcp -z endpoints,ip -z dns,tree -z http,tree` with the script splitting the blocks (each begins with a `====` rule and a title line) and capping conv/endpoints. On the synthetic file each single stat took ~5 s; combining avoids N× dissection.
- Because conv byte columns are humanized ("19 kB") before 4.6, sorting conversations by bytes from `-z conv` text is lossy on ≤4.4; sort by frame count, or compute exact per-stream bytes from `-T fields -e tcp.stream -e frame.len` in the script. On ≥4.6 set `-o conv.machine_readable:TRUE` (guard by version, since unknown `-o` names are a fatal error, exit 1 [V]).
- Stats whose size is bounded by protocol vocabulary (phs, io,stat with chosen interval, expert,note, http,stat/tree, dns,tree, sip,stat, plen, ptype, smb srt) can be passed to the LLM nearly verbatim; everything keyed by address/URI/stream/packet needs script-side top-N.

### Gaps
- Whether 4.4/4.6/5.0 add TLS/QUIC-specific `-z` trees was not confirmed (the fetched man-page excerpts did not show one; `tshark -z help` on the installed version is the authority).
- Exact output format of `-o statistics.output_format` (values such as JSON/YAML/CSV?) not confirmed — release note only says the format "can be controlled".
- `-z expert` exact semantics of the severity argument (minimum level) is inferred from behaviour, not quoted from the man page.

---

## Stage 2 (filtering): -Y vs -R/-2 vs -f; when two-pass is needed; filter idioms

### Takeaway
For files, use `-Y <display filter>` (single pass) by default and add `-2` only when the filter or printed fields depend on later packets (`http.response_in`, `tcp.reassembled_in`, "response in frame" style fields); `-f` capture filters are rejected with `-r`, and `-R` is only legal together with `-2`.

### Cited Findings
- [V] `tshark -r F -f "tcp port 80"` → stderr `tshark: Only read filters, not capture filters, can be specified when reading a capture file.`, exit 1. BPF prefiltering of files must be done with `tcpdump -r … -w …` instead.
- [V] `tshark -r F -R http.request` (no `-2`) → `tshark: -R without -2 is deprecated. For single-pass filtering use -Y.`, exit 1.
- [D] `-2`: two-pass analysis; output is buffered until the first pass completes; cannot be used with live capture or pipes. `-R`: read filter applied during the first pass (with `-2`); packets not matching are not considered in later passes; forward-looking fields cannot be used in it. `-Y`: display filter applied before printing/writing — https://www.wireshark.org/docs/man-pages/tshark.html
- [V] One-pass vs two-pass difference: `-Y http.request -T fields -e frame.number -e http.response_in` gives an **empty** `http.response_in` in one pass and `4→38`, `18→27` with `-2`. `-Y tcp.reassembled_in` matched 0 frames in one pass and 14 with `-2`. `tcp.analysis.flags` (retransmission, dup ACK) matched the same 2 frames in both modes (those are backward-looking).
- [V] `-2 -R "tcp.stream==1" -Y "http.response_in"` works (R narrows pass 1, Y filters output). Because `-R` drops packets before pass 2, frame-dependent state is computed only over the kept packets.
- [V] `-2` roughly doubles time: 9.6 s vs 5.1 s, 453 MB vs 416 MB RSS on the synthetic file.
- [V] `-2` cannot read stdin: `tshark: The standard input is a pipe or FIFO; TShark can't read pipe or FIFO files in two-pass mode.` One-pass `-r -` from a pipe works.
- [V] **`-c N` counts packets read, not packets matched**: `-Y http -c 5` printed 1 line (only 1 of the first 5 packets is HTTP). To cap matched rows, cap in the script (`head`, or read the pipe and terminate tshark).
- [D] `-M <n>` "Automatically reset internal session when reached to specified number of packets"; not supported with `-2` — https://www.wireshark.org/docs/man-pages/tshark.html
- Filter operators [D: https://www.wireshark.org/docs/man-pages/wireshark-filter.html]: `eq/any_eq/==` "Any field must be equal"; `ne/all_ne/!=` "All fields must be not equal"; `all_eq/===`; `any_ne/!==`; `contains`; `matches`/`~` uses PCRE2 and "Matches are case-insensitive by default" (force with `(?-i)`); membership `tcp.port in {443, 4430..4434}`; slices `[i:j]`; layer operator `#`; raw-bytes `@field`; functions `upper, lower, len, count, string, vals, max, min, abs`; arithmetic grouped with `{}`; quantifiers `any`/`all`; raw strings `r"..."`.
- Idioms verified to parse and run on 4.2.2 [V] (match counts on test files in parentheses where non-zero):
  - TCP problems: `tcp.analysis.flags` (2); `tcp.analysis.retransmission || tcp.analysis.fast_retransmission` (1); `tcp.len > 0 and not tcp.analysis.flags`; `tcp.flags.syn==1 && tcp.flags.ack==0` (1); `tcp.completeness` exists (fields `tcp.completeness`, `tcp.completeness.str` e.g. `·····S`).
  - Stream / range selection: `tcp.stream eq 1` (7); `frame.number in {4..10, 18}` (8); `frame.number >= 4 && frame.number <= 10` (7); `frame.time_relative >= 2.5 && frame.time_relative < 5` (28); `frame.time >= "2004-05-13 10:17:10"` (29; string is interpreted in **local time zone** unless suffixed — 4.0 added ISO 8601 UTC with `Z` [D: https://www.wireshark.org/docs/relnotes/wireshark-4.0.0.html]).
  - App errors: `dns.flags.rcode != 0`; `http.response.code >= 400`; `tls.alert_message` (4 on tls12-dsb.pcapng); `tls.handshake.type==1` (2); `icmp.type==3`; `arp.duplicate-address-detected`; `dhcp` (4; legacy alias `bootp` also still matched 4).
  - Strings: `http.host contains "ethereal"`; `http.host matches "ETHEREAL"` (matched — case-insensitive); `http.request.method == GET` still accepted in 4.2.2 without quotes (4.2 notes: "Writing value strings without double quotes is deprecated and will generate a warning" [D: https://www.wireshark.org/docs/relnotes/wireshark-4.2.0.html]) → always quote strings.
  - Sets: `tcp.port in {80, 53}` works; old whitespace-separated `{"GET" "HEAD"}` is a **syntax error** (exit 4) on 4.2.2.
  - Slices: `eth.addr[0:3] == 00:00:01`.
- [V] `!=` semantics on 4.2.2: `ip.addr != 145.254.160.237` matched 0 of 43 packets (= `!(ip.addr == X)`), while `ip.addr !== X` (any_ne) matched 43. [D] This is the post-3.6 meaning: "The expression 'a != b' now always has the same meaning as '!(a == b)'" — https://www.wireshark.org/docs/relnotes/wireshark-3.6.0.html
- [V] Invalid filter syntax → message on stderr (e.g. `tshark: Unexpected end of filter expression.`), exit **4**. A deprecated/alias field such as `ssl.record` is accepted silently on 4.2.2 (17 matches, same as `tls.record`).
- [V] Decryption with embedded keys: a pcapng containing a Decryption Secrets Block (`tls12-dsb.pcapng`) is decrypted automatically (`-Y http` showed requests and 200 responses); otherwise `-o tls.keylog_file:PATH`. `capinfos -D` reports the number of decryption secrets.

### Inferences
- A script-level rule: add `-2` automatically when the filter or `-e` list contains any of a known forward-reference set (`*.response_in`, `*.request_in` is backward so not needed, `tcp.reassembled_in`, `*.reassembled.in`, `http.next_request_in`, `dns.response_in` [U for the last two names]); otherwise stay one-pass for half the cost.
- To extract a stream for deeper work, prefer `tshark -r F -Y "tcp.stream==N" -w sub.pcapng` over `-R`: stream indices come from the full-file pass. Note that tcp.stream numbers in the extracted file restart at 0, so the script must tell the agent that stream IDs are per-file.
- Since `-c` is pre-filter, "first K matches" should be implemented by the wrapper reading stdout and killing the process (and reporting that the row cap was hit), not by `-c`.

### Gaps
- No authoritative list of all fields that require two-pass was found; the list above is empirical.
- Behaviour of `-Y` in combination with `-z` taps (whether taps see only filtered packets) differs historically and was not re-tested here.

---

## Stage 3 (detail): output formats, token efficiency, selecting layers/frames

### Takeaway
`-T fields` with an explicit `-e` list is by far the smallest and most parse-robust format (33 bytes for a frame that is 7,966 bytes as `-T json` and 24,668 bytes as `-T pdml`); for a full decode of a few frames, `-O <proto>` text or `-T json -J <proto>` on a `frame.number`-filtered read keeps output to 1–2 KB per frame.

### Cited Findings
- [V] Output size for **one** frame (#4 of http.cap, an HTTP GET, 533 bytes on wire), tshark 4.2.2:

| Command suffix (after `-n -r F -Y "frame.number==4"`) | Bytes |
|---|---|
| `-T fields -e frame.number -e ip.src -e http.request.uri` | 33 |
| *(default one-line summary)* / `-T tabs` | 90 |
| `-T json -e http.host -e http.request.uri` | 267 |
| `-T psml` | 533 |
| `-O http` | 1,238 |
| `-T ek -J http` | 1,676 |
| `-T json -j http` | 1,978 |
| `-T json -J http` | 2,297 |
| `-x` (summary + hex) | 2,472 |
| `-V` | 4,906 |
| `-T ek` | 6,113 |
| `-V -x` | 7,378 |
| `-T json --no-duplicate-keys` | 7,890 |
| `-T json` | 7,966 |
| `-T jsonraw` | 23,501 |
| `-T pdml` | 24,668 |
| `-T json -x` | 25,407 |

- [V] At scale: first 20,000 packets as `-T json` = **281 MB** (~14 KB/packet); `-T ek` = 203 MB; 7-column `-T fields` = 2.5 MB; default summary = 2.6 MB.
- [D] `-T` formats: `ek` (newline-delimited JSON for Elasticsearch bulk import; works with `-j`, `-J`, `-x`), `fields`, `json`, `jsonraw` (raw hex only), `pdml` (XML, equivalent of `-V`), `ps`, `psml` (XML one-line summary), `tabs` (default summary with TAB-separated columns), `text` (default) — https://www.wireshark.org/docs/man-pages/tshark.html
- [D] `-e field`: valid with `-T ek|fields|json|pdml`; prefix `@` to print the field's raw bytes as hex. `-E` options and defaults: `bom=y|n` (n), `header=y|n` (n), `separator=/t|/s|<char>` (tab), `occurrence=f|l|a` (a), `aggregator=,|/s|<char>` (comma), `quote=d|s|n` (n), `escape=y|n` (y, C-style escapes for control chars), `escape_formulas=y|n` (n), `split=<proto>` (CSV only; one row per message instance) — same URL. (`bom`, `escape`, `escape_formulas`, `split` availability by version not individually confirmed.)
- [V] `-T fields -E header=y` prints the header using the `-e` names (lower-cased for columns: `_ws.col.protocol`, `_ws.col.info`). Multi-occurrence fields are comma-joined by default (`dns.a` → `216.239.59.104,216.239.59.99`); `-E occurrence=f` keeps the first; `-E aggregator="|" -E quote=d -E separator=,` gives `"17","216.239.59.104|216.239.59.99","pagead2.googlesyndication.com"`.
- [V] Column pseudo-fields `_ws.col.Protocol` and `_ws.col.Info` work with `-e` in 4.2.2 and give the familiar summary text inside a TSV row. [D] 4.2 changed column fields: "the previous support in the -e option to TShark for displaying column text via the column title has been removed in general … the titles of the default columns can continue to be used with `tshark -e`" — https://www.wireshark.org/docs/relnotes/wireshark-4.2.0.html. Canonical lower-case names such as `_ws.col.info` / `_ws.col.protocol` appear in the 4.2.2 header output [V]; these are the safer spelling on ≥4.2, whereas ≤4.0 used the title form `_ws.col.Info` [U].
- [V] `-T json` shape: top-level array of `{"_index": "packets-YYYY-MM-DD", "_type": "doc", "_score": null, "_source": {"layers": {...}}}`. With `-e`, `layers` is flat and every value is an **array of strings** (`"frame.number": ["4"]`). Pretty-printed with 2-space indent (no compact option in 4.2.2). [D] 5.0 adds `--json-compact` for `-T json`/`-T jsonraw` — https://www.wireshark.org/docs/relnotes/wireshark-5.0.0.html
- [V] `-T ek` shape: two lines per packet — `{"index":{"_index":"packets-…","_type":"doc"}}` then `{"timestamp":"<epoch ms>","layers":{…}}`; field names have dots replaced by underscores (`frame_number`, `http_host`), and with `-J` the nested keys are prefixed (`http_http_host`). It is compact (no indentation) and line-oriented, so `-T ek -e …` is the streaming-friendly JSON; drop the `index` lines.
- [D] `-j "<protos/fields>"`: protocol *match* filter for ek/json/jsonraw/pdml — only the named nodes (parents; children must be named explicitly). `-J "<protos>"`: protocol *top-level* filter — named protocol with all its children. — https://www.wireshark.org/docs/man-pages/tshark.html
- [V] `-T json -J http` still emits keys for `frame`, `eth`, `ip`, `tcp` but as stubs (`"tcp": {"filtered": "tcp"}`); `-j "http http.host"` keeps listed leaves and stubs out un-named subtrees (`{"filtered": …}`).
- [D] `--no-duplicate-keys`: "-T json only; repeated keys become a single entry holding a JSON array" — same URL. [V] Without it, a DNS answer section yields duplicate `"dns.a"`-style keys inside one object (2 occurrences), which most JSON parsers silently collapse to the last value → always pass `--no-duplicate-keys` when emitting full-tree JSON.
- [D] `-V` prints full packet details; `-O proto1,proto2` is like `-V` but full details only for listed protocols (others get the one-line layer header); `-P` prints the summary line even when `-V`/`-w` would suppress it; `-x` adds hex+ASCII dump; `--hexdump all|frames|ascii|delimit|noascii|time|notime` (the `time` option is new in 4.6) — https://www.wireshark.org/docs/man-pages/tshark.html, https://www.wireshark.org/docs/relnotes/wireshark-4.6.0.html
- [V] `-O http` on one frame prints the `Frame`, `Ethernet II`, `Internet Protocol`, `Transmission Control Protocol` single header lines then the fully expanded HTTP tree (25 lines); `-P -O http` prefixes the summary line.
- [V] `--color` in a non-TTY pipe produced no ANSI escapes on 4.2.2 for the summary line tested; never pass it from scripts regardless.
- [V] Default one-line summary and `_ws.col.Info` contain the Unicode arrow `→` (UTF-8 `E2 86 92`) between addresses/ports.
- [D] 4.6: "absolute times … are always written in ISO 8601 format in UTC with -T json"; for `-T fields`/text "the formatting similar to asctime (e.g., Dec 18, 2017 05:28:39.071704055 EST) has been deprecated in favor of ISO 8601", controllable by preference `protocols.display_abs_time_ascii` — https://www.wireshark.org/docs/relnotes/wireshark-4.6.0.html. [V] On 4.2.2 `-e frame.time` prints `May 13, 2004 10:17:07.311224000 UTC` (asctime style, local TZ), while `-e frame.time_epoch` prints `1084443427.311224000` and `-e frame.time_relative` `0.000000000`.
- [D] 4.4: "Custom output fields for `tshark -e <field>` can also be defined using any valid field expression" (e.g. logical tests/arithmetic), and `-E occurrence` etc. work with them — https://www.wireshark.org/docs/relnotes/wireshark-4.4.0.html

**Recipes (all [V] on 4.2.2)**
- Packet list for a filter, fixed TSV: `tshark -n -r F -Y "<filter>" -T fields -E header=y -E separator=/t -E quote=n -E occurrence=f -e frame.number -e frame.time_relative -e ip.src -e tcp.srcport -e ip.dst -e tcp.dstport -e tcp.stream -e _ws.col.Protocol -e _ws.col.Info`
- Selected layer(s) of selected frames, text: `tshark -n -r F -Y "frame.number in {4, 38}" -O http,tls`
- Selected layer(s) of selected frames, JSON: `tshark -n -r F -Y "frame.number==4" -T json --no-duplicate-keys -J "http"` (then drop `{"filtered":…}` stubs in the script)
- Selected fields as JSON lines: `tshark -n -r F -Y "<filter>" -T ek -e frame.number -e http.host` (skip lines starting `{"index"`)
- Hex of one frame: `tshark -n -r F -Y "frame.number==4" -x` (2.5 KB for 533 bytes; ~4.6× payload size)
- Follow one stream, bounded: `tshark -n -r F -q -z "follow,tcp,ascii,<stream>"` + byte cap in script.

### Inferences
- Token ranking for an LLM (smallest first): `-T fields` TSV < default summary ≈ `-T tabs` < `-O proto` < `-T json -J proto` < `-V` < full `-T json` < `-T pdml`/`jsonraw`. PDML/PSML/PS and `jsonraw` have no place in an LLM pipeline; `-T json -x` only for byte-offset work.
- Robustness ranking for scripts: `-T fields` (stable, version-insensitive, but values containing TAB/newline rely on `-E escape=y`, and multi-value fields need an aggregator that cannot occur in data) ≥ `-T ek -e` (typed-ish, line-delimited) > `-T json` (must load the whole array; duplicate keys; key names for text-only nodes are the display string, e.g. `"GET /download.html HTTP/1.1\\r\\n": {…}`) > `-V`/`-O` text (not machine-parseable, but most readable for the LLM itself).
- Since frame-number filtering still dissects the whole file from frame 1 up to the end (tshark has no random access; 5.3 s to pull one stream out of 258k packets [V]), for repeated drill-downs on large files the script should first carve a sub-capture (`editcap -r F out N-M` — 0.1 s) and then run tshark on it. Carving by frame range loses earlier TCP context (relative seq numbers, reassembly), so carve by stream (`-Y tcp.stream==N -w`) when stream context matters.

### Gaps
- `-T json` tree shape differences across 3.x→5.0 (e.g. `_type` key presence, `_ws.expert` nesting) were not diffed; only 4.2.2 was observed.
- Whether `--color` emits escapes when stdout is not a TTY on other versions/OSes is unconfirmed.
- `-E split=<proto>` and `-E escape_formulas` first-supported versions unknown.

---

## Name resolution, time formats, -o overrides, -d, -C, --export-objects, --color: what to pin for deterministic output

### Takeaway
A user's personal Wireshark profile (preferences, disabled protocols, decode-as, columns, hosts files) silently changes tshark output, so scripts should isolate configuration (point `WIRESHARK_CONFIG_DIR` at an empty directory, or at least avoid `-C`), force `-n`, set `TZ=UTC`, prefer epoch/relative time fields, and pin the handful of dissection prefs they rely on with `-o`.

### Cited Findings
- [D] `-n`: "Disable network object name resolution (such as hostname, TCP and UDP port names)". `-N` flags: `d` (from captured DNS packets), `g` (MaxMind geolocation), `m` (MAC), `n` (network address), `N` (external resolvers, e.g. DNS), `s` (SNI from captured handshakes), `t` (transport port names), `v` (VLAN names). Default when neither is given is `-N dmN` per preferences — https://www.wireshark.org/docs/man-pages/tshark.html
- [D] 4.2: "The -n option also now disables IP address geolocation information lookup in configured MaxMind databases" (re-enable with `-Ng`); "This is most relevant for TShark, where geolocation lookups are synchronous." — https://www.wireshark.org/docs/relnotes/wireshark-4.2.0.html
- [V] Without `-n`, `-e eth.src_resolved` gives `Xerox_00:00:00`; with `-n` it gives the raw MAC. 4.2.2 defaults from `-G currentprefs`: `nameres.mac_name: TRUE`, `nameres.transport_name: FALSE`, `nameres.network_name: FALSE`, `nameres.dns_pkt_addr_resolution: TRUE`, `nameres.use_external_name_resolver: TRUE`, `nameres.maxmind_geoip: TRUE`. With network-name resolution enabled by a user profile, tshark would issue live DNS lookups for capture addresses (slow, non-deterministic, and a privacy leak of the capture contents) — hence always `-n`.
- [D] `-t` formats: `a` absolute local time, `ad` absolute with date, `adoy`, `d` delta, `dd` delta displayed, `e` epoch, `r` relative (default), `rc` relative to capture start, `u` UTC, `ud` UTC with date, `udoy`; append `.N` for N decimals (0–9). `-u s|hms` seconds format (default seconds) — https://www.wireshark.org/docs/man-pages/tshark.html
- [V] Sample summary-line time column for the same packet: `-t a` `10:17:08.222534`; `-t ad` `2004-05-13 10:17:08.222534`; `-t e` `1084443428.222534`; `-t r`/`-t d` `0.911310`; `-t ud` `2004-05-13 10:17:08.222534`. [D] In 4.6 "UTC frame time column formats" gain a `Z` suffix — https://www.wireshark.org/docs/relnotes/wireshark-4.6.0.html
- [D] `-o prefname:value` overrides a preference for one run; tshark never saves prefs. `-d layer.selector==value,proto` = Decode As (e.g. `tcp.port==8888,http`, ranges allowed). `-C profile` runs with a named configuration profile; 4.4 added `--global-profile` — https://www.wireshark.org/docs/man-pages/tshark.html, https://www.wireshark.org/docs/relnotes/wireshark-4.4.0.html
- [V] Unknown preference: `tshark: -o flag "nosuch.pref:1" specifies unknown preference`, exit 1. Unknown decode-as protocol: `tshark: Unknown protocol -- "nosuch"`. Missing profile: `tshark: Configuration Profile "NoSuchProfile" does not exist`.
- [V] Preference names and 4.2.2 defaults (from `tshark -G currentprefs`): `tcp.desegment_tcp_streams: TRUE`, `tcp.analyze_sequence_numbers: TRUE`, `tcp.relative_sequence_numbers: TRUE`, `tcp.reassemble_out_of_order: FALSE`, `tcp.check_checksum: FALSE`, `udp.check_checksum: FALSE`, `ip.check_checksum: FALSE`, `ip.defragment: TRUE`, `http.desegment_body: TRUE`, `http.decompress_body: TRUE`, `tls.desegment_ssl_records: TRUE`, `tls.desegment_ssl_application_data: TRUE`, `tls.keylog_file:` (empty), `gui.column.format`.
- [V] Effect example: with `-o tcp.desegment_tcp_streams:FALSE` frame 38 is shown as `HTTP 478 Continuation`; with defaults it is `HTTP/XML 478 HTTP/1.1 200 OK` (reassembled response). So reassembly prefs change which frame "is" the HTTP response.
- [D] Config locations and env vars: `WIRESHARK_CONFIG_DIR` "overrides the location of personal configuration files"; also `WIRESHARK_DATA_DIR`, `WIRESHARK_PLUGIN_DIR`, `WIRESHARK_EXTCAP_DIR`, `WIRESHARK_LOG_LEVEL`. Files read: global then personal `preferences`, `disabled_protos`, `heuristic_protos`, name-resolution files (`hosts`, `subnets`, `ethers`, `manuf`, `services`, `vlans`, …), coloring rules — https://www.wireshark.org/docs/man-pages/tshark.html
- [V] `WIRESHARK_CONFIG_DIR=/path/empty tshark -G folders` reports `Personal configuration: /path/empty` → personal profile fully bypassed. `tshark -G folders` prints all directories (Temp, Personal/Global configuration, plugins, extcap, MaxMind path); [D] recommended in 4.2/4.6 notes for locating folders — https://www.wireshark.org/docs/relnotes/wireshark-4.2.0.html
- [D] `--export-objects protocol,destdir`; list protocols with `--export-objects help`. [V] 4.2.2 list: `dicom, ftp-data, http, imf, smb, tftp`. [D] 4.6 adds `x509af` — https://www.wireshark.org/docs/relnotes/wireshark-4.6.0.html. [V] `tshark -n -r F -q --export-objects http,outdir` wrote 2 files named from the URL (`download.html`, and a percent-escaped, truncated name for a long query string).
- [D] `--color`: "Enable coloring of packets according to standard Wireshark color filters" (and adds non-standard attributes to PDML) — https://www.wireshark.org/docs/man-pages/tshark.html
- [D] `--export-tls-session-keys` exists since 3.6 — https://www.wireshark.org/docs/relnotes/wireshark-3.6.0.html
- [D] Wireshark performance wiki: disabling coloring rules "will significantly increase performance"; turning off name resolution helps — https://wiki.wireshark.org/Performance

**Suggested pinned baseline (inference, assembled from the verified items above)**
```
env TZ=UTC WIRESHARK_CONFIG_DIR=<empty dir inside plugin work dir> \
tshark -n -r <file> \
  -o tcp.desegment_tcp_streams:TRUE -o tcp.analyze_sequence_numbers:TRUE \
  -o tcp.relative_sequence_numbers:TRUE -o ip.defragment:TRUE \
  -o tcp.check_checksum:FALSE -o udp.check_checksum:FALSE -o ip.check_checksum:FALSE \
  ... (-T fields -E header=y -E separator=/t -E quote=n -E occurrence=f -e …)
```
Use `-e frame.time_epoch` / `-e frame.time_relative` rather than `-e frame.time`; never pass `--color` or `-C`; pass `-t ud` (or `-t e`) when summary lines are printed.

### Inferences
- Export-objects writes attacker-controlled bytes to disk with URL-derived names; a plugin should gate it behind explicit user intent, write into a fresh directory, and never execute/open the results automatically.
- Offering an opt-in `--use-user-profile` switch is still useful: users who decode proprietary ports rely on their Decode-As/keylog settings. Default should be isolated.
- Checksum validation is off by default in 4.2.2, which avoids false "bad checksum" noise from offloading; pin it off anyway because a user profile may enable it.

### Gaps
- Whether `WIRESHARK_CONFIG_DIR` also bypasses the *global* `preferences`/`disabled_protos` (system-wide) — it does not by its documented meaning; no flag was found to ignore global config.
- Exact default of `protocols.display_abs_time_ascii` in 4.6/5.0 and its effect on `-e frame.time` was not checked on a real ≥4.6 binary.
- `--export-objects` behaviour on filename collisions and maximum name length not documented in sources read.

---

## Version differences that matter (3.x → 4.0 / 4.2 / 4.4 / 4.6 / 5.0); minimum version; detection

### Takeaway
The filter language stabilized in 3.6–4.0 (comma-separated sets, `!=` = "all not equal", PCRE2) and `tls.*` names date from 3.0, so requiring **≥ 4.0** as a hard floor and testing on 4.2 (Ubuntu 24.04), 4.4, 4.6 and 5.0 is reasonable; newer conveniences (`conv.machine_readable`, `statistics.output_format`, ISO-8601 times in 4.6; `--json-compact`, zstd writing in 5.0) must be feature-detected, not assumed.

### Cited Findings
- **3.0**: "The SSL dissector has been renamed to TLS"; old `ssl.*` filter fields remain supported but "may be removed in a future release". "The BOOTP dissector has been renamed to DHCP" (`bootp.*` still work except `bootp.dhcp`). `-G elastic-mapping` added; `-z compare` removed; Windows installers ship Npcap instead of WinPcap — https://www.wireshark.org/docs/relnotes/wireshark-3.0.0.html. [V] `ssl.record`, `ssl.handshake.type == 1` and `bootp` are still accepted as aliases by 4.2.2, but `tshark -G fields` lists only `tls.*` names (no `ssl.` abbreviations), and preferences are `tls.*`.
- **3.6**: "The expression 'a != b' now always has the same meaning as '!(a == b)'"; "Set elements must now be separated using a comma" (whitespace deprecated); "a not in b" added; raw string literals; `tcp.completeness` added; `--export-tls-session-keys` added; macOS Arm64 package; Intel macOS packages require 10.13+ — https://www.wireshark.org/docs/relnotes/wireshark-3.6.0.html
- **4.0**: display filter engine "now uses PCRE2 instead of GRegex"; `===`/`all_eq` strict equality added; aliases `any_eq` (`==`) and `all_ne` (`!=`); `~=` deprecated in favour of `!==`; "Set elements must be separated using a comma"; "Arithmetic expressions must be grouped using curly brackets"; layer operator syntax (`#`) added; `any`/`all` quantifiers; `<literal>` in angle brackets and leading-dot `.field` disambiguation; "Unrecognized escape sequences are now treated as a syntax error"; dates/times accept ISO 8601 with `Z`; no more official 32-bit Windows packages; `mergecap`/`editcap` "'v' and 'V' switches have been swapped"; text2pcap defaults to pcapng — https://www.wireshark.org/docs/relnotes/wireshark-4.0.0.html
- **4.2**: `--print-timers` option; `-n` also disables MaxMind geolocation; column-title form of `-e` removed except default column titles; `@field == <bytes>` raw filtering; XOR operator; unquoted value strings deprecated (warning); the deprecated `~=` operator removed ([V] `ip.addr ~= 1.2.3.4` → `"=" was unexpected in this context`, exit 4); Windows Arm64 installer added; installer names `Wireshark-<version>-<architecture>.exe`; `tshark -G manuf|enterprises|services`; `tshark -G folders` — https://www.wireshark.org/docs/relnotes/wireshark-4.2.0.html
- **4.4**: `-e` accepts arbitrary field expressions; `--global-profile`; `--compress` for mergecap/editcap/tshark/text2pcap output ("For now, it supports the gzip and LZ4 compression formats"; also deduced from output filename extension); LZ4 capture files with fast random access (independent blocks); "Fast random access has been supported with gzip compressed files since version 1.8.0 … but this is not supported for Zstd compressed files"; can be built with zlib-ng ("substantially faster than zlib"); `editcap --extract-secrets`; display-filter macro file renamed `dmacros`; `tshark -G` with no argument deprecated — https://www.wireshark.org/docs/relnotes/wireshark-4.4.0.html
- **4.6**: `-T json` absolute times always ISO 8601 UTC; asctime-style times deprecated in favour of ISO 8601 (`protocols.display_abs_time_ascii`); `conv.machine_readable` preference governs exact byte counts in `-z conv`/`-z endpoints`; `-o statistics.output_format` for some stats taps; `--hexdump time`; `-G` need not be first option; `-G fields,prefix` syntax; `-G` without argument removed; `--export-objects` gains `x509af`; `--compress` works for live captures; display-filter `float()`/`double()` functions; universal macOS installer (single package for Arm64+Intel); WinPcap/AirPcap support removed — https://www.wireshark.org/docs/relnotes/wireshark-4.6.0.html
- **5.0 (2026-12-02)**: `--json-compact` (with `-T json`/`-T jsonraw`); `-z imsi`, `-z conv,udx`, `-z endpoints,udx`; capture files can be saved with Zstandard compression and CLI tools accept `--compress zstd`; `editcap --sctp-split`, `editcap --discard-process-info`; process-information capture (`--process-info`, `frame.process` fields); display-filter English operators (`and`/`or`) case-insensitive; `ike` preferred over `isakmp` (alias kept); coloring rules stored as JSONC with legacy format slated for removal; Qt 5 builds unsupported; minimum Windows 10 21H2 (build 19044) / Windows Server 2022; MSI packages no longer include Visual C++ Redistributable — https://www.wireshark.org/docs/relnotes/wireshark-5.0.0.html. Secondary coverage says 5.0 is the last branch using the odd/even dev/stable minor-version convention — https://www.warp2search.net/story/wireshark-500-released-new-theme-engine-zstd-captures-and-the-end-of-oddeven-versioning/ (secondary source; the official notes as fetched did not state this).
- **Detection [V on 4.2.2]**:
  - `tshark --version` → first stdout line `TShark (Wireshark) 4.2.2 (Git v4.2.2 packaged as 4.2.2-1.1build3).`; later lines list compile-time features (`with zlib 1.3 … with LZ4, with Zstandard, with Snappy … with MaxMind, with nghttp2 …`), usable to detect compression support. Regex: `^TShark \(Wireshark\) (\d+)\.(\d+)\.(\d+)`.
  - `tshark -z help` → available statistics (176 lines on 4.2.2).
  - `tshark -G fields` → TAB-separated; 251,575 lines on 4.2.2; lines start with `P` (protocol: name, abbrev) or `F` (field: name, abbrev, type, parent, …), e.g. `F	Alert Message	tls.alert_message	FT_NONE	tls		0x0	`. `tshark -G protocols` → 3,001 lines (`Transport Layer Security	TLS	tls	T	T	T`). Too large for an LLM; the script should grep it (`grep -P '\ttls\.'`).
  - `tshark -G currentprefs` / `-G defaultprefs` → every preference with value (commented `#name: value` when default).
  - `tshark --export-objects help`, `tshark -F` (output file types), `tshark --compress` with no argument lists methods on ≥4.4 [D].
- [V] Invalid field in `-e`: `tshark: Some fields aren't valid:\n\tnosuch.field`, exit 1 — a cheap way to probe field existence per version (`tshark -T fields -e X -r /dev/null`-style probing not tested).

### Inferences
- Minimum version: **4.0** hard floor (anything older has different set syntax/`!=`/regex engine and is EOL); **4.2** is the oldest version actually verified here and the one in current Ubuntu LTS, so "supported: 4.2+; best effort: 4.0" is a defensible policy. Debian 12's packaged version is believed to be 4.0.x [U], which argues against a 4.2 hard floor.
- Scripts should always emit canonical modern names (`tls.*`, `dhcp.*`, comma sets, quoted strings, `!==` rather than `~=`) — these work from 4.0 through 5.0.
- Version gates worth coding: `>=4.2` lower-case `_ws.col.*` names; `>=4.4` `--compress`, `-e` expressions; `>=4.6` `-o conv.machine_readable:TRUE`, `-o statistics.output_format:…`, ISO time strings; `>=5.0` `--json-compact`, `--compress zstd`.
- Because `frame.time` text changed in 4.6, any parser that reads `frame.time` breaks across versions → use `frame.time_epoch` exclusively.

### Gaps
- No 4.4/4.6/5.0 binary was available to run; all ≥4.4 statements are release-note based.
- The 5.0 release-note details were read through an automatic summarizer; confirm specific flag spellings (`--json-compact`, `--compress zstd`) against `tshark -h` of a 5.0 install.
- Support/EOL dates of 4.2 and 4.4 branches as of Dec 2026 not checked (https://wiki.wireshark.org/Development/LifeCycle would be the source).
- Whether `ssl.*` aliases were finally removed in 4.6/5.0 is unknown.

---

## OS differences: install locations, PATH, packaging of companion tools, permissions, quoting, encoding

### Takeaway
Only Linux reliably has tshark on PATH; on Windows the installer does not add `C:\Program Files\Wireshark` to PATH and on macOS the binaries live inside the app bundle unless the optional "system path" package (or Homebrew) is used, so the plugin needs a locator that checks PATH, then well-known directories, then an override env var — and must pass filters as argv elements (no shell) to avoid quoting differences.

### Cited Findings
- **Windows**: default install dir is `%ProgramFiles%\Wireshark`, "usually `C:\Program Files\Wireshark`"; installer components include Wireshark and TShark; silent switches `/S` (does not install Npcap), `/desktopicon`, `/D=` (last, unquoted), `/EXTRACOMPONENTS` — https://www.wireshark.org/docs/wsug_html_chunked/ChBuildInstallWinInstall.html. "the Wireshark installer does NOT add the Wireshark binary directory to the path" (old Q&A answer; behaviour not contradicted by current docs) — https://osqa-ask.wireshark.org/questions/57350/why-cant-i-run-tshark-from-any-location-other-than-the-wireshark-install-directory-though-i-have-it-in-my-path-variable/. Windows Arm64 installer exists since 4.2 — https://www.wireshark.org/docs/relnotes/wireshark-4.2.0.html. 5.0 minimum: Windows 10 21H2 / Server 2022 — https://www.wireshark.org/docs/relnotes/wireshark-5.0.0.html. Npcap is only needed for live capture, not for reading files [U].
- **macOS (official dmg)**: drag-install of the app bundle; ChmodBPF needed only for capture; "The installer package includes Wireshark along with ChmodBPF and system path packages" — https://www.wireshark.org/docs/wsug_html_chunked/ChBuildInstallOSXInstall.html. The bundled read-me says to install the "Add Wireshark to the system path" package to get "Wireshark, TShark, capinfos, editcap, and other command line utilities" on PATH; it writes `/etc/paths.d/Wireshark` and `/etc/manpaths.d/Wireshark` — https://sources.debian.org/src/wireshark/4.4.7-1/packaging/macosx/Wireshark_read_me_first.adoc (via search result). Universal (Arm64+Intel) installer since 4.6 — https://www.wireshark.org/docs/relnotes/wireshark-4.6.0.html
- **macOS (Homebrew)**: formula `wireshark` (5.0.0) "only installs the command-line utilities by default": `capinfos, captype, dftest, dumpcap, editcap, idl2wrs, mergecap, mmdbresolve, randpkt, rawshark, reordercap, sharkd, text2pcap, tshark`; GUI is the cask `wireshark-app`; `wireshark-chmodbpf` cask for capture permissions — https://formulae.brew.sh/formula/wireshark
- **Linux (Debian/Ubuntu) [V]**: `apt-get install tshark` (Ubuntu 24.04) installs `/usr/bin/tshark` from package `tshark` and pulls `wireshark-common`, which owns `/usr/bin/capinfos`, `/usr/bin/editcap` (and mergecap, reordercap, text2pcap, captype, dumpcap, rawshark, sharkd were present after install). So capinfos/editcap always accompany tshark on Debian-family systems. tcpdump is a separate package (`tcpdump`).
- **Permissions [V]**: reading capture files needs only file read permission. Run as root, tshark prints `Running as user "root" and group "root". This could be dangerous.` to **stderr** on every invocation (exit code unaffected); scripts must not treat non-empty stderr as failure.
- **Output encoding [V]**: tshark emits UTF-8; the default summary and `_ws.col.Info` contain `→` (U+2192). [D] `-E bom=y` can prepend a UTF-8 BOM for `-T fields` — https://www.wireshark.org/docs/man-pages/tshark.html
- **Temp dir [D]**: `--temp-dir` defaults to `$TMPDIR` or `/tmp`; `%TEMP%` on Windows — https://www.wireshark.org/docs/man-pages/tshark.html

### Inferences
- Locator order for the plugin: (1) env override e.g. `TSHARK_PATH`; (2) `shutil.which("tshark")`; (3) Windows: `%ProgramFiles%\Wireshark\tshark.exe`, `%ProgramFiles(x86)%\Wireshark\tshark.exe`; macOS: `/Applications/Wireshark.app/Contents/MacOS/tshark` [U — conventional bundle path, not confirmed by a fetched source], `/opt/homebrew/bin/tshark`, `/usr/local/bin/tshark`; (4) fail with OS-specific install hint. Locate capinfos/editcap/mergecap/reordercap in the **same directory as the found tshark** before consulting PATH (they ship together in the Windows install dir, the macOS bundle and Homebrew formula [formula list D; Windows/macOS bundle co-location U]).
- Implement the bundled scripts in a cross-platform runtime (Python or Node) using `subprocess` with an argument list and `shell=False`; this removes every quoting difference between bash, cmd.exe and PowerShell (display filters contain `"`, `&&`, `||`, `!`, `{}`, `>`, `<`, which are all shell-active somewhere). If the agent itself must type a tshark command: bash → wrap the filter in single quotes; cmd.exe → double quotes with inner `\"`; PowerShell → single quotes, but native-argument passing of embedded double quotes changed in PowerShell 7.3 [U]. Prefer filters that need no inner quotes (`tcp.port==80`, `eq`/`and`/`or` word operators instead of `==`/`&&`/`||`).
- Decode tshark stdout as UTF-8 with `errors="replace"` explicitly (Python on Windows defaults to the ANSI code page; a PowerShell `>` redirect re-encodes to UTF-16 in Windows PowerShell 5.1 [U]); normalise `\r\n` line endings on Windows [U]; replace `→` with `->` before handing rows to the LLM to save tokens and avoid mojibake.
- Paths with spaces/non-ASCII characters (this very repository uses Japanese directory names) must be passed as argv, never interpolated into a shell string.

### Gaps
- Could not confirm from a fetched primary source: exact macOS bundle binary path; whether the current Windows installer has a "Tools" component that makes capinfos/editcap/mergecap/reordercap optional; winget ID (`WiresharkFoundation.Wireshark`) and Chocolatey (`wireshark`) PATH behaviour; Fedora/RHEL package name (`wireshark-cli`) and Arch (`wireshark-cli`) [all U].
- No Windows or macOS machine was available: CRLF behaviour, console code page effects, and PowerShell quoting are untested.
- Portable/zip Windows distribution status in 4.6/5.0 not checked.

---

## Large files: memory growth, splitting, prefiltering, early stop, speed-ups, compression, sampling

### Takeaway
tshark is single-threaded and keeps per-conversation/reassembly state for the whole file, so memory grows with packet/flow count (official wiki rule of thumb: ~10× file size for Wireshark; observed here ~2.8× for tshark on a synthetic HTTP file); the robust strategy is "never dissect the whole multi-GB file in one tshark": use capinfos first, then cut by time/frame range with editcap or by BPF with tcpdump (both ~constant memory, orders of magnitude faster), and run tshark on slices — accepting that slicing breaks cross-slice TCP analysis.

### Cited Findings
- [D] Why memory grows: packet-list info plus state for "conversations, reassembly, and TCP sequence analysis"; Wireshark "keeps this information in memory until the capture file is closed"; "I need memory about ten times the actual capture file size" (author's estimate, depends on traffic and preferences such as TCP desegmentation); on out-of-memory the process is terminated ("g_malloc() will terminate the program") — https://wiki.wireshark.org/KnownBugs/OutOfMemory (old page; Windows XP-era numbers).
- [D] tshark "doesn't load the whole file but keeps state for the sessions it has seen, so memory grows"; advice from developers: split with editcap into chunks, "Turn off TCP reassembly and all protocols you see above TCP/UDP"; a user reported 1M-packet chunks peaking at 2 GB RAM (2013) — https://lists.wireshark.org/archives/wireshark-users/201306/msg00015.html, https://lists.wireshark.org/archives/wireshark-users/201306/msg00029.html
- [D] "multi-core CPUs won't help much; dissection is done as a single task"; for files >100 MB Wireshark "will become slow"; disable coloring rules and name resolution; consider disabling IP defragmentation / TCP subdissector reassembly (with the caveat that packets may be misinterpreted); no published packets/sec figures on the page — https://wiki.wireshark.org/Performance
- [V] Measurements on the synthetic 148 MB / 258,000-packet pcap (12k TCP conversations of HTTP; 4-core VM; single runs; tshark startup alone is ~150 MB RSS / 0.2–0.3 s):

| Command | Time | Max RSS |
|---|---|---|
| `capinfos F` (incl. SHA256/SHA1) | 0.2 s | 13 MB |
| `tcpdump -nn -r F -w out.pcap udp port 53` | <0.1 s | 13 MB |
| `editcap -c 100000 F chunk.pcap` | 0.1 s | 13 MB |
| `tshark -n -r F -q -z io,stat,0` (defaults) | 5.1 s (~50k pkt/s) | 416 MB |
| same with `-z io,phs` / `-z conv,tcp` / `-z expert` | 4.6–5.1 s | 416–421 MB |
| `tshark -n -2 -r F -q -z io,stat,0` | 9.6 s | 453 MB |
| `… -o tcp.desegment_tcp_streams:FALSE -o tcp.analyze_sequence_numbers:FALSE -o tcp.calculate_timestamps:FALSE -o ip.defragment:FALSE` | 1.7 s (~150k pkt/s) | 178 MB |
| `… --disable-protocol http --disable-protocol dns` | 1.9 s | 277 MB |
| `… -M 50000` | 5.0 s | 210 MB |
| `tshark -n -r F -c 10000 -q -z io,stat,0` | 0.3 s | 157 MB |
| `tshark -n -r F -Y http.request -T fields -e frame.number -e http.host` | 13.4 s | 421 MB |
| `tshark -n -r F -Y "tcp.stream==5000" -w s.pcapng` | 5.3 s | 417 MB |
| `tshark -n -r F -c 20000 -T json` (281 MB output) | 6.7 s | 171 MB |
| `tshark -n -r F -c 20000` (summary) | 0.5 s | 167 MB |

  Above-baseline memory ≈ 270 MB for 258k packets ≈ **~1 KB per packet** with default prefs on this traffic; ≈0.1 KB/packet with TCP analysis+reassembly off. These are synthetic-traffic single measurements, not general constants.
- **editcap** [V unless noted; option text from `editcap --help` 4.2.2; man page https://www.wireshark.org/docs/man-pages/editcap.html not fetched]:
  - `editcap -c <packets per file> IN OUT` → `OUT_00000_20040513101707.pcap`, `OUT_00001_…` (index + first-packet timestamp inserted before the extension).
  - `editcap -i <seconds per file> IN OUT` → same naming, split on time.
  - `editcap -A "<start>" -B "<stop>" IN OUT` → time window; accepts `YYYY-MM-DDThh:mm:ss[.nnnnnnnnn][Z|+-hh:mm]` (help text), and both `"2004-05-13 10:17:10"` (local time) and bare epoch seconds (`-A 1084443430`) worked. Without `Z` the time is local → run with `TZ=UTC` or append `Z`.
  - `editcap -r IN OUT 4-10 18` → keep only those frames (8 packets); **without `-r` the listed frames are deleted** (`editcap IN OUT 1-10` left 33 of 43).
  - `editcap -s <snaplen>` truncates packets (file 25 kB → 4.7 kB at `-s 96`; capinfos then shows `Packet size limit: inferred: 96 bytes`).
  - `-F <type>`: "default is pcapng" (`editcap -F pcapng in.pcap out.pcapng` verified); note that with `-c`/`-A` and no `-F`, a `.pcap` output name does not imply pcap format — pass `-F pcap` explicitly when a tcpdump-readable file is needed [inference from the help text].
  - `-d` / `-D <window>` / `-w <time window>` de-duplicate (`43 packets seen, 0 packets skipped with duplicate window of 5 packets.`).
  - Also present: `-C` chop, `-t` time adjust, `-S` strict time adjust, `-a frame:comment`, `--inject-secrets`, `--discard-all-secrets`, `--discard-capture-comment`, `--discard-packet-comments`. [D] 4.4 `--extract-secrets`, `--compress`; 5.0 `--sctp-split`, `--discard-process-info` — release notes URLs above.
- **tshark subset extraction** [V]: `tshark -n -r F -Y "tcp.stream==1" -w sub.pcapng` writes pcapng by default; `-F pcap -w sub.pcap` writes classic pcap. Needs a full dissection pass (5.3 s on the synthetic file vs <0.1 s for tcpdump/editcap).
- **tcpdump prefilter** [V]: `tcpdump -nn -r F -w out.pcap 'host 216.239.59.99 and tcp port 80'` (exit 0; prints `reading from file …` to stderr). tcpdump 4.99.4/libpcap 1.10.4 read a pcapng file, but **could not read a gzip file** (`tcpdump: unknown file format`). tcpdump is not shipped with Wireshark and is generally absent on Windows [U].
- **mergecap / reordercap** [V]: `mergecap -w out.pcapng a.pcap b.pcap` merges chronologically by timestamp; `reordercap IN OUT` prints `43 frames, 0 out of order`; `reordercap -n` skips writing when already ordered (`Not writing output file because input file is already in order.`). capinfos `Strict time order: True/False` (`-o`) tells whether reordering is needed.
- **`-c N`** [V]: stops after N packets read (0.3 s for 10k of 258k) — cheap "peek".
- **`-M N`** [V]: prints `resetting session.` to stderr at each reset; halved RSS (416→210 MB) with no speed gain; all conversation/reassembly state is discarded at each reset [D: "Automatically reset internal session"], so stream indices and analysis restart; incompatible with `-2` [D] — https://www.wireshark.org/docs/man-pages/tshark.html
- **Protocol disabling** [V/D]: `--disable-protocol <name>` (verified: disabling `http` turns payload into `data` in io,phs; disabling `tcp` shows `IPv4 … TCP (6)`), `--enable-protocol`, `--only-protocols <list>` ("Only enable dissection of these protocols, comma separated. Disable everything else."), `--disable-all-protocols`, `--enable-heuristic` / `--disable-heuristic <short_name>` — present in 4.2.2 `--help` and https://www.wireshark.org/docs/man-pages/tshark.html
- **Compressed captures**: [V] tshark and capinfos 4.2.2 read `.pcap.gz` transparently; the 4.2.2 build string includes `with zlib 1.3 … with LZ4, with Zstandard`. [D] gzip fast random access since 1.8.0; LZ4 capture files with fast random access in 4.4; no fast random access for zstd; `--compress` (gzip, LZ4) for tool output in 4.4; zstd writing in 5.0 — https://www.wireshark.org/docs/relnotes/wireshark-4.4.0.html, https://www.wireshark.org/docs/relnotes/wireshark-5.0.0.html
- **pcap vs pcapng** [V/D]: pcapng can carry multiple interfaces, comments, name-resolution blocks and decryption secrets (DSB auto-decrypt verified); tshark/editcap/mergecap default output is pcapng; capinfos reports `File type`. Splitting pcapng with editcap keeps it pcapng unless `-F pcap`.
- [V] Stats that are tiny on small files become dangerous on big ones (`conv,ip` 2.4 MB, `dests,tree` 4.9 MB, `flow,tcp,network` 646 MB on the synthetic file).

### Inferences
- Suggested size policy for scripts (thresholds are judgment calls, to be tuned): from `capinfos -c -s -u` decide: small (≤ ~1M packets / ≤ ~1 GB) → run tshark directly; large → (a) overview from a cheap pass with analysis prefs off or from `tcpdump`/`editcap` slices, (b) ask the agent to choose a time window / host / port, (c) carve with `editcap -A/-B` or `tcpdump -r … -w … <bpf>`, (d) full-fidelity tshark on the slice. Always enforce a wall-clock timeout and report it.
- Two-profile execution: "fast overview" profile (`-o tcp.desegment_tcp_streams:FALSE -o tcp.analyze_sequence_numbers:FALSE -o ip.defragment:FALSE`, ~3× faster and ~1/10 the incremental memory here) is fine for io,phs/io,stat/conv/endpoints but **invalid** for expert/tcp.analysis/HTTP-object/TLS stats, which need the default profile. The script must label which profile produced each output.
- Sampling pitfalls: (1) `editcap -c`/`-i`/`-A -B`/`-r` slices cut TCP streams — the slice start lacks SYN (no window scale → wrong window sizes, `tcp.completeness` incomplete), segments at the cut produce spurious "previous segment not captured"/"ACKed unseen segment" expert items, reassembly of PDUs spanning the cut fails, and `tcp.stream` numbers are per-slice; (2) `-s` snaplen truncation keeps headers (good for conv/io stats, TCP analysis still works on lengths [U]) but kills payload dissection and produces "[Packet size limited during capture]"; (3) `-c N` only sees the head of the file — time-biased; (4) every-Nth-packet sampling destroys all TCP analysis; (5) `-M` silently restarts stream numbering. Preferred "sampling" is **flow-preserving**: BPF by host/port (tcpdump) or `-Y "tcp.stream in {…}" -w`, which keeps whole conversations.
- BPF prefiltering misses IP fragments beyond the first for port filters and does not see inside tunnels/VLAN without `vlan` keyword — mention in skill docs [U].
- Since tcpdump may be unavailable (Windows) and cannot read gz, the portable fallback for coarse cutting is editcap (always ships with tshark); tcpdump should be an optional accelerator.

### Gaps
- No published, authoritative packets/sec or bytes-per-packet figures for modern tshark were found; the only numbers are the wiki's "about ten times the capture file size" (old, GUI) and a 2013 user report (1M packets → 2 GB). The table above is a single synthetic measurement.
- Not tested on a real multi-GB capture; behaviour of `-z` taps' own memory (conversation tables with millions of flows) unmeasured.
- zstd/lz4 input was not tested (no `zstd`/`lz4` CLI in the sandbox); first version with zstd/lz4 *read* support not confirmed.
- Whether editcap needs `-F pcap` to keep classic pcap output when the input is pcap was not isolated (the `-c` outputs here were not format-checked).
- `-M` effect on `tcp.stream` numbering was not conclusively demonstrated on the small test file.

---

## Exit codes and stderr behaviour

### Takeaway
tshark reports problems on stderr with a `tshark: ` prefix and distinct non-zero exit codes, but it also writes harmless notices to stderr (root warning, `resetting session.`) and can exit non-zero *after* producing valid partial output (truncated file → exit 2), so wrappers must capture stdout, stderr and exit code separately and surface all three.

### Cited Findings
All [V] on tshark 4.2.2 (Linux):

| Situation | stderr text | Exit |
|---|---|---|
| Success | (possibly `Running as user "root" and group "root". This could be dangerous.`) | 0 |
| Unknown `-e` field | `tshark: Some fields aren't valid:` + tab-indented field names | 1 |
| Unknown `-z` stat | `tshark: Invalid -z argument "x"; it must be one of:` + full list (≈180 lines) | 1 |
| Unknown `-o` preference | `tshark: -o flag "nosuch.pref:1" specifies unknown preference` | 1 |
| `-R` without `-2` | `tshark: -R without -2 is deprecated. For single-pass filtering use -Y.` | 1 |
| `-f` with `-r` | `tshark: Only read filters, not capture filters, can be specified when reading a capture file.` | 1 |
| Truncated capture | `tshark: The file "trunc.pcap" appears to have been cut short in the middle of a packet.` — statistics/packets up to the cut **are still printed** | 2 |
| File not found | `tshark: The file "nofile.pcap" doesn't exist.` | 3 |
| Display filter syntax error | e.g. `tshark: Unexpected end of filter expression.` / `tshark: "=" was unexpected in this context.` followed by the filter and a caret line | 4 |
| `-2` on stdin pipe | `tshark: The standard input is a pipe or FIFO; TShark can't read pipe or FIFO files in two-pass mode.` | 3 |
| `-M` resets | `resetting session.` (no `tshark:` prefix) | 0 |
| Deprecated alias field in filter (`ssl.record`) | none on 4.2.2 | 0 |

- capinfos on a truncated file: error lines on stderr, report still printed, exit 1 [V].
- [D] `-Q`: only true errors on stderr; `--log-level` and `WIRESHARK_LOG_LEVEL` control log verbosity (levels noisy, debug, info, message, warning, critical, error) — https://www.wireshark.org/docs/man-pages/tshark.html
- [D] 4.2: "Writing value strings without double quotes is deprecated and will generate a warning" (a stderr warning that does not change the exit code) — https://www.wireshark.org/docs/relnotes/wireshark-4.2.0.html

### Inferences
- Wrapper contract: return `{exit_code, stdout (capped), stderr_filtered, truncated_output: bool, warnings: []}`. Filter the root warning and `resetting session.` lines; classify by exit code: 2 → "capture truncated/damaged; results cover packets up to the cut" (keep stdout); 4 → "display filter error" (echo tshark's message including the caret line — it is exactly what the LLM needs to fix the filter); 1 → usage/field/pref/stat error (for the invalid `-z` case, do **not** echo the 180-line list; replace with "unknown statistic; run list-stats"); 3 → file problem.
- Pre-validate filters cheaply before a long run: `tshark -Y "<filter>" -r <tiny file>` or `dftest "<filter>"` (dftest ships with Homebrew's formula [D: https://formulae.brew.sh/formula/wireshark]; availability elsewhere [U]) so a syntax error does not cost a full pass over a multi-GB file.
- When the wrapper itself kills tshark after reaching a row cap, the exit code/SIGPIPE status is expected — report "stopped after N rows" rather than an error.

### Gaps
- The symbolic meaning of exit codes (believed to be INVALID_OPTION=1, INVALID_INTERFACE/read error=2, INVALID_FILE=3, INVALID_FILTER=4 in `ws_exit_codes.h`) is [U]; the tshark man page excerpts fetched contained no EXIT STATUS section. Only the observed values above are verified, and only for 4.2.2 on Linux.
- Exit codes on Windows and for crashes/OOM (abort signal vs code) not observed.

---

## Zeek / Suricata offline as optional summarizers

### Takeaway
Zeek (`zeek -r file.pcap`) produces compact, connection-level, already-aggregated logs (conn/dns/http/ssl/weird) that are a better "what happened" summary for large captures than tshark's per-packet view, and Suricata (`suricata -r file.pcap -l dir`) adds signature alerts; both are heavier, largely Unix-centric installs, so treating them as optional, auto-detected enrichments is reasonable.

### Cited Findings
- [D] Zeek offline: `zeek -r quickstart.pcap LogAscii::use_json=T` — writes logs to the current directory, no terminal output; default log format is TSV, `LogAscii::use_json=T` switches to JSON; logs named in the quickstart: `conn.log` ("each connection Zeek detects"), `http.log`, `weird.log`; `-C` skips checksum validation (otherwise packets with offload-invalid checksums are reported in weird.log and marked in conn history); "Zeek works on most modern Unix-based systems" — https://docs.zeek.org/en/master/quickstart.html
- [D] Suricata offline: `-r <path>` "Run in pcap offline mode (replay mode) reading files from pcap file"; a directory processes all files by modification time; `--pcap-file-recursive`, `--pcap-file-continuous`, `--pcap-file-delete` (**deletes pcaps after processing — never pass**); `-k all|none` checksum checking; `-l <dir>` log directory; `-S <file>` load signatures exclusively, `-s <file>` in addition to yaml rules; `--set key=value` config override — https://docs.suricata.io/en/latest/command-line-options.html
- [V] By comparison tshark's flow-level outputs are bulky: `-z conv,tcp` for 12k conversations is 1.75 MB of text with humanized byte counts (4.2.2).

### Inferences
- When Zeek helps most: multi-GB captures where the first question is "which hosts/services/flows, how long, how many bytes, what state" — conn.log gives one row per connection with duration, bytes each way, conn_state and history, plus dns.log/http.log/ssl.log/files.log/notice.log with transaction-level rows [U for the logs not named in the quickstart]. It streams with bounded per-flow state and handles large files better than tshark's all-state-in-memory model [U — no benchmark found].
- When Suricata helps: "is anything known-bad in this capture" (requires a ruleset such as ET Open to be present/updated — network access and licensing considerations) and its `eve.json` flow/app-layer events (JSON lines) [U].
- Neither replaces tshark for stage 3 (per-packet/field detail, TCP analysis flags, decode-as, decryption).
- Plugin stance: detect with `zeek --version` / `suricata -V`; if present, offer an optional "flow summary via Zeek" script writing logs into a temp dir and returning top-N aggregates; never require them, never auto-install. On Windows assume absent [U].

### Gaps
- Zeek/Suricata current versions as of Dec 2026, Windows support status, and any published tshark-vs-Zeek performance comparison were not researched (deliberately brief per scope).
- Suricata behaviour offline without any rules (whether eve.json flow/app-layer events are still produced) not confirmed by the page fetched.

---

## Concrete recommendations for token-efficient output

### Takeaway
Have scripts — not the LLM — do capping, sorting and aggregation: emit fixed-column TSV with `frame.number` in every per-packet row, hard row/byte caps with an explicit "N more rows omitted" trailer, and script-computed top-N tables; reserve verbose decodes (`-O`, `-T json -J`) for a handful of frames chosen by number.

### Cited Findings
- [V] Size evidence (4.2.2): one frame = 33 B as 3-field TSV vs 90 B summary vs 1.2 KB `-O http` vs 4.9 KB `-V` vs 8.0 KB `-T json` vs 24.7 KB `-T pdml`; 20,000 packets = 2.5 MB as 7-column TSV vs 281 MB as `-T json`.
- [V] `-c` cannot cap matched rows (counts packets read), and `-z conv/endpoints/*_hosts/dests/http_req/flow/follow` have no built-in limit (see Stage 1 table for sizes up to 646 MB).
- [V] stats_tree and box-table outputs are padded: `http_req,tree` pads every line to the longest URI; `*,tree` rows are ~130 columns of mostly blanks.
- [V] `-z expert` aggregates by message and carries counts but no frame numbers; `-z follow … yaml` carries frame numbers per chunk; `-T fields` can always carry `frame.number` and `tcp.stream`.
- [V] `-E occurrence=f`, `-E aggregator=`, `-E quote=`, `-E header=y` behave as documented; multi-value fields otherwise comma-join.
- [V] Conversations' byte columns are humanized in ≤4.4 output; [D] exact with `conv.machine_readable` in ≥4.6 — https://www.wireshark.org/docs/relnotes/wireshark-4.6.0.html

### Inferences (design recommendations)
1. **Fixed column sets per view**, header row once, TAB-separated, `-E occurrence=f -E quote=n`: e.g. packet list = `frame.number, frame.time_relative, ip.src|ipv6.src, srcport, ip.dst|ipv6.dst, dstport, tcp.stream|udp.stream, protocol, frame.len, info`. Merge IPv4/IPv6 and TCP/UDP columns in the script (tshark has no coalesce before 4.4's `-e` expressions) to avoid empty columns.
2. **Always include `frame.number`** (and `tcp.stream` where applicable) so the next call can be `-Y "frame.number in {…}"` or `-z follow,tcp,ascii,N`.
3. **Row cap with trailer**: default ~50–100 rows; trailer line `# … 12,345 more rows omitted (total 12,445); refine filter or use --offset/--limit`. Counting the total requires letting tshark finish (or a separate `-T fields -e frame.number | wc -l` pass); on large files report "≥ cap reached, total unknown" and kill the process instead.
4. **Top-N in script**: for conv/endpoints, DNS names, HTTP hosts/URIs, TLS SNI, expert messages — stream `-T fields` rows into a counter and print top 10–20 with counts and a "+K others (M rows)" line; include one example `frame.number` per bucket for drill-down.
5. **Truncate long fields** (URI, Info, User-Agent, payload text) to ~80–120 chars with `…(+N chars)`; strip trailing padding and box-drawing rules (`====`, `|`), collapse runs of spaces in `-z` tables, drop always-empty stats_tree columns (Average/Min/Max/Burst when blank).
6. **Normalise for tokens**: replace `→` with `>`; print relative time with 3–6 decimals instead of 9; prefer `frame.time_relative` plus a single "capture start (UTC)" header line over absolute timestamps per row.
7. **Staged defaults**: stage 1 returns ≤ ~2–4 KB (capinfos subset + phs + io,stat ≤ 30 rows + expert,note + top-10 conversations/endpoints); stage 2 returns capped TSV; stage 3 returns `-O <proto>` or `-T json -J <proto> --no-duplicate-keys` (minus `filtered` stubs) for ≤ ~5 frames, or a byte-capped follow.
8. **Never emit** full `-T json`/`-V`/`pdml`/`jsonraw`/`-x` for unfiltered input, nor unfiltered `flow`/`follow`; enforce in the script by requiring a frame/stream selector for those modes.
9. **Echo the exact tshark command line and version** in a one-line header of each output so the agent (and user) can reproduce it, and so version-dependent quirks are visible.
10. **Follow output**: default to `ascii` with a byte cap per direction and note total stream bytes; for binary protocols return only sizes/direction per chunk (from `yaml` mode: packet, peer, length of decoded data).

### Gaps
- No published guidance specific to "tshark output for LLMs" from Wireshark core developers was found in this session; the recommendations are derived from the measured output sizes above.
- Actual token counts (as opposed to bytes) were not measured; ASCII-heavy TSV is roughly 3–4 bytes per token [U].

---

## Source list (all URLs referenced)
- tshark man page (current): https://www.wireshark.org/docs/man-pages/tshark.html
- wireshark-filter man page: https://www.wireshark.org/docs/man-pages/wireshark-filter.html
- capinfos / editcap man pages (not fetched; options taken from local `-h` on 4.2.2): https://www.wireshark.org/docs/man-pages/capinfos.html , https://www.wireshark.org/docs/man-pages/editcap.html
- Release notes: 3.0.0 https://www.wireshark.org/docs/relnotes/wireshark-3.0.0.html ; 3.6.0 https://www.wireshark.org/docs/relnotes/wireshark-3.6.0.html ; 4.0.0 https://www.wireshark.org/docs/relnotes/wireshark-4.0.0.html ; 4.2.0 https://www.wireshark.org/docs/relnotes/wireshark-4.2.0.html ; 4.4.0 https://www.wireshark.org/docs/relnotes/wireshark-4.4.0.html ; 4.6.0 https://www.wireshark.org/docs/relnotes/wireshark-4.6.0.html ; 5.0.0 https://www.wireshark.org/docs/relnotes/wireshark-5.0.0.html
- 5.0.0 release news: https://www.wireshark.org/news/20261202.html ; secondary: https://www.warp2search.net/story/wireshark-500-released-new-theme-engine-zstd-captures-and-the-end-of-oddeven-versioning/
- Wiki: https://wiki.wireshark.org/KnownBugs/OutOfMemory ; https://wiki.wireshark.org/Performance
- Mailing list (large files): https://lists.wireshark.org/archives/wireshark-users/201306/msg00015.html ; https://lists.wireshark.org/archives/wireshark-users/201306/msg00029.html
- User's Guide install pages: https://www.wireshark.org/docs/wsug_html_chunked/ChBuildInstallWinInstall.html ; https://www.wireshark.org/docs/wsug_html_chunked/ChBuildInstallOSXInstall.html
- macOS read-me (system path package): https://sources.debian.org/src/wireshark/4.4.7-1/packaging/macosx/Wireshark_read_me_first.adoc
- Windows PATH Q&A: https://osqa-ask.wireshark.org/questions/57350/why-cant-i-run-tshark-from-any-location-other-than-the-wireshark-install-directory-though-i-have-it-in-my-path-variable/
- Homebrew formula: https://formulae.brew.sh/formula/wireshark
- Zeek quickstart: https://docs.zeek.org/en/master/quickstart.html
- Suricata CLI options: https://docs.suricata.io/en/latest/command-line-options.html
- Sample captures used for local verification: https://wiki.wireshark.org/SampleCaptures (http.cap) ; https://gitlab.com/wireshark/wireshark/-/tree/master/test/captures (tls12-dsb.pcapng, sip.pcapng, dhcp.pcap, dns_port.pcap, http-ooo.pcap)
