v {xschem version=3.1.0 file_version=1.2}

}
G {}
K {}
V {}
S {}
E {}
T {txdrv_bit -- one trim bit: cnt unit nfet_06v0 sinks (gates at vb) selected by b} 0 -140 0 0 0.3 0.3 {layer=15}
T {b=1: Mpass/Mpassp connect vb to the bank gate.  b=0: Mpd pulls it to vss (the sinks carry no current).} 0 -110 0 0 0.3 0.3 {layer=15}
T {Rb slows the static control edge so it does not couple onto the small bank gate (issue #144).} 0 -62 0 0 0.3 0.3 {layer=15}
T {The bank current is cnt x the reference-diode current: a ratio, not an absolute value.} 0 -85 0 0 0.3 0.3 {layer=15}
C {devices/iopin.sym} -100 30 0 0 {name=p_vb lab=vb}
C {devices/ipin.sym} -100 0 0 0 {name=p_b lab=b}
C {devices/ipin.sym} 0 -70 0 0 {name=p_avdd lab=avdd}
C {devices/iopin.sym} 100 0 0 0 {name=p_d lab=d}
C {devices/ipin.sym} 0 70 0 0 {name=p_vss lab=vss}
C {symbols/nfet_06v0.sym} 240 40 0 0 {name=Mbank
L=l
W=w
nf=1
m=cnt
model=nfet_06v0
spiceprefix=X
}
N 220 40 190 40 {
lab=g}
C {devices/lab_pin.sym} 190 40 0 0 {name=p0 sig_type=std_logic lab=g}
N 260 10 260 -20 {
lab=d}
C {devices/lab_pin.sym} 260 -20 0 0 {name=p1 sig_type=std_logic lab=d}
N 260 70 260 100 {
lab=vss}
C {devices/lab_pin.sym} 260 100 0 0 {name=p2 sig_type=std_logic lab=vss}
N 260 40 290 40 {
lab=vss}
C {devices/lab_pin.sym} 290 40 0 0 {name=p3 sig_type=std_logic lab=vss}
C {symbols/ppolyf_u_1k_6p0.sym} 240 110 0 0 {name=Rb
model=ppolyf_u_1k_6p0
spiceprefix=X
W=2u
L=4u
m=1
}
N 240 80 240 50 {
lab=b}
C {devices/lab_pin.sym} 240 50 0 0 {name=pP sig_type=std_logic lab=b}
N 240 140 240 170 {
lab=bi}
C {devices/lab_pin.sym} 240 170 0 0 {name=pM sig_type=std_logic lab=bi}
N 220 110 190 110 {
lab=vss}
C {devices/lab_pin.sym} 190 110 0 0 {name=pB sig_type=std_logic lab=vss}
C {symbols/nfet_06v0.sym} 240 220 0 0 {name=Mpass
L=0.7u
W=pw
nf=1
m=pm
model=nfet_06v0
spiceprefix=X
}
N 220 220 190 220 {
lab=bi}
C {devices/lab_pin.sym} 190 220 0 0 {name=p0 sig_type=std_logic lab=bi}
N 260 190 260 160 {
lab=g}
C {devices/lab_pin.sym} 260 160 0 0 {name=p1 sig_type=std_logic lab=g}
N 260 250 260 280 {
lab=vb}
C {devices/lab_pin.sym} 260 280 0 0 {name=p2 sig_type=std_logic lab=vb}
N 260 220 290 220 {
lab=vss}
C {devices/lab_pin.sym} 290 220 0 0 {name=p3 sig_type=std_logic lab=vss}
C {symbols/pfet_06v0.sym} 680 220 0 0 {name=Mpassp
L=0.55u
W=pw
nf=1
m=pm
model=pfet_06v0
spiceprefix=X
}
N 660 220 630 220 {
lab=bn}
C {devices/lab_pin.sym} 630 220 0 0 {name=p0 sig_type=std_logic lab=bn}
N 700 190 700 160 {
lab=vb}
C {devices/lab_pin.sym} 700 160 0 0 {name=p1 sig_type=std_logic lab=vb}
N 700 250 700 280 {
lab=g}
C {devices/lab_pin.sym} 700 280 0 0 {name=p2 sig_type=std_logic lab=g}
N 700 220 730 220 {
lab=avdd}
C {devices/lab_pin.sym} 730 220 0 0 {name=p3 sig_type=std_logic lab=avdd}
C {symbols/nfet_06v0.sym} 240 360 0 0 {name=Mpd
L=0.7u
W=10u
nf=1
m=1
model=nfet_06v0
spiceprefix=X
}
N 220 360 190 360 {
lab=bn}
C {devices/lab_pin.sym} 190 360 0 0 {name=p0 sig_type=std_logic lab=bn}
N 260 330 260 300 {
lab=g}
C {devices/lab_pin.sym} 260 300 0 0 {name=p1 sig_type=std_logic lab=g}
N 260 390 260 420 {
lab=vss}
C {devices/lab_pin.sym} 260 420 0 0 {name=p2 sig_type=std_logic lab=vss}
N 260 360 290 360 {
lab=vss}
C {devices/lab_pin.sym} 290 360 0 0 {name=p3 sig_type=std_logic lab=vss}
C {symbols/pfet_06v0.sym} 480 220 0 0 {name=MPbn
L=0.55u
W=8u
nf=1
m=1
model=pfet_06v0
spiceprefix=X
}
N 460 220 430 220 {
lab=b}
C {devices/lab_pin.sym} 430 220 0 0 {name=p0 sig_type=std_logic lab=b}
N 500 190 500 160 {
lab=avdd}
C {devices/lab_pin.sym} 500 160 0 0 {name=p1 sig_type=std_logic lab=avdd}
N 500 250 500 280 {
lab=bn}
C {devices/lab_pin.sym} 500 280 0 0 {name=p2 sig_type=std_logic lab=bn}
N 500 220 530 220 {
lab=avdd}
C {devices/lab_pin.sym} 530 220 0 0 {name=p3 sig_type=std_logic lab=avdd}
C {symbols/nfet_06v0.sym} 480 360 0 0 {name=MNbn
L=0.7u
W=8u
nf=1
m=1
model=nfet_06v0
spiceprefix=X
}
N 460 360 430 360 {
lab=b}
C {devices/lab_pin.sym} 430 360 0 0 {name=p0 sig_type=std_logic lab=b}
N 500 330 500 300 {
lab=bn}
C {devices/lab_pin.sym} 500 300 0 0 {name=p1 sig_type=std_logic lab=bn}
N 500 390 500 420 {
lab=vss}
C {devices/lab_pin.sym} 500 420 0 0 {name=p2 sig_type=std_logic lab=vss}
N 500 360 530 360 {
lab=vss}
C {devices/lab_pin.sym} 530 360 0 0 {name=p3 sig_type=std_logic lab=vss}
