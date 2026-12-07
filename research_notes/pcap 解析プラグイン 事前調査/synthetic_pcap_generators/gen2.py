import sys,struct
from scapy.all import *
from scapy.layers.can import CAN
from scapy.contrib.mqtt import *
out=sys.argv[1]
C,S="10.0.0.2","10.0.0.1"; cm,sm="02:00:00:00:00:02","02:00:00:00:00:01"
def c2s(p,t): p=Ether(src=cm,dst=sm)/IP(src=C,dst=S,id=1)/p; p.time=t; return p
def s2c(p,t): p=Ether(src=sm,dst=cm)/IP(src=S,dst=C,id=1)/p; p.time=t; return p
T=1700000000.0
# fast retransmit: server sends seg1, seg2(lost, not in capture), seg3, seg4, seg5 ; client dupacks x3; server fast retx seg2
sp=41000; hs=[c2s(TCP(sport=sp,dport=80,flags="S",seq=1000,window=64240,options=[("MSS",1460),("SAckOK",b"")]),T),
 s2c(TCP(sport=80,dport=sp,flags="SA",seq=5000,ack=1001,window=65535,options=[("MSS",1460),("SAckOK",b"")]),T+0.05),
 c2s(TCP(sport=sp,dport=80,flags="A",seq=1001,ack=5001,window=64240),T+0.0501)]
req=b"GET /x HTTP/1.1\r\nHost: dev.example\r\n\r\n"
pk=hs+[c2s(TCP(sport=sp,dport=80,flags="PA",seq=1001,ack=5001,window=64240)/req,T+0.06)]
a=1001+len(req); body=b"Z"*5000; hdr=b"HTTP/1.1 500 Internal Server Error\r\nContent-Length: 5000\r\n\r\n"; data=hdr+body
segs=[data[i:i+1000] for i in range(0,len(data),1000)]
t=T+0.9
for i,sg in enumerate(segs[:5]):
    if i==1: continue
    pk.append(s2c(TCP(sport=80,dport=sp,flags="A",seq=5001+i*1000,ack=a,window=65535)/sg,t+i*0.0001))
    pk.append(c2s(TCP(sport=sp,dport=80,flags="A",seq=a,ack=5001+(1000 if i>=1 else 1000),window=64240),t+i*0.0001+0.00005))
pk.append(s2c(TCP(sport=80,dport=sp,flags="A",seq=6001,ack=a,window=65535)/segs[1],t+0.051))
pk.append(c2s(TCP(sport=sp,dport=80,flags="A",seq=a,ack=10001,window=64240),t+0.0511))
pk.append(s2c(TCP(sport=80,dport=sp,flags="PA",seq=10001,ack=a,window=65535)/segs[5],t+0.052))
wrpcap(out+"/fastretx_http500.pcap",pk)
# CAN
pk=[]
for i in range(10):
    p=CAN(identifier=0x123,length=2,data=bytes([i,0])); p.time=T+0.01*i; pk.append(p)
wrpcap(out+"/can.pcap",pk,linktype=227)
# MQTT connack refused
sp=41001
con=bytes(MQTT()/MQTTConnect(protoname="MQTT",protolevel=4,klive=60,clientId="dev1"))
ack=bytes(MQTT()/MQTTConnack(retcode=5))
pk=[c2s(TCP(sport=sp,dport=1883,flags="S",seq=1000,window=2144,options=[("MSS",536)]),T),
 s2c(TCP(sport=1883,dport=sp,flags="SA",seq=5000,ack=1001,window=65535,options=[("MSS",1460)]),T+0.002),
 c2s(TCP(sport=sp,dport=1883,flags="A",seq=1001,ack=5001,window=2144),T+0.003),
 c2s(TCP(sport=sp,dport=1883,flags="PA",seq=1001,ack=5001,window=2144)/con,T+0.004),
 s2c(TCP(sport=1883,dport=sp,flags="PA",seq=5001,ack=1001+len(con),window=65535)/ack,T+0.005)]
wrpcap(out+"/mqtt_refused.pcap",pk+pk)  # doubled = duplicate frames
