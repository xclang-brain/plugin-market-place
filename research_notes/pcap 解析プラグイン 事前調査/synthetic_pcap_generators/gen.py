import sys
from scapy.all import *
out=sys.argv[1]
C,S="10.0.0.2","10.0.0.1"; cm,sm="02:00:00:00:00:02","02:00:00:00:00:01"
def c2s(p,t): p=Ether(src=cm,dst=sm)/IP(src=C,dst=S,id=1)/p; p.time=t; return p
def s2c(p,t): p=Ether(src=sm,dst=cm)/IP(src=S,dst=C,id=1)/p; p.time=t; return p
T=1700000000.0
# 1 retransmission + dup acks + fast retx
pk=[]; sp=40000
pk+=[c2s(TCP(sport=sp,dport=80,flags="S",seq=1000,window=64240,options=[("MSS",1460)]),T),
     s2c(TCP(sport=80,dport=sp,flags="SA",seq=5000,ack=1001,window=65535,options=[("MSS",1460)]),T+0.010),
     c2s(TCP(sport=sp,dport=80,flags="A",seq=1001,ack=5001,window=64240),T+0.0101),
     c2s(TCP(sport=sp,dport=80,flags="PA",seq=1001,ack=5001,window=64240)/(b"A"*100),T+0.02),
     # RTO retransmission of same data 300ms later
     c2s(TCP(sport=sp,dport=80,flags="PA",seq=1001,ack=5001,window=64240)/(b"A"*100),T+0.32),
     s2c(TCP(sport=80,dport=sp,flags="A",seq=5001,ack=1101,window=65535),T+0.33),
     c2s(TCP(sport=sp,dport=80,flags="R",seq=1101,window=0),T+0.5)]
wrpcap(out+"/tcp_retx_rst.pcap",pk)
# 2 SYN retries no answer
pk=[c2s(TCP(sport=40001,dport=443,flags="S",seq=1,window=64240),T+d) for d in (0,1,3,7)]
wrpcap(out+"/syn_noresp.pcap",pk)
# 3 refused
pk=[c2s(TCP(sport=40002,dport=81,flags="S",seq=1,window=64240),T), s2c(TCP(sport=81,dport=40002,flags="RA",seq=0,ack=2,window=0),T+0.001)]
wrpcap(out+"/refused.pcap",pk)
# 4 zero window
sp=40003
pk=[c2s(TCP(sport=sp,dport=80,flags="S",seq=1000,window=64240),T),
    s2c(TCP(sport=80,dport=sp,flags="SA",seq=5000,ack=1001,window=1000),T+0.01),
    c2s(TCP(sport=sp,dport=80,flags="A",seq=1001,ack=5001,window=64240),T+0.011),
    c2s(TCP(sport=sp,dport=80,flags="PA",seq=1001,ack=5001,window=64240)/(b"B"*1000),T+0.02),
    s2c(TCP(sport=80,dport=sp,flags="A",seq=5001,ack=2001,window=0),T+0.03),
    c2s(TCP(sport=sp,dport=80,flags="A",seq=2001,ack=5001,window=64240)/b"B",T+0.5),
    s2c(TCP(sport=80,dport=sp,flags="A",seq=5001,ack=2001,window=0),T+0.501),
    s2c(TCP(sport=80,dport=sp,flags="A",seq=5001,ack=2001,window=1000),T+2.0)]
wrpcap(out+"/zerowin.pcap",pk)
# 5 DNS NXDOMAIN + timeout
pk=[c2s(UDP(sport=5000,dport=53)/DNS(id=1,rd=1,qd=DNSQR(qname="nope.example.")),T),
    s2c(UDP(sport=53,dport=5000)/DNS(id=1,qr=1,rd=1,ra=1,rcode=3,qd=DNSQR(qname="nope.example.")),T+0.25),
    c2s(UDP(sport=5001,dport=53)/DNS(id=2,rd=1,qd=DNSQR(qname="lost.example.")),T+1),
    c2s(UDP(sport=5001,dport=53)/DNS(id=2,rd=1,qd=DNSQR(qname="lost.example.")),T+2)]
wrpcap(out+"/dns.pcap",pk)
# 6 TLS alert handshake_failure after minimal ClientHello
load_layer("tls")
sp=40004
ch=bytes(TLS(msg=[TLSClientHello(version=0x0303,ciphers=[0x002f],ext=[TLS_Ext_ServerName(servernames=[ServerName(servername=b"dev.example")])])]))
al=bytes.fromhex("15030300020228")
pk=[c2s(TCP(sport=sp,dport=443,flags="S",seq=1000,window=64240),T),
    s2c(TCP(sport=443,dport=sp,flags="SA",seq=5000,ack=1001,window=65535),T+0.01),
    c2s(TCP(sport=sp,dport=443,flags="A",seq=1001,ack=5001,window=64240),T+0.011),
    c2s(TCP(sport=sp,dport=443,flags="PA",seq=1001,ack=5001,window=64240)/ch,T+0.02),
    s2c(TCP(sport=443,dport=sp,flags="PA",seq=5001,ack=1001+len(ch),window=65535)/al,T+0.03),
    s2c(TCP(sport=443,dport=sp,flags="FA",seq=5001+len(al),ack=1001+len(ch),window=65535),T+0.031)]
wrpcap(out+"/tls_alert.pcap",pk)
# 7 periodic custom UDP w/ one missed cycle
pk=[c2s(UDP(sport=6000,dport=6000)/bytes([0xA5,i,0,0]),T+0.1*i) for i in range(20) if i!=12]
wrpcap(out+"/periodic.pcap",pk)
