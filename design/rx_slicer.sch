v {xschem version=3.1.0 file_version=1.2}

}
G {}
K {}
V {}
S {}
E {}
T {rx_slicer -- one MLT-3 threshold: signal pair and reference pair share two drains} 0 -200 0 0 0.3 0.3 {layer=15}
T {MSP / MSN take the equalizer outputs, MRP / MRN the reference; the pfet mirror copies the oa} 0 -170 0 0 0.3 0.3 {layer=15}
T {current into ob and rx_inv restores ob. Each pair has its own tail, a mirror of the diode that} 0 -145 0 0 0.3 0.3 {layer=15}
T {sets ibn. out is high while v(inp) - v(inn) is below v(refp) - v(refn).} 0 -120 0 0 0.3 0.3 {layer=15}
C {devices/ipin.sym} -120 -90 0 0 {name=p_inp lab=inp}
C {devices/ipin.sym} -120 -30 0 0 {name=p_inn lab=inn}
C {devices/ipin.sym} -120 30 0 0 {name=p_refp lab=refp}
C {devices/ipin.sym} -120 90 0 0 {name=p_refn lab=refn}
C {devices/iopin.sym} 0 -150 0 0 {name=p_avdd lab=avdd}
C {devices/opin.sym} 120 0 0 0 {name=p_out lab=out}
C {devices/iopin.sym} 0 150 0 0 {name=p_vss lab=vss}
C {devices/ipin.sym} -120 150 0 0 {name=p_ibn lab=ibn}
C {symbols/nfet_03v3.sym} 240 40 0 0 {name=MSP
L=0.5u
W=20u
nf=1
m=1
model=nfet_03v3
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
C {symbols/nfet_03v3.sym} 440 40 0 0 {name=MSN
L=0.5u
W=20u
nf=1
m=1
model=nfet_03v3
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
C {symbols/nfet_03v3.sym} 340 240 0 0 {name=MTSP
L=1u
W=40u
nf=1
m=2
model=nfet_03v3
spiceprefix=X
}
N 320 240 290 240 {
lab=ibn}
C {devices/lab_pin.sym} 290 240 0 0 {name=p0 sig_type=std_logic lab=ibn}
N 360 210 360 180 {
lab=ns}
C {devices/lab_pin.sym} 360 180 0 0 {name=p1 sig_type=std_logic lab=ns}
N 360 270 360 300 {
lab=vss}
C {devices/lab_pin.sym} 360 300 0 0 {name=p2 sig_type=std_logic lab=vss}
N 360 240 390 240 {
lab=vss}
C {devices/lab_pin.sym} 390 240 0 0 {name=p3 sig_type=std_logic lab=vss}
C {symbols/nfet_03v3.sym} 700 40 0 0 {name=MRP
L=0.5u
W=20u
nf=1
m=1
model=nfet_03v3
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
C {symbols/nfet_03v3.sym} 900 40 0 0 {name=MRN
L=0.5u
W=20u
nf=1
m=1
model=nfet_03v3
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
C {symbols/nfet_03v3.sym} 800 240 0 0 {name=MTRP
L=1u
W=40u
nf=1
m=2
model=nfet_03v3
spiceprefix=X
}
N 780 240 750 240 {
lab=ibn}
C {devices/lab_pin.sym} 750 240 0 0 {name=p0 sig_type=std_logic lab=ibn}
N 820 210 820 180 {
lab=nr}
C {devices/lab_pin.sym} 820 180 0 0 {name=p1 sig_type=std_logic lab=nr}
N 820 270 820 300 {
lab=vss}
C {devices/lab_pin.sym} 820 300 0 0 {name=p2 sig_type=std_logic lab=vss}
N 820 240 850 240 {
lab=vss}
C {devices/lab_pin.sym} 850 240 0 0 {name=p3 sig_type=std_logic lab=vss}
C {symbols/pfet_03v3.sym} 1160 40 0 0 {name=MPM
L=1u
W=20u
nf=1
m=1
model=pfet_03v3
spiceprefix=X
}
N 1140 40 1110 40 {
lab=oa}
C {devices/lab_pin.sym} 1110 40 0 0 {name=p0 sig_type=std_logic lab=oa}
N 1180 10 1180 -20 {
lab=avdd}
C {devices/lab_pin.sym} 1180 -20 0 0 {name=p1 sig_type=std_logic lab=avdd}
N 1180 70 1180 100 {
lab=oa}
C {devices/lab_pin.sym} 1180 100 0 0 {name=p2 sig_type=std_logic lab=oa}
N 1180 40 1210 40 {
lab=avdd}
C {devices/lab_pin.sym} 1210 40 0 0 {name=p3 sig_type=std_logic lab=avdd}
C {symbols/pfet_03v3.sym} 1360 40 0 0 {name=MPO
L=1u
W=20u
nf=1
m=1
model=pfet_03v3
spiceprefix=X
}
N 1340 40 1310 40 {
lab=oa}
C {devices/lab_pin.sym} 1310 40 0 0 {name=p0 sig_type=std_logic lab=oa}
N 1380 10 1380 -20 {
lab=avdd}
C {devices/lab_pin.sym} 1380 -20 0 0 {name=p1 sig_type=std_logic lab=avdd}
N 1380 70 1380 100 {
lab=ob}
C {devices/lab_pin.sym} 1380 100 0 0 {name=p2 sig_type=std_logic lab=ob}
N 1380 40 1410 40 {
lab=avdd}
C {devices/lab_pin.sym} 1410 40 0 0 {name=p3 sig_type=std_logic lab=avdd}
C {rx_inv.sym} 1640 40 0 0 {name=XI

}
N 1540 40 1510 40 {
lab=ob}
C {devices/lab_pin.sym} 1510 40 0 0 {name=p0 sig_type=std_logic lab=ob}
N 1640 -30 1640 -60 {
lab=avdd}
C {devices/lab_pin.sym} 1640 -60 0 0 {name=p1 sig_type=std_logic lab=avdd}
N 1740 40 1770 40 {
lab=out}
C {devices/lab_pin.sym} 1770 40 0 0 {name=p2 sig_type=std_logic lab=out}
N 1640 110 1640 140 {
lab=vss}
C {devices/lab_pin.sym} 1640 140 0 0 {name=p3 sig_type=std_logic lab=vss}
