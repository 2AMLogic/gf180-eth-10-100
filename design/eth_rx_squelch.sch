v {xschem version=3.1.0 file_version=1.2}

}
G {}
K {}
V {}
S {}
E {}
T {eth_rx_squelch -- 10BASE-T receive comparator with squelch (spec row 19, DR-0001 D9; issue #66)} 0 -260 0 0 0.3 0.3 {layer=15}
T {pos: v(rxp)-v(rxn) > +Vth.  neg: v(rxp)-v(rxn) < -Vth.  dat: v(rxp)-v(rxn) > +Vz (idle reads low).} 0 -230 0 0 0.3 0.3 {layer=15}
T {Vth = AVDD - v(vth) and Vz = AVDD - v(vz), taps of one resistor string (8 and 1 of 64 units).} 0 -200 0 0 0.3 0.3 {layer=15}
T {vth / vz are ports so a bench can probe them, and short the squelch (vth to vz) as a negative control.} 0 -170 0 0 0.3 0.3 {layer=15}
T {Qualification is digital: rtl/eth_10baset_squelch.v.} 0 -140 0 0 0.3 0.3 {layer=15}
C {devices/iopin.sym} 0 0 0 0 {name=p_rxp lab=rxp}
C {devices/iopin.sym} 0 40 0 0 {name=p_rxn lab=rxn}
C {devices/iopin.sym} 0 80 0 0 {name=p_avdd lab=avdd}
C {devices/iopin.sym} 0 120 0 0 {name=p_vss lab=vss}
C {devices/iopin.sym} 0 160 0 0 {name=p_vth lab=vth}
C {devices/iopin.sym} 0 200 0 0 {name=p_vz lab=vz}
C {devices/opin.sym} 0 240 0 0 {name=p_pos lab=pos}
C {devices/opin.sym} 0 280 0 0 {name=p_neg lab=neg}
C {devices/opin.sym} 0 320 0 0 {name=p_dat lab=dat}
C {symbols/ppolyf_u.sym} 400 100 0 0 {name=RZ
model=ppolyf_u
spiceprefix=X
W=1u
L=2u
m=1
}
N 400 70 400 40 {
lab=avdd}
C {devices/lab_pin.sym} 400 40 0 0 {name=p_P sig_type=std_logic lab=avdd}
N 400 130 400 160 {
lab=vz}
C {devices/lab_pin.sym} 400 160 0 0 {name=p_M sig_type=std_logic lab=vz}
N 380 100 350 100 {
lab=avdd}
C {devices/lab_pin.sym} 350 100 0 0 {name=p_B sig_type=std_logic lab=avdd}
C {symbols/ppolyf_u.sym} 600 100 0 0 {name=RTH
model=ppolyf_u
spiceprefix=X
W=1u
L=14u
m=1
}
N 600 70 600 40 {
lab=vz}
C {devices/lab_pin.sym} 600 40 0 0 {name=p_P sig_type=std_logic lab=vz}
N 600 130 600 160 {
lab=vth}
C {devices/lab_pin.sym} 600 160 0 0 {name=p_M sig_type=std_logic lab=vth}
N 580 100 550 100 {
lab=avdd}
C {devices/lab_pin.sym} 550 100 0 0 {name=p_B sig_type=std_logic lab=avdd}
C {symbols/ppolyf_u.sym} 800 100 0 0 {name=RB
model=ppolyf_u
spiceprefix=X
W=1u
L=112u
m=1
}
N 800 70 800 40 {
lab=vth}
C {devices/lab_pin.sym} 800 40 0 0 {name=p_P sig_type=std_logic lab=vth}
N 800 130 800 160 {
lab=vss}
C {devices/lab_pin.sym} 800 160 0 0 {name=p_M sig_type=std_logic lab=vss}
N 780 100 750 100 {
lab=avdd}
C {devices/lab_pin.sym} 750 100 0 0 {name=p_B sig_type=std_logic lab=avdd}
C {sq_cmp.sym} 1200 100 0 0 {name=XPOS

}
N 1080 10 1050 -20 {
lab=rxn}
C {devices/lab_pin.sym} 1050 -20 0 0 {name=p0 sig_type=std_logic lab=rxn}
N 1080 70 1050 40 {
lab=rxp}
C {devices/lab_pin.sym} 1050 40 0 0 {name=p1 sig_type=std_logic lab=rxp}
N 1080 130 1050 160 {
lab=vth}
C {devices/lab_pin.sym} 1050 160 0 0 {name=p2 sig_type=std_logic lab=vth}
N 1080 190 1050 220 {
lab=avdd}
C {devices/lab_pin.sym} 1050 220 0 0 {name=p3 sig_type=std_logic lab=avdd}
N 1200 -50 1200 -80 {
lab=avdd}
C {devices/lab_pin.sym} 1200 -80 0 0 {name=p4 sig_type=std_logic lab=avdd}
N 1320 100 1350 100 {
lab=pos}
C {devices/lab_pin.sym} 1350 100 0 0 {name=p5 sig_type=std_logic lab=pos}
N 1200 250 1200 280 {
lab=vss}
C {devices/lab_pin.sym} 1200 280 0 0 {name=p6 sig_type=std_logic lab=vss}
C {sq_cmp.sym} 1600 100 0 0 {name=XNEG

}
N 1480 10 1450 -20 {
lab=rxp}
C {devices/lab_pin.sym} 1450 -20 0 0 {name=p0 sig_type=std_logic lab=rxp}
N 1480 70 1450 40 {
lab=rxn}
C {devices/lab_pin.sym} 1450 40 0 0 {name=p1 sig_type=std_logic lab=rxn}
N 1480 130 1450 160 {
lab=vth}
C {devices/lab_pin.sym} 1450 160 0 0 {name=p2 sig_type=std_logic lab=vth}
N 1480 190 1450 220 {
lab=avdd}
C {devices/lab_pin.sym} 1450 220 0 0 {name=p3 sig_type=std_logic lab=avdd}
N 1600 -50 1600 -80 {
lab=avdd}
C {devices/lab_pin.sym} 1600 -80 0 0 {name=p4 sig_type=std_logic lab=avdd}
N 1720 100 1750 100 {
lab=neg}
C {devices/lab_pin.sym} 1750 100 0 0 {name=p5 sig_type=std_logic lab=neg}
N 1600 250 1600 280 {
lab=vss}
C {devices/lab_pin.sym} 1600 280 0 0 {name=p6 sig_type=std_logic lab=vss}
C {sq_cmp.sym} 2000 100 0 0 {name=XDAT

}
N 1880 10 1850 -20 {
lab=rxn}
C {devices/lab_pin.sym} 1850 -20 0 0 {name=p0 sig_type=std_logic lab=rxn}
N 1880 70 1850 40 {
lab=rxp}
C {devices/lab_pin.sym} 1850 40 0 0 {name=p1 sig_type=std_logic lab=rxp}
N 1880 130 1850 160 {
lab=vz}
C {devices/lab_pin.sym} 1850 160 0 0 {name=p2 sig_type=std_logic lab=vz}
N 1880 190 1850 220 {
lab=avdd}
C {devices/lab_pin.sym} 1850 220 0 0 {name=p3 sig_type=std_logic lab=avdd}
N 2000 -50 2000 -80 {
lab=avdd}
C {devices/lab_pin.sym} 2000 -80 0 0 {name=p4 sig_type=std_logic lab=avdd}
N 2120 100 2150 100 {
lab=dat}
C {devices/lab_pin.sym} 2150 100 0 0 {name=p5 sig_type=std_logic lab=dat}
N 2000 250 2000 280 {
lab=vss}
C {devices/lab_pin.sym} 2000 280 0 0 {name=p6 sig_type=std_logic lab=vss}
