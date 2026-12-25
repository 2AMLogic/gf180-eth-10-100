v {xschem version=3.1.0 file_version=1.2}

}
G {}
K {}
V {}
S {}
E {}
T {sq_cmp -- one pin comparator: 6 V signal pair (MSP/MSN) against a matched 6 V reference pair (MRP/MRN)} 0 -200 0 0 0.3 0.3 {layer=15}
T {Shared drains oa / ob on resistors to avdd, then a 3.3 V differential stage (MA/MB) and rx_inv.} 0 -170 0 0 0.3 0.3 {layer=15}
T {Ideal tail current sources (bias-generator placeholder). out is high while v(inp)-v(inn) < v(refp)-v(refn).} 0 -140 0 0 0.3 0.3 {layer=15}
C {devices/ipin.sym} -120 -90 0 0 {name=p_inp lab=inp}
C {devices/ipin.sym} -120 -30 0 0 {name=p_inn lab=inn}
C {devices/ipin.sym} -120 30 0 0 {name=p_refp lab=refp}
C {devices/ipin.sym} -120 90 0 0 {name=p_refn lab=refn}
C {devices/iopin.sym} 0 -150 0 0 {name=p_avdd lab=avdd}
C {devices/opin.sym} 120 0 0 0 {name=p_out lab=out}
C {devices/iopin.sym} 0 150 0 0 {name=p_vss lab=vss}
C {symbols/nfet_06v0.sym} 240 40 0 0 {name=MSP
L=1u
W=8u
nf=1
m=1
model=nfet_06v0
spiceprefix=X
}
N 220 40 190 40 {
lab=inp}
C {devices/lab_pin.sym} 190 40 0 0 {name=p0 sig_type=std_logic lab=inp}
N 260 10 260 -20 {
lab=oa}
C {devices/lab_pin.sym} 260 -20 0 0 {name=p1 sig_type=std_logic lab=oa}
N 260 70 260 100 {
lab=ns}
C {devices/lab_pin.sym} 260 100 0 0 {name=p2 sig_type=std_logic lab=ns}
N 260 40 290 40 {
lab=vss}
C {devices/lab_pin.sym} 290 40 0 0 {name=p3 sig_type=std_logic lab=vss}
C {symbols/nfet_06v0.sym} 440 40 0 0 {name=MSN
L=1u
W=8u
nf=1
m=1
model=nfet_06v0
spiceprefix=X
}
N 420 40 390 40 {
lab=inn}
C {devices/lab_pin.sym} 390 40 0 0 {name=p0 sig_type=std_logic lab=inn}
N 460 10 460 -20 {
lab=ob}
C {devices/lab_pin.sym} 460 -20 0 0 {name=p1 sig_type=std_logic lab=ob}
N 460 70 460 100 {
lab=ns}
C {devices/lab_pin.sym} 460 100 0 0 {name=p2 sig_type=std_logic lab=ns}
N 460 40 490 40 {
lab=vss}
C {devices/lab_pin.sym} 490 40 0 0 {name=p3 sig_type=std_logic lab=vss}
C {devices/isource.sym} 340 240 0 0 {name=ISP
value=100u
}
N 340 210 340 180 {
lab=ns}
C {devices/lab_pin.sym} 340 180 0 0 {name=p_ns sig_type=std_logic lab=ns}
N 340 270 340 300 {
lab=vss}
C {devices/lab_pin.sym} 340 300 0 0 {name=p_vss sig_type=std_logic lab=vss}
C {symbols/nfet_06v0.sym} 700 40 0 0 {name=MRP
L=1u
W=8u
nf=1
m=1
model=nfet_06v0
spiceprefix=X
}
N 680 40 650 40 {
lab=refp}
C {devices/lab_pin.sym} 650 40 0 0 {name=p0 sig_type=std_logic lab=refp}
N 720 10 720 -20 {
lab=ob}
C {devices/lab_pin.sym} 720 -20 0 0 {name=p1 sig_type=std_logic lab=ob}
N 720 70 720 100 {
lab=nr}
C {devices/lab_pin.sym} 720 100 0 0 {name=p2 sig_type=std_logic lab=nr}
N 720 40 750 40 {
lab=vss}
C {devices/lab_pin.sym} 750 40 0 0 {name=p3 sig_type=std_logic lab=vss}
C {symbols/nfet_06v0.sym} 900 40 0 0 {name=MRN
L=1u
W=8u
nf=1
m=1
model=nfet_06v0
spiceprefix=X
}
N 880 40 850 40 {
lab=refn}
C {devices/lab_pin.sym} 850 40 0 0 {name=p0 sig_type=std_logic lab=refn}
N 920 10 920 -20 {
lab=oa}
C {devices/lab_pin.sym} 920 -20 0 0 {name=p1 sig_type=std_logic lab=oa}
N 920 70 920 100 {
lab=nr}
C {devices/lab_pin.sym} 920 100 0 0 {name=p2 sig_type=std_logic lab=nr}
N 920 40 950 40 {
lab=vss}
C {devices/lab_pin.sym} 950 40 0 0 {name=p3 sig_type=std_logic lab=vss}
C {devices/isource.sym} 800 240 0 0 {name=IRP
value=100u
}
N 800 210 800 180 {
lab=nr}
C {devices/lab_pin.sym} 800 180 0 0 {name=p_nr sig_type=std_logic lab=nr}
N 800 270 800 300 {
lab=vss}
C {devices/lab_pin.sym} 800 300 0 0 {name=p_vss sig_type=std_logic lab=vss}
C {symbols/ppolyf_u.sym} 1100 40 0 0 {name=RDA
model=ppolyf_u
spiceprefix=X
W=1u
L=18u
m=1
}
N 1100 10 1100 -20 {
lab=avdd}
C {devices/lab_pin.sym} 1100 -20 0 0 {name=p_P sig_type=std_logic lab=avdd}
N 1100 70 1100 100 {
lab=oa}
C {devices/lab_pin.sym} 1100 100 0 0 {name=p_M sig_type=std_logic lab=oa}
N 1080 40 1050 40 {
lab=avdd}
C {devices/lab_pin.sym} 1050 40 0 0 {name=p_B sig_type=std_logic lab=avdd}
C {symbols/ppolyf_u.sym} 1260 40 0 0 {name=RDB
model=ppolyf_u
spiceprefix=X
W=1u
L=18u
m=1
}
N 1260 10 1260 -20 {
lab=avdd}
C {devices/lab_pin.sym} 1260 -20 0 0 {name=p_P sig_type=std_logic lab=avdd}
N 1260 70 1260 100 {
lab=ob}
C {devices/lab_pin.sym} 1260 100 0 0 {name=p_M sig_type=std_logic lab=ob}
N 1240 40 1210 40 {
lab=avdd}
C {devices/lab_pin.sym} 1210 40 0 0 {name=p_B sig_type=std_logic lab=avdd}
C {symbols/nfet_03v3.sym} 1460 40 0 0 {name=MA
L=0.5u
W=20u
nf=1
m=1
model=nfet_03v3
spiceprefix=X
}
N 1440 40 1410 40 {
lab=ob}
C {devices/lab_pin.sym} 1410 40 0 0 {name=p0 sig_type=std_logic lab=ob}
N 1480 10 1480 -20 {
lab=x}
C {devices/lab_pin.sym} 1480 -20 0 0 {name=p1 sig_type=std_logic lab=x}
N 1480 70 1480 100 {
lab=nt}
C {devices/lab_pin.sym} 1480 100 0 0 {name=p2 sig_type=std_logic lab=nt}
N 1480 40 1510 40 {
lab=vss}
C {devices/lab_pin.sym} 1510 40 0 0 {name=p3 sig_type=std_logic lab=vss}
C {symbols/nfet_03v3.sym} 1660 40 0 0 {name=MB
L=0.5u
W=20u
nf=1
m=1
model=nfet_03v3
spiceprefix=X
}
N 1640 40 1610 40 {
lab=oa}
C {devices/lab_pin.sym} 1610 40 0 0 {name=p0 sig_type=std_logic lab=oa}
N 1680 10 1680 -20 {
lab=w}
C {devices/lab_pin.sym} 1680 -20 0 0 {name=p1 sig_type=std_logic lab=w}
N 1680 70 1680 100 {
lab=nt}
C {devices/lab_pin.sym} 1680 100 0 0 {name=p2 sig_type=std_logic lab=nt}
N 1680 40 1710 40 {
lab=vss}
C {devices/lab_pin.sym} 1710 40 0 0 {name=p3 sig_type=std_logic lab=vss}
C {devices/isource.sym} 1560 240 0 0 {name=IS2
value=100u
}
N 1560 210 1560 180 {
lab=nt}
C {devices/lab_pin.sym} 1560 180 0 0 {name=p_nt sig_type=std_logic lab=nt}
N 1560 270 1560 300 {
lab=vss}
C {devices/lab_pin.sym} 1560 300 0 0 {name=p_vss sig_type=std_logic lab=vss}
C {symbols/pfet_03v3.sym} 1860 40 0 0 {name=MPA
L=0.5u
W=20u
nf=1
m=1
model=pfet_03v3
spiceprefix=X
}
N 1840 40 1810 40 {
lab=x}
C {devices/lab_pin.sym} 1810 40 0 0 {name=p0 sig_type=std_logic lab=x}
N 1880 10 1880 -20 {
lab=avdd}
C {devices/lab_pin.sym} 1880 -20 0 0 {name=p1 sig_type=std_logic lab=avdd}
N 1880 70 1880 100 {
lab=x}
C {devices/lab_pin.sym} 1880 100 0 0 {name=p2 sig_type=std_logic lab=x}
N 1880 40 1910 40 {
lab=avdd}
C {devices/lab_pin.sym} 1910 40 0 0 {name=p3 sig_type=std_logic lab=avdd}
C {symbols/pfet_03v3.sym} 2060 40 0 0 {name=MPB
L=0.5u
W=20u
nf=1
m=1
model=pfet_03v3
spiceprefix=X
}
N 2040 40 2010 40 {
lab=w}
C {devices/lab_pin.sym} 2010 40 0 0 {name=p0 sig_type=std_logic lab=w}
N 2080 10 2080 -20 {
lab=avdd}
C {devices/lab_pin.sym} 2080 -20 0 0 {name=p1 sig_type=std_logic lab=avdd}
N 2080 70 2080 100 {
lab=w}
C {devices/lab_pin.sym} 2080 100 0 0 {name=p2 sig_type=std_logic lab=w}
N 2080 40 2110 40 {
lab=avdd}
C {devices/lab_pin.sym} 2110 40 0 0 {name=p3 sig_type=std_logic lab=avdd}
C {symbols/pfet_03v3.sym} 2260 40 0 0 {name=MPAO
L=0.5u
W=20u
nf=1
m=1
model=pfet_03v3
spiceprefix=X
}
N 2240 40 2210 40 {
lab=x}
C {devices/lab_pin.sym} 2210 40 0 0 {name=p0 sig_type=std_logic lab=x}
N 2280 10 2280 -20 {
lab=avdd}
C {devices/lab_pin.sym} 2280 -20 0 0 {name=p1 sig_type=std_logic lab=avdd}
N 2280 70 2280 100 {
lab=y}
C {devices/lab_pin.sym} 2280 100 0 0 {name=p2 sig_type=std_logic lab=y}
N 2280 40 2310 40 {
lab=avdd}
C {devices/lab_pin.sym} 2310 40 0 0 {name=p3 sig_type=std_logic lab=avdd}
C {symbols/pfet_03v3.sym} 2460 40 0 0 {name=MPBO
L=0.5u
W=20u
nf=1
m=1
model=pfet_03v3
spiceprefix=X
}
N 2440 40 2410 40 {
lab=w}
C {devices/lab_pin.sym} 2410 40 0 0 {name=p0 sig_type=std_logic lab=w}
N 2480 10 2480 -20 {
lab=avdd}
C {devices/lab_pin.sym} 2480 -20 0 0 {name=p1 sig_type=std_logic lab=avdd}
N 2480 70 2480 100 {
lab=v}
C {devices/lab_pin.sym} 2480 100 0 0 {name=p2 sig_type=std_logic lab=v}
N 2480 40 2510 40 {
lab=avdd}
C {devices/lab_pin.sym} 2510 40 0 0 {name=p3 sig_type=std_logic lab=avdd}
C {symbols/nfet_03v3.sym} 2460 240 0 0 {name=MND
L=0.5u
W=8u
nf=1
m=1
model=nfet_03v3
spiceprefix=X
}
N 2440 240 2410 240 {
lab=v}
C {devices/lab_pin.sym} 2410 240 0 0 {name=p0 sig_type=std_logic lab=v}
N 2480 210 2480 180 {
lab=v}
C {devices/lab_pin.sym} 2480 180 0 0 {name=p1 sig_type=std_logic lab=v}
N 2480 270 2480 300 {
lab=vss}
C {devices/lab_pin.sym} 2480 300 0 0 {name=p2 sig_type=std_logic lab=vss}
N 2480 240 2510 240 {
lab=vss}
C {devices/lab_pin.sym} 2510 240 0 0 {name=p3 sig_type=std_logic lab=vss}
C {symbols/nfet_03v3.sym} 2260 240 0 0 {name=MNO
L=0.5u
W=8u
nf=1
m=1
model=nfet_03v3
spiceprefix=X
}
N 2240 240 2210 240 {
lab=v}
C {devices/lab_pin.sym} 2210 240 0 0 {name=p0 sig_type=std_logic lab=v}
N 2280 210 2280 180 {
lab=y}
C {devices/lab_pin.sym} 2280 180 0 0 {name=p1 sig_type=std_logic lab=y}
N 2280 270 2280 300 {
lab=vss}
C {devices/lab_pin.sym} 2280 300 0 0 {name=p2 sig_type=std_logic lab=vss}
N 2280 240 2310 240 {
lab=vss}
C {devices/lab_pin.sym} 2310 240 0 0 {name=p3 sig_type=std_logic lab=vss}
C {rx_inv.sym} 2740 40 0 0 {name=XI

}
N 2640 40 2610 40 {
lab=y}
C {devices/lab_pin.sym} 2610 40 0 0 {name=p0 sig_type=std_logic lab=y}
N 2740 -30 2740 -60 {
lab=avdd}
C {devices/lab_pin.sym} 2740 -60 0 0 {name=p1 sig_type=std_logic lab=avdd}
N 2840 40 2870 40 {
lab=out}
C {devices/lab_pin.sym} 2870 40 0 0 {name=p2 sig_type=std_logic lab=out}
N 2740 110 2740 140 {
lab=vss}
C {devices/lab_pin.sym} 2740 140 0 0 {name=p3 sig_type=std_logic lab=vss}
