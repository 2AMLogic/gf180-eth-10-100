v {xschem version=3.1.0 file_version=1.2}

}
G {}
K {}
V {}
S {}
E {}
T {txdrv_pre -- sink-gate pre-driver with edge-rate control} 0 -200 0 0 0.3 0.3 {layer=15}
T {MP1/MP2/MN1/MN2: n1 = ~(en & x).  MPu/MPcs and MNd/MNcs form a current-starved inverter:} 0 -170 0 0 0.3 0.3 {layer=15}
T {g ramps at I_dyn / C_gate; the output current edge is set by that ramp, not by logic speed.} 0 -145 0 0 0.3 0.3 {layer=15}
T {The pull-up current is a PMOS mirror of pbn; the pull-down is the NMOS mirror of the live} 0 -120 0 0 0.3 0.3 {layer=15}
T {mode reference (vb100 or vb10), so the slew scales with the mode's reference current.} 0 -95 0 0 0.3 0.3 {layer=15}
T {MPcs / MPbn are 4800 um and MPu 4800 um (issue #132): the sink current is I_dyn / CLAMP_M} 0 -70 0 0 0.3 0.3 {layer=15}
T {per unit, so MPcs must stay in saturation at avdd - vgp to copy MNsr, the NMOS mirror of iref.} 0 -45 0 0 0.3 0.3 {layer=15}
T {MNd (10 um) limits the turn-off's initial pull to the pull-down current, matching the edges.} 0 -25 0 0 0.3 0.3 {layer=15}
T {Mclamp: CLAMP_M reference units, diode-connected: the ramp stops at the reference VGS.} 0 -5 0 0 0.3 0.3 {layer=15}
C {devices/ipin.sym} -120 60 0 0 {name=p_en lab=en}
C {devices/ipin.sym} -120 0 0 0 {name=p_x lab=x}
C {devices/ipin.sym} 0 -90 0 0 {name=p_avdd lab=avdd}
C {devices/ipin.sym} 0 90 0 0 {name=p_vss lab=vss}
C {devices/ipin.sym} 120 60 0 0 {name=p_vb100 lab=vb100}
C {devices/ipin.sym} 120 90 0 0 {name=p_vb10 lab=vb10}
C {devices/ipin.sym} 120 0 0 0 {name=p_pbn lab=pbn}
C {devices/ipin.sym} -120 -60 0 0 {name=p_g lab=g}
C {symbols/pfet_06v0.sym} 240 120 0 0 {name=MP1
L=0.55u
W=60u
nf=1
m=4
model=pfet_06v0
spiceprefix=X
}
N 220 120 190 120 {
lab=en}
C {devices/lab_pin.sym} 190 120 0 0 {name=p0 sig_type=std_logic lab=en}
N 260 90 260 60 {
lab=n1}
C {devices/lab_pin.sym} 260 60 0 0 {name=p1 sig_type=std_logic lab=n1}
N 260 150 260 180 {
lab=avdd}
C {devices/lab_pin.sym} 260 180 0 0 {name=p2 sig_type=std_logic lab=avdd}
N 260 120 290 120 {
lab=avdd}
C {devices/lab_pin.sym} 290 120 0 0 {name=p3 sig_type=std_logic lab=avdd}
C {symbols/pfet_06v0.sym} 420 120 0 0 {name=MP2
L=0.55u
W=60u
nf=1
m=4
model=pfet_06v0
spiceprefix=X
}
N 400 120 370 120 {
lab=x}
C {devices/lab_pin.sym} 370 120 0 0 {name=p0 sig_type=std_logic lab=x}
N 440 90 440 60 {
lab=n1}
C {devices/lab_pin.sym} 440 60 0 0 {name=p1 sig_type=std_logic lab=n1}
N 440 150 440 180 {
lab=avdd}
C {devices/lab_pin.sym} 440 180 0 0 {name=p2 sig_type=std_logic lab=avdd}
N 440 120 470 120 {
lab=avdd}
C {devices/lab_pin.sym} 470 120 0 0 {name=p3 sig_type=std_logic lab=avdd}
C {symbols/nfet_06v0.sym} 240 300 0 0 {name=MN1
L=0.7u
W=96u
nf=1
m=4
model=nfet_06v0
spiceprefix=X
}
N 220 300 190 300 {
lab=en}
C {devices/lab_pin.sym} 190 300 0 0 {name=p0 sig_type=std_logic lab=en}
N 260 270 260 240 {
lab=n1}
C {devices/lab_pin.sym} 260 240 0 0 {name=p1 sig_type=std_logic lab=n1}
N 260 330 260 360 {
lab=na}
C {devices/lab_pin.sym} 260 360 0 0 {name=p2 sig_type=std_logic lab=na}
N 260 300 290 300 {
lab=vss}
C {devices/lab_pin.sym} 290 300 0 0 {name=p3 sig_type=std_logic lab=vss}
C {symbols/nfet_06v0.sym} 420 300 0 0 {name=MN2
L=0.7u
W=96u
nf=1
m=4
model=nfet_06v0
spiceprefix=X
}
N 400 300 370 300 {
lab=x}
C {devices/lab_pin.sym} 370 300 0 0 {name=p0 sig_type=std_logic lab=x}
N 440 270 440 240 {
lab=na}
C {devices/lab_pin.sym} 440 240 0 0 {name=p1 sig_type=std_logic lab=na}
N 440 330 440 360 {
lab=vss}
C {devices/lab_pin.sym} 440 360 0 0 {name=p2 sig_type=std_logic lab=vss}
N 440 300 470 300 {
lab=vss}
C {devices/lab_pin.sym} 470 300 0 0 {name=p3 sig_type=std_logic lab=vss}
C {symbols/pfet_03v3.sym} 700 120 0 0 {name=MPcs
L=pm_l
W=pm_w
nf=1
m=pm_m
model=pfet_03v3
spiceprefix=X
}
N 680 120 650 120 {
lab=pbn}
C {devices/lab_pin.sym} 650 120 0 0 {name=p0 sig_type=std_logic lab=pbn}
N 720 90 720 60 {
lab=ps}
C {devices/lab_pin.sym} 720 60 0 0 {name=p1 sig_type=std_logic lab=ps}
N 720 150 720 180 {
lab=avdd}
C {devices/lab_pin.sym} 720 180 0 0 {name=p2 sig_type=std_logic lab=avdd}
N 720 120 750 120 {
lab=avdd}
C {devices/lab_pin.sym} 750 120 0 0 {name=p3 sig_type=std_logic lab=avdd}
C {symbols/pfet_06v0.sym} 700 300 0 0 {name=MPu
L=0.55u
W=100u
nf=1
m=48
model=pfet_06v0
spiceprefix=X
}
N 680 300 650 300 {
lab=n1}
C {devices/lab_pin.sym} 650 300 0 0 {name=p0 sig_type=std_logic lab=n1}
N 720 270 720 240 {
lab=g}
C {devices/lab_pin.sym} 720 240 0 0 {name=p1 sig_type=std_logic lab=g}
N 720 330 720 360 {
lab=ps}
C {devices/lab_pin.sym} 720 360 0 0 {name=p2 sig_type=std_logic lab=ps}
N 720 300 750 300 {
lab=avdd}
C {devices/lab_pin.sym} 750 300 0 0 {name=p3 sig_type=std_logic lab=avdd}
C {symbols/nfet_06v0.sym} 900 300 0 0 {name=MNd
L=0.7u
W=10u
nf=1
m=1
model=nfet_06v0
spiceprefix=X
}
N 880 300 850 300 {
lab=n1}
C {devices/lab_pin.sym} 850 300 0 0 {name=p0 sig_type=std_logic lab=n1}
N 920 270 920 240 {
lab=g}
C {devices/lab_pin.sym} 920 240 0 0 {name=p1 sig_type=std_logic lab=g}
N 920 330 920 360 {
lab=ns}
C {devices/lab_pin.sym} 920 360 0 0 {name=p2 sig_type=std_logic lab=ns}
N 920 300 950 300 {
lab=vss}
C {devices/lab_pin.sym} 950 300 0 0 {name=p3 sig_type=std_logic lab=vss}
C {symbols/nfet_06v0.sym} 900 520 0 0 {name=MNcs1
L=cs_l
W=cs_w
nf=1
m=cs_m
model=nfet_06v0
spiceprefix=X
}
N 880 520 850 520 {
lab=vb100}
C {devices/lab_pin.sym} 850 520 0 0 {name=p0 sig_type=std_logic lab=vb100}
N 920 490 920 460 {
lab=ns}
C {devices/lab_pin.sym} 920 460 0 0 {name=p1 sig_type=std_logic lab=ns}
N 920 550 920 580 {
lab=vss}
C {devices/lab_pin.sym} 920 580 0 0 {name=p2 sig_type=std_logic lab=vss}
N 920 520 950 520 {
lab=vss}
C {devices/lab_pin.sym} 950 520 0 0 {name=p3 sig_type=std_logic lab=vss}
C {symbols/nfet_06v0.sym} 1100 520 0 0 {name=MNcs2
L=cs_l
W=cs_w
nf=1
m=cs_m
model=nfet_06v0
spiceprefix=X
}
N 1080 520 1050 520 {
lab=vb10}
C {devices/lab_pin.sym} 1050 520 0 0 {name=p0 sig_type=std_logic lab=vb10}
N 1120 490 1120 460 {
lab=ns}
C {devices/lab_pin.sym} 1120 460 0 0 {name=p1 sig_type=std_logic lab=ns}
N 1120 550 1120 580 {
lab=vss}
C {devices/lab_pin.sym} 1120 580 0 0 {name=p2 sig_type=std_logic lab=vss}
N 1120 520 1150 520 {
lab=vss}
C {devices/lab_pin.sym} 1150 520 0 0 {name=p3 sig_type=std_logic lab=vss}
C {symbols/nfet_06v0.sym} 1300 300 0 0 {name=Mclamp
L=cl_l
W=cl_w
nf=1
m=clamp_m
model=nfet_06v0
spiceprefix=X
}
N 1280 300 1250 300 {
lab=g}
C {devices/lab_pin.sym} 1250 300 0 0 {name=p0 sig_type=std_logic lab=g}
N 1320 270 1320 240 {
lab=g}
C {devices/lab_pin.sym} 1320 240 0 0 {name=p1 sig_type=std_logic lab=g}
N 1320 330 1320 360 {
lab=vss}
C {devices/lab_pin.sym} 1320 360 0 0 {name=p2 sig_type=std_logic lab=vss}
N 1320 300 1350 300 {
lab=vss}
C {devices/lab_pin.sym} 1350 300 0 0 {name=p3 sig_type=std_logic lab=vss}
