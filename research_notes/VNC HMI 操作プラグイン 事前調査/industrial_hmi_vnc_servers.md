# How VNC servers built into industrial HMI touch panels behave (as of 2026-12-11)

Scope: what a stdlib-only Python RFB client (connect → operate → screenshot → disconnect) must cope with when it talks to the VNC servers in HMI panels, and what a realistic emulator should mimic. Vendor coverage is uneven. Primary manuals were readable for Siemens (Unified Comfort, Comfort via the Sm@rtServer documents), Omron (NA/NB), Fuji/Hakko (MONITOUCH V9), Weintek (EBPro manual and release notes, plus Maple Systems, which rebrands Weintek), Mitsubishi (product page, tech bulletins, PSIRT advisory, manual excerpt) and Unitronics, and I also read the source code of Qt's VNC QPA plugin and of LibVNCServer. Rockwell, Pro-face/Schneider and Rockwell PDF sites returned HTTP 403, so for those vendors I had only search-result snippets. Treat those items as lower confidence; they are marked "(snippet)".

Legend: **[doc]** = vendor manual/help/official PDF; **[src]** = source code; **[forum]** = forum/community anecdote; **[blog]** = third-party blog (often low quality); **(snippet)** = seen only in a search-result summary, page not opened.

---

## 1. Per-vendor fact sheet: which panels have a VNC server and how is it configured?

### Takeaway
Siemens (Comfort/Unified "Sm@rtServer"), Mitsubishi GOT2000 (licensed option), Weintek (cMT/MT/cMT X), Omron NA/NB, Fuji/Hakko MONITOUCH V9, Rockwell PanelView (Plus 7 / 5000), Unitronics UniStream and B&R (VC4 / mapp View) all ship a **built-in, standard-VNC-client-compatible server**. In the material I could read, Pro-face/Schneider, Keyence VT5, IDEC, Beckhoff and Phoenix Contact rely on proprietary remote viewers, web servers or Windows tooling rather than an embedded VNC server. On every vendor that has one, the server is **off by default**, takes a **password of 8 characters or fewer**, and nearly always offers a **monitor-only (view-only) mode**.

### Cited Findings

#### Summary matrix (details and sources in the vendor subsections below)
| Vendor / line | Built-in VNC server | Auth | Password rules | View-only | Max clients | Port |
|---|---|---|---|---|---|---|
| Siemens Comfort Panels (WinCC Comfort/Advanced, Win CE) | Yes, Sm@rtServer (license; runs unlicensed with nag dialog) | TightVNC-based, Tight security type; 3rd-party clients use std VNC auth | 2 passwords; >8 chars only works with Sm@rtClient | Yes, per password ("View only") | Device-dependent; up to 4 on RT Advanced PC | 5900 |
| Siemens Unified Comfort (MTP) | Yes, "SmartServer" | 2 users; SSL via self-signed cert **on by default** | **Exactly 8 chars**, upper+lower+digit+special | Yes, per user ("allowed to remote control" unchecked) | "Several users"; not numerically documented | 5900 |
| Siemens Unified Basic | No Smart Server (forum) | – | – | – | – | – |
| Mitsubishi GOT2000 (GT27/GT25/GT21 wide/SoftGOT) | Yes, licensed (GT25-VNCSKEY) | password | not found | Yes, decided by the password used | 1 (product page) | not found |
| Weintek cMT / cMT X / MT | Yes | VNC password (can be disabled) | default "111111"; stored in LW-9530 | "Monitor mode" (LB-12088) | single, or multi (up to 3 per Maple) | 5900 (5800/80 Java/web) |
| Omron NA5 | Yes | password, must be set | 5–8 alphanumeric | Mode = View Only / View and Operate (global, not per password) | single or "multiple login"; IP/MAC whitelist | 5900 default, configurable |
| Omron NB | Yes (NB-Designer ≥1.46) | numeric passwords | 0–4294967295, leading zeros dropped | separate monitor / operation passwords | unlimited with "Multi Access" | – |
| Fuji/Hakko MONITOUCH V9 | Yes, all models | **user name + password** | up to 16 alnum (8 if shared with security fn); 32 users | per user "Allow remote operation" | **1; a new client kicks the current one** | 5900 fixed |
| Rockwell PanelView 5000 / Plus 7 | Yes | password | 6–8 chars (View Designer help) | separate View-Only and Full-Control passwords | not found in official docs | 5900 (blog) |
| Unitronics UniStream | Yes | password, required | 6–8, letters+digits only, ≥1 digit/lower/upper | View Only / Full Control levels | 16 (8 via UniCloud) | not stated |
| B&R X20/C30/C50 + VC4 | Yes (VC4 VNC server; mapp View VNC licensed) | password configurable; one observed instance needed none | – | not found | – | configurable (e.g. 5904) |
| Pro-face GP4000/SP5000 | No native VNC server found (proprietary Remote HMI / GP-Viewer EX; GP can be a VNC *client*) | – | – | – | Remote HMI: 5 (IPC/SP5000), 3 (GP4000) | – |
| Keyence VT5, IDEC HG, Phoenix Contact | No embedded VNC server found | – | – | IDEC web server has "monitor only" | – | – |

