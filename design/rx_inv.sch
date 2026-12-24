v {xschem version=3.1.0 file_version=1.2}

}
G {}
K {}
V {}
S {}
E {}
T {rx_inv -- CMOS inverter: the slicer's gain stage to a rail-to-rail output} 0 -140 0 0 0.3 0.3 {layer=15}
C {devices/ipin.sym} -100 0 0 0 {name=p_in lab=in}
C {devices/iopin.sym} 0 -70 0 0 {name=p_avdd lab=avdd}
C {devices/iopin.sym} 100 0 0 0 {name=p_out lab=out}
C {devices/iopin.sym} 0 70 0 0 {name=p_vss lab=vss}
C {symbols/nfet_03v3.sym} 240 40 0 0 {name=MN
L=0.28u
W=2u
nf=1
m=1
model=nfet_03v3
spiceprefix=X
}
N 220 40 190 40 {
lab=in}
C {devices/lab_pin.sym} 190 40 0 0 {name=p0 sig_type=std_logic lab=in}
N 260 10 260 -20 {
lab=out}
C {devices/lab_pin.sym} 260 -20 0 0 {name=p1 sig_type=std_logic lab=out}
N 260 70 260 100 {
lab=vss}
C {devices/lab_pin.sym} 260 100 0 0 {name=p2 sig_type=std_logic lab=vss}
N 260 40 290 40 {
lab=vss}
C {devices/lab_pin.sym} 290 40 0 0 {name=p3 sig_type=std_logic lab=vss}
C {symbols/pfet_03v3.sym} 240 220 0 0 {name=MP
L=0.28u
W=6u
nf=1
m=1
model=pfet_03v3
spiceprefix=X
}
N 220 220 190 220 {
lab=in}
C {devices/lab_pin.sym} 190 220 0 0 {name=p0 sig_type=std_logic lab=in}
N 260 190 260 160 {
lab=avdd}
C {devices/lab_pin.sym} 260 160 0 0 {name=p1 sig_type=std_logic lab=avdd}
N 260 250 260 280 {
lab=out}
C {devices/lab_pin.sym} 260 280 0 0 {name=p2 sig_type=std_logic lab=out}
N 260 220 290 220 {
lab=avdd}
C {devices/lab_pin.sym} 290 220 0 0 {name=p3 sig_type=std_logic lab=avdd}
