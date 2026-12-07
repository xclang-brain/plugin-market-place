# Packet-capture troubleshooting use cases, tshark playbooks, and sample pcaps / licensing (as of 2026-12-07)

Research conventions used in these notes:

- **[WEB]** = statement taken from a page fetched during this research (URL given).
- **[LOCAL]** = statement verified by running it during this research on `TShark (Wireshark) 4.2.2` (Ubuntu package) with scapy-generated captures. Field names marked verified were checked against `tshark -G fields` on 4.2.2. Current upstream is newer (Debian lists `wireshark/4.6.4-1`, developer docs are titled "Wireshark 4.7.0" — [Debian sources](https://sources.debian.org/src/wireshark/4.6.4-1/wiretap/socketcan.c), [wsar](https://www.wireshark.org/docs/wsar_html/socketcan_8c.html)); field names should be re-checked on the user's version with `tshark -G fields`.
- **[SNIPPET]** = known only from a search-result summary; the page itself was not opened.
- Playbook command sequences under "Inferences" are my synthesis of standard practice; individual fields/taps are verified as marked, but the ordering and interpretation rules are not quoted from a single authoritative source.

---

## A1. What are the most common questions people bring to a packet capture? Any ranking?

### Takeaway
No survey or talk that *ranks* the questions was found. Vendor and SharkFest material converge on the same small set: connection fails/resets, "slow" (client vs network vs server), packet loss, and "is the capture itself trustworthy". The list in the task brief is a fair working taxonomy, but its ordering is not evidence-based.

### Cited Findings
- Microsoft's TCP/IP troubleshooting guide (updated 2026-02-19) lists the typical symptoms that lead to a capture: "Application connectivity to a database server", "SQL timeout errors", "BizTalk application timeout errors", "Remote Desktop Protocol (RDP) failures", "File share access failures", "General connectivity", and says "During the troubleshooting process, you might encounter a TCP RESET in the network capture" — [Microsoft Learn](https://learn.microsoft.com/en-us/troubleshoot/windows-client/networking/tcp-ip-connectivity-issues-troubleshooting) [WEB]
- Chris Greer (SharkFest'14, "Common Mistakes in Packet Analysis") frames capture-quality as a first-order question: mistakes include "Initially Capturing Too Much Traffic", "Not Thinking Before Capturing" ("What is the goal? ... Where do those packets flow? Capturing a problem doesn't mean we can interpret it"), and "Capturing Locally on a System" — [SharkFest'14 I2.pdf](https://sharkfest.wireshark.org/retrospective/sfus/presentations14/I2.pdf) [WEB, PDF text extracted locally]
- SharkFest decks describe the "long gap in application-layer messages while TCP keeps running normally" pattern and the goal of showing whether delay sits on the client side or the server side; one deck compares handshake RTT (~43 ms) with a ~1,100 ms gap before a Client Hello using `tcp.time_delta`, and traces a 35-second gap to a slow backend LDAP server — [SharkFest EU'17 23.pdf](https://sharkfest.wireshark.org/retrospective/sfeu/presentations17eu/23.pdf), [SharkFest EU'21 06.pdf](https://sharkfest.wireshark.org/retrospective/sfeu/presentations21eu/06.pdf) [SNIPPET — which of the two decks carries which statement was not confirmed]
- QA Cafe's slow-application article isolates the client-server exchange and compares TCP ACK timing with the server's HTTP response time — [QA Cafe](https://qacafe.com/resources/slow-application-troubleshooting-with-packet-captures) [SNIPPET]
- Wireshark ships dedicated statistics for exactly these questions: protocol hierarchy (`io,phs`), conversations/endpoints, expert info, HTTP status/method trees, DNS tree, ICMP/SMB2 service response time, RTP stream jitter and loss — [tshark man page](https://www.wireshark.org/docs/man-pages/tshark.html) [WEB]; taps `conv,*`, `endpoints,*`, `expert`, `io,phs`, `io,stat`, `dns,tree`, `http,tree`, `http2,tree`, `icmp,srt`, `rtp,streams`, `flow,tcp`, `follow,*`, `dhcp,stat`, `plen,tree`, `credentials` exist in 4.2.2 `tshark -z help` [LOCAL]

### Inferences
- Working question taxonomy for skill triggers (unranked): (1) what is in this file / who talks to whom; (2) why did the connection fail or reset; (3) why is it slow, and is it client, network or server; (4) is there packet loss; (5) name resolution failure; (6) TLS handshake failure; (7) HTTP errors/timeouts; (8) addressing problems (DHCP/ARP/ICMP); (9) device/fieldbus protocol behaviour (embedded); (10) "can I trust this capture".
- Because no ranking exists, playbook priority should follow the marketplace audience (embedded): triage, TCP connect/reset, loss/latency, periodicity/timing of device protocols, then DNS/TLS/HTTP.

### Gaps
- No survey, ask.wireshark.org tag statistics, or talk ranking question frequency was found. ask.wireshark.org tag counts were not checked.
- Kary Rogers (Packet Bomb), Betty DuBois, Sake Blok, Jasper Bongertz, Hansang Bae, Laura Chappell book content and Chris Sanders' "Practical Packet Analysis" were **not** opened in this research; nothing in these notes should be attributed to them except the Chappell SharkFest'11 snippet below.

---

## A2. Standard procedures per problem class (tshark statistics, filters, fields, interpretation)

### Takeaway
Every playbook follows the same staged shape — file metadata → statistics → narrow filter → per-frame fields — and almost every TCP conclusion rests on Wireshark's *inferred* analysis flags, whose exact definitions (20 ms, 3 ms/iRTT thresholds, completeness bits) must be known to interpret them. Two-pass mode (`-2`) is required for several fields to be correct; this was confirmed experimentally.

### Cited Findings

**Wireshark TCP analysis definitions (paraphrased from the User's Guide §7.5; the fetch tool did not return verbatim text)** — [WSUG 7.5 TCP Analysis](https://www.wireshark.org/docs/wsug_html_chunked/ChAdvTCPAnalysis.html) [WEB]
- *Retransmission*: not a keepalive, carries data (or SYN/FIN), and the next expected sequence number is ahead of the current one.
- *Fast Retransmission*: as above, plus at least two duplicate ACKs seen in the reverse direction (or more than 2 MSS skipped) and the last ACK arrived **less than 20 ms** earlier. Overrides Out-Of-Order and Retransmission.
- *Out-Of-Order*: as Retransmission, but the segment arrived within the Out-Of-Order RTT threshold — the iRTT (`tcp.analysis.initial_rtt`) if present, otherwise **3 ms**. Overrides Retransmission.
- *Spurious Retransmission*: data already acknowledged is sent again (next sequence number at or below the last-seen ACK). Overrides Fast Retransmission, Out-Of-Order, Retransmission.
- *Previous segment not captured*: current sequence number is beyond the next expected one.
- *ACKed unseen segment*: the ACK covers data the capture never saw in the reverse direction.
- *Dup ACK*: zero-length segment, window non-zero and unchanged (or valid SACK data), same seq/ack as before, no SYN/FIN/RST.
- *Window Full*: the segment fills the peer's last advertised receive window. *ZeroWindow*: window field is zero with no SYN/FIN/RST. *ZeroWindowProbe*: one byte at the expected sequence number when the reverse window was last zero. *ZeroWindowProbeAck*, *Window Update*, *Keep-Alive* (0 or 1 byte, seq one below next expected), *Keep-Alive ACK*, *Port numbers reused* (new SYN on an existing 4-tuple with a different ISN) are separately defined.
- Ambiguity handling: a preference lets Fast Retransmission take precedence over Out-of-Order; Wireshark's duplicate-ACK handling follows RFC 6675 but not RFC 5827 or RFC 8985.
- Conversation completeness bits (`tcp.completeness`): 1 SYN, 2 SYN-ACK, 4 ACK, 8 DATA, 16 FIN, 32 RST.

**Expert info** — [WSUG Expert Information](https://www.wireshark.org/docs/wsug_html_chunked/ChAdvExpert.html) [WEB]
- Severities: Chat = "Information about usual workflow, e.g., a TCP packet with the SYN flag set."; Note = "Notable events, e.g., an application returned a common error code such as HTTP 404."; Warn = "Warnings, e.g., application returned an unusual error code like a connection problem."; Error = "Serious problems, such as malformed packets."
- "Expert information is the starting point for investigation, not the stopping point."; "The presence of expert information doesn't necessarily indicate a problem" and "absence of expert information doesn't necessarily mean everything is OK."

**Capture-point and offload caveats**
- Checksum offload: "IP, TCP, and UDP checksums are calculated on the NIC just before they're transmitted on the wire." / "It won't see the correct checksum because it has not been calculated yet." Wireshark 1.2+ disables IP/TCP/UDP checksum validation by default — [Wireshark wiki, CaptureSetup/Offloading](https://wiki.wireshark.org/CaptureSetup/Offloading) [WEB]
- Segmentation offload: "Some cards can reassemble traffic." producing "packets that are larger than expected, such as a 2900-byte packet on a network with a 1500-byte MTU." — [same page](https://wiki.wireshark.org/CaptureSetup/Offloading) [WEB]
- Capturing locally: "False Alarms with TCP — TCP Checksum Errors", "Things may look 'weird' — Example – 16,000 byte packets. Strange timing issues (0.000000 deltas)", "Non-dedicated capture hardware will have a limit!"; a tested laptop "Consistently can capture 80Mbps"; dropped packets look like "Expert Info: Previous Segment Lost, ACKed Lost Packet, Out of Order" — [Greer, SharkFest'14](https://sharkfest.wireshark.org/retrospective/sfus/presentations14/I2.pdf) [WEB]
- SPAN: "Easy to overload if monitoring many ports"; "A tap is the best means to capture packets" — [Greer, SharkFest'14](https://sharkfest.wireshark.org/retrospective/sfus/presentations14/I2.pdf) [WEB]
- A CMU SharkFest'17 talk advises looking for "TCP ACKed unseen segment" and "TCP Previous segment not captured" to detect SPAN drops, and discusses VLAN/SPAN duplicate packets and deduplication — [SharkFest'17 36.pdf](https://sharkfest.wireshark.org/retrospective/sfus/presentations17/36.pdf) [SNIPPET]
- Timestamps: "accuracy will depend on the capture system (operating system, performance, etc.) that you use."; "Don't use USB connected NICs when you need precise time stamp accuracy." — [WSUG Time Stamps](https://www.wireshark.org/docs/wsug_html_chunked/ChAdvTimestamps.html) [WEB]
- Retransmission labels are inferred from stream state because TCP has no retransmission header flag — ["Practical Wireshark" ch. 9 (Leanpub)](https://leanpub.com/read/practical-wireshark/chapter-9-tcp-under-the-microscope-handshakes-retransmissions-and-sequence-analysis) [SNIPPET]

**TCP connect / reset interpretation (Microsoft, updated 2026-02-19)** — [Microsoft Learn](https://learn.microsoft.com/en-us/troubleshoot/windows-client/networking/tcp-ip-connectivity-issues-troubleshooting) [WEB]
- "A network trace collected simultaneously on the source and the destination helps you to determine the flow of the traffic and identify the point of failure."
- "If the initial TCP handshake fails due to packet drops, the TCP SYN packet is retransmitted three times by default." (Windows; "can be different based on the OS".)
- SYN seen on source but not on destination "implies that the TCP SYN packet was dropped over the intermediate network." If SYN reaches the destination and is unanswered, check the port is LISTENING, then suspect local filtering (WFP).
- After establishment, Windows "retransmits the packet five times by default", then sends ACK+RST.
- "Application-level resets are characterized by the Acknowledgment (ACK) flag being set to 1 along with the Reset (R) flag."; an ACK+RST in reply to a SYN means the destination did not accept the connection on that port.
- Middleboxes: "intermediary devices in the network modify packets ... the TCP sequence number might be altered"; "Common culprits include Riverbed devices or WAN accelerators."
- UDP: no retransmission/reset; a closed port answers with ICMP "Port Unreachable".

**PMTUD** — [Cloudflare blog, "Path MTU discovery in practice", 2015-02-04](https://blog.cloudflare.com/path-mtu-discovery-in-practice/) [WEB]
- A router that cannot forward a DF packet must return ICMP Destination Unreachable, "fragmentation needed and DF set" (type 3 code 4).
- Black hole symptom: "When that happens the whole connection gets stuck."; "The sending side constantly tries to resend lost packets"; "The most common problems are caused by misconfigured firewalls that drop ICMP packets."

**TLS visibility and decryption** — [Wireshark wiki, TLS](https://wiki.wireshark.org/TLS) [WEB]
- "A key log file is a universal mechanism that always enables decryption"; written when "the `SSLKEYLOGFILE` environment variable is set."
- RSA private key works only when "The cipher suite selected by the server is not using (EC)DHE."; "It does _not_ work with TLS 1.3."
- "Since Wireshark 3.0 you can embed the TLS key log file in a **pcapng** file." via `editcap --inject-secrets tls,keys.txt in.pcap out-dsb.pcapng`.

**tshark mechanics** — [tshark man page](https://www.wireshark.org/docs/man-pages/tshark.html) [WEB]
- `-2` performs two-pass analysis and "cannot be used with live captures or when reading from a pipe or FIFO."; `-R` is the read filter "applied during the first pass"; `-Y` is the display filter; `-M` "Automatically reset internal session when reached to specified number of packets." and "does not support -2".
- `-z io,stat,interval[,filter]` supports `COUNT`, `SUM`, `MIN`, `MAX`, `AVG`, `LOAD` over a field; `-z follow,prot,mode,filter` supports tcp, udp, tls, http, http2, quic and modes ascii/hex/raw/yaml; `-z expert[,error|warn|note|chat|comment][,filter]`; `-d` is decode-as; `-X lua_script:` loads a Lua dissector; `--export-objects` exports protocol objects.

**Experimental results on tshark 4.2.2 with synthetic captures (this research)** [LOCAL]
- `tcp.completeness` printed in **one-pass** mode is the running value at each frame (0,1,3,7,15,15,15 for a 7-frame stream ending in RST); with `-2` every frame shows the final value 47. Any "was the handshake complete / did it end in RST" logic must use `-2`.
- `dns.response_in` is empty in one-pass mode even for answered queries; the filter `dns.flags.response==0 && !dns.response_in` returned all queries in one pass and only the truly unanswered ones with `-2`.
- A SYN + three SYN retries produced expert "Connection establish request (SYN)" plus "This frame is a (suspected) retransmission" on frames 2–4. SYN answered by RST/ACK produced "Connection reset (RST)" with flags `·······A·R··`.
- A retransmission arriving 51 ms after three duplicate ACKs was labelled plain "TCP Retransmission", not "Fast Retransmission" — consistent with the 20 ms rule. Counts for that stream: retransmission 1, fast_retransmission 0, duplicate_ack 3, lost_segment 1.
- Zero-window sequence produced, in order: "TCP window specified by the receiver is now completely full", "TCP Zero Window segment", "TCP Zero Window Probe", "ACK to a TCP Zero Window Probe", "TCP window update".
- `tcp.analysis.initial_rtt` is populated on frames after the handshake (0.0101 s for a 10 ms SYN→SYN/ACK plus 0.1 ms ACK) and is empty when the handshake is not in the capture portion analysed.
- `dns.time` = 0.25 s on the response frame; `dns.retransmission` = True on a repeated query; `dns.flags.rcode` = 3 for NXDOMAIN.
- `http.time` = 0.892 s and `http.request_in` = 4 on the response frame of an HTTP 500 whose body was segmented and partly retransmitted (i.e. `http.time` is measured to the frame where the response is reported after reassembly, so it includes transfer and loss recovery time, not only server think time).
- TLS: `tls.handshake.type`=1 with `tls.handshake.extensions_server_name`, then `tls.alert_message.level`=2, `tls.alert_message.desc`=40 ("Alert (Level: Fatal, Description: Handshake Failure)").
- A capture containing every frame twice (simulated double-SPAN) made tshark count 4 "retransmissions" in a 5-packet MQTT exchange with no loss at all; identical `ip.id` on the copies is the tell. `editcap -d` (default window 5) did **not** remove duplicates that were exactly 5 frames apart ("10 packets seen, 0 packets skipped with duplicate window of 5 packets").
- SocketCAN: scapy `wrpcap(..., linktype=227)` gives capinfos "File encapsulation: SocketCAN", `frame.protocols` = `can:data`, `can.id` = 291 (0x123), and `frame.time_delta` exposes the 10 ms period.
- Periodic UDP with one missing cycle: `frame.time_delta_displayed > 0.15` isolated exactly the frame after the gap.
- `text2pcap -u 6000,6001 in.txt out.pcap` wraps a hex line as Ethernet/IP/UDP with source 10.1.1.1; `-d udp.port==6001,mqtt` changed dissection (decode-as works on such files).
- Field names confirmed present in 4.2.2: `tcp.analysis.{retransmission,fast_retransmission,spurious_retransmission,out_of_order,duplicate_ack,duplicate_ack_num,lost_segment,ack_lost_segment,window_full,window_update,zero_window,zero_window_probe,keep_alive,reused_ports,rto,ack_rtt,initial_rtt,bytes_in_flight,acks_frame,push_bytes_sent}`, `tcp.connection.{syn,synack,rst}`, `tcp.time_delta`, `tcp.time_relative`, `tcp.options.{mss_val,sack_perm,wscale.shift,sack_le,sack.dsack,timestamp.tsval}`, `tcp.window_size_scalefactor`, `tcp.window_size_value`, `tcp.checksum.status`, `frame.{cap_len,len,time_delta,time_delta_displayed,time_epoch,interface_id,encap_type,protocols}`, `dns.{time,response_in,retransmission,unsolicited,flags.rcode,flags.truncated,qry.type,count.answers}`, `tls.{handshake.type,handshake.version,handshake.ciphersuite,handshake.extensions_server_name,handshake.extensions.supported_version,handshake.extensions_alpn_str,alert_message.level,alert_message.desc,record.content_type}`, `x509ce.dNSName`, `x509af.notAfter`, `http.{time,request_in,response_in,response.code,request.method,host}`, `http2.{streamid,type,headers.status,rst_stream.error,goaway.error}`, `quic.{version,long.packet_type,connection.number}`, `icmp.{type,code,mtu,resptime}`, `ip.flags.df`, `arp.{opcode,isgratuitous,duplicate-address-detected,src.proto_ipv4,src.hw_mac}`, `dhcp.{type,option.dhcp,id,hw.mac_addr,option.requested_ip_address,ip.your}`, `mqtt.{msgtype,msgid,topic,qos,dupflag,retain,kalive,clientid,conack.val}`, `coap.{code,type,mid,token,response_time,retransmitted,response_in}`, `mbtcp.{trans_id,unit_id,len}`, `modbus.{func_code,exception_code,request_frame,response_time,reference_num,word_cnt}`, `enip.{command,status,session}`, `cip.{service,genstat,sc,rr}`, `pn_rt.{frame_id,cycle_counter,transfer_status}`, `pn_io.alarm_type`, `opcua.{transport.type,servicenodeid.numeric,StatusCode}`, `can.{id,len,flags.err,flags.rtr,flags.xtd}`, `canfd.flags.brs`, `canopen.cob_id`, `j1939.pgn`, `usb.{urb_type,urb_status,transfer_type,endpoint_address,device_address,src,dst,data_len,capdata,time,idVendor,idProduct,setup.bRequest}`, `bthci_cmd.opcode`, `bthci_evt.{code,status,reason}`, `btatt.{opcode,handle,value,error_code}`, `btle.{advertising_address,control_opcode,crc.incorrect}`, `btsmp.opcode`, `nordic_ble.rssi`, `wpan.{seq_no,fcs_ok,frame_type,src16,dst16,ack_request}`, `zbee_nwk.{src,cmd.id}`, `zbee_aps.cluster`, `mle.cmd`, `rtp.{seq,ssrc,marker,p_type}`, `rtcp.ssrc.{jitter,fraction}`, `data.data`, `tcp.payload`, `udp.payload`, `_ws.expert.{message,severity,group}`, `_ws.malformed`.
- Names that do **not** exist in 4.2.2 (guessed names that an LLM might emit): `mqtt.reason_code`, `mqtt.conack.reason_code`, `quic.connection_close.error_code`, `pn_rt.data_status`.
- Conversation/endpoint tap types available in 4.2.2 include `bluetooth, eth, ip, ipv6, tcp, udp, usb, wlan, wpan, zbee_nwk, sctp, mptcp, sll, opensafety`.

**Embedded stack defaults (lwIP 2.1.x documentation)** — [lwIP TCP options](https://www.nongnu.org/lwip/2_1_x/group__lwip__opts__tcp.html) [WEB]
- `TCP_MSS` default 536: "TCP Maximum segment size. (default is 536, a conservative default, you might want to increase this.)"
- `TCP_WND` default `(4 * TCP_MSS)`: "The size of a TCP window. This must be at least (2 * TCP_MSS) for things to work well."
- `TCP_SND_BUF` default `(2 * TCP_MSS)`.
- `LWIP_TCP_SACK_OUT` default 0; `LWIP_WND_SCALE` default 0; `LWIP_TCP_TIMESTAMPS` default 0; `TCP_QUEUE_OOSEQ` default on ("Define to 0 if your device is low on memory").
- `TCP_MAXRTX` 12 ("Maximum number of retransmissions of data segments"), `TCP_SYNMAXRTX` 6.
- `TCP_WND_UPDATE_THRESHOLD` default `LWIP_MIN((TCP_WND / 4), (TCP_MSS * 4))`.
- lwip-users example (2014-01): lwIP raw mode on MicroBlaze with "very slow ACK's"; device ACK arrives about 1.02 s after the client's data, only after the client's keep-alive probe; raising TCP_WND to 8192 and TCP_MSS to 1450 "didn't help" — [lwip-users 2014-01 msg00070](https://lists.gnu.org/archive/html/lwip-users/2014-01/msg00070.html) [WEB]
- Other lwip-users threads report slow receive with TCP_MSS 536 / TCP_WND 4×MSS showing retransmissions from the PC and Dup ACKs from lwIP, and advise that setting TCP_WND equal to TCP_MSS "effectively disable[s] the sliding window algorithm" — [lwip-users 2016-01 msg00065](https://lists.gnu.org/archive/html/lwip-users/2016-01/msg00065.html), [lwip-users 2009-08 msg00239](https://lists.gnu.org/archive/html/lwip-users/2009-08/msg00239.html) [SNIPPET — thread-to-quote mapping not confirmed]

**CAN / USB link types**
- LINKTYPE_CAN_SOCKETCAN supports classic CAN, CAN FD and CAN XL frames; classic and FD share a header, XL uses a different one — [tcpdump.org LINKTYPE_CAN_SOCKETCAN](https://tcpdump.org/linktypes/LINKTYPE_CAN_SOCKETCAN.html) [SNIPPET]
- CAN ID byte order is a recurring trap: files written by non-libpcap tools that do not store `can_id` big-endian decode with wrong IDs — [ask.wireshark (osqa) "wireshark with slcan"](https://osqa-ask.wireshark.org/questions/53398/wireshark-with-slcan/) [SNIPPET]
- usbmon event types: "S - submission, C - callback, E - submission error"; the status field holds the error code on error — [kernel.org usbmon](https://docs.kernel.org/7.3/usb/usbmon.html) [SNIPPET]

### Inferences (playbooks; synthesis — commands use only taps/fields verified above unless flagged)

Common shell conventions: always `-n` (no name resolution), `-r file`, `-q` with `-z`; use `-2` whenever a field refers to a later frame (`*.response_in`, `tcp.completeness`, final expert state); emit `-T fields -E header=y -E separator=,` with `frame.number` first; cap output with `-c N` or `| head`.

**P0. First-look triage of an unknown capture**
1. `capinfos -A file` → file type, encapsulation, snaplen ("Packet size limit"), packet count, duration, first/last time, interfaces. Check: encapsulation not Ethernet (SocketCAN, USB, Bluetooth HCI, 802.15.4, Linux cooked `sll`) → switch to the embedded playbook; snaplen < 65535 or `frame.cap_len < frame.len` → truncated payloads, no reassembly conclusions.
2. `tshark -r f -q -z io,phs` → protocol mix; a large `data` leaf means undissected payload (custom protocol or wrong port → decode-as).
3. `-z conv,tcp` / `-z conv,udp` / `-z endpoints,ip` (sorted by bytes) → who talks to whom; one-sided conversations (frames only in one direction) signal asymmetric capture.
4. `-z expert` (optionally `expert,warn`) → counts per message; treat as leads only.
5. `-z io,stat,<duration/20>,"COUNT(tcp.analysis.retransmission)tcp.analysis.retransmission","COUNT(tcp.analysis.lost_segment)tcp.analysis.lost_segment","COUNT(tcp.analysis.ack_lost_segment)tcp.analysis.ack_lost_segment","COUNT(tcp.analysis.zero_window)tcp.analysis.zero_window"` → when did trouble happen.
6. Capture-quality checks before any diagnosis:
   - Capture point: compare `tcp.analysis.initial_rtt` halves — SYN→SYN/ACK gap large and SYN/ACK→ACK gap tiny means capture near the client; the reverse means near the server.
   - Offload: frames with `frame.len` far above 1514 → TSO/LRO/GRO artefact from local capture; do not report "jumbo frames" or compute per-packet loss from them.
   - Checksums: bad `tcp.checksum.status` only on packets *sent by the capture host* → offload artefact.
   - Duplicates: same `ip.id` + same seq within microseconds, retransmission counts near 50% → mirrored twice; dedupe (`editcap -d` or `-D <window>`) and re-run. (The default window failed on a 5-frame offset in the local test; `-D` with a larger window was not tested.)
   - Capture drops: `tcp.analysis.ack_lost_segment` ("ACKed unseen segment") present → the capture missed packets that the receiver demonstrably got; loss figures from this file are unreliable.
   - Mid-stream start: streams lacking SYN (`tcp.completeness` without bit 1) have no iRTT and unknown window scale (`tcp.window_size_scalefactor` = -1) → window sizes are not trustworthy.

**P1. TCP connection failure / reset**
1. `tshark -2 -r f -Y "tcp.flags.syn==1 && tcp.flags.ack==0" -T fields -e frame.number -e frame.time_relative -e tcp.stream -e ip.src -e ip.dst -e tcp.dstport -e tcp.analysis.retransmission` → SYNs and SYN retries.
2. Per stream, `tcp.completeness` (with `-2`): only SYN (1) → no answer seen (drop/filter/host down, *or* reply not captured); SYN + RST (33) → refused (port closed or policy reject); 7 or more without DATA → handshake fine, application silent.
3. RSTs: `-Y "tcp.flags.reset==1" -e frame.number -e tcp.stream -e ip.src -e tcp.flags.str -e tcp.seq -e tcp.ack -e ip.ttl -e ip.id -e frame.time_relative`. Establish who sent it, what the previous frame in that stream was (`-Y "tcp.stream==N"` tail), and time since the last packet. Compare `ip.ttl` of the RST with other packets from the same IP — a different TTL suggests a middlebox-injected reset (inference, standard practice; not sourced here).
4. Interpretation table: RST/ACK in reply to SYN = refused; RST after idle period = idle timeout by firewall/LB or application; RST right after request data = application/server abort; RST after FIN = close with unread data (often benign); RST from client after server data = client abort/timeout.
5. Zero window / keep-alive: `-Y "tcp.analysis.zero_window || tcp.analysis.window_full || tcp.analysis.zero_window_probe || tcp.analysis.keep_alive"`; zero window is a *receiver application* problem (not the network); measure its duration from ZeroWindow to Window Update.

**P2. Loss and latency**
1. Counts per stream and direction: `-Y "tcp.analysis.retransmission || tcp.analysis.fast_retransmission || tcp.analysis.spurious_retransmission || tcp.analysis.out_of_order || tcp.analysis.duplicate_ack || tcp.analysis.lost_segment" -e frame.number -e tcp.stream -e ip.src -e _ws.col.Info`. `tcp.analysis.retransmission` matches fast retransmissions too (Chappell, SharkFest'11 — [slides](https://sharkfest.wireshark.org/retrospective/sfus/presentations11/I-9_Chappell-Troubleshooting_Tips_and_Tricks_for_TCP_IP_Networks.pdf) [SNIPPET]).
2. Locate loss relative to capture point: "Previous segment not captured" followed by retransmission = loss upstream of the capture; retransmission with no preceding gap = original was seen here, so loss (or ACK loss) is downstream; spurious retransmission = data was already ACKed (ACK lost on return path or RTO too short).
3. RTT: `tcp.analysis.initial_rtt` (handshake), `tcp.analysis.ack_rtt` (`io,stat` MIN/AVG/MAX). ack_rtt only reflects network delay for the direction whose receiver is far from the capture point; near-side values measure the local stack's delayed ACK.
4. Client/network/server split per request: network ≈ iRTT; server time ≈ (first response data time − request time) − iRTT when captured at the client; client think time = gap between response end and next request. Use `tcp.time_delta` with `-o tcp.calculate_timestamps:TRUE` (preference name from memory — verify) sorted descending to find "dead air".
5. Throughput ceilings: SYN options `tcp.options.mss_val`, `tcp.options.wscale.shift`, `tcp.options.sack_perm`; `tcp.analysis.bytes_in_flight` flat-topping at the receiver window means receive-window-limited; without window scaling the cap is 65,535 bytes per RTT.
6. Nagle + delayed ACK: small write, then ~40 ms (Linux) / ~200 ms (Windows, many RTOS) pause until the peer's ACK, then the next small write — look for `tcp.time_delta` clustered at those values with `tcp.len` < MSS (timer values from memory; not sourced here).
7. MTU/PMTUD black hole: handshake and small packets work, full-size segments (`tcp.len == mss`) retransmit forever; check `ip.flags.df==1`, look for `icmp.type==3 && icmp.code==4` (and `icmp.mtu`); absence of the ICMP at this capture point is consistent with a black hole but does not prove it.

**P3. DNS**
- Overview `-z dns,tree`; unanswered `-2 -Y "dns.flags.response==0 && !dns.response_in"`; errors `-Y "dns.flags.response==1 && dns.flags.rcode!=0" -e dns.qry.name -e dns.flags.rcode`; slow `-Y "dns.time > 0.5"`; retries `dns.retransmission`; truncation/TCP fallback `dns.flags.truncated==1` then `tcp.port==53`; wrong server = queries to an unexpected `ip.dst`; also check mDNS/LLMNR (5353/5355) fallbacks which indicate unicast DNS failed.
- Interpretation: NXDOMAIN (3) is an authoritative "no such name" — look at the exact name queried (search-suffix expansion typos); SERVFAIL (2) is a resolver-side failure; no response at all needs a second capture point before blaming the server.

**P4. TLS**
- `-Y "tls.handshake.type==1" -e frame.number -e tcp.stream -e ip.dst -e tls.handshake.extensions_server_name -e tls.handshake.extensions.supported_version -e tls.handshake.ciphersuite`; ServerHello `type==2` for chosen version/cipher; alerts `-Y tls.alert_message -e tls.alert_message.level -e tls.alert_message.desc`.
- Stage classification: no ServerHello after ClientHello (RST/FIN/timeout) → pre-TLS filtering or SNI/policy reject; fatal alert from server right after ClientHello → version/cipher/SNI mismatch (40 handshake_failure, 70 protocol_version, 112 unrecognized_name); alert from client after server flight → certificate rejected (42 bad_certificate, 45 certificate_expired, 48 unknown_ca) — alert numbers from memory of RFC 5246/8446, not fetched.
- Visibility limits: in TLS 1.3 everything after ServerHello (certificate, most alerts) is encrypted, so an "Encrypted Alert"/Application Data record followed by close cannot be classified without keys; with ECH the real SNI is hidden; QUIC Initial packets are decodable but later packets need keys. Decryption requires a key log or a DSB-embedded pcapng (Wireshark wiki citation above).

**P5. HTTP**
- HTTP/1.1: `-z http,tree`; `-2 -Y http.response -e frame.number -e http.response.code -e http.time -e http.request_in`; unanswered requests `-2 -Y "http.request && !http.response_in"`. `http.time` includes body transfer up to the frame where the response is reported (LOCAL result), so compare it with first-response-byte timing before blaming the server.
- HTTP/2: only visible when decrypted or cleartext (h2c); `-z http2,tree`, `http2.headers.status`, `http2.rst_stream.error`, `http2.goaway.error`, pair by `tcp.stream` + `http2.streamid`.
- HTTP/3/QUIC: without keys only `quic.version`, `quic.long.packet_type`, connection counts and timing are available; treat as UDP flows for loss/timing.

**P6. DHCP / ARP / ICMP**
- DHCP: `-z dhcp,stat`; `-Y dhcp -e frame.time_relative -e dhcp.id -e dhcp.option.dhcp -e dhcp.hw.mac_addr -e dhcp.ip.your`; patterns: Discover repeated with no Offer (no server/relay/VLAN), Request→NAK (stale lease / wrong subnet), Decline (client detected conflict).
- ARP: `arp.duplicate-address-detected`, `arp.isgratuitous`, unanswered requests (same target repeatedly), two MACs for one `arp.src.proto_ipv4`.
- ICMP: `-Y "icmp.type==3 || icmp.type==11 || icmp.type==5"`; the embedded original header tells which flow was affected; `-z icmp,srt` for echo timing.

**P7. Embedded / industrial / IoT**
- Small-stack fingerprint in the SYN: `tcp.options.mss_val` 536 (lwIP default) or ≤1460, `tcp.window_size_value` ≈ 4×MSS (2144), no SACK-permitted, no window scale, no timestamps (defaults cited above; LOCAL test confirmed tshark notes "The SYN packet does not contain a SACK PERM option"). Consequences to check: sender stalls at 2–4 segments in flight; loss recovery by RTO only; "Window Full"/"ZeroWindow" from the device = device RX buffer/application is the bottleneck, not the network; peer delayed-ACK interaction when the device's send buffer holds only 2×MSS.
- MQTT: `-Y mqtt -e frame.time_relative -e mqtt.msgtype -e mqtt.msgid -e mqtt.topic -e mqtt.qos -e mqtt.dupflag -e mqtt.conack.val`; checks: CONNACK return code non-zero (LOCAL: 5 = not authorized in 3.1.1), PINGREQ interval vs `mqtt.kalive` (broker drops at 1.5× keep-alive — from memory of the MQTT spec), PUBLISH QoS1/2 without matching PUBACK/PUBREC by `mqtt.msgid`, DUP flag set, reconnect loops (repeated CONNECT with same `mqtt.clientid`). On port 8883 nothing is visible without TLS keys.
- CoAP: `coap.type` (CON/NON/ACK/RST), `coap.mid`, `coap.token`, `coap.code`, `coap.retransmitted`, `coap.response_time`; unanswered CON with retransmissions = loss or sleeping node.
- Modbus/TCP: pair by `mbtcp.trans_id`; `modbus.exception_code` present = device rejected request; `modbus.response_time` for slow slaves; `mbtcp.unit_id` for gateway routing; poll period via `frame.time_delta_displayed` on a filter of one function/unit.
- EtherNet/IP + CIP: `enip.command`, `enip.status`, `cip.service`, `cip.genstat` non-zero = error; implicit I/O (UDP 2222) period/jitter by time delta; ForwardOpen failures.
- PROFINET: not IP — `pn_rt.frame_id`, `pn_rt.cycle_counter` gaps = missed cyclic frames, `pn_io.alarm_type`, DCP identify; capture must be from a TAP/mirror on the wire.
- OPC UA: `opcua.transport.type` (HEL/ACK/ERR/OPN/MSG/CLO), `opcua.StatusCode`; payload often encrypted (SignAndEncrypt).
- CAN: encapsulation SocketCAN; `can.id`, `can.len`, `can.flags.err`; per-ID period/jitter `-Y "can.id==0x123" -e frame.time_delta_displayed`; higher layers via decode-as (`canopen.cob_id`, `j1939.pgn`). Beware ID byte-order in files written by non-libpcap tools (cited above).
- USB (usbmon/USBPcap): `usb.urb_type` (S/C), `usb.urb_status` non-zero = error/stall, `usb.transfer_type`, `usb.endpoint_address`, `usb.time`; enumeration via descriptors (`usb.idVendor`, `usb.idProduct`); `-z conv,usb`.
- Bluetooth HCI/BLE: `bthci_cmd.opcode`, `bthci_evt.code`, `bthci_evt.status`/`bthci_evt.reason` (disconnect reason), `btatt.opcode`, `btatt.error_code`, `btsmp.opcode`; sniffer captures add `nordic_ble.rssi`, `btle.crc.incorrect`.
- 802.15.4/Zigbee/Thread: `wpan.seq_no`, `wpan.fcs_ok`, `wpan.ack_request`; network-layer payload is usually encrypted — keys must be configured or analysis stops at MAC level.
- Custom/proprietary on raw TCP/UDP: (1) `io,phs` shows `data`; (2) try `-d tcp.port==N,<proto>` if a known protocol on an odd port; (3) dump `-e data.data` / `-e tcp.payload` / `-e udp.payload` hex with `frame.time_delta_displayed` and `frame.len`; (4) `-z follow,tcp,hex,<stream>` for request/response framing; (5) histogram of deltas for periodicity and missed cycles (LOCAL test); (6) write a Lua dissector and load it with `-X lua_script:file.lua` once the framing is known.
- Serial/UART in pcap: [no source fetched] — typically appears as a user DLT (147–162) requiring a DLT_USER mapping preference, or as Modbus RTU via a serial sniffer; treat as unverified.

**P8. VoIP/RTP (brief)**: `-z rtp,streams` gives per-stream packet count, lost, max delta, max/mean jitter (tap confirmed in man page); `-z sip,stat` for response codes and resends.

### Gaps
- The verbatim text of the WSUG TCP-analysis definitions could not be extracted (the fetch tool paraphrased). The thresholds (20 ms, 3 ms/iRTT, bit values) are as reported from that page; quote directly from the page before publishing.
- Not sourced in this research (from memory; verify before relying on them): TLS alert code meanings, Linux 40 ms / Windows 200 ms delayed-ACK timers, MQTT 1.5× keep-alive rule, RST-TTL middlebox heuristic, the `tcp.calculate_timestamps` preference name, lwIP delayed-ACK/fast-timer interval, serial/UART link types.
- Protocol-specific Wireshark wiki pages (MQTT, Modbus, CoAP, USB, Bluetooth, SocketCAN) were not opened; embedded playbooks rest on verified field names plus general protocol knowledge, not on a published expert procedure.
- HTTP/2, QUIC, USB, BLE, 802.15.4, PROFINET, OPC UA, EtherNet/IP playbooks were **not** exercised against real captures here; only TCP, DNS, TLS alert, HTTP/1.1, MQTT, CAN and raw-UDP were tested with synthetic files.
- `tshark -z` help text beyond character 100,000 of the man page (and `-n`, memory-growth notes) was not read.

---

## A3. Reporting conventions used by expert analysts; templates

### Takeaway
No published report template was found. The conventions (cite frame numbers, state capture point and limitations, separate observation from inference, give a timeline) are consistent with the source material but are assembled here rather than quoted from one authority.

### Cited Findings
- Wireshark itself warns that expert items are leads: "Expert information is the starting point for investigation, not the stopping point." — [WSUG Expert Information](https://www.wireshark.org/docs/wsug_html_chunked/ChAdvExpert.html) [WEB]
- Microsoft's guide bases conclusions on comparing simultaneous source-side and destination-side traces and names the next owner ("engage your internal network team to investigate the different hops") — [Microsoft Learn](https://learn.microsoft.com/en-us/troubleshoot/windows-client/networking/tcp-ip-connectivity-issues-troubleshooting) [WEB]
- Greer: "Think before you capture — What is the goal? What is 'it' that we are capturing? Where do those packets flow?" — [SharkFest'14](https://sharkfest.wireshark.org/retrospective/sfus/presentations14/I2.pdf) [WEB]
- SharkFest packet-challenge answer keys are short factual answers tied to a named trace file (e.g. the 2015 "Pay Me Now" trace `dnsing.pcapng`, "Go Go Speed Racer" `http-gogo.pcapng`) — [SharkFest'15 packet challenge PDF](https://sharkfest.wireshark.org/retrospective/sfus/presentations15/packetchallenge.pdf) [SNIPPET]

### Inferences
- Proposed report skeleton for the skill: (1) Question asked; (2) Capture facts — file, tshark version, packet count, duration, encapsulation, snaplen, inferred capture point, known artefacts (offload, duplicates, drops, mid-stream start, encrypted layers); (3) Findings — each with frame numbers, stream index, timestamps, the exact filter/command that produced it; (4) Timeline of key events; (5) Interpretation, each labelled *observed* / *inferred* / *cannot be determined from this capture*; (6) Confidence and what additional capture (other side, keys, longer snaplen) would settle it; (7) Next action/owner.
- Rule worth encoding: never state "packet loss in the network" from a single capture point without saying on which side of the capture the loss must lie; never state a cause for a RST without quoting the preceding frames.

### Gaps
- No formal template (e.g. from Chappell, Sanders, SANS) was located or opened. Treat the skeleton as a proposal.

---

## A4. Known traps where analysts (and LLMs) draw wrong conclusions

### Takeaway
Most false conclusions come from treating Wireshark's inferred labels or capture artefacts as facts about the network. Several were reproduced here with synthetic files, which makes them usable as regression tests.

### Cited Findings
- Local capture artefacts: false TCP checksum errors, "16,000 byte packets", "0.000000 deltas" — [Greer, SharkFest'14](https://sharkfest.wireshark.org/retrospective/sfus/presentations14/I2.pdf); mechanism — [Wireshark wiki Offloading](https://wiki.wireshark.org/CaptureSetup/Offloading) [WEB]
- Capture-device drops masquerade as network loss ("Previous Segment Lost, ACKed Lost Packet, Out of Order"); a laptop was measured to capture reliably only to about 80 Mbps — [Greer, SharkFest'14](https://sharkfest.wireshark.org/retrospective/sfus/presentations14/I2.pdf) [WEB]
- SPAN ports are "Easy to overload if monitoring many ports" — [same](https://sharkfest.wireshark.org/retrospective/sfus/presentations14/I2.pdf) [WEB]
- Expert info presence ≠ problem; absence ≠ healthy — [WSUG Expert Information](https://www.wireshark.org/docs/wsug_html_chunked/ChAdvExpert.html) [WEB]
- Fast Retransmission vs Retransmission vs Out-of-Order is decided by timing thresholds (20 ms; iRTT or 3 ms), so labels change with capture point and with whether the handshake was captured — [WSUG TCP Analysis](https://www.wireshark.org/docs/wsug_html_chunked/ChAdvTCPAnalysis.html) [WEB]
- RSA private keys do not decrypt (EC)DHE or TLS 1.3 sessions — [Wireshark wiki TLS](https://wiki.wireshark.org/TLS) [WEB]
- Middleboxes can alter sequence numbers or replay packets, so the two ends may not see the same packets — [Microsoft Learn](https://learn.microsoft.com/en-us/troubleshoot/windows-client/networking/tcp-ip-connectivity-issues-troubleshooting) [WEB]
- An arXiv study (2611.22575, CICIDS2017 benign traffic) reports that protocol-filtered trace representations reduce prompt overhead and improve LLM answer accuracy versus raw textual dumps — [arXiv 2611.22575](https://arxiv.org/abs/2611.22575) [WEB, abstract only]
- Reproduced locally on tshark 4.2.2 [LOCAL]: (a) duplicated frames → 4 phantom retransmissions in a loss-free 5-packet exchange; (b) one-pass `tcp.completeness` and `dns.response_in` give wrong/empty values, so "unanswered query" filters over-report without `-2`; (c) `http.time` of 0.892 s on a response whose server think time was ~0.84 s and whose remainder was loss recovery; (d) a dup-ACK-triggered retransmission 51 ms later is not labelled "fast"; (e) nonexistent field names fail (`mqtt.reason_code`, `quic.connection_close.error_code`).

### Inferences
Trap checklist for the skill (each should have a guard step):
1. Counting retransmissions without deduplicating / checking `ip.id`.
2. Calling TSO/GRO super-frames "jumbo frames" or MTU problems; calling offload checksum errors corruption.
3. Reading "ACKed unseen segment"/"Previous segment not captured" as network loss when they indicate capture loss or asymmetric capture.
4. Treating window sizes as real when the SYN was not captured (unknown scale factor).
5. Blaming "the network" for zero-window/window-full events (receiver application).
6. Using `ack_rtt` from the near side as network latency.
7. Equating `http.time`/`dns.time` with server processing time without subtracting RTT and transfer.
8. Interpreting every RST as an error (RST after FIN, RST-on-close are common and often benign).
9. Assuming absence of a packet in the file means it was never sent (capture filter, snaplen, drops, one-direction mirror, capture started late).
10. Trusting tshark's protocol guess on non-standard ports (heuristic dissectors) or missing a protocol because it is on a non-standard port.
11. Claiming TLS certificate/alert details in TLS 1.3 or QUIC without keys.
12. Timestamps: comparing two captures without clock-offset alignment; time zone assumptions; USB NIC timestamp jitter.
13. LLM-specific: inventing display-filter field names; summarising from a truncated `head` of output as if it were the whole file; forgetting `-2`; mixing frame numbers across filtered and unfiltered runs; drawing rate conclusions from tiny samples.

### Gaps
- No published study specifically cataloguing LLM error modes on pcap troubleshooting (as opposed to attack detection/QA accuracy) was found; item 13 is from this research's own experiments and reasoning.
- Jasper Bongertz's pitfalls material (packet-foo) was not retrieved.

---

## B1. Public sources of sample pcaps and their license / terms

### Takeaway
Very few public pcap collections carry an explicit licence. Explicit terms were found only for: tjcruz-dei/ICS_PCAPS (CC BY 3.0), agentic-pcap (CC BY 4.0), 4SICS (attribution request, redistribution contemplated), Chris Sanders (free use with citation), MAWI (research-only), CAIDA (no redistribution), and code-licensed test suites (Wireshark GPLv2, Scapy GPLv2, tcpreplay GPLv3, Zeek BSD, tcpdump BSD). Everything else is "publicly downloadable, licence unstated".

### Cited Findings
- **Wireshark SampleCaptures wiki**: the full page text (≈180k characters, read in two parts) contains no licence, copyright or redistribution statement; the only contribution guidance is "If you want to include a new example capture file, you should attach it to this page". Files are user-contributed. Embedded-relevant files listed include USB (`VariousUSBDevices.pcap`, `usb_memory_stick.pcap`, `STM32L053-Nucleo-via-hub.7z`, `XHC20-*.pcapng.gz`), Bluetooth (`l2ping.cap`, `Bluetooth1.cap`), 802.15.4/Zigbee/Thread (`ieee802154-association-data.pcap.gz`, `zigbee-join-authenticate.pcap.gz`, `6LoWPAN.pcap.gz`, `ThreadCommissioning-JPAKE-DTLS-1.pcapng`), CoAP (`coap-cbor.pcap`), CAN (`caneth.pcapng`), S7comm (`s7comm_*.pcap`), DNP3 (`dnp3_read.pcap`), EtherCAT (`ethercat.cap.gz`), IEC 104 (`iec104.pcap`), Ethernet Powerlink, openSAFETY, TCP (`nfs_bad_stalls.cap`, `200722_tcp_anon.pcapng`, `200722_win_scale_examples_anon.pcapng`), DNS (`dns.cap`), DHCP (`dhcp.pcap`), HTTP/2 (`http2-16-ssl.pcapng`), TLS with keys (`snakeoil2_070531.tgz`, `dump.pcapng` + `premaster.txt`). The reader did not find MQTT, Modbus, EtherNet/IP, PROFINET, OPC UA, BLE, QUIC or BACnet entries — [Wireshark wiki SampleCaptures](https://wiki.wireshark.org/SampleCaptures) [WEB; extraction by summariser, file lists may be incomplete]
- **Wireshark GitLab `test/captures`**: the repository README says "Wireshark is distributed under the GNU GPLv2. See the file COPYING" and "Most parts of Wireshark are covered by a 'GPL version 2 or later' license. Some files are covered by different licenses that are compatible with the GPLv2." No separate licence file for captures was found. The directory tree holds 2,675 entries (GitLab API `x-total`), including many `*_coverage.pcap(ng).gz` files and `_gen_*.py` generator scripts; names seen include `coap_coverage.pcapng.gz`, `cip_coverage.pcap.gz`, `cip_fwdopen_state.pcap.gz`, `canopen_coverage.pcapng.gz`, `caneth_coverage.pcap.gz`, `btle_coverage.pcapng.gz`, `btatt_coverage.pcap.gz`, `bthci_evt_coverage.pcap.gz`, `btmesh_coverage.pcap.gz`, `dhcp.pcap`, `dns_coverage.pcap.gz`, `dns-ooo.pcap`, `dtls12-aes128ccm8-dsb.pcapng` — [Wireshark README](https://gitlab.com/wireshark/wireshark/-/raw/master/README.md), [test/captures tree](https://gitlab.com/wireshark/wireshark/-/tree/master/test/captures), [test README](https://gitlab.com/wireshark/wireshark/-/raw/master/test/README.test) [WEB/LOCAL API query; only the first 700 names alphabetically were inspected]
- **tcpreplay sample captures (bigFlows.pcap, smallFlows.pcap)**: the sample-captures page (moved to `/reference/sample-captures/`) states no licence for the captures; the only text is the footer "Tcpreplay is free software under the GPLv3. Copyright © the Tcpreplay authors." The page now gives no direct download links and no size/flow statistics — [tcpreplay sample captures](https://tcpreplay.appneta.com/reference/sample-captures/), [tcpreplay README](https://raw.githubusercontent.com/appneta/tcpreplay/master/README.md) [WEB]
- **Malware-Traffic-Analysis.net**: "Use this website at your own risk!"; "Many of the zip archives contain malware samples."; "There's a risk of infection if you handle these files on a host vulnerable to the associated malware."; "you assume complete responsibility for any resulting loss or damage."; "these pcaps may be flagged as malicious by anti-virus or other endpoint security systems."; footer "Copyright © 2026"; no licence or redistribution permission stated; archives are password-protected — [MTA about page](https://www.malware-traffic-analysis.net/about.html) [WEB]
- **NETRESEC list**: describes its listed sources as "freely available on the Internet" and states no licence for any of them. Status notes: PacketLife.net captures and Nicholas Russo's job-aid captures are linked only as "(archived site)" via web.archive.org (2024 snapshots); Contagio is an "archived web page" with "WARNING: The password protected zip files contain real malware." Lists ICS sources (4SICS, ITI/ICS-Security-Tools, automayt/ICS-pcap, EmreEkin/ICS-Pcaps, tjcruz-dei/ICS_PCAPS, DigitalBond S4x15, NewBee119/ctf_ics_traffic, kargs.net BACnet), reference captures (weberblog "Ultimate PCAP", Chappell, chrissanders/packets, No Starch PPA zip), CTF sets (DEF CON, CSAW 2011, HackEire), datasets (MACCDC, WRCCDC, UNSW-NB15, DARPA 1998/1999, CIC, Stratosphere), and the Megalodon Challenge — [NETRESEC PcapFiles](https://www.netresec.com/?page=PcapFiles) [WEB]
- **4SICS ICS lab pcaps** (25 MB, 134 MB, 200 MB): no named licence; the page asks that CS3Sthlm be credited if the dataset is redistributed or used in training and says "We would also appreciate a link back to this page." Lab devices exposed Modbus/TCP (502), S7 (102), DNP3 (20000) — [NETRESEC PCAP4SICS](https://www.netresec.com/?page=PCAP4SICS) [WEB; credit wording paraphrased by the fetch tool]
- **automayt/ICS-pcap**: no LICENSE file (HTTP 404 at repo root); README says the collection aggregates third parties: "Credit for these go out to digitalbond, 4sics, netresec ..., https://scadahacker.com, wireshark sample captures ..., shodan.io, http://kargs.net/captures/, Oak Ridge Datasets, Many others! (If your stuff is here and I've forgotten you, please feel free to reach out!)"; requires git-lfs — [automayt/ICS-pcap README](https://raw.githubusercontent.com/automayt/ICS-pcap/master/README.md) [WEB]
- **ITI/ICS-Security-Tools pcaps**: no LICENSE file at repo root (404); pcaps README says "Developed as a community asset" and aggregates Bro-IDS DNP3/Modbus test captures, OpenICS, "Profinet Captures - Random profinet captures from the wild", QuickDraw, OpenDNP3 conformance captures — [ITI pcaps README](https://raw.githubusercontent.com/ITI/ICS-Security-Tools/master/pcaps/README.md) [WEB]. The top-level README contains the phrase "(creative commons license)" at one line, context not inspected — [ITI README](https://raw.githubusercontent.com/ITI/ICS-Security-Tools/master/README.md) [WEB, unverified scope]
- **tjcruz-dei/ICS_PCAPS (Univ. of Coimbra, Modbus TCP SCADA)**: "The content of this repository itself is licensed under the Creative Commons Attribution 3.0 Unported license" (sentence continues; remainder not read) and "If you use these trace captures for your own research, we ask you to please cite the corresponding article" — [README](https://raw.githubusercontent.com/tjcruz-dei/ICS_PCAPS/master/README.md) [WEB]
- **chrissanders/packets**: "You are free to use these, but should cite that they came from me (unless another source is specified). Take caution as some of these captures may contain live malware." No formal licence — [README](https://raw.githubusercontent.com/chrissanders/packets/master/README.md) [WEB]
- **Chappell University traces**: page states no licence or terms; footer "©2026 Chappell University"; "hundreds of trace files" via a public Google Drive folder and wiresharktraces.com — [Chappell University traces](https://www.chappell-university.com/traces) [WEB]
- **Zeek test traces**: Zeek is BSD-licensed ("Redistribution and use in source and binary forms, with or without modification, are permitted provided that the following conditions are met"). `testing/btest/Traces/README` says "We install these traces with the Zeek distribution" and "Many pcaps in the library are generated by associated Python files using the Scapy library", but also records third-party provenance for individual files (4SICS, Arkime, Wireshark wiki sample captures, CTU-SME-11, GitHub issue reporters) — [Zeek COPYING](https://raw.githubusercontent.com/zeek/zeek/master/COPYING), [Traces README](https://raw.githubusercontent.com/zeek/zeek/master/testing/btest/Traces/README) [WEB]
- **Suricata-verify**: no LICENSE, COPYING or LICENSE.md at the repo root (all 404); README describes one pcap per test directory — [suricata-verify README](https://raw.githubusercontent.com/OISF/suricata-verify/master/README.md) [WEB]
- **Scapy**: "Scapy's code, tests and tools are licensed under GPL v2. The documentation ... is licensed under CC BY-NC-SA 2.5." — [Scapy README](https://raw.githubusercontent.com/secdev/scapy/master/README.md) [WEB]
- **tcpdump tests**: repository licence is "License: BSD" (3-clause text) — [tcpdump LICENSE](https://raw.githubusercontent.com/the-tcpdump-group/tcpdump/master/LICENSE) [WEB]
- **MAWI/WIDE**: guideline says "Traffic data can be used only for research purposes."; "It is prohibited to use traffic data for other than research."; "Care should be taken not to trespass upon users' privacy."; anonymisation: "As a general rule, remove payload of TCP and UDP which contains users' private information." and "Provide anonymity to individuals and organizations by scrambling source and destination addresses in IP headers." — [MAWI guideline](https://mawi.wide.ad.jp/mawi/guideline.txt) [WEB; the main MAWI page returned HTTP 503]
- **CAIDA**: AUA — "You will not distribute, disclose, transfer or otherwise make available the dataset(s)"; collaborators "must request access to the dataset(s) separately and directly from CAIDA."; use "solely for the purpose of non-profit research, non-profit education"; CAIDA "reserves the right, in its sole discretion, to refuse requests for dataset(s)." — [CAIDA AUA](https://www.caida.org/about/legal/aua/) [WEB]
- **CIC-IDS2017**: page names no licence; says data "are publicly available for researchers" and "If you are using our dataset, you should cite our related paper"; download link points to cicresearch.ca — [UNB CIC-IDS2017](https://www.unb.ca/cic/datasets/ids-2017.html) [WEB]
- **Stratosphere IoT-23**: no licence on the page; citation requested (Garcia, Parmisano, Erquiaga, Zenodo 2020, DOI 10.5281/zenodo.4743746); 23 scenarios (20 malicious on a Raspberry Pi, 3 benign from Philips Hue, Amazon Echo, Somfy door lock); full archive ≈20–21 GB — [IoT-23](https://www.stratosphereips.org/datasets-iot23) [WEB]
- **CTU-13**: no licence on the page; "For privacy issues the complete pcap file containing all the background, normal and botnet data is not available."; only botnet-only pcaps are published; citation requested; 1.9 GB — [CTU-13](https://www.stratosphereips.org/datasets-ctu13) [WEB]
- **agentic-pcap (Hugging Face)**: licence field "cc-by-4.0" for data, MIT for software; 44 thirty-minute pcaps, 73.33 GiB, generated in a GNS3 testbed; "no human user traffic was collected" — [HF dataset card](https://huggingface.co/datasets/maureille/agentic-pcap) [WEB]

### Inferences
- "Publicly downloadable" is not a licence. For sources with no stated terms (Wireshark wiki uploads, MTA, IoT-23, CTU-13, CIC, Chappell, automayt, ITI, suricata-verify), redistribution rights rest with the original capturers and are unknown.
- Aggregator repositories (automayt/ICS-pcap, ITI) inherit unknown third-party rights; they cannot grant what they did not receive.
- Captures inside code-licensed repos (Wireshark, Scapy, Zeek, tcpdump) are plausibly covered by the repo licence only for files the project generated itself; Zeek's README shows that third-party-sourced files sit side by side with generated ones.
- Privacy is a second, independent constraint: real captures contain IP/MAC addresses, hostnames and sometimes credentials, regardless of copyright status.

### Gaps
- Not checked at all (no fetch performed): CloudShark public captures, PacketLife terms (site only archived per NETRESEC), Wireshark bug/issue attachments terms, DARPA/MIT-LL terms, UNSW IoT traces, Aposemat pages beyond IoT-23, EmreEkin/ICS-Pcaps (README path 404 on `main`), Bluetooth/USB-specific collections beyond the Wireshark wiki, weberblog "Ultimate PCAP" terms, No Starch PPA zip terms, Zenodo licence field for IoT-23.
- Whether the Wireshark wiki has a site-wide content licence elsewhere (not on the SampleCaptures page) was not determined.
- tcpreplay bigFlows/smallFlows statistics and provenance (previously published on the old wiki page) are no longer on the current page; no licence statement for those files was found.
- suricata-verify's licence may be stated somewhere other than the three root filenames tried.
- GitHub API access was blocked in this environment; repo licence metadata comes from raw file fetches only.

---

## B2. What can be redistributed in an MIT-licensed public repo, what is download-at-test-time only, what to avoid

### Takeaway
On the evidence gathered, nothing third-party is cleanly MIT-compatible for in-repo redistribution except permissively licensed, self-generated material; the safe plan is synthetic captures in-repo plus an optional, pinned download-at-test-time tier, with malware and research-only datasets excluded. This is an engineering reading of the quoted terms, not legal advice.

### Cited Findings
- GPL-covered test corpora: Wireshark "distributed under the GNU GPLv2" — [Wireshark README](https://gitlab.com/wireshark/wireshark/-/raw/master/README.md); Scapy "code, tests and tools are licensed under GPL v2" — [Scapy README](https://raw.githubusercontent.com/secdev/scapy/master/README.md); tcpreplay "licensed under [GPLv3]" — [tcpreplay README](https://raw.githubusercontent.com/appneta/tcpreplay/master/README.md) [WEB]
- Permissive: Zeek BSD — [Zeek COPYING](https://raw.githubusercontent.com/zeek/zeek/master/COPYING); tcpdump BSD — [tcpdump LICENSE](https://raw.githubusercontent.com/the-tcpdump-group/tcpdump/master/LICENSE); tjcruz-dei CC BY 3.0 — [README](https://raw.githubusercontent.com/tjcruz-dei/ICS_PCAPS/master/README.md); agentic-pcap CC BY 4.0 — [HF](https://huggingface.co/datasets/maureille/agentic-pcap) [WEB]
- Attribution-only informal terms: Chris Sanders "free to use these, but should cite" — [README](https://raw.githubusercontent.com/chrissanders/packets/master/README.md); 4SICS credit request on redistribution — [NETRESEC](https://www.netresec.com/?page=PCAP4SICS) [WEB]
- Restricted: MAWI "prohibited to use traffic data for other than research" — [MAWI guideline](https://mawi.wide.ad.jp/mawi/guideline.txt); CAIDA "You will not distribute..." — [CAIDA AUA](https://www.caida.org/about/legal/aua/) [WEB]
- Malware risk: MTA "Many of the zip archives contain malware samples" and pcaps "may be flagged as malicious by anti-virus" — [MTA](https://www.malware-traffic-analysis.net/about.html); Sanders "some of these captures may contain live malware" — [README](https://raw.githubusercontent.com/chrissanders/packets/master/README.md) [WEB]

### Inferences
Proposed three-tier classification:

| Tier | Sources | Basis |
|---|---|---|
| **A. Commit to the MIT repo** | Captures generated by the project's own scripts (scapy/text2pcap) — commit generator + output | Own work; no third-party rights or personal data |
| **A′. Commit possible with separate licence notice (not MIT)** | Individual Zeek/tcpdump test traces that those projects generated themselves (BSD, keep notice); tjcruz-dei Modbus set (CC BY 3.0, attribution; large); 4SICS extracts (credit CS3Sthlm + link; informal permission) | Permissive or attribution terms; keep in a `third_party/` directory with per-file provenance and licence text. Verify per-file origin first (Zeek README shows mixed provenance) |
| **B. Download at test time only (pin URL + SHA-256, never commit)** | Wireshark `test/captures` and Scapy test pcaps (GPLv2 — mere aggregation in an MIT repo is arguable, but keeping them out avoids the question); Wireshark wiki SampleCaptures (no licence); tcpreplay bigFlows/smallFlows (no licence stated); chrissanders/packets non-malware files; automayt/ICS-pcap and ITI pcaps (aggregated, unknown rights); IoT-23 benign scenarios, CIC-IDS2017 (citation, no licence; multi-GB); agentic-pcap (CC BY 4.0 but 73 GiB); SharkFest challenge traces | Publicly downloadable; redistribution rights unstated or copyleft; size |
| **C. Avoid** | Malware-Traffic-Analysis.net and Contagio (live malware, AV triggers, no licence); MAWI and CAIDA (research-only / no redistribution / access request); Chappell University traces and book traces (copyright notice, no licence — commercial training material); CTU-13 and other botnet captures; any capture with real user payload | Legal restriction, malware handling risk for end users' machines and CI, or privacy |

- For tier B, the evaluation harness should skip gracefully when offline, and expected answers (which are the project's own text) can live in the MIT repo even though the pcaps do not.
- Whether GPLv2 data files placed in an MIT repo constitute "mere aggregation" is a legal judgement not resolved here.

### Gaps
- No lawyer-grade analysis; no upstream was contacted for clarification.
- CC BY 3.0 sentence for tjcruz-dei was truncated in the fetch — read the full LICENSE section before relying on it.
- Per-file provenance inside Zeek/tcpdump test directories was not audited.

---

## B3. Generating fully synthetic, licence-free captures with known ground truth

### Takeaway
Scapy `wrpcap` with explicit timestamps, sequence numbers and MAC/IP constants produces byte-deterministic captures on which tshark's analysis flags fire exactly as designed; seven fault classes were generated and verified here. Both Zeek and Wireshark already use generator scripts next to their test pcaps, so this is established practice.

### Cited Findings
- Zeek: "Many pcaps in the library are generated by associated Python files using the Scapy library. Look for Python files with the same name as the pcap file with a .py extension."; derived traces are documented with the exact command, e.g. "`tcprewrite -r 3268:32681 -i simpleauth.pcap -o simpleauth-diff-port.pcap`" — [Zeek Traces README](https://raw.githubusercontent.com/zeek/zeek/master/testing/btest/Traces/README) [WEB]
- Wireshark's `test/captures` contains generator scripts (`_gen_epb_processid_threadid.py`, `_gen_gtpv2_session.py`, `_gen_pfcp_session.py`, `_gen_rtpproxy_tcp.py`, ...) and a `generators` subdirectory; baselines are regenerated with `TZ=UTC ... tshark --global-profile -T ek -r test/captures/dhcp.pcap > test/baseline/dhcp.ek` — [test/captures tree](https://gitlab.com/wireshark/wireshark/-/tree/master/test/captures), [test README](https://gitlab.com/wireshark/wireshark/-/raw/master/test/README.test) [WEB]
- text2pcap: "each line must begin with an offset describing the position in the packet."; `-e` "Include a dummy Ethernet header before each packet."; `-i` "Include dummy IP headers"; `-u`/`-T` dummy UDP/TCP headers with ports; `-4`/`-6` custom addresses; `-l` "Sets the packet encapsulation type of the output capture file, using pcap link-layer header type numbers."; `-t` "Treats the text before the packet as a date/time code"; `-D` direction markers; `-F` output format (default pcapng); `-r` regex mode — [text2pcap man page](https://www.wireshark.org/docs/man-pages/text2pcap.html) [WEB]
- Embedding TLS secrets for decryptable fixtures: `editcap --inject-secrets tls,keys.txt in.pcap out-dsb.pcapng` — [Wireshark wiki TLS](https://wiki.wireshark.org/TLS) [WEB]
- Scapy itself is GPLv2 — [Scapy README](https://raw.githubusercontent.com/secdev/scapy/master/README.md) [WEB]
- Verified recipes (scapy + tshark 4.2.2, this research) [LOCAL]:
  - **RTO retransmission + RST**: handshake; client `PA` seq=1001 len=100 at t+0.02; identical segment at t+0.32; server ACK; client RST. Result: frame 5 "This frame is a (suspected) retransmission", frame 7 "Connection reset (RST)", `tcp.completeness` (two-pass) = 47, iRTT 0.0101.
  - **SYN no response**: four identical SYNs at t+0,1,3,7 → frames 2–4 flagged retransmission; completeness 1.
  - **Refused**: SYN then `RA` from server → completeness 33 (two-pass value inferred from bits; one-pass printed 0/1).
  - **Zero window**: server SYN/ACK window 1000 (no scaling); client sends 1000 bytes → Window Full; server ACK window 0 → ZeroWindow; client 1-byte segment → ZeroWindowProbe; server ACK window 0 → ZeroWindowProbeAck; server ACK window 1000 → Window Update.
  - **Loss with dup ACKs**: omit one server segment from the file, emit three identical client ACKs, then the missing segment → "Previous segment not captured", "Dup ACK #1–#3", "Retransmission" (or "Fast Retransmission" if placed <20 ms after the last dup ACK — the <20 ms variant was not run).
  - **DNS**: `DNS(id=1, qr=1, rcode=3)` reply 0.25 s after the query → rcode 3, `dns.time` 0.25; a query repeated with the same ID and no reply → `dns.retransmission`, and unanswered under `-2`.
  - **TLS alert**: scapy `TLSClientHello` with `TLS_Ext_ServerName` followed by raw record bytes `15 03 03 00 02 02 28` → fatal handshake_failure (40).
  - **HTTP 500 with latency**: plain-text request/response bytes in TCP segments → `http.response.code` 500, `http.time`.
  - **MQTT refused**: `MQTT()/MQTTConnect(...)`, `MQTT()/MQTTConnack(retcode=5)` from `scapy.contrib.mqtt` → `mqtt.conack.val` 5; SYN with `options=[("MSS",536)]`, window 2144 imitates lwIP.
  - **CAN**: `CAN(identifier=0x123, length=2, data=...)` with `wrpcap(..., linktype=227)` → SocketCAN encapsulation.
  - **Periodic UDP with a missed cycle**: 100 ms period, skip one index → one delta of 0.2 s.
  - **Duplicate-capture artefact**: write the packet list twice (`pk+pk`) → phantom retransmissions.
  - Determinism levers used: fixed `p.time`, fixed MACs/IPs/ports/ISNs/`id`, no reliance on wall clock; capinfos showed the expected fixed first-packet time.

### Inferences
- Recommended fixture design: one small pcap per fault (5–30 packets) + a JSON ground-truth file (expected frame numbers, stream index, flag, numeric values with tolerance) produced by the same generator; regenerate in CI and compare hashes.
- Add "trap" fixtures alongside fault fixtures: duplicated frames, TSO-sized segments (`frame.len` > 1514), bad checksums only from one host, mid-stream start (no SYN), snaplen-truncated file (`editcap -s`), asymmetric (one direction only), handshake-less stream — each with the expected *caveat* the agent must state rather than a fault to diagnose.
- For scale tests (staged reading of large files), loop a generator to millions of packets or `mergecap` many fixtures rather than downloading bigFlows.
- For non-Ethernet link types, set `linktype` in `wrpcap` or `-l` in text2pcap (USB, Bluetooth HCI H4, 802.15.4 not exercised here).
- Expected values should be asserted against the tshark version in CI, since analysis heuristics (e.g. Fast Retransmission vs Out-of-Order precedence) are version- and preference-dependent.
- Committing scapy-*generated* pcaps to an MIT repo does not make them GPL (output of a GPL tool); the generator script importing scapy is also the project's own code. This is the common reading, not a sourced legal opinion.

### Gaps
- `trafgen` (netsniff-ng), `tcprewrite` fault editing, and hand-written-hex full pcaps were not tested; only text2pcap with `-u` was run.
- Not generated/verified here: Fast Retransmission (<20 ms), Out-of-Order, Spurious Retransmission, keep-alive, window-scaling cases, PMTUD/ICMP type 3 code 4, DHCP NAK, ARP duplicate address, HTTP/2, QUIC, USB, BLE, 802.15.4, Modbus exception, CoAP retransmission.
- Scapy's own documentation for `wrpcap`/PcapWriter options (nanosecond precision, pcapng writer) was not fetched.

---

## B4. Existing benchmarks / eval sets for packet-analysis question answering

### Takeaway
Public LLM-on-pcap benchmarks exist but are security/attack-detection oriented; none targets network *troubleshooting* (slow/reset/loss) or embedded protocols. SharkFest packet challenges are the closest human-oriented troubleshooting Q&A sets, with unclear reuse terms.

### Cited Findings
- **agentic-pcap** (2026, v1.0.0): 44 thirty-minute pcaps (22 low-background, 22 high-background; 11 attack + 11 benign each), 73.33 GiB; the agent receives only a pcap path and descriptions of 11 attack classes, writes its own queries and returns one verdict; release includes 4,752 recorded investigation sessions across 18 model/reasoning configurations and six prompt variants; data CC BY 4.0, software MIT; manuscript under review — [Hugging Face](https://huggingface.co/datasets/maureille/agentic-pcap) [WEB]
- **"Do LLMs Understand Network Traces? A Comparative Study of Reasoning over Raw and Filtered Traffic Data"** (arXiv 2611.22575): CICIDS2017 benign traffic; questions on packet-level field extraction and flow-level sequence reconstruction; LLM-as-judge validated against human evaluation; "protocol filtering significantly reduces prompt overhead" "while improving answer accuracy by reducing incorrect responses." QA pairs reportedly generated from PCAPNG with PyShark and published as JSON in a project repository — [arXiv abstract](https://arxiv.org/abs/2611.22575) [WEB]; repository detail from [search summary of the PDF](https://arxiv.org/pdf/2611.22575) [SNIPPET]
- **IoT traffic interpretation agent framework** (arXiv 2510.13925): 40 ground-truth QA pairs per capture, 160 in total, six open-source models — [arXiv 2510.13925](https://arxiv.org/pdf/2510.13925) [SNIPPET]
- **CFA-Bench** (IEEE EuroS&PW 2025): agents analyse pcaps and logs from a testbed with attacked vulnerable services; identify service, CVE and attack success — [PoliTO IRIS](https://iris.polito.it/retrieve/handle/11583/3002951/932028) [SNIPPET]
- **CyberSleuth** (arXiv 2508.20643): 20 incident scenarios; reconstruct attacks from packet traces and application logs — [arXiv 2508.20643](https://web3.arxiv.org/pdf/2508.20643) [SNIPPET]
- **LLMcap** (arXiv 2407.06085): telecom PCAP failure detection model, not a QA benchmark — [arXiv 2407.06085](https://arxiv.org/pdf/2407.06085) [SNIPPET]
- **SharkFest packet challenges**: the SharkFest'15 retrospective links questions, answers and pcaps; the answer PDF covers traces such as "Pay Me Now" (`dnsing.pcapng`) and "Go Go Speed Racer" (`http-gogo.pcapng`). Infosec Institute published walkthroughs for 2013 and 2014 — [SharkFest'15 answers PDF](https://sharkfest.wireshark.org/retrospective/sfus/presentations15/packetchallenge.pdf), [SharkFest'15 retrospective](http://sharkfest.wireshark.org/retrospective/sfus/sf15us/), [Infosec 2014 part I](https://infosecinstitute.com/resources/digital-forensics/sharkfest-2014-part-i/) [SNIPPET]
- **CTF / forensics sets** listed by NETRESEC: DEF CON CTF pcaps, CSAW 2011, HackEire, FIRST 2015 network-forensics training, DFIR Madness Case 001, Megalodon Challenge (sanitised pcapng), Ming Chow "Packet Sleuth" labs — [NETRESEC](https://www.netresec.com/?page=PcapFiles) [WEB]

### Inferences
- A troubleshooting-oriented eval must be built in-house: synthetic fixtures (B3) for exact-answer assertions, plus a small download-at-test-time tier of realistic captures for qualitative checks.
- Design lessons transferable from the cited work: give the agent only a file path and let it issue its own queries (agentic-pcap); score with exact-match on frame numbers/values where possible and LLM-as-judge only for narrative; expect filtered/statistical views to beat raw dumps (2611.22575), which supports the staged statistics → filter → detail design.
- Suggested question types: fact extraction (count, who, when), diagnosis (cause class + evidence frames), caveat recognition (must flag capture artefact), and negative cases ("nothing wrong in this capture" / "cannot be determined").

### Gaps
- Terms of use for SharkFest challenge files, DEF CON/CSAW CTF pcaps and the Megalodon Challenge were not verified.
- Only abstracts/snippets were read for the arXiv papers; QA-pair counts, model lists and repository licences for 2611.22575, 2510.13925, CFA-Bench and CyberSleuth are unconfirmed.
- No benchmark covering embedded/fieldbus protocol debugging or TCP performance troubleshooting by LLM agents was found; absence is based on two searches, not an exhaustive review.
- SharkFest challenge availability for 2016–2026 was not confirmed.