#### Siemens SIMATIC (Comfort Panels, Unified Comfort Panels, Basic)
- **Unified Comfort Panels** (Operating Instructions, TIA V18, 11/2022) [doc]: the Control Panel has a "Remote connection" page where "you can define two passwords for remote access, for example, a password for the 'Operate' right and a password for the 'Monitor' right"; "Enable Smart Server" is off by default "and can only be activated if two different passwords have been set"; clients can be "the SmartClient application or a VNC client, such as Tigervnc"; "Several users can access the SmartServer simultaneously via one password"; each user has a checkbox "UserX is allowed to remote control the panel" (default deactivated) — [Siemens Unified Comfort Panels Operating Instructions](https://cache.industry.siemens.com/dl/files/754/109810754/att_1121834/v1/HWUnifiedComfortPanelsenUS_en-US.pdf)
- Unified password policy [doc]: "The passwords under 'Users' must have a length of **exactly 8 characters**" and include at least one upper-case letter, one lower-case letter, one digit and one special character from `! $ % & ( ) * + , - . / : ; < = > ? @ [ \ ] _ { | } ~ ^` — [same manual](https://cache.industry.siemens.com/dl/files/754/109810754/att_1121834/v1/HWUnifiedComfortPanelsenUS_en-US.pdf)
- Unified transport security [doc]: "Secure communication via self-signed certificate: Option to enable secure communications via SSL encryption. Default setting: 'activated'. Client access is only possible if the client application supports SSL encryption. For access via the SmartClient application, this option must be cleared." Port: automatic, default 5900. "Changing the settings disconnects all client connections." — [same manual](https://cache.industry.siemens.com/dl/files/754/109810754/att_1121834/v1/HWUnifiedComfortPanelsenUS_en-US.pdf)
- A Siemens Sweden support how-to (2021-02-22, MTP1500 Unified, V16 Upd3) says "Secure communication via self-signed certificate" should be deactivated, and that at that time you could connect only with Sm@rtClient.exe [doc, older] — [Siemens Industrisupport UCP Sm@rtServer tip](https://assets.new.siemens.com/siemens/assets/api/uuid:ebf03269-e4c8-493b-929d-2397bccdcd54/ucp-smartserver.pdf)
- Siemens' own EDGE VNC client sample for Unified panels: the default port is 5900, changeable in the Sm@rtServer settings [doc/sample] — [SiemensIndustryPL EDGE VNC Client](https://github.com/SiemensIndustryPL/-EDGE-VNC-Client-for-Unified-Panels) (snippet)
- **Unified Basic** panels do not support Smart Server, per a Siemens forum reply [forum] — [Siemens SiOS forum 1242445](https://support.industry.siemens.com/forum/cn/en/post/1242445) (snippet)
- **Comfort Panels / WinCC RT Advanced** (Siemens application example 109476153 V2.0, 04/2020) [doc]: set "Password 1" and "Password 2" and "check the 'View only' check box if you want a Sm@rtClient to only monitor the operator panel with this password"; "If you are using an operator panel with a version lower than V13, always change the default passwords"; "Up to four Sm@rtClients per WinCC Runtime Advanced station are possible simultaneously (number depends on the device)"; "Operator actions are displayed on the device on site; i.e., an employee on site can follow your operator steps" — [Remote Access to Runtime Advanced – Sm@rtServer](https://cache.industry.siemens.com/dl/files/153/109476153/att_1016762/v3/109476153_Remote_Panels_RTAdv_V16_DOC_en.pdf)
- On Comfort Panels the passwords are set on the panel itself: Control Panel → "WinCC Internet Settings" → "Remote" tab → "Change settings"; Password 1 has View only unchecked, Password 2 has View only checked [integrator guide, author unknown] — [Sm@rtServer setup guide PDF](https://future4200.com/uploads/short-url/h7jRzBxrSwrlNCc6YXNzpBChfLm.pdf). Enabling also requires "Start Sm@rtServer" under Runtime Settings → Services in TIA Portal and a download of the project — [same](https://future4200.com/uploads/short-url/h7jRzBxrSwrlNCc6YXNzpBChfLm.pdf)
- University of Bristol technical report (arXiv 2009.03961, 2020; tested KTP700 Basic fw 15.01, TP1500 Comfort V2 fw 15.01, Mobile Panel 277 IWLAN V2 fw 12.0) [academic]:
  - "TightVNC is used as the underlying VNC protocol, utilising the 'Tight' security type. For third party VNC clients, standard VNC authentication is used, limiting password lengths to 8 character." Sm@rtClient uses Siemens-specific Tight auth capabilities "SICRSCHANNEL" and "SICRSCHANLPW", "both of which are rejected by other VNC clients".
  - The panel shows a warning when a password longer than 8 characters is set, because legacy and third-party clients will not work with it.
  - Two passwords can be set on both the Basic and the advanced server, and "By default, the second is set to allow read-only access".
  - "Connections from third party VNC clients are always unencrypted (except for password transmission)."
  - The server "requires a licence to operate fully" but runs unlicensed "with full functionality, but a dialog appears frequently on the screen advising that the running server is unlicensed".
  - The Basic (KTP) server has "fewer options"; the Windows CE Comfort/Mobile server is "more advanced".
  - Source: [Gardiner & Rashid, "Gone in 20 Seconds"](https://www.arxiv.org/pdf/2009.03961)
- Conflicting or low-quality claims (do not rely on them): a 2007 Siemens forum post says Sm@rtServer allows a maximum of 5 viewing clients [forum, old] — [Siemens forum 28299](https://support.industry.siemens.com/forum/cn/el/post/28299) (snippet). A blog claims a TP1900 allows 2 clients, KTP700/900 allow 1, and the port is 5847 [blog; port contradicts Siemens docs] — [industrialmonitordirect](https://industrialmonitordirect.com/blogs/knowledgebase/tp1900-comfort-panel-smrtserver-connection-limit-configuration)

#### Mitsubishi Electric GOT2000 / GOT1000
- The VNC server function is supported on GT27, GT25, GT21 (GT21 wide models only) and SoftGOT. It needs a separate license, "別途ライセンス(GT25-VNCSKEY-□)が必要です", and is limited to one client: "1台のGOTに対して、同時に接続できるクライアント数は1つです" [doc] — [三菱電機 GOT2000 ソリューション事例 case_02](https://www.mitsubishielectric.co.jp/fa/products/hmi/got/pmerit/got2000/got_solutions/case_02.html)
- The connection password decides whether the client can only monitor or can also operate, and operation rights are controlled exclusively ("操作権の排他制御") to prevent simultaneous operation from several devices [doc] — [case_02](https://www.mitsubishielectric.co.jp/fa/products/hmi/got/pmerit/got2000/got_solutions/case_02.html)
- GT2107-W "VNC server function setting": the "authorization guarantee time" is 0–3600 s (factory default 0). "Authorized equipment keeps its authorization for the set time after it is operated. Unauthorized equipment cannot obtain authorization until that time elapses." Signal GS1792.b8 cancels it. The setting is reached from Main menu → GOT Setup → VNC server [doc] — [GOT2000 manual §12.5 via Manualslib](https://Manualslib.com/manual/1264698/Mitsubishi-Electric-Got2000-Series.html?page=458)
- Trial use without the license: up to 30 times in total (up to 15 hours), where "one continuous use within 30 minutes" counts as one time [doc/FAQ] — [Mitsubishi FA FAQ 23427](https://fa-faq.mitsubishielectric.com/faq/show/23427)
- Technical News GOT-D-0234-A lists the VNC client software verified with the GOT VNC server: UltraVNC (Windows); RealVNC "VNC Viewer" (iOS, Android); Mocha VNC Lite (iOS/iPadOS); "bVNC Free Secure VNC Viewer" (Android, Iordan Iordanov/Undatech) on several iPad and Android tablets [doc; text decoded from a font-shifted PDF, version numbers not recoverable] — [GOT-D-0234-A](https://www.mitsubishielectric.co.jp/fa/document/technews/got/got-d-0234/gotd0234a.pdf)
- Technical Bulletin GOT-A-0110-E (Ver. E, Feb 2024) treats GOT2000 (GT27/GT25) and GOT1000 (GT16) units running the "VNC server function" as servers validated for another GOT's "remote personal computer operation" (VNC client) function. It also lists validated UltraVNC 1.0.5–1.4.3.1, Keyence XG-X/CV-X vision controllers and Sharp IV-S300 as VNC servers [doc] — [GOT-A-0110-E](https://www.mitsubishielectric.com/fa/document/technews/got/got-a-0110/gota0110e.pdf)
- "GOT Mobile" (browser-based) was not researched in depth; see Gaps.

#### Weintek (EasyBuilder Pro; cMT, cMT X, MT8000/MT6000/iE/XE) and rebrands (Maple Systems)
- EasyBuilder Pro V6.10.01 manual, Chapter 4 [doc]:
  - cMT X system settings have VNC [Enable], [Multiple Connection] ("the more VNC client devices connected simultaneously, the more it may impact the communication speed of the HMI") and [Require Password].
  - They also have "VNC Interlock: [Enable] … [Timeout] Set the timeout period for VNC interlock. If there is no operation within the set time, the session will be automatically disconnected. [Status Bar Style]".
  - Older MT/iE/XE settings offer "[Start VNC single-connection]" or "[Start VNC multi-connection]". Setup steps: "Enable HMI VNC server, set password … in VNC Viewer enter remote HMI IP and password".
  - Source: [EBPro Ch.4 Hardware Settings](https://www.rusavtomatika.com/upload_files/documents/weintek/EBPro/UserManual/eng/UserManual_separate_chapter/Chapter_04_Hardware_Settings.pdf)
- EBPro V6.09.02 release notes [doc]: new system registers "LB-12824: Enable/disable VNC/WebView interlock; LW-12831: VNC/WebView interlock timeout (1 to 86400 seconds); LW-12833: VNC/WebView interlock status bar (0: regular, 1: minimal)". A bug-fix entry reads "The keyboard input may not function properly in VNC Viewer under certain circumstances." — [EBPro V6.09.02 Release Notes](https://www.rusavtomatika.com/upload_files/soft/EBPro/release_notes/EBProV60902_ReleaseNotes_en.pdf)
- Maple Systems page for the cMT Web HMI / interlock [doc of a Weintek rebrander]: "Multi connection: When enabled, up to 3 VNC clients can connect simultaneously." The VNC/WebView interlock keeps cMT Web HMI, VNC and WebView users from interfering with one another. "Timeout (seconds): … After this period, control will be released, allowing the next client in line to gain control." Status bar style is Regular or Minimal — [Maple Systems p=119243](https://maplesystems.com/?p=119243)
- Maple Systems Technical Note 5050 rev 05 (posted 2024-06-11, updated 2026-04-30; HMI5000 and cMT series) [doc]:
  - On cMT, VNC is enabled with system bit LB-12092. Other system bits: "LB-12088: enable VNC monitor mode (ON enables monitor mode only)", "LB-12089: VNC password free", "LB-12090: indicates when a VNC client has connected", "LB-12091: disables auto-logout while a VNC client is connected", "LB-12093: single connection (OFF) / multi-connection (ON)". The password is in "LW-9530 (8 words)".
  - The **default password is 111111**.
  - Ports: 5900 for a stand-alone viewer; 80 and 5800 for a web browser or Java viewer.
  - Warning: VNC gives "full-access control" of the HMI, so anything possible on the touchscreen is possible remotely, including activating machinery.
  - Source: [Maple TN5050 Enabling VNC](https://maplesystems.com/?p=46666)
- Maple FAQ: "To allow multiple users to connect to the HMI VNC server, select [Start VNC multi-connection]"; "Connecting more VNC clients may slow down the communication speed." — [Maple FAQ multi-user VNC](https://maplesystems.com/faq/how-to-allow-multiple-users-to-connect-to-one-hmi-via-vnc)
- EasyBuilder X (new in 2026) supports cMT X models running OS 20260715 or later and cannot open EBPro projects (snippet) — [PLCtalk news](https://www.plctalk.net/news/weintek-introduces-easybuilder-x-hmi-programming-software/)

#### Omron NA5 / NB
- NA-series Software User's Manual (Cat. V118) [doc]:
  - VNC settings are VNC Server (use), Port No., **Mode** ("Sets the operations to enable from the VNC client"), Password, "Enable VNC multiple login", "Enable registered client login" plus IP address / MAC address whitelist entries.
  - "Only password security is provided for using VNC and FTP."
  - "Use the same keyboard layout settings for the VNC client computer and the HMI. If the settings are not the same, different characters may results from the characters input from the VNC client."
  - A revision entry reads "Enhanced VNC functionality: Support for accesses control of VNC clients for various conditions".
  - Source: [Omron NA Software User's Manual](https://assets.omron.com/m/4aa8519062e731f9/original/NA-Series-Software-Users-Manual.pdf)
- HMI Remote Viewer Practices Guide V430-E1-02 (04/2018) [doc]: NA setting "Port No.: 5900 (default)"; "Mode: Choose from 'View Only' or 'View and Operate'"; "Password: must be set (5 to 8 alphanumeric characters long)". The same settings can be changed at runtime from the NA Device System Menu → Interface Settings → VNC — [Omron V430](https://files.omron.eu/downloads/latest/manual/en/v430_hmi_remote_viewer_practice_guide_en.pdf)
- NB series (NB-Designer ≥ V1.46) [doc]: "Set numeric passwords in range from 0 to 4294967295 … A password must be set for monitor mode and operation mode, respectively. When the same password is set for both modes, the password is set for operation mode." Multi-client login needs "Enable Multi Access", which has "no restriction on the number of devices to be connected simultaneously" (response slows as clients are added). A leading-zero password such as "001234" is stored as "1234", and entering "001234" at login fails — [Omron V430](https://files.omron.eu/downloads/latest/manual/en/v430_hmi_remote_viewer_practice_guide_en.pdf)
- An Omron tech guide says VNC is disabled by default, and connecting shows a warning that the VNC server is not encrypted (snippet) — [Omron TG NA5 VNC](https://omronelectronicsllc.freshdesk.com/en/support/solutions/articles/150000198060-tg-how-to-configure-the-vnc-property-of-the-na5)

#### Fuji Electric / Hakko Electronics MONITOUCH V9
- V9 Series Reference Manual 2, §6.10 [doc]:
  - "Simultaneous access from multiple clients is prohibited. All connections are 1:1."
  - Port 5900 "Fixed". "Number of client connections: 1 — If the server receives connection requests from multiple clients, the currently connected client is disconnected and the client that made a subsequent request is connected."
  - "Authentication method: Password authentication"; up to 32 registered users. "When a client accesses a V9 series unit, a user name and password must be entered." User name and password are each up to 16 one-byte alphanumeric characters, or at most 8 when shared with the security function.
  - Per user: "VNC Server — Allow" and "Allow remote operation (When remote operations are not allowed, only monitoring can be performed)."
  - Remote operation works on RUN, Local and error screens.
  - Source: [Fuji V9 Reference Manual 2](https://americas.fujielectric.com/files/V9_Reference2_Ea.pdf)
- All V9 models include the VNC server [doc] — [Fuji Electric India V9 page](https://www.india.fujielectric.com/automation/motion-control/v9-series)
- Verified V9 clients: UltraVNC (Windows 2000–8), TightVNC (XP 32-bit), VNC Viewer Lite, RemoteToGo (Android), VNC Viewer, VNC Lite, abtoVNC Viewer, Jump Desktop (iOS). "Communication may be unstable depending on the OS version of the client, VNC Viewer version, and operating environment." [doc] — [V9 Reference Manual 2](https://americas.fujielectric.com/files/V9_Reference2_Ea.pdf). Hakko also publishes a free "Simple Remote" VNC client app for MONITOUCH — [App Store: Simple Remote](https://apps.apple.com/np/app/simple-remote-monitouch/id1586469818)
- Older V8 series (2009) acted only as a VNC *client* ("Remote Desktop", license V-RemoteDT) to UltraVNC on a PC [doc, 2009] — [V-SFT Update Information No.7](https://monitouch.fujielectric.com/uploaded/attachment/132.pdf)

#### Rockwell Automation (PanelView 5000 / PanelView Plus 7)
- Studio 5000 View Designer help, for PanelView 5000 [doc] (snippet; the page returned 403 to the fetcher):
  - "Do not use the same password for View-Only and Full-Control access. If the same password is set for View-Only and Full-Control, View-Only access is assigned to all users."
  - "A blank password disables access."
  - "Passwords must be between 6 and 8 characters in length." One snippet adds that the runtime ignores any characters beyond 8.
  - Source: [Enable VNC access rights to an HMI device](https://www.rockwellautomation.com/en-us/docs/studio-5000-view-designer/10-00/studio-5000-view-designer-help-ditamap/-st5k--view-designer-help/set-security/enable-vnc-access-rights-to-an-hmi-device.html)
- On PanelView Plus 7 Performance the newer OS shows separate "View Only" and "Full Control" password fields in a drop-down. On older models a blank password was enough for View Only [forum] (snippet) — [PLCtalk "PanelView Performance no VNC?"](https://www.plctalk.net/forums/threads/panelview-performance-no-vnc.139368/)
- Unverified blog claims: VNC menu path Terminal Settings → Network/Communication → VNC Server; Series B has no VNC menu; at most 2 remote sessions on CE (1 ViewPoint + 1 VNC) [blog, conflicting] — [industrialmonitordirect PVP7 Series A vs B](https://industrialmonitordirect.com/blogs/knowledgebase/configuring-vnc-on-panelview-plus-7-performance-series-a-vs-b); [PVP multi-user](https://industrialmonitordirect.com/blogs/knowledgebase/panelview-plus-multi-user-remote-access-viewpoint-vs-vnc-solutions)

#### Pro-face / Schneider Electric (GP-Pro EX, GP4000, SP5000, Harmony ST6/GTU) and Digital Electronics
- GP-Pro EX "Remote PC Access (RPA)" makes the GP display a VNC **client** of a PC running UltraVNC. It requires key code EX-RPA, and "You must enter the same password in [Remote PC Access Window Display] as the [VNC Password]" of UltraVNC [doc] (snippet; proface.com returned 403) — [GP-Pro EX RPA](https://www.proface.com/data/manual/gpproex/v4_0/refer/mergedProjects/rpa/rpa_pr_display_and_operate_pc_screen_on_display_unit.htm)
- "Pro-face Remote HMI" is Pro-face's own screen-sharing application, not VNC. Client limits: IPC Series and SP5000 = 5 clients; GP4000 (except GP-4201TM, GP-4301TM, GP-Rear Module) and LT4000 = 3 clients. A connection password is configured [doc] (snippet) — [GP-Pro EX Remote HMI](https://www.proface.com/data/manual/gpproex/new/refer/mergedProjects/remote/remote_sg_remotehmi.htm)
- GP-Viewer EX (remote monitoring) needs an EX-VIEWER-LICENSE per display unit [doc] (snippet) — [GP-Viewer EX overview](https://www.proface.com/data/manual/gpproex/new/refer/mergedProjects/remote/remote_ov_aboutgp-viewer_ex.htm)
- Harmony ST6: remote maintenance is via pre-installed EcoStruxure Secure Connect Advisor and Web Viewer; ST6 also offers an OPC UA server (snippet) — [Harmony ST6 range](https://www.se.com/sg/en/product-range/65770). A Schneider community thread "HMIST6500 remote via VNC" exists but I could not read the answer — [community.se.com](https://community.se.com/t5/Remote-Operations-Forum/HMIST6500-remote-via-VNC/td-p/517293)
- Digital Electronics Corporation is Pro-face's Japanese corporate name, so it is covered by the Pro-face items above (general knowledge).

#### Keyence VT5, IDEC MICRO/I, Beckhoff, Phoenix Contact, B&R, Unitronics
- **Keyence VT5**: searches of Keyence product and support pages in English and Japanese found no VNC server function. The VT5 markets tablet/PC "visualisation". VT5-WX12 runs Windows 10 IoT Enterprise 2019 LTSC, so a third-party VNC server could in principle be installed — [Keyence VT5-WX12](https://www.keyence.com/products/controls/hmi/vt5/models/vt5-wx12/) (snippet). Keyence *vision* controllers (XG-X, CV-X) do act as VNC servers that Mitsubishi GOT validated — [GOT-A-0110-E](https://www.mitsubishielectric.com/fa/document/technews/got/got-a-0110/gota0110e.pdf)
- **IDEC MICRO/I (WindO/I-NV4)**: the user's manual (HG2G-5T edition) has no "VNC" text. Remote access is a Web Server function with "Enable Remote Control and Monitor" and "Enable Remote Monitor only", a 0–5000 ms response interval and a configurable port [doc] — [IDEC WindO/I-NV4 User's Manual](https://wolfautomation.com/content/idec-wind-io-nvfour-usersmanual.pdf). WindO/I-NV4 ≤3.0.1 stored sensitive information in cleartext (JVN) — [JVN08342147](https://jvn.jp/en/jp/JVN08342147/)
- **Beckhoff**: the documented CE remote access is the proprietary CE Remote Display (CERHOST), disabled by default and unencrypted (advisory 2019-006). Panels are fed via CP-Link 3; I found no VNC server in Beckhoff docs (snippet) — [Beckhoff infosys remote display](https://infosys.beckhoff.com/content/1033/cx9020_hw/6436348939.html); [Beckhoff advisory 2019-006](https://download.beckhoff.com/download/document/product-security/Advisories/advisory-2019-006.pdf)
- **Phoenix Contact**: no VNC documentation found.
- **B&R**:
  - The X20 PLC VC4 visualisation VNC server is configured under the IF2 port "VNC Servers" section with a configurable port (e.g. `10.0.0.100:5904`). In one 2024 thread "the server reported RFB protocol version 3.3" and no authentication was needed. Running out of PLC memory caused "Cannot read from socket: error 10054" [forum] — [B&R community 3123](https://community.br-automation.com/t/vnc-connection-to-the-x20-plc-vnc-server/3123)
  - A B&R community answer says there are no B&R default VNC passwords; the developer sets them [forum] (snippet) — [B&R community 4709](https://community.br-automation.com/t/vnc-connection-monitoring/4709/3)
  - The mapp View VNC license needs Automation Studio ≥4.3.3 and AR ≥B4.34 (snippet) — [B&R 1TGMPVNCVIEW20-01](https://br-automation.com/en/products/accessories/technology-guard/1tgmpvncview20-01)
- **Unitronics UniStream** (an HMI+PLC, included as a useful data point) [doc]:
  - Access levels "View Only" and "Full Control". The password must be 6–8 characters with at least one digit, one lower-case and one upper-case English letter, letters and digits only. "Enabled (No Password)" is disabled.
  - Up to 16 VNC clients, or 8 via UniCloud.
  - Optional "Force H264 Encoding"; with it disabled, "standard encodings" and any client work.
  - Transmitted resolution: US5/US7 800x480, US10 1024x600, US15 1366x768.
  - Source: [UniLogic VNC Server Management](https://www.unitronicsplc.com/Download/SoftwareHelp/!UniLogicWebhelp2024/VNC_Server_Management.htm)

### Inferences
- The realistic population a client will meet is: (a) classic VNC-auth servers on proprietary embedded OSes (GOT, Weintek, Omron, Rockwell, Unitronics, B&R); (b) a TightVNC-derived server on Siemens Comfort; (c) a TLS-by-default server on Siemens Unified; (d) a user-name/password server on Hakko V9; (e) generic Linux/Windows servers on PC-based panels. A client that supports only RFB 3.8 with security type 2 will fail on (c), (d) and some (e) cases unless the panel is reconfigured.
- Because nearly every vendor offers a monitor-only mode bound to the *password used*, the plugin must be told which password it holds. An operate attempt with a view-only password will look like the HMI "ignored the tap".

### Gaps
- Mitsubishi GOT2000: password length/charset, the exact way monitor-vs-operate passwords are configured, the port, and the RFB version and encodings are not confirmed. Those are in GT Designer3 (GOT2000) Screen Design Manual SH-081220ENG, which I could not open. A search snippet of a Mitsubishi comparison table suggested "up to 5" simultaneous VNC clients, which conflicts with the official "1 client" statement and is unverified. "GOT Mobile" (web-based) was not researched.
- Weintek: one Maple snippet said the password occupies LW-9530–9533 (4 words, i.e. 8 ASCII characters), while TN5050 says "LW-9530 (8 words)". Unresolved; classic VNC auth uses only 8 characters anyway.
- Rockwell: the official PanelView Plus 7 VNC section (2711P-UM008/UM001) could not be retrieved (403). Max clients, port, and Series A vs B behaviour are unverified.
- Pro-face SP5000 "Open Box" / PS6000 (Windows) can presumably run any third-party VNC server; not documented here. Whether Harmony GTU/ST6 have any VNC server is unknown.
- Keyence VT5, IDEC, Phoenix Contact: absence of evidence, not confirmed absence.
- B&R VC4 VNC server parameter names (view/control passwords, max connections) were not found in official docs.

---

## 2. RFB protocol versions and security types the client must handle

### Takeaway
Expect **RFB 3.3, 3.7 and 3.8**, and nonstandard version strings. At minimum, security types **1 (None)** and **2 (VNC Authentication)** are needed. A robust client should also handle **16 (Tight)** for Siemens Comfort/TightVNC servers, and ideally **19 (VeNCrypt/TLS)** for Siemens Unified with its default SSL setting and for TigerVNC defaults. Hakko V9's user-name+password login implies a non-classic scheme whose type is undocumented.

### Cited Findings
- Published RFB versions are 3.3, 3.7 and 3.8. "Version 3.5 was wrongly reported by some clients, but this should be interpreted by all servers as 3.3." In 3.3 the server *chooses* the security type (U32); from 3.7 on it sends a list. A client "should never request a protocol version higher than that offered by the server" [spec] — [rfbproto.rst](https://github.com/rfbproto/rfbproto/blob/master/rfbproto.rst)
- Security type registry: 1 None, 2 VNC Authentication, 5/6/13 RSA-AES (RealVNC RA2 family), 16 Tight, 19 VeNCrypt, 20 SASL, 22 xvp, 30 Diffie-Hellman (Apple), 113 MSLogonII (UltraVNC), 129/130/133 RSA-AES-256; also registered: 17 Ultra, 18 TLS, 21 MD5 hash, 23 Secure Tunnel, 24 Integrated SSH. The official list is at IANA [spec] — [rfbproto.rst](https://github.com/rfbproto/rfbproto/blob/master/rfbproto.rst)
- **Qt VNC QPA plugin** (`QT_QPA_PLATFORM=vnc`) sends `"RFB 003.003\n"`. If the client answers 3.3 it writes security type 1 (no authentication) and goes straight to ClientInit. Code paths for 3.7/3.8 replies send nothing. There is **no password support** [src] — [qtbase qvncclient.cpp](https://code.qt.io/cgit/qt/qtbase.git/tree/src/plugins/platforms/vnc/qvncclient.cpp) (read from the GitHub mirror `qt/qtbase` dev branch)
- B&R X20 VC4 VNC server: "The server reported RFB protocol version 3.3" and needed no authentication in that installation [forum] — [B&R community 3123](https://community.br-automation.com/t/vnc-connection-to-the-x20-plc-vnc-server/3123)
- **LibVNCServer**: the default protocol is the library's major/minor (3.8). It also accepts 3.3/3.7 clients and Apple's "3.889", and implements None and VncAuth security handlers [src] — [libvncserver auth.c](https://github.com/LibVNC/libvncserver/blob/master/src/libvncserver/auth.c); [main.c](https://github.com/LibVNC/libvncserver/blob/master/src/libvncserver/main.c)
- **TigerVNC Xvnc/x0vncserver**: `SecurityTypes` accepts None, VncAuth, Plain, TLS*/X509* variants and RA2. "Default is TLSVnc,VncAuth." [doc] — [TigerVNC Xvnc manual](https://tigervnc.org/doc/Xvnc.html)
- **Siemens Comfort Sm@rtServer**: uses the Tight security type with Siemens-specific auth capabilities. Third-party clients use standard VNC authentication [academic] — [arXiv 2009.03961](https://www.arxiv.org/pdf/2009.03961)
- **Siemens Unified SmartServer**: "Secure communication via self-signed certificate … Default setting: 'activated'. Client access is only possible if the client application supports SSL encryption." TigerVNC is named as a working client [doc] — [Unified Comfort Panels manual](https://cache.industry.siemens.com/dl/files/754/109810754/att_1121834/v1/HWUnifiedComfortPanelsenUS_en-US.pdf). The Comfort/WinCC Sm@rtServer can use imported certificates named "SmartServer.pfx"/"SmartServer.p12". The header turns red when the certificate is missing or incorrect [doc, 2019] — [Siemens 109763500 certificates](https://cache.industry.siemens.com/dl/files/500/109763500/att_989100/v1/109763500_SmartServer_Certificate_DOC_V1.0_en.pdf)
- **Hakko V9**: the client must enter a user name and password, and the V9 shows its own "user authentication screen" [doc] — [V9 Reference Manual 2](https://americas.fujielectric.com/files/V9_Reference2_Ea.pdf)
- **RealVNC Server** (Windows panel PCs): to use non-RealVNC viewers, change Encryption from AlwaysOn to PreferOn and reset the VNC password with "Allow connections from legacy VNC Viewers" checked [doc] — [RealVNC help: non-RealVNC viewer](https://help.realvnc.com/hc/en-us/articles/10406396398877-How-do-I-connect-from-a-non-RealVNC-VNC-Viewer-to-RealVNC-Server-on-a-Raspberry-Pi). Users report "No configured security type is supported by 3.3 viewer" errors and that 3.3 clients could not connect to RealVNC Server 7.12.1 [forum] — [Jump Desktop support](https://support.jumpdesktop.com/hc/en-us/articles/216424363/comments/205602563); [RealVNC community](https://help.realvnc.com/hc/en-us/community/posts/20902157131037-Clients-using-protocol-version-3-3-can-t-connect-to-RealVNC-server-version-7-12-1-latest-at-least-on-Raspberry-PI-OS-Bookworm-64-bit)
- **UltraVNC** (Windows panel PCs): `MSLogonRequired=1` replaces the VNC password with Windows account credentials, and `UseDSMPlugin` enables encryption plugins. Both are default 0 [doc] — [UltraVNC ultravnc.ini](https://uvnc.com/docs/ultravnc-server/69-ultravnc-ini.html)

### Inferences
- Version negotiation: reply with min(server, 3.8). Treat 3.4–3.6 and unknown minors as 3.3. In 3.3 mode read a U32 security type (0 = failure plus reason string). A Qt-based or B&R panel will hand out None without a password prompt, so the client must not *require* a password.
- For Siemens Unified with SSL left on, the likely mechanism is VeNCrypt (19) or TLS (18) with VNC-auth inside, since TigerVNC is the named client. Python's `ssl` module can do this without third-party packages. Anonymous-TLS subtypes (TLSNone/TLSVnc) need `set_ciphers("aNULL:...:@SECLEVEL=0")` and may be blocked by OpenSSL 3 security levels. X509 subtypes with a self-signed certificate need verification disabled or certificate pinning. This needs lab verification; the alternative is to ask the user to untick "Secure communication via self-signed certificate".
- For Hakko V9's user+password login, the most plausible standard mechanisms are UltraVNC MS-Logon (113 or legacy) or VeNCrypt Plain, because UltraVNC is the reference client. This is unverified and the type number must be captured from a real unit.
- A Tight (16) handler is cheap: tunnel "NOTUNNEL" plus auth capability "VNCAUTH" and the extended ServerInit capability lists. It improves compatibility with TightVNC-derived servers such as Siemens Comfort and TightVNC for Windows.

### Gaps
- Exact security-type lists offered by GOT2000, Weintek, Omron NA, Rockwell, Unitronics and Hakko V9 were not found in any document. They should be captured with a packet trace or a probing client on real units (or from Shodan banners).
- RFB version strings of most embedded HMI servers are undocumented, apart from B&R (3.3, forum) and Qt (3.3, source).

---

## 3. Passwords: length, view-only vs full control, lockouts

### Takeaway
Classic VNC auth uses **only the first 8 characters** (DES key). Vendors enforce anywhere from 5–8 (Omron NA) to exactly 8 with complexity (Siemens Unified), and Weintek ships with "111111". Most vendors let the **password itself select view-only vs operate**. Several servers **lock out an IP after about 5 failed attempts**, so the client must never auto-retry wrong passwords.

### Cited Findings
- VNC Authentication: 16-byte challenge, DES-ECB with the password as key; "A password longer than the 64 bits required by DES is simply truncated. If the password is shorter … padded with zeroes." The key bits are reversed per byte relative to most DES implementations [spec] — [rfbproto.rst](https://github.com/rfbproto/rfbproto/blob/master/rfbproto.rst)
- x11vnc: "due to the VNC protocol only the first 8 characters of a password are used (DES key)"; `-viewpasswd` supplies "a 2nd password for view-only logins" [doc] — [x11vnc(1)](https://man.archlinux.org/man/x11vnc.1.en)
- Siemens: third-party clients are limited to 8 characters, and the panel warns when a longer password is set. With an 8-char password set, longer guesses such as "password1" authenticate as "password" (CVE-2020-15787, password truncation). Comfort/Mobile panels refuse connections after 5 incorrect guesses from one IP; the researchers inferred about a 20 s lockout per IP. Basic (KTP) panels have no brute-force protection (CVE-2020-15786) [academic] — [arXiv 2009.03961](https://www.arxiv.org/pdf/2009.03961)
- TigerVNC: `BlacklistThreshold` "The number of unauthenticated connection attempts allowed from any individual host before that host is black-listed. Default is 5."; `BlacklistTimeout` "The initial timeout applied when a host is first black-listed … Default is 10." [doc] — [TigerVNC Xvnc](https://tigervnc.org/doc/Xvnc.html)
- UltraVNC: `passwd` = full control; `passwd2` = read-only "watch" password, available since 1.0.8.0. If passwd2 equals passwd, only watch access applies. `AuthRequired=1` (default) refuses connections without a password [doc] — [UltraVNC ultravnc.ini](https://uvnc.com/docs/ultravnc-server/69-ultravnc-ini.html)
- Rockwell: if View-Only and Full-Control passwords are the same, everyone gets View-Only; blank disables that level; 6–8 characters (snippet) — [Rockwell View Designer help](https://www.rockwellautomation.com/en-us/docs/studio-5000-view-designer/10-00/studio-5000-view-designer-help-ditamap/-st5k--view-designer-help/set-security/enable-vnc-access-rights-to-an-hmi-device.html)
- Omron NB is the opposite: the same password for monitor and operation results in *operation* mode [doc] — [Omron V430](https://files.omron.eu/downloads/latest/manual/en/v430_hmi_remote_viewer_practice_guide_en.pdf)
- Omron NA: one password; view-only vs operate is a global "Mode" setting; 5–8 alphanumeric [doc] — [Omron V430](https://files.omron.eu/downloads/latest/manual/en/v430_hmi_remote_viewer_practice_guide_en.pdf)
- Siemens Unified: two users with different passwords, exactly 8 chars with upper/lower/digit/special, per-user operate right [doc] — [Unified manual](https://cache.industry.siemens.com/dl/files/754/109810754/att_1121834/v1/HWUnifiedComfortPanelsenUS_en-US.pdf)
- Weintek: default password 111111; monitor mode via LB-12088; password requirement can be switched off via LB-12089 [doc] — [Maple TN5050](https://maplesystems.com/?p=46666)
- Unitronics: 6–8 characters, letters and digits only, at least one digit, one lower-case and one upper-case [doc] — [UniLogic VNC Server Management](https://www.unitronicsplc.com/Download/SoftwareHelp/!UniLogicWebhelp2024/VNC_Server_Management.htm)
- Hakko V9: per-user name/password (≤16 alnum), per-user "Allow remote operation" [doc] — [V9 Reference Manual 2](https://americas.fujielectric.com/files/V9_Reference2_Ea.pdf)
- Mitsubishi GOT2000: password authentication bypass in the VNC server function (CVE-2021-20590; GT27/GT25 VNC server ≤01.39.010, GT2107-WTBD ≤01.40.000; fixed e.g. in GT27 VNC server 01.40.000); vendor CVSS 3.1 5.9 [doc] — [Mitsubishi PSIRT 2021-001](https://www.mitsubishielectric.com/psirt/vulnerability/pdf/2021-001_en.pdf); [NVD CVE-2021-20590](https://nvd.nist.gov/vuln/detail/cve-2021-20590); [CISA ICSA-21-112-02](https://us-cert.cisa.gov/ics/advisories/icsa-21-112-02)

### Inferences
- The client must implement DES itself (Python stdlib has no DES): about 100 lines of pure Python with the per-byte bit-reversal of the key. Truncate the password to 8 bytes and zero-pad. Warn, but do not fail, if the user supplies more than 8 characters, because the server ignores the rest.
- After an authentication failure (SecurityResult ≠ 0), report it and stop. Retrying in a loop can trip Siemens/TigerVNC blacklists (5 attempts) and lock the plugin out for 10–20+ seconds, or longer as TigerVNC's timeout grows.
- A realistic emulator should support two passwords (full and view-only), an 8-char truncation flag, a lockout after N failures per source IP, and optionally a "no auth" mode.

### Gaps
- Whether GOT2000, Weintek, Omron NA, Rockwell or Unitronics rate-limit failed VNC logins is not documented in anything I found.
- TigerVNC's blacklist-timeout growth after repeated blacklisting is not stated in the fetched text ("initial timeout" only).

---

## 4. Simultaneous connections, shared flag, takeover, control arbitration and idle timeouts

### Takeaway
Many HMIs allow **one client by default**: GOT2000 (1), Hakko V9 (1, and newcomers *evict* the current client), Weintek (single unless multi enabled; max 3), and Omron NA (single unless "multiple login"). Generic servers decide eviction from the **ClientInit shared flag** (TigerVNC/LibVNCServer/UltraVNC disconnect existing clients on a non-shared connect). Some HMIs add **control-token interlocks** (Weintek VNC/WebView interlock, Mitsubishi authorization-guarantee time), so a connected client's input can be ignored.

### Cited Findings
- Hakko V9: "If the server receives connection requests from multiple clients, the currently connected client is disconnected and the client that made a subsequent request is connected." [doc] — [V9 Reference Manual 2](https://americas.fujielectric.com/files/V9_Reference2_Ea.pdf)
- Mitsubishi GOT2000: one simultaneous client; exclusive control of operation rights [doc] — [case_02](https://www.mitsubishielectric.co.jp/fa/products/hmi/got/pmerit/got2000/got_solutions/case_02.html). The authorization guarantee time (0–3600 s, default 0) keeps the authority with the device that last operated, and others cannot obtain it until the time elapses [doc] — [Manualslib GOT2000 §12.5](https://Manualslib.com/manual/1264698/Mitsubishi-Electric-Got2000-Series.html?page=458)
- Weintek: single or multi connection (LB-12093), multi up to 3 clients; VNC/WebView interlock: "After this period, control will be released, allowing the next client in line to gain control"; the interlock timeout disconnects idle sessions ("If there is no operation within the set time, the session will be automatically disconnected"), 1–86400 s [doc] — [Maple p=119243](https://maplesystems.com/?p=119243); [EBPro Ch.4](https://www.rusavtomatika.com/upload_files/documents/weintek/EBPro/UserManual/eng/UserManual_separate_chapter/Chapter_04_Hardware_Settings.pdf); [EBPro V6.09.02 RN](https://www.rusavtomatika.com/upload_files/soft/EBPro/release_notes/EBProV60902_ReleaseNotes_en.pdf)
- Omron NA: "Enable VNC multiple login" and registered-client (IP/MAC) whitelist; NB "Multi Access" unlimited [doc] — [NA Software Manual](https://assets.omron.com/m/4aa8519062e731f9/original/NA-Series-Software-Users-Manual.pdf); [V430](https://files.omron.eu/downloads/latest/manual/en/v430_hmi_remote_viewer_practice_guide_en.pdf)
- Siemens Unified: several users may share one password simultaneously; keep clients few for performance; changing remote settings disconnects all clients [doc] — [Unified manual](https://cache.industry.siemens.com/dl/files/754/109810754/att_1121834/v1/HWUnifiedComfortPanelsenUS_en-US.pdf). Siemens RT Advanced: up to 4 clients, device-dependent [doc] — [109476153](https://cache.industry.siemens.com/dl/files/153/109476153/att_1016762/v3/109476153_Remote_Panels_RTAdv_V16_DOC_en.pdf)
- TigerVNC: `AlwaysShared` off, `NeverShared` off, `DisconnectClients` "Disconnect existing clients if an incoming connection is non-shared … Default is on"; `IdleTimeout` default 0 (never drop); `MaxIdleTime`, `MaxConnectionTime`, `MaxDisconnectionTime` default 0 [doc] — [TigerVNC Xvnc](https://tigervnc.org/doc/Xvnc.html)
- x11vnc: `-shared` default off ("more than one viewer can connect at the same time (default off)"); **`-once` "Exit after the first successfully connected viewer disconnects … This is the Default"**; `-forever` keeps listening [doc] — [x11vnc(1)](https://man.archlinux.org/man/x11vnc.1.en)
- LibVNCServer defaults: `alwaysShared = FALSE`, `neverShared = FALSE`, `dontDisconnect = FALSE` [src] — [libvncserver main.c](https://github.com/LibVNC/libvncserver/blob/master/src/libvncserver/main.c)
- UltraVNC: `ConnectPriority` default 0, meaning existing connections are dropped once a new non-shared one authenticates. `IdleTimeout` default 0 (none). `QuerySetting`/`QueryTimeout` (10 s)/`QueryAccept` can pop a local accept/reject box. `LockSetting` 2 = log off on disconnect [doc] — [UltraVNC ultravnc.ini](https://uvnc.com/docs/ultravnc-server/69-ultravnc-ini.html)
- Siemens sample project (optional, project-level): when a local user is logged in and a Sm@rtClient connects, a 10 s window lets the local operator cancel *all* remote connections. Remote access is blocked until the timer expires, then the local user is logged out [doc] — [109476153](https://cache.industry.siemens.com/dl/files/153/109476153/att_1016762/v3/109476153_Remote_Panels_RTAdv_V16_DOC_en.pdf)
- Hakko V9 with auto-reconnect: after a forced disconnect from the panel, the viewer shows the auth screen again and "cannot be dismissed" [doc] — [V9 Reference Manual 2](https://americas.fujielectric.com/files/V9_Reference2_Ea.pdf)

### Inferences
- The plugin should **always send shared-flag = 1**. Otherwise, connecting for a screenshot can kick a human operator's VNC session on TigerVNC, LibVNCServer/x11vnc-style or UltraVNC servers. On V9 and GOT (1 client) the plugin will still evict or be refused regardless, so the tool should warn about this.
- **Default x11vnc (`-once`) dies after the first disconnect.** A connect-per-call design requires the server to run with `-forever` (and `-shared`). The emulator should offer an "x11vnc default" mode that exits after the first client to reproduce this failure.
- "Connected but input ignored" has several causes: view-only password, Weintek interlock held by another client, GOT authorization-guarantee time held by the local operator, a Siemens confirmation window. The client cannot see these at the protocol level. Post-action screenshot diffing is the only generic detection; HMI status tags could also be used.
- Idle timeouts mostly default to 0. The plugin's short sessions are unlikely to hit them, but a long "hold" (such as a jog) could collide with Weintek interlock timeouts.

### Gaps
- GOT2000 / Rockwell / Unitronics behaviour when a second client connects (refuse vs evict) is undocumented.
- Whether Weintek's server honours the RFB shared flag at all is unknown.

---

## 5. Encodings, pixel formats, frame rate, incompatibilities

### Takeaway
Embedded HMI servers rarely document encodings. The two hard data points are **Qt's QPA plugin (effectively Raw only; SetPixelFormat honoured)** and **LibVNCServer/TigerVNC (full set: Raw, CopyRect, RRE, Hextile, Zlib, Tight, ZRLE, …)**. A client that offers **Raw + CopyRect + Hextile + ZRLE** (zlib is in Python's stdlib), requests **32-bpp true colour**, and can also decode the server's native format will work almost everywhere. Update rates can be slow (B&R VC4 default refresh 1000 ms), and Unitronics can be forced to **H.264-only**.

### Cited Findings
- Qt QPA VNC (open source):
  - `setEncodings()` records Raw/CopyRect/RRE/CoRRE/Hextile/ZRLE/Cursor/DesktopSize flags, but only ever instantiates `QRfbRawEncoder`, with a fallback to Raw. The Hextile encoder class exists in the header, but the selection code never creates it.
  - ServerInit pixel format follows the screen depth (32/24/18/16/15/12/8). `setPixelFormat()` is honoured and `convertPixels` converts to client 8/16/32 bpp.
  - Desktop name is "Qt for Embedded Linux VNC Server".
  - Source [src]: [qtbase qvncclient.cpp](https://code.qt.io/cgit/qt/qtbase.git/tree/src/plugins/platforms/vnc/qvncclient.cpp); [qvnc_p.h](https://code.qt.io/cgit/qt/qtbase.git/tree/src/plugins/platforms/vnc/qvnc_p.h)
- Qt's commercial Qt VNC Server adds Hextile and zlib compression beyond the basic QPA plugin. Qt says the QPA plugin cannot provide live remote control of an already-running app; the app must be started with `-platform vnc` (snippet) — [Qt blog: Commercial add-on Qt VNC Server](https://www.qt.io/blog/commercial-add-on-qt-vnc-server)
- LibVNCServer handles Raw, CopyRect, RRE, CoRRE, Hextile, Ultra, Zlib, ZRLE, ZYWRLE, Tight, TightPng and pseudo-encodings XCursor, RichCursor, PointerPos, LastRect, NewFBSize, ExtDesktopSize, KeyboardLedState, SupportedMessages, SupportedEncodings, ServerIdentity, xvp, ExtendedClipboard. The default `deferUpdateTime` is 5 ms [src] — [libvncserver rfbserver.c](https://github.com/LibVNC/libvncserver/blob/master/src/libvncserver/rfbserver.c); [main.c](https://github.com/LibVNC/libvncserver/blob/master/src/libvncserver/main.c)
- TigerVNC: `FrameRate` default 60 updates/s per client; `CompareFB` default 2 (auto); `-depth` default 24 (16 and 32 possible); "The default for depth 16 is RGB565 and for depth 24 and 32 is RGB888" [doc] — [TigerVNC Xvnc](https://tigervnc.org/doc/Xvnc.html)
- B&R VC4 VNC server: an answer to a 1 s touch-lag complaint suggested checking "What refresh rate is set in the VNC server configuration? If it is the default of 1000 ms, reduce it to 250 ms" [forum] — [B&R community 4563](https://community.br-automation.com/t/touch-response-delay-with-vnc-connection-between-6ppt30-101g-20b-and-x20cp1584/4563)
- Unitronics: "Force H264 Encoding … the client must support H.264 decoding. When this option is disabled, the server uses standard encodings, and any VNC client can connect" [doc] — [UniLogic VNC](https://www.unitronicsplc.com/Download/SoftwareHelp/!UniLogicWebhelp2024/VNC_Server_Management.htm)
- Weintek viewer object (Weintek HMI acting as a VNC *client*) exposes a "color level (0 Very low, 1 Low, 2 Medium, 3 Full)" and "auto select color level". This suggests Weintek's own stack negotiates reduced colour depths [doc] — [Maple VNC Viewer object](https://maplesystems.com/knowledgebase/hmi/remote-access-iiot-features/remote-access-vnc-viewer-object/)
- Hakko V9: "Communication may be unstable depending on the OS version of the client, VNC Viewer version, and operating environment. Always perform tests in the usage environment." [doc] — [V9 Reference Manual 2](https://americas.fujielectric.com/files/V9_Reference2_Ea.pdf)
- Weintek: more simultaneous VNC clients "may slow down the communication speed of the HMI" [doc] — [EBPro Ch.4](https://www.rusavtomatika.com/upload_files/documents/weintek/EBPro/UserManual/eng/UserManual_separate_chapter/Chapter_04_Hardware_Settings.pdf). Siemens Unified: client performance depends on bandwidth and client count [doc] — [Unified manual](https://cache.industry.siemens.com/dl/files/754/109810754/att_1121834/v1/HWUnifiedComfortPanelsenUS_en-US.pdf)
- UltraVNC polling defaults (Windows panel PCs): `OnlyPollOnEvent=1` ("Polls only on mouse or keyboard activity … can cause bad updates"), `TurboMode=1` ("small changes may be missed"), `RemoveWallpaper=1` [doc] — [UltraVNC ultravnc.ini](https://uvnc.com/docs/ultravnc-server/69-ultravnc-ini.html)
- B&R PLC VNC server failed with socket error 10054 when PLC memory ran short [forum] — [B&R community 3123](https://community.br-automation.com/t/vnc-connection-to-the-x20-plc-vnc-server/3123)

### Inferences
- Minimal robust client set: SetEncodings [ZRLE(16), Hextile(5), CopyRect(1), Raw(0), DesktopSize(-223)], plus optionally Zlib(6). Tight (7) has JPEG sub-encoding, which needs a JPEG decoder not in the stdlib, so do not advertise Tight unless the JPEG quality pseudo-encoding is omitted and only Tight's zlib/fill paths are implemented. ZRLE needs only `zlib`.
- Always send SetPixelFormat for 32 bpp little-endian true colour. Still parse the ServerInit format and decode it if a server ignores SetPixelFormat. No source documents an HMI ignoring it; this is defensive.
- For screenshots, send a **non-incremental** FramebufferUpdateRequest after actions and wait until the update arrives. On slow servers (B&R 1000 ms refresh, UltraVNC poll-on-event) the first update can be stale, so wait about 1–2 s or request twice and compare.
- Emulator: offer Raw-only (Qt-like), Raw+Hextile+ZRLE (LibVNCServer-like), a server-native 16-bit RGB565 format, and a configurable update delay of 0–1000 ms.

### Gaps
- No vendor (Siemens, Mitsubishi, Weintek, Omron, Rockwell, Hakko) documents its server's encoding list or native pixel format. Siemens Comfort is TightVNC-derived per the academic report, so Tight/ZRLE/Hextile are likely, but this is unverified.
- No documented case was found of an HMI server ignoring SetPixelFormat or supporting only 8/16-bit.

---

## 6. Screen resolutions and colour depth

### Takeaway
The common panel framebuffers are **800x480 (7")**, **1024x600 (7"/10" wide)**, **1280x800 (10–12")**, **1024x768 (9.7–15" 4:3)**, **1366x768 (15.6")** and **1920x1080 (18.5–21.5")**. Older Mitsubishi GOT models are still **640x480 VGA** and **800x600 SVGA**. Panels are typically 16.7M colours (24-bit) in hardware, with some 65,536-colour (16-bit) paths.

### Cited Findings
- Siemens Unified Comfort: MTP700 800x480; MTP1000/MTP1200 1280x800; MTP1500 1366x768; MTP1900/MTP2200 1920x1080; "Up to 16.7 million" colours [doc] — [Unified manual](https://cache.industry.siemens.com/dl/files/754/109810754/att_1121834/v1/HWUnifiedComfortPanelsenUS_en-US.pdf)
- Unitronics VNC output: US5/US7 800x480; US10 1024x600; US15 1366x768; USC uses the configured panel resolution. "Up-scaling is no longer available" [doc] — [UniLogic VNC](https://www.unitronicsplc.com/Download/SoftwareHelp/!UniLogicWebhelp2024/VNC_Server_Management.htm)
- Weintek: cMT3072X 800x480; cMT3072XH (XH2/XHT) 1024x600; cMT3092X 9.7" 1024x768; cMT3152X 15" 1024x768 (snippets from datasheets) — [cMT3072X datasheet](https://rohtekautomation.com/wp-content/uploads/2021/09/cMT3072X_Datasheet_ENG.pdf); [cMT3072XH2 datasheet](https://www.mouser.com/datasheet/2/1660/cMT3072XH2_Datasheet_ENG-3600276.pdf); [cMT3152X datasheet](https://nnz-ipc.ru/files/documentation/weintek/cMT3152X_Datasheet_ENG_20230629.pdf); [Teco: cMT3092X](https://tecotechnology.com/blogs/weintek/weintek-9in-and-new-7in-hmis)
- Mitsubishi GOT2000: GT2507-WTBD 7" WVGA 800x480; GT2710-VTBA and GT2508-VTBA VGA 640x480; GT2710-STBA/GT2708-STBA SVGA 800x600; GT2715 1024x768 (snippets) — [Mitsubishi GOT spec list](https://mitsubishielectric.com/fa/products/faspec/search.page?kisyu=/got); [GOT2000 catalog L08270](https://dl.mitsubishielectric.co.jp/dl/fa/document/catalog/got/l08270/l08270engj.pdf)
- GOT tech bulletin: "The resolution of output video data depends on the product … select the same resolution as that of the GOT" (GOT as client of other VNC servers) [doc] — [GOT-A-0110-E](https://www.mitsubishielectric.com/fa/document/technews/got/got-a-0110/gota0110e.pdf)
- Weintek viewer object "mirrors the server's resolution and does not scale" [doc] — [Maple VNC Viewer object](https://maplesystems.com/knowledgebase/hmi/remote-access-iiot-features/remote-access-vnc-viewer-object/)
- Unitronics VNC rotation can be Landscape or Portrait. Weintek supports portrait projects (90/270°), set at the OS level [doc] — [UniLogic VNC](https://www.unitronicsplc.com/Download/SoftwareHelp/!UniLogicWebhelp2024/VNC_Server_Management.htm); [EBPro Ch.4](https://www.rusavtomatika.com/upload_files/documents/weintek/EBPro/UserManual/eng/UserManual_separate_chapter/Chapter_04_Hardware_Settings.pdf)
- Hakko V9 hardware: 16,777,216 colours on one input path and 65,536 colours on the RGB input path [doc] — [V9 Reference Manual 2](https://americas.fujielectric.com/files/V9_Reference2_Ea.pdf)

### Inferences
- An emulator default of 800x480 (7") with a second profile of 1024x600 or 1280x800 covers most panels. Portrait framebuffers (480x800) are worth a test case.
- The client must read width and height from ServerInit and handle DesktopSize changes (project download, rotation). It must not assume fixed sizes.

### Gaps
- Omron NA, Rockwell, Keyence and Hakko V9 per-model resolutions were not collected in this pass.
- The *VNC framebuffer* pixel format (as opposed to LCD colours) is undocumented for every vendor.

---

## 7. How VNC pointer and keyboard events are treated (touch mapping, holds, drags, keys)

### Takeaway
HMIs treat VNC button-1 press/move/release as a **single-finger touch**. A press held over a momentary button keeps it pressed (Omron NA documents long-tap = held momentary, and drag works). Too-fast press/release pairs can be missed by PLC logic (anecdotal). **Multi-touch is not possible over standard RFB.** Keyboard input works for text/numeric entry and some function keys (Hakko F1–F8). Physical panel keys are not reachable from generic clients on Siemens.

### Cited Findings
- Omron NA via VNC (HMI Remote Viewer guide) [doc]:
  - Single tap = "the same motion when the NA screen is tapped/clicked once".
  - Double tap is used e.g. to zoom trend graphs.
  - Long tap: "During a long tap, the tapped momentary button is being pressed down … This gesture is mainly used to run a momentary button".
  - Drag moves sliders and scroll bars; flick scrolls lists.
  - Pinch is described for the iOS viewer app only.
  - Source: [Omron V430](https://files.omron.eu/downloads/latest/manual/en/v430_hmi_remote_viewer_practice_guide_en.pdf)
- Qt QPA VNC maps PointerEvent to `QWindowSystemInterface::handleMouseEvent` (press/release decided by a button-mask comparison) and KeyEvent to `handleKeyEvent` (Shift/Ctrl/Alt tracked as modifiers) [src] — [qtbase qvncclient.cpp](https://code.qt.io/cgit/qt/qtbase.git/tree/src/plugins/platforms/vnc/qvncclient.cpp)
- Hakko V9 keyboard over VNC (only when remote operation is permitted): numeric and text entry in entry screens and text boxes; PC keys F1–F7 map to V9 function switches F1–F7, and **F8 maps to the SYSTEM switch** [doc] — [V9 Reference Manual 2](https://americas.fujielectric.com/files/V9_Reference2_Ea.pdf)
- Siemens: a generic VNC connection "does not allow the attacker to control the physical inputs (such as buttons and dials)". Only Sm@rtClient maps them [academic] — [arXiv 2009.03961](https://www.arxiv.org/pdf/2009.03961). Siemens notes that Sm@rtClient app/viewer reproduce the panel layout and keyboards [doc] — [109476153](https://cache.industry.siemens.com/dl/files/153/109476153/att_1016762/v3/109476153_Remote_Panels_RTAdv_V16_DOC_en.pdf)
- Omron NA: the client keyboard layout must match the HMI's, or different characters result [doc] — [NA Software Manual](https://assets.omron.com/m/4aa8519062e731f9/original/NA-Series-Software-Users-Manual.pdf)
- Weintek fixed "keyboard input may not function properly in VNC Viewer under certain circumstances" in V6.09.02 [doc] — [EBPro V6.09.02 RN](https://www.rusavtomatika.com/upload_files/soft/EBPro/release_notes/EBProV60902_ReleaseNotes_en.pdf)
- B&R VC4: numeric keypad and arrow keys did not reach the HMI in a simulation where keypad and HMI ran as separate VNC visualisations on separate ports. On real hardware the physical keys belong to the same visualisation [forum, 2026] — [B&R community 11245](https://community.br-automation.com/t/numeric-keypad-and-navigation-keys-not-working-in-vnc-interface/11245)
- Fast clicks: if press and release are faster than the HMI update plus PLC scan, the PLC may see only the final reset and miss the set. Suggested fixes are set-only buttons with PLC reset, or pulse stretching [forum/blog, anecdotal] (snippets) — [PLCnext community](https://forum.plcnext-community.net/discussion/comment/9196); [industrialmonitordirect Siemens click behaviour](https://industrialmonitordirect.com/blogs/knowledgebase/siemens-simatic-touch-panel-click-behavior-troubleshooting)
- Press-and-hold on some touch drivers becomes a right-click, which breaks hold-type buttons on PC-based HMIs; with a mouse (as with VNC) press-and-hold worked [forum, anecdotal] (snippet) — [Inductive Automation forum](https://forum.inductiveautomation.com/t/momentary-button-not-working-with-hmi-in-touchscreen-mode/7526)
- Unitronics: "Visible pointer control and touch input are supported" over VNC [doc] — [UniLogic VNC](https://www.unitronicsplc.com/Download/SoftwareHelp/!UniLogicWebhelp2024/VNC_Server_Management.htm)
- Older Hakko V8 as a VNC *client*: touching the V8 screen controls the remote PC's mouse, and a USB mouse or keyboard can be used [doc, 2009] — [V-SFT Update No.7](https://monitouch.fujielectric.com/uploaded/attachment/132.pdf)

### Inferences
- Tap primitive: PointerEvent(mask=0, x, y) (move/hover), then mask=1, hold ≥100–300 ms, then mask=0, all at the same coordinates. Make the hold configurable. Use explicit long-press (seconds) for momentary/jog buttons and interpolated move events with mask=1 for drags/sliders. Avoid button 3, which may be a right-click on PC-based HMIs.
- Multi-touch (pinch zoom) cannot be expressed in standard RFB. Use HMI on-screen zoom buttons instead.
- Text entry: prefer typing into the HMI's own on-screen keypad by taps, which is robust to keyboard-layout mismatch (Omron caution). Use X11 keysyms for ASCII and Return; F-keys may trigger panel function switches (Hakko F8 = SYSTEM), so treat F-keys as potentially dangerous.

### Gaps
- No vendor documents a minimum press duration or debounce for VNC pointer events. The PLC scan issue is anecdotal.
- Whether VNC input conflicts with simultaneous physical touch (who wins) is not documented, except through vendor interlocks (Weintek, GOT) and the Siemens disable-local-touch option (Section 8).

---

## 8. On-screen indications, local lockout, logging and audit

### Takeaway
Indications vary. Hakko V9 has a **status-bar icon** and $s1674; Weintek has LB-12090 and an interlock status bar; Omron NA has a system variable for connected clients plus **event actions on connect/disconnect**; Siemens has optional Sm@rtServiceMonitor tags/sample UI and an **unlicensed-server nag dialog**. Siemens Comfort can **disable the physical touchscreen while a remote client is connected**, and Hakko V9 blocks some local settings during remote operation. Operation logs (Siemens, Mitsubishi, Hakko, Omron) record operations, but none states that VNC-originated actions are tagged as remote.

### Cited Findings
- Hakko V9: "The connection state of VNC clients can be checked on the status bar … This status bar can also be used to forcibly disconnect VNC clients". `$s1674` holds VNC client status (0 disconnected, 1 connected). The status bar auto-hides after 15 s unless pinned [doc] — [V9 Reference Manual 2](https://americas.fujielectric.com/files/V9_Reference2_Ea.pdf)
- Hakko V9 local restrictions while a remote-operation-permitted client is connected: Local mode → System Setting → Buzzer Setting, Backlight Setting, and I/O Check → touch switch "Correct" cannot be performed [doc] — [V9 Reference Manual 2](https://americas.fujielectric.com/files/V9_Reference2_Ea.pdf)
- Weintek: LB-12090 "indicates when a VNC client has connected"; LB-12091 disables auto-logout while a client is connected [doc] — [Maple TN5050](https://maplesystems.com/?p=46666). Interlock status bar (Regular/Minimal) [doc] — [EBPro V6.09.02 RN](https://www.rusavtomatika.com/upload_files/soft/EBPro/release_notes/EBProV60902_ReleaseNotes_en.pdf). When a user is logged in on the HMI, a WebView user shares that login and security classes (snippet, WebView not VNC) — [Maple p=119243](https://maplesystems.com/?p=119243)
- Omron NA: event triggers "Connect to VNC server — When a user logs in from a VNC client" and "Disconnect VNC server — When a VNC client logs out"; system variable `_HMI_ConnectedVNCClientCount`; event log entries "Connect to VNC server / Disconnect VNC server" with the IP address; operation logging and "Disable touch input" events exist [doc] — [NA Software Manual](https://assets.omron.com/m/4aa8519062e731f9/original/NA-Series-Software-Users-Manual.pdf)
- Siemens:
  - Sm@rtServiceMonitor stores client IPs and count in tags `VncClient1..4` and `VncConnectionCount`.
  - In the sample project a button flashes blue/yellow while clients are connected and disconnects them when pressed.
  - "Operator actions are displayed on the device on site".
  - Source [doc]: [109476153](https://cache.industry.siemens.com/dl/files/153/109476153/att_1016762/v3/109476153_Remote_Panels_RTAdv_V16_DOC_en.pdf)
- Siemens Comfort: the Sm@rtServer can be configured "to disable the physical touchscreen whilst a remote connection is active", so "a local operator would not be able to take back control until the attacker has closed the connection". An unlicensed server shows a frequent dialog [academic] — [arXiv 2009.03961](https://www.arxiv.org/pdf/2009.03961)
- Mitsubishi: per-operator operate/view rights and an operation log show who operated what, when and how (GT27/GT25/GT21 partial, SoftGOT) [doc] — [三菱 case_38](https://www.mitsubishielectric.co.jp/fa/products/hmi/got/pmerit/got2000/got_solutions/case_38.html)
- Hakko operation log viewer: "Operations made through the panel such as pressing buttons, changing values, etc. are logged chronologically" (V-SFT-5, 2009) [doc] — [V-SFT Update No.7](https://monitouch.fujielectric.com/uploaded/attachment/132.pdf)
- UltraVNC (Windows panel PCs): `LocalInputsDisabled=1` → "only remote input works"; `QueryAccept`/`QueryTimeout` local accept box; `RemoveWallpaper=1` removes the wallpaper when a viewer connects (a visible sign) [doc] — [UltraVNC ultravnc.ini](https://uvnc.com/docs/ultravnc-server/69-ultravnc-ini.html)

### Inferences
- The emulator should render an optional "remote connected" indicator and expose a "connected clients" counter, so tests can assert it appears and disappears with each call.
- Because VNC actions generally go into the same operation log as local touches, the plugin should keep its own audit log (time, coordinates, intent, before/after screenshots).

### Gaps
- Mitsubishi GOT2000 and Rockwell on-screen indicators for active VNC sessions were not found.
- No source confirms whether any HMI's operation log marks an action as "via VNC".

---

## 9. Safety guidance and security posture (vendor warnings, advisories, exposure studies)

### Takeaway
Vendors explicitly warn that remote operation may go **unnoticed by on-site workers** and that **network delay or interruption** can make remote control misbehave. Several VNC authentication flaws in HMI-class products have been published (Siemens 2020 and 2025, Mitsubishi 2021). Internet scans keep finding HMIs exposed over VNC without authentication.

### Cited Findings
- Mitsubishi: "If remote monitoring and operation functions are used to perform remote control of control equipment, the field operator may not notice the remote control, possibly leading to an accident. In addition, a communication delay or interruption may occur … Before using the functions to perform remote control, fully grasp the circumstances of the field site and ensure safety." [doc] — [GOT-A-0110-E](https://www.mitsubishielectric.com/fa/document/technews/got/got-a-0110/gota0110e.pdf). The Japanese page says the same: "現場の作業員がその操作に気付かず事故に繋がることがあります" — [case_02](https://www.mitsubishielectric.co.jp/fa/products/hmi/got/pmerit/got2000/got_solutions/case_02.html)
- Maple/Weintek: VNC gives "full-access control … including activating connected machinery", so put safety measures in place [doc] — [Maple TN5050](https://maplesystems.com/?p=46666)
- Omron: "Only password security is provided for using VNC and FTP … implement any required measures to prevent unauthorized access" [doc] — [NA Software Manual](https://assets.omron.com/m/4aa8519062e731f9/original/NA-Series-Software-Users-Manual.pdf)
- Siemens recommends VPN for Sm@rtClient access [doc] — [109476153](https://cache.industry.siemens.com/dl/files/153/109476153/att_1016762/v3/109476153_Remote_Panels_RTAdv_V16_DOC_en.pdf). The Bristol report cites Siemens' Security Guidelines as suggesting that direct control of physical processes be limited for remote access, and that on-screen confirmation be configured for remote connections [academic] — [arXiv 2009.03961](https://www.arxiv.org/pdf/2009.03961)
- Advisories:
  - Siemens Sm@rtServer brute force and truncation: CVE-2020-15786 and CVE-2020-15787 (SSA-524525) [academic] — [arXiv 2009.03961](https://www.arxiv.org/pdf/2009.03961)
  - Mitsubishi GOT2000/GOT SIMPLE VNC password bypass: CVE-2021-20590 — [Mitsubishi PSIRT 2021-001](https://www.mitsubishielectric.com/psirt/vulnerability/pdf/2021-001_en.pdf)
  - Siemens SINUMERIK VNC access-service authentication bypass: CVE-2025-40743, CVSS 3.1 8.3. Mitigations: close the VNC port on X130, set VNC passwords on X120/X130 [doc] — [CISA ICSA-25-226-19](https://www.cisa.gov/news-events/ics-advisories/icsa-25-226-19)
- Exposure studies:
  - Cyble (Aug 2022): over 8,000–9,000 internet-facing VNC endpoints with authentication disabled, including HMI/SCADA systems (one HMI controlled pumps) — [Cyble blog](https://cyble.com/blog/exposed-vnc-a-major-threat-to-critical-infrastructure-sectors/); [BleepingComputer](https://www.bleepingcomputer.com/news/security/over-9-000-vnc-servers-exposed-online-without-a-password/?web_view=true)
  - Forescout (reported 2026-04-29): about 29,000 industry-attributable VNC servers; nearly 60,000 VNC servers without authentication; **670 unauthenticated VNC servers giving direct access to ICS/OT panels** — [SecurityWeek](https://www.securityweek.com/hundreds-of-internet-facing-vnc-servers-expose-ics-ot/)

### Inferences
- For natural-language operation the plugin should require an explicit "operate" capability flag (separate from "view") and an allow-list of target hosts. It should screenshot-confirm before and after each write action and refuse actions while a "remote locked"/interlock indicator shows another controller. These are design suggestions derived from the vendor warnings.
- A view-only default for the plugin fits vendor practice. Siemens sets the second Sm@rtServer password to read-only by default ([arXiv 2009.03961](https://www.arxiv.org/pdf/2009.03961)), and Rockwell, Omron, Hakko, Weintek, Unitronics and UltraVNC all provide a separate view-only or monitor mode (Sections 1 and 3).

### Gaps
- No vendor document was found that forbids VNC operation outright. The guidance is caution- and site-awareness-based.

---

## 10. Generic servers on Linux/Windows-based panels (x11vnc, TigerVNC, LibVNCServer, Qt, UltraVNC, TightVNC, RealVNC)

### Takeaway
PC-class and embedded-Linux panels expose the full spread of VNC behaviours. The biggest traps for a connect-per-call client are **x11vnc's default `-once`**, **non-shared connects evicting other viewers**, **TigerVNC's TLS-first security list and 5-failure blacklist**, **Qt's 3.3/no-auth/Raw-only server**, and **RealVNC Server's encryption defaults**, which block legacy clients.

### Cited Findings
- x11vnc: `-once` is the default (exit after first viewer disconnects); `-forever` keeps serving; `-shared` default off; `-viewonly`; `-viewpasswd`; `-passwdfile`; `-input` fine-tunes allowed input for normal vs view-only clients; port 5900 default [doc] — [x11vnc(1)](https://man.archlinux.org/man/x11vnc.1.en)
- TigerVNC (Xvnc/x0vncserver):
  - SecurityTypes default "TLSVnc,VncAuth".
  - BlacklistThreshold 5, BlacklistTimeout 10.
  - DisconnectClients on.
  - AcceptPointerEvents and AcceptKeyEvents on.
  - FrameRate 60; depth 24; IdleTimeout 0.
  - PasswordFile has no default.
  - Source [doc]: [TigerVNC Xvnc](https://tigervnc.org/doc/Xvnc.html)
- LibVNCServer: 3.8 with 3.3/3.7 compatibility; None and VncAuth; `authPasswdFirstViewOnly` for view-only password lists; per-client `viewOnly` suppresses input and cut text; encodings listed in Section 5; sharing defaults FALSE [src] — [libvncserver rfb.h](https://github.com/LibVNC/libvncserver/blob/master/include/rfb/rfb.h); [rfbserver.c](https://github.com/LibVNC/libvncserver/blob/master/src/libvncserver/rfbserver.c); [main.c](https://github.com/LibVNC/libvncserver/blob/master/src/libvncserver/main.c)
- Qt QPA VNC: RFB 3.3, security None, Raw, mouse-event mapping, name "Qt for Embedded Linux VNC Server"; options such as `vnc:size=WxH`, `port`, `addr` are passed as colon-separated plugin arguments (snippets for args) [src] — [qtbase qvncclient.cpp](https://code.qt.io/cgit/qt/qtbase.git/tree/src/plugins/platforms/vnc/qvncclient.cpp); [raymii.org article](https://www.raymii.org/s/articles/Expose_any_QT_program_via_VNC.html)
- UltraVNC: `passwd`/`passwd2` (view-only); `AuthRequired=1`; `MSLogonRequired`; `ConnectPriority=0`; `IdleTimeout=0`; `QuerySetting=2`/`QueryTimeout=10`; `LocalInputsDisabled`; `InputsEnabled=1`; `AllowLoopback=0` (blocks viewers from the same machine); `AutoPortSelect=1` (moves off 5900 if busy) [doc] — [UltraVNC ultravnc.ini](https://uvnc.com/docs/ultravnc-server/69-ultravnc-ini.html)
- TightVNC family: a second password grants view-only access and Xvnc restricts mouse and keyboard input from such clients (Unix man page; Windows TightVNC 2.x not verified) (snippet) — [tightvncpasswd(1)](https://manpages.ubuntu.com/manpages/lunar/man1/tightvncpasswd.1.html)
- RealVNC Server: legacy/third-party viewers need Encryption PreferOn (or PreferOff) and a VNC password with "Allow connections from legacy VNC Viewers"; PreferOff/AlwaysOff means session data may be readable [doc] — [RealVNC non-RealVNC viewer](https://help.realvnc.com/hc/en-us/articles/10406396398877-How-do-I-connect-from-a-non-RealVNC-VNC-Viewer-to-RealVNC-Server-on-a-Raspberry-Pi); [RealVNC Connection Encryption Methods](https://help.realvnc.com/hc/en-us/articles/37653068502045-Connection-Encryption-Methods)
- UltraVNC is the most frequently "validated" server in Japanese HMI ecosystems: Mitsubishi GOT client validation lists UltraVNC 1.0.5 through 1.4.3.1; Pro-face RPA and Hakko V8 use UltraVNC on the PC side [doc] — [GOT-A-0110-E](https://www.mitsubishielectric.com/fa/document/technews/got/got-a-0110/gota0110e.pdf); [GP-Pro EX RPA](https://www.proface.com/data/manual/gpproex/v4_0/refer/mergedProjects/rpa/rpa_pr_display_and_operate_pc_screen_on_display_unit.htm); [V-SFT Update No.7](https://monitouch.fujielectric.com/uploaded/attachment/132.pdf)

### Inferences
- Test matrix for the client: TigerVNC Xvnc (VncAuth chosen from a list that includes VeNCrypt), x11vnc `-forever -shared -rfbauth`, LibVNCServer example server, the Qt `-platform vnc` demo app, UltraVNC (Windows; MS-Logon off), TightVNC 2.x for Windows (Tight security type), and RealVNC Server 7 with PreferOn + legacy password.
- Emulator presets could map directly onto these behaviours, alongside "HMI" presets: GOT-like (1 client, evict or refuse, view/operate passwords), V9-like (1 client, newest evicts, user+password), Weintek-like (single/multi≤3, monitor mode, interlock with timeout), Siemens-Comfort-like (two passwords, 5-failure lockout, Tight security type).

### Gaps
- Behaviour of UltraVNC `ConnectPriority` values 1–3 is not defined on the fetched page.
- Windows TightVNC 2.x and RealVNC 7 option names for sharing and idle disconnect were not verified.

---

## 11. Cross-vendor conclusions: what the client must cope with and what an emulator should mimic

### Takeaway
Design for the **lowest common denominator** (RFB 3.3–3.8, None/VNC-auth with 8-char DES, Raw/CopyRect/Hextile/ZRLE, 32-bpp request), with optional Tight-auth and TLS paths. Make every session **shared, short, non-retrying and verify-by-screenshot**. The emulator should reproduce the HMI-specific behaviours, not just a desktop VNC server: single-client eviction, view-only passwords, lockouts, interlocks, slow refresh and the 800x480-class framebuffer.

### Cited Findings
- 8-character DES truncation is protocol-level [spec] — [rfbproto.rst](https://github.com/rfbproto/rfbproto/blob/master/rfbproto.rst). Vendors cap at 8 (Siemens Unified exactly 8; Omron NA 5–8; Rockwell 6–8; Unitronics 6–8) — see Section 3 sources.
- Single-client defaults and eviction (GOT 1 client; V9 newest wins; Weintek single unless multi) — [case_02](https://www.mitsubishielectric.co.jp/fa/products/hmi/got/pmerit/got2000/got_solutions/case_02.html); [V9 Reference Manual 2](https://americas.fujielectric.com/files/V9_Reference2_Ea.pdf); [Maple TN5050](https://maplesystems.com/?p=46666)
- Lockout after 5 failures (Siemens Comfort; TigerVNC) — [arXiv 2009.03961](https://www.arxiv.org/pdf/2009.03961); [TigerVNC Xvnc](https://tigervnc.org/doc/Xvnc.html)
- Slow refresh (B&R 1000 ms default) — [B&R community 4563](https://community.br-automation.com/t/touch-response-delay-with-vnc-connection-between-6ppt30-101g-20b-and-x20cp1584/4563)
- TLS by default on Siemens Unified — [Unified manual](https://cache.industry.siemens.com/dl/files/754/109810754/att_1121834/v1/HWUnifiedComfortPanelsenUS_en-US.pdf)
- RFB 3.3, no auth, Raw-only on Qt — [qtbase qvncclient.cpp](https://code.qt.io/cgit/qt/qtbase.git/tree/src/plugins/platforms/vnc/qvncclient.cpp)

### Inferences
Checklist for the Python stdlib client. These are inferences built on the findings above.
1. **Handshake**: accept "RFB 003.00x" (x=3..8 and odd values such as 003.889); reply 3.8, 3.7 or 3.3; support both the 3.3 U32 security path and the 3.7+ list path; read and report failure reason strings.
2. **Security**: prefer 2 (VNC auth) when the user gave a password, else 1 (None). Add 16 (Tight: no tunnel + VNC auth) and, optionally, 19 (VeNCrypt: TLSVnc/X509Vnc via `ssl`). Explicitly report unsupported types (e.g. 113 MS-Logon II, RealVNC RA2) with a vendor hint ("Siemens Unified: untick SSL", "RealVNC: set Encryption=PreferOn + legacy password").
3. **DES**: pure-Python DES with key bit-reversal; truncate or zero-pad to 8 bytes; never auto-retry on failure (lockout).
4. **ClientInit shared flag = 1** always. Warn that on single-client HMIs (GOT, V9, Weintek single mode) connecting may evict or be refused.
5. **Pixel format**: send SetPixelFormat 32bpp/24 depth/true-colour/little-endian. Be able to decode 8/16/32 bpp server-native formats if ignored.
6. **Encodings**: ZRLE, Hextile, CopyRect, Raw (+ DesktopSize pseudo). Avoid advertising Tight/JPEG unless implemented. Never depend on H.264 (Unitronics option).
7. **Screenshot**: after actions, wait (configurable, default ~1 s; up to 2 s for B&R/UltraVNC poll-on-event), send a non-incremental update request, and assemble the full frame. Save PNG with `zlib` + `struct`.
8. **Pointer**: move → press(mask 1) → hold (default ~150–300 ms, configurable; long-press for momentary/jog) → release; drags as interpolated moves with mask 1; no multi-touch.
9. **Keys**: X11 keysyms; prefer on-screen keypad taps; treat F-keys as potentially mapped to panel function or SYSTEM keys (Hakko).
10. **Detect view-only or locked input** by comparing screenshots before and after; surface "input appears ignored (view-only password, interlock or local priority?)".
11. **Timeouts**: set connect, handshake and read timeouts. Panels drop connections when their settings change (Siemens Unified) or memory runs short (B&R).

Checklist for the emulator. These are also inferences.
- Profiles: 800x480 (default), 1024x600, 1280x800, 1024x768, portrait 480x800.
- Auth modes: None; VNC auth with full and view-only passwords (8-char truncation); lockout after N=5 failures for T=10–20 s per IP; optional Tight security type.
- Protocol: selectable RFB 3.3 (Qt/B&R-like) or 3.8; selectable encodings (Raw-only vs Raw/Hextile/ZRLE); native 16-bit RGB565 or 32-bit; honour or ignore SetPixelFormat (for fault testing).
- Sessions: max clients 1/3/N; policy refuse / evict-oldest / evict-on-non-shared; "exit after first disconnect" (x11vnc `-once`) fault mode; interlock token with timeout; optional idle disconnect.
- Rendering and timing: optional "VNC connected" status icon and connected-client counter; refresh delay 0–1000 ms; momentary buttons that need a minimum hold time; a PLC-scan model that can miss sub-scan press/release pairs.

### Gaps
- The real HMI's vendor, model, RFB version string and security list are not yet known. A one-shot probe (read ProtocolVersion, offer 3.8, list security types, read ServerInit name/size/pixel format) against the user's panel would settle which of the profiles above applies.
