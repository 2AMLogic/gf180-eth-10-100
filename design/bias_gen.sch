v {xschem version=3.1.0 file_version=1.2}

}
G {}
K {}
V {}
S {}
E {}
T {bias_gen -- reference buffer and current generators (DR-0001 D12; issues #65, #155)} 0 -330 0 0 0.3 0.3 {layer=15}
T {The OTA (MNa / MNb, PMOS mirror load) drives pbias until vfb, across R, equals vref: I = vref / R.} 0 -300 0 0 0.3 0.3 {layer=15}
T {vref sees only the gate of MNb. MPm / MPc is the cascoded master; every output is a ratio of its units.} 0 -275 0 0 0.3 0.3 {layer=15}
T {mode10 switches the unused output's cascode gate to avdd and the live one's to vcas.} 0 -250 0 0 0.3 0.3 {layer=15}
T {MNt's current comes from RT off avdd, not from the loop: there is no self-biased zero-current state.} 0 -225 0 0 0.3 0.3 {layer=15}
T {RREF is trimmed (issue #155): a base in series with five segments; an rtrim<k> high turns on the thick-oxide shunt across segment k.} 0 -200 0 0 0.3 0.3 {layer=15}
C {devices/iopin.sym} 0 0 0 0 {name=p_avdd lab=avdd}
C {devices/iopin.sym} 0 40 0 0 {name=p_vss lab=vss}
C {devices/ipin.sym} 0 80 0 0 {name=p_vref lab=vref}
C {devices/ipin.sym} 0 120 0 0 {name=p_mode10 lab=mode10}
C {devices/iopin.sym} 0 160 0 0 {name=p_iref100 lab=iref100}
C {devices/iopin.sym} 0 200 0 0 {name=p_iref10 lab=iref10}
C {devices/iopin.sym} 0 240 0 0 {name=p_irx lab=irx}
C {devices/ipin.sym} 0 280 0 0 {name=p_rtrim0 lab=rtrim0}
C {devices/ipin.sym} 0 320 0 0 {name=p_rtrim1 lab=rtrim1}
C {devices/ipin.sym} 0 360 0 0 {name=p_rtrim2 lab=rtrim2}
C {devices/ipin.sym} 0 400 0 0 {name=p_rtrim3 lab=rtrim3}
C {devices/ipin.sym} 0 440 0 0 {name=p_rtrim4 lab=rtrim4}
C {symbols/nfet_03v3.sym} 400 300 0 0 {name=MNa
L=1u
W=80u
m=1
nf=1
model=nfet_03v3
spiceprefix=X
}
N 380 300 350 300 {
lab=vsns}
C {devices/lab_pin.sym} 350 300 0 0 {name=p0 sig_type=std_logic lab=vsns}
N 420 270 420 240 {
lab=na}
C {devices/lab_pin.sym} 420 240 0 0 {name=p1 sig_type=std_logic lab=na}
N 420 330 420 360 {
lab=tail}
C {devices/lab_pin.sym} 420 360 0 0 {name=p2 sig_type=std_logic lab=tail}
N 420 300 450 300 {
lab=vss}
C {devices/lab_pin.sym} 450 300 0 0 {name=p3 sig_type=std_logic lab=vss}
C {symbols/nfet_03v3.sym} 600 300 0 0 {name=MNb
L=1u
W=80u
m=1
nf=1
model=nfet_03v3
spiceprefix=X
}
N 580 300 550 300 {
lab=vref}
C {devices/lab_pin.sym} 550 300 0 0 {name=p0 sig_type=std_logic lab=vref}
N 620 270 620 240 {
lab=pbias}
C {devices/lab_pin.sym} 620 240 0 0 {name=p1 sig_type=std_logic lab=pbias}
N 620 330 620 360 {
lab=tail}
C {devices/lab_pin.sym} 620 360 0 0 {name=p2 sig_type=std_logic lab=tail}
N 620 300 650 300 {
lab=vss}
C {devices/lab_pin.sym} 650 300 0 0 {name=p3 sig_type=std_logic lab=vss}
C {symbols/pfet_03v3.sym} 400 100 0 0 {name=MPla
L=2u
W=10u
m=1
nf=1
model=pfet_03v3
spiceprefix=X
}
N 380 100 350 100 {
lab=na}
C {devices/lab_pin.sym} 350 100 0 0 {name=p0 sig_type=std_logic lab=na}
N 420 70 420 40 {
lab=avdd}
C {devices/lab_pin.sym} 420 40 0 0 {name=p1 sig_type=std_logic lab=avdd}
N 420 130 420 160 {
lab=na}
C {devices/lab_pin.sym} 420 160 0 0 {name=p2 sig_type=std_logic lab=na}
N 420 100 450 100 {
lab=avdd}
C {devices/lab_pin.sym} 450 100 0 0 {name=p3 sig_type=std_logic lab=avdd}
C {symbols/pfet_03v3.sym} 600 100 0 0 {name=MPlb
L=2u
W=10u
m=1
nf=1
model=pfet_03v3
spiceprefix=X
}
N 580 100 550 100 {
lab=na}
C {devices/lab_pin.sym} 550 100 0 0 {name=p0 sig_type=std_logic lab=na}
N 620 70 620 40 {
lab=avdd}
C {devices/lab_pin.sym} 620 40 0 0 {name=p1 sig_type=std_logic lab=avdd}
N 620 130 620 160 {
lab=pbias}
C {devices/lab_pin.sym} 620 160 0 0 {name=p2 sig_type=std_logic lab=pbias}
N 620 100 650 100 {
lab=avdd}
C {devices/lab_pin.sym} 650 100 0 0 {name=p3 sig_type=std_logic lab=avdd}
C {symbols/nfet_03v3.sym} 500 500 0 0 {name=MNt
L=2u
W=10u
m=1
nf=1
model=nfet_03v3
spiceprefix=X
}
N 480 500 450 500 {
lab=nt}
C {devices/lab_pin.sym} 450 500 0 0 {name=p0 sig_type=std_logic lab=nt}
N 520 470 520 440 {
lab=tail}
C {devices/lab_pin.sym} 520 440 0 0 {name=p1 sig_type=std_logic lab=tail}
N 520 530 520 560 {
lab=vss}
C {devices/lab_pin.sym} 520 560 0 0 {name=p2 sig_type=std_logic lab=vss}
N 520 500 550 500 {
lab=vss}
C {devices/lab_pin.sym} 550 500 0 0 {name=p3 sig_type=std_logic lab=vss}
C {symbols/nfet_03v3.sym} 300 500 0 0 {name=MNtd
L=2u
W=10u
m=1
nf=1
model=nfet_03v3
spiceprefix=X
}
N 280 500 250 500 {
lab=nt}
C {devices/lab_pin.sym} 250 500 0 0 {name=p0 sig_type=std_logic lab=nt}
N 320 470 320 440 {
lab=nt}
C {devices/lab_pin.sym} 320 440 0 0 {name=p1 sig_type=std_logic lab=nt}
N 320 530 320 560 {
lab=vss}
C {devices/lab_pin.sym} 320 560 0 0 {name=p2 sig_type=std_logic lab=vss}
N 320 500 350 500 {
lab=vss}
C {devices/lab_pin.sym} 350 500 0 0 {name=p3 sig_type=std_logic lab=vss}
C {symbols/ppolyf_u_1k.sym} 300 300 0 0 {name=RT
model=ppolyf_u_1k
spiceprefix=X
W=1u
L=230u
m=1
}
N 300 270 300 240 {
lab=avdd}
C {devices/lab_pin.sym} 300 240 0 0 {name=p_P sig_type=std_logic lab=avdd}
N 300 330 300 360 {
lab=nt}
C {devices/lab_pin.sym} 300 360 0 0 {name=p_M sig_type=std_logic lab=nt}
N 280 300 250 300 {
lab=vss}
C {devices/lab_pin.sym} 250 300 0 0 {name=p_B sig_type=std_logic lab=vss}
C {symbols/pfet_03v3.sym} 900 100 0 0 {name=MPm
L=1u
W=32u
m=1
nf=1
model=pfet_03v3
spiceprefix=X
}
N 880 100 850 100 {
lab=pbias}
C {devices/lab_pin.sym} 850 100 0 0 {name=p0 sig_type=std_logic lab=pbias}
N 920 70 920 40 {
lab=avdd}
C {devices/lab_pin.sym} 920 40 0 0 {name=p1 sig_type=std_logic lab=avdd}
N 920 130 920 160 {
lab=nm}
C {devices/lab_pin.sym} 920 160 0 0 {name=p2 sig_type=std_logic lab=nm}
N 920 100 950 100 {
lab=avdd}
C {devices/lab_pin.sym} 950 100 0 0 {name=p3 sig_type=std_logic lab=avdd}
C {symbols/pfet_03v3.sym} 900 300 0 0 {name=MPc
L=0.5u
W=32u
m=1
nf=1
model=pfet_03v3
spiceprefix=X
}
N 880 300 850 300 {
lab=vcas}
C {devices/lab_pin.sym} 850 300 0 0 {name=p0 sig_type=std_logic lab=vcas}
N 920 270 920 240 {
lab=nm}
C {devices/lab_pin.sym} 920 240 0 0 {name=p1 sig_type=std_logic lab=nm}
N 920 330 920 360 {
lab=vfb}
C {devices/lab_pin.sym} 920 360 0 0 {name=p2 sig_type=std_logic lab=vfb}
N 920 300 950 300 {
lab=avdd}
C {devices/lab_pin.sym} 950 300 0 0 {name=p3 sig_type=std_logic lab=avdd}
C {symbols/ppolyf_u.sym} 900 500 0 0 {name=RREF
model=ppolyf_u
spiceprefix=X
W=2u
L=102u
m=1
}
N 900 470 900 440 {
lab=vfb}
C {devices/lab_pin.sym} 900 440 0 0 {name=p_P sig_type=std_logic lab=vfb}
N 900 530 900 560 {
lab=rt4}
C {devices/lab_pin.sym} 900 560 0 0 {name=p_M sig_type=std_logic lab=rt4}
N 880 500 850 500 {
lab=vss}
C {devices/lab_pin.sym} 850 500 0 0 {name=p_B sig_type=std_logic lab=vss}
C {symbols/ppolyf_u.sym} 900 700 0 0 {name=RRT4
model=ppolyf_u
spiceprefix=X
W=2u
L=38.6u
m=1
}
N 900 670 900 640 {
lab=rt4}
C {devices/lab_pin.sym} 900 640 0 0 {name=p_P sig_type=std_logic lab=rt4}
N 900 730 900 760 {
lab=rt3}
C {devices/lab_pin.sym} 900 760 0 0 {name=p_M sig_type=std_logic lab=rt3}
N 880 700 850 700 {
lab=vss}
C {devices/lab_pin.sym} 850 700 0 0 {name=p_B sig_type=std_logic lab=vss}
C {symbols/ppolyf_u_1k_6p0.sym} 1300 700 0 0 {name=RG4
model=ppolyf_u_1k_6p0
spiceprefix=X
W=1u
L=20u
m=1
}
N 1300 670 1300 640 {
lab=rtrim4}
C {devices/lab_pin.sym} 1300 640 0 0 {name=p_P sig_type=std_logic lab=rtrim4}
N 1300 730 1300 760 {
lab=rg4}
C {devices/lab_pin.sym} 1300 760 0 0 {name=p_M sig_type=std_logic lab=rg4}
N 1280 700 1250 700 {
lab=vss}
C {devices/lab_pin.sym} 1250 700 0 0 {name=p_B sig_type=std_logic lab=vss}
C {symbols/nfet_06v0.sym} 1100 700 0 0 {name=MNrt4
L=0.7u
W=96u
nf=1
m=1
model=nfet_06v0
spiceprefix=X
}
N 1080 700 1050 700 {
lab=rg4}
C {devices/lab_pin.sym} 1050 700 0 0 {name=p0 sig_type=std_logic lab=rg4}
N 1120 670 1120 640 {
lab=rt4}
C {devices/lab_pin.sym} 1120 640 0 0 {name=p1 sig_type=std_logic lab=rt4}
N 1120 730 1120 760 {
lab=rt3}
C {devices/lab_pin.sym} 1120 760 0 0 {name=p2 sig_type=std_logic lab=rt3}
N 1120 700 1150 700 {
lab=vss}
C {devices/lab_pin.sym} 1150 700 0 0 {name=p3 sig_type=std_logic lab=vss}
C {symbols/ppolyf_u.sym} 900 900 0 0 {name=RRT3
model=ppolyf_u
spiceprefix=X
W=2u
L=19.1u
m=1
}
N 900 870 900 840 {
lab=rt3}
C {devices/lab_pin.sym} 900 840 0 0 {name=p_P sig_type=std_logic lab=rt3}
N 900 930 900 960 {
lab=rt2}
C {devices/lab_pin.sym} 900 960 0 0 {name=p_M sig_type=std_logic lab=rt2}
N 880 900 850 900 {
lab=vss}
C {devices/lab_pin.sym} 850 900 0 0 {name=p_B sig_type=std_logic lab=vss}
C {symbols/ppolyf_u_1k_6p0.sym} 1300 900 0 0 {name=RG3
model=ppolyf_u_1k_6p0
spiceprefix=X
W=1u
L=20u
m=1
}
N 1300 870 1300 840 {
lab=rtrim3}
C {devices/lab_pin.sym} 1300 840 0 0 {name=p_P sig_type=std_logic lab=rtrim3}
N 1300 930 1300 960 {
lab=rg3}
C {devices/lab_pin.sym} 1300 960 0 0 {name=p_M sig_type=std_logic lab=rg3}
N 1280 900 1250 900 {
lab=vss}
C {devices/lab_pin.sym} 1250 900 0 0 {name=p_B sig_type=std_logic lab=vss}
C {symbols/nfet_06v0.sym} 1100 900 0 0 {name=MNrt3
L=0.7u
W=96u
nf=1
m=1
model=nfet_06v0
spiceprefix=X
}
N 1080 900 1050 900 {
lab=rg3}
C {devices/lab_pin.sym} 1050 900 0 0 {name=p0 sig_type=std_logic lab=rg3}
N 1120 870 1120 840 {
lab=rt3}
C {devices/lab_pin.sym} 1120 840 0 0 {name=p1 sig_type=std_logic lab=rt3}
N 1120 930 1120 960 {
lab=rt2}
C {devices/lab_pin.sym} 1120 960 0 0 {name=p2 sig_type=std_logic lab=rt2}
N 1120 900 1150 900 {
lab=vss}
C {devices/lab_pin.sym} 1150 900 0 0 {name=p3 sig_type=std_logic lab=vss}
C {symbols/ppolyf_u.sym} 900 1100 0 0 {name=RRT2
model=ppolyf_u
spiceprefix=X
W=2u
L=9.4u
m=1
}
N 900 1070 900 1040 {
lab=rt2}
C {devices/lab_pin.sym} 900 1040 0 0 {name=p_P sig_type=std_logic lab=rt2}
N 900 1130 900 1160 {
lab=rt1}
C {devices/lab_pin.sym} 900 1160 0 0 {name=p_M sig_type=std_logic lab=rt1}
N 880 1100 850 1100 {
lab=vss}
C {devices/lab_pin.sym} 850 1100 0 0 {name=p_B sig_type=std_logic lab=vss}
C {symbols/ppolyf_u_1k_6p0.sym} 1300 1100 0 0 {name=RG2
model=ppolyf_u_1k_6p0
spiceprefix=X
W=1u
L=20u
m=1
}
N 1300 1070 1300 1040 {
lab=rtrim2}
C {devices/lab_pin.sym} 1300 1040 0 0 {name=p_P sig_type=std_logic lab=rtrim2}
N 1300 1130 1300 1160 {
lab=rg2}
C {devices/lab_pin.sym} 1300 1160 0 0 {name=p_M sig_type=std_logic lab=rg2}
N 1280 1100 1250 1100 {
lab=vss}
C {devices/lab_pin.sym} 1250 1100 0 0 {name=p_B sig_type=std_logic lab=vss}
C {symbols/nfet_06v0.sym} 1100 1100 0 0 {name=MNrt2
L=0.7u
W=96u
nf=1
m=1
model=nfet_06v0
spiceprefix=X
}
N 1080 1100 1050 1100 {
lab=rg2}
C {devices/lab_pin.sym} 1050 1100 0 0 {name=p0 sig_type=std_logic lab=rg2}
N 1120 1070 1120 1040 {
lab=rt2}
C {devices/lab_pin.sym} 1120 1040 0 0 {name=p1 sig_type=std_logic lab=rt2}
N 1120 1130 1120 1160 {
lab=rt1}
C {devices/lab_pin.sym} 1120 1160 0 0 {name=p2 sig_type=std_logic lab=rt1}
N 1120 1100 1150 1100 {
lab=vss}
C {devices/lab_pin.sym} 1150 1100 0 0 {name=p3 sig_type=std_logic lab=vss}
C {symbols/ppolyf_u.sym} 900 1300 0 0 {name=RRT1
model=ppolyf_u
spiceprefix=X
W=2u
L=4.53u
m=1
}
N 900 1270 900 1240 {
lab=rt1}
C {devices/lab_pin.sym} 900 1240 0 0 {name=p_P sig_type=std_logic lab=rt1}
N 900 1330 900 1360 {
lab=rt0}
C {devices/lab_pin.sym} 900 1360 0 0 {name=p_M sig_type=std_logic lab=rt0}
N 880 1300 850 1300 {
lab=vss}
C {devices/lab_pin.sym} 850 1300 0 0 {name=p_B sig_type=std_logic lab=vss}
C {symbols/ppolyf_u_1k_6p0.sym} 1300 1300 0 0 {name=RG1
model=ppolyf_u_1k_6p0
spiceprefix=X
W=1u
L=20u
m=1
}
N 1300 1270 1300 1240 {
lab=rtrim1}
C {devices/lab_pin.sym} 1300 1240 0 0 {name=p_P sig_type=std_logic lab=rtrim1}
N 1300 1330 1300 1360 {
lab=rg1}
C {devices/lab_pin.sym} 1300 1360 0 0 {name=p_M sig_type=std_logic lab=rg1}
N 1280 1300 1250 1300 {
lab=vss}
C {devices/lab_pin.sym} 1250 1300 0 0 {name=p_B sig_type=std_logic lab=vss}
C {symbols/nfet_06v0.sym} 1100 1300 0 0 {name=MNrt1
L=0.7u
W=96u
nf=1
m=1
model=nfet_06v0
spiceprefix=X
}
N 1080 1300 1050 1300 {
lab=rg1}
C {devices/lab_pin.sym} 1050 1300 0 0 {name=p0 sig_type=std_logic lab=rg1}
N 1120 1270 1120 1240 {
lab=rt1}
C {devices/lab_pin.sym} 1120 1240 0 0 {name=p1 sig_type=std_logic lab=rt1}
N 1120 1330 1120 1360 {
lab=rt0}
C {devices/lab_pin.sym} 1120 1360 0 0 {name=p2 sig_type=std_logic lab=rt0}
N 1120 1300 1150 1300 {
lab=vss}
C {devices/lab_pin.sym} 1150 1300 0 0 {name=p3 sig_type=std_logic lab=vss}
C {symbols/ppolyf_u.sym} 900 1500 0 0 {name=RRT0
model=ppolyf_u
spiceprefix=X
W=2u
L=2.09u
m=1
}
N 900 1470 900 1440 {
lab=rt0}
C {devices/lab_pin.sym} 900 1440 0 0 {name=p_P sig_type=std_logic lab=rt0}
N 900 1530 900 1560 {
lab=vss}
C {devices/lab_pin.sym} 900 1560 0 0 {name=p_M sig_type=std_logic lab=vss}
N 880 1500 850 1500 {
lab=vss}
C {devices/lab_pin.sym} 850 1500 0 0 {name=p_B sig_type=std_logic lab=vss}
C {symbols/ppolyf_u_1k_6p0.sym} 1300 1500 0 0 {name=RG0
model=ppolyf_u_1k_6p0
spiceprefix=X
W=1u
L=20u
m=1
}
N 1300 1470 1300 1440 {
lab=rtrim0}
C {devices/lab_pin.sym} 1300 1440 0 0 {name=p_P sig_type=std_logic lab=rtrim0}
N 1300 1530 1300 1560 {
lab=rg0}
C {devices/lab_pin.sym} 1300 1560 0 0 {name=p_M sig_type=std_logic lab=rg0}
N 1280 1500 1250 1500 {
lab=vss}
C {devices/lab_pin.sym} 1250 1500 0 0 {name=p_B sig_type=std_logic lab=vss}
C {symbols/nfet_06v0.sym} 1100 1500 0 0 {name=MNrt0
L=0.7u
W=96u
nf=1
m=1
model=nfet_06v0
spiceprefix=X
}
N 1080 1500 1050 1500 {
lab=rg0}
C {devices/lab_pin.sym} 1050 1500 0 0 {name=p0 sig_type=std_logic lab=rg0}
N 1120 1470 1120 1440 {
lab=rt0}
C {devices/lab_pin.sym} 1120 1440 0 0 {name=p1 sig_type=std_logic lab=rt0}
N 1120 1530 1120 1560 {
lab=vss}
C {devices/lab_pin.sym} 1120 1560 0 0 {name=p2 sig_type=std_logic lab=vss}
N 1120 1500 1150 1500 {
lab=vss}
C {devices/lab_pin.sym} 1150 1500 0 0 {name=p3 sig_type=std_logic lab=vss}
C {devices/vsource.sym} 1300 500 0 0 {name=VPRB
value=0
}
N 1300 470 1300 440 {
lab=vfb}
C {devices/lab_pin.sym} 1300 440 0 0 {name=p_vfb sig_type=std_logic lab=vfb}
N 1300 530 1300 560 {
lab=vsns}
C {devices/lab_pin.sym} 1300 560 0 0 {name=p_vsns sig_type=std_logic lab=vsns}
C {symbols/cap_mim_2f0fF.sym} 1300 100 0 0 {name=CCOMP
model=cap_mim_2f0_m3m4_noshield
spiceprefix=X
m=1
W=60u
L=60u
}
N 1300 70 1300 40 {
lab=avdd}
C {devices/lab_pin.sym} 1300 40 0 0 {name=p_avdd sig_type=std_logic lab=avdd}
N 1300 130 1300 160 {
lab=pbias}
C {devices/lab_pin.sym} 1300 160 0 0 {name=p_pbias sig_type=std_logic lab=pbias}
C {symbols/pfet_03v3.sym} 1500 100 0 0 {name=MPn
L=1u
W=32u
m=1
nf=1
model=pfet_03v3
spiceprefix=X
}
N 1480 100 1450 100 {
lab=pbias}
C {devices/lab_pin.sym} 1450 100 0 0 {name=p0 sig_type=std_logic lab=pbias}
N 1520 70 1520 40 {
lab=avdd}
C {devices/lab_pin.sym} 1520 40 0 0 {name=p1 sig_type=std_logic lab=avdd}
N 1520 130 1520 160 {
lab=nbias}
C {devices/lab_pin.sym} 1520 160 0 0 {name=p2 sig_type=std_logic lab=nbias}
N 1520 100 1550 100 {
lab=avdd}
C {devices/lab_pin.sym} 1550 100 0 0 {name=p3 sig_type=std_logic lab=avdd}
C {symbols/nfet_03v3.sym} 1500 500 0 0 {name=MNn
L=2u
W=10u
m=1
nf=1
model=nfet_03v3
spiceprefix=X
}
N 1480 500 1450 500 {
lab=nbias}
C {devices/lab_pin.sym} 1450 500 0 0 {name=p0 sig_type=std_logic lab=nbias}
N 1520 470 1520 440 {
lab=nbias}
C {devices/lab_pin.sym} 1520 440 0 0 {name=p1 sig_type=std_logic lab=nbias}
N 1520 530 1520 560 {
lab=vss}
C {devices/lab_pin.sym} 1520 560 0 0 {name=p2 sig_type=std_logic lab=vss}
N 1520 500 1550 500 {
lab=vss}
C {devices/lab_pin.sym} 1550 500 0 0 {name=p3 sig_type=std_logic lab=vss}
C {symbols/nfet_03v3.sym} 1700 500 0 0 {name=MNv
L=2u
W=10u
m=1
nf=1
model=nfet_03v3
spiceprefix=X
}
N 1680 500 1650 500 {
lab=nbias}
C {devices/lab_pin.sym} 1650 500 0 0 {name=p0 sig_type=std_logic lab=nbias}
N 1720 470 1720 440 {
lab=vcas}
C {devices/lab_pin.sym} 1720 440 0 0 {name=p1 sig_type=std_logic lab=vcas}
N 1720 530 1720 560 {
lab=vss}
C {devices/lab_pin.sym} 1720 560 0 0 {name=p2 sig_type=std_logic lab=vss}
N 1720 500 1750 500 {
lab=vss}
C {devices/lab_pin.sym} 1750 500 0 0 {name=p3 sig_type=std_logic lab=vss}
C {symbols/pfet_03v3.sym} 1700 100 0 0 {name=MPvc
L=1u
W=6u
m=1
nf=1
model=pfet_03v3
spiceprefix=X
}
N 1680 100 1650 100 {
lab=vcas}
C {devices/lab_pin.sym} 1650 100 0 0 {name=p0 sig_type=std_logic lab=vcas}
N 1720 70 1720 40 {
lab=avdd}
C {devices/lab_pin.sym} 1720 40 0 0 {name=p1 sig_type=std_logic lab=avdd}
N 1720 130 1720 160 {
lab=vcas}
C {devices/lab_pin.sym} 1720 160 0 0 {name=p2 sig_type=std_logic lab=vcas}
N 1720 100 1750 100 {
lab=avdd}
C {devices/lab_pin.sym} 1750 100 0 0 {name=p3 sig_type=std_logic lab=avdd}
C {symbols/pfet_03v3.sym} 2000 100 0 0 {name=MPm100
L=1u
W=32u
m=48
nf=1
model=pfet_03v3
spiceprefix=X
}
N 1980 100 1950 100 {
lab=pbias}
C {devices/lab_pin.sym} 1950 100 0 0 {name=p0 sig_type=std_logic lab=pbias}
N 2020 70 2020 40 {
lab=avdd}
C {devices/lab_pin.sym} 2020 40 0 0 {name=p1 sig_type=std_logic lab=avdd}
N 2020 130 2020 160 {
lab=n100}
C {devices/lab_pin.sym} 2020 160 0 0 {name=p2 sig_type=std_logic lab=n100}
N 2020 100 2050 100 {
lab=avdd}
C {devices/lab_pin.sym} 2050 100 0 0 {name=p3 sig_type=std_logic lab=avdd}
C {symbols/pfet_03v3.sym} 2000 300 0 0 {name=MPc100
L=0.5u
W=32u
m=48
nf=1
model=pfet_03v3
spiceprefix=X
}
N 1980 300 1950 300 {
lab=cg100}
C {devices/lab_pin.sym} 1950 300 0 0 {name=p0 sig_type=std_logic lab=cg100}
N 2020 270 2020 240 {
lab=n100}
C {devices/lab_pin.sym} 2020 240 0 0 {name=p1 sig_type=std_logic lab=n100}
N 2020 330 2020 360 {
lab=iref100}
C {devices/lab_pin.sym} 2020 360 0 0 {name=p2 sig_type=std_logic lab=iref100}
N 2020 300 2050 300 {
lab=avdd}
C {devices/lab_pin.sym} 2050 300 0 0 {name=p3 sig_type=std_logic lab=avdd}
C {symbols/pfet_03v3.sym} 2300 100 0 0 {name=MPm10
L=1u
W=32u
m=120
nf=1
model=pfet_03v3
spiceprefix=X
}
N 2280 100 2250 100 {
lab=pbias}
C {devices/lab_pin.sym} 2250 100 0 0 {name=p0 sig_type=std_logic lab=pbias}
N 2320 70 2320 40 {
lab=avdd}
C {devices/lab_pin.sym} 2320 40 0 0 {name=p1 sig_type=std_logic lab=avdd}
N 2320 130 2320 160 {
lab=n10}
C {devices/lab_pin.sym} 2320 160 0 0 {name=p2 sig_type=std_logic lab=n10}
N 2320 100 2350 100 {
lab=avdd}
C {devices/lab_pin.sym} 2350 100 0 0 {name=p3 sig_type=std_logic lab=avdd}
C {symbols/pfet_03v3.sym} 2300 300 0 0 {name=MPc10
L=0.5u
W=32u
m=120
nf=1
model=pfet_03v3
spiceprefix=X
}
N 2280 300 2250 300 {
lab=cg10}
C {devices/lab_pin.sym} 2250 300 0 0 {name=p0 sig_type=std_logic lab=cg10}
N 2320 270 2320 240 {
lab=n10}
C {devices/lab_pin.sym} 2320 240 0 0 {name=p1 sig_type=std_logic lab=n10}
N 2320 330 2320 360 {
lab=iref10}
C {devices/lab_pin.sym} 2320 360 0 0 {name=p2 sig_type=std_logic lab=iref10}
N 2320 300 2350 300 {
lab=avdd}
C {devices/lab_pin.sym} 2350 300 0 0 {name=p3 sig_type=std_logic lab=avdd}
C {symbols/pfet_03v3.sym} 2600 100 0 0 {name=MPmrx
L=1u
W=32u
m=1
nf=1
model=pfet_03v3
spiceprefix=X
}
N 2580 100 2550 100 {
lab=pbias}
C {devices/lab_pin.sym} 2550 100 0 0 {name=p0 sig_type=std_logic lab=pbias}
N 2620 70 2620 40 {
lab=avdd}
C {devices/lab_pin.sym} 2620 40 0 0 {name=p1 sig_type=std_logic lab=avdd}
N 2620 130 2620 160 {
lab=nrx}
C {devices/lab_pin.sym} 2620 160 0 0 {name=p2 sig_type=std_logic lab=nrx}
N 2620 100 2650 100 {
lab=avdd}
C {devices/lab_pin.sym} 2650 100 0 0 {name=p3 sig_type=std_logic lab=avdd}
C {symbols/pfet_03v3.sym} 2600 300 0 0 {name=MPcrx
L=0.5u
W=32u
m=1
nf=1
model=pfet_03v3
spiceprefix=X
}
N 2580 300 2550 300 {
lab=vcas}
C {devices/lab_pin.sym} 2550 300 0 0 {name=p0 sig_type=std_logic lab=vcas}
N 2620 270 2620 240 {
lab=nrx}
C {devices/lab_pin.sym} 2620 240 0 0 {name=p1 sig_type=std_logic lab=nrx}
N 2620 330 2620 360 {
lab=irx}
C {devices/lab_pin.sym} 2620 360 0 0 {name=p2 sig_type=std_logic lab=irx}
N 2620 300 2650 300 {
lab=avdd}
C {devices/lab_pin.sym} 2650 300 0 0 {name=p3 sig_type=std_logic lab=avdd}
C {symbols/nfet_03v3.sym} 2900 500 0 0 {name=MNinv
L=0.3u
W=4u
m=1
nf=1
model=nfet_03v3
spiceprefix=X
}
N 2880 500 2850 500 {
lab=mode10}
C {devices/lab_pin.sym} 2850 500 0 0 {name=p0 sig_type=std_logic lab=mode10}
N 2920 470 2920 440 {
lab=mode100}
C {devices/lab_pin.sym} 2920 440 0 0 {name=p1 sig_type=std_logic lab=mode100}
N 2920 530 2920 560 {
lab=vss}
C {devices/lab_pin.sym} 2920 560 0 0 {name=p2 sig_type=std_logic lab=vss}
N 2920 500 2950 500 {
lab=vss}
C {devices/lab_pin.sym} 2950 500 0 0 {name=p3 sig_type=std_logic lab=vss}
C {symbols/pfet_03v3.sym} 2900 100 0 0 {name=MPinv
L=0.3u
W=8u
m=1
nf=1
model=pfet_03v3
spiceprefix=X
}
N 2880 100 2850 100 {
lab=mode10}
C {devices/lab_pin.sym} 2850 100 0 0 {name=p0 sig_type=std_logic lab=mode10}
N 2920 70 2920 40 {
lab=avdd}
C {devices/lab_pin.sym} 2920 40 0 0 {name=p1 sig_type=std_logic lab=avdd}
N 2920 130 2920 160 {
lab=mode100}
C {devices/lab_pin.sym} 2920 160 0 0 {name=p2 sig_type=std_logic lab=mode100}
N 2920 100 2950 100 {
lab=avdd}
C {devices/lab_pin.sym} 2950 100 0 0 {name=p3 sig_type=std_logic lab=avdd}
C {symbols/nfet_03v3.sym} 3100 500 0 0 {name=MNsw100
L=0.3u
W=10u
m=1
nf=1
model=nfet_03v3
spiceprefix=X
}
N 3080 500 3050 500 {
lab=mode100}
C {devices/lab_pin.sym} 3050 500 0 0 {name=p0 sig_type=std_logic lab=mode100}
N 3120 470 3120 440 {
lab=cg100}
C {devices/lab_pin.sym} 3120 440 0 0 {name=p1 sig_type=std_logic lab=cg100}
N 3120 530 3120 560 {
lab=vcas}
C {devices/lab_pin.sym} 3120 560 0 0 {name=p2 sig_type=std_logic lab=vcas}
N 3120 500 3150 500 {
lab=vss}
C {devices/lab_pin.sym} 3150 500 0 0 {name=p3 sig_type=std_logic lab=vss}
C {symbols/pfet_03v3.sym} 3100 300 0 0 {name=MPsw100
L=0.3u
W=20u
m=1
nf=1
model=pfet_03v3
spiceprefix=X
}
N 3080 300 3050 300 {
lab=mode10}
C {devices/lab_pin.sym} 3050 300 0 0 {name=p0 sig_type=std_logic lab=mode10}
N 3120 270 3120 240 {
lab=vcas}
C {devices/lab_pin.sym} 3120 240 0 0 {name=p1 sig_type=std_logic lab=vcas}
N 3120 330 3120 360 {
lab=cg100}
C {devices/lab_pin.sym} 3120 360 0 0 {name=p2 sig_type=std_logic lab=cg100}
N 3120 300 3150 300 {
lab=avdd}
C {devices/lab_pin.sym} 3150 300 0 0 {name=p3 sig_type=std_logic lab=avdd}
C {symbols/pfet_03v3.sym} 3100 100 0 0 {name=MPoff100
L=0.3u
W=10u
m=1
nf=1
model=pfet_03v3
spiceprefix=X
}
N 3080 100 3050 100 {
lab=mode100}
C {devices/lab_pin.sym} 3050 100 0 0 {name=p0 sig_type=std_logic lab=mode100}
N 3120 70 3120 40 {
lab=avdd}
C {devices/lab_pin.sym} 3120 40 0 0 {name=p1 sig_type=std_logic lab=avdd}
N 3120 130 3120 160 {
lab=cg100}
C {devices/lab_pin.sym} 3120 160 0 0 {name=p2 sig_type=std_logic lab=cg100}
N 3120 100 3150 100 {
lab=avdd}
C {devices/lab_pin.sym} 3150 100 0 0 {name=p3 sig_type=std_logic lab=avdd}
C {symbols/nfet_03v3.sym} 3400 500 0 0 {name=MNsw10
L=0.3u
W=10u
m=1
nf=1
model=nfet_03v3
spiceprefix=X
}
N 3380 500 3350 500 {
lab=mode10}
C {devices/lab_pin.sym} 3350 500 0 0 {name=p0 sig_type=std_logic lab=mode10}
N 3420 470 3420 440 {
lab=cg10}
C {devices/lab_pin.sym} 3420 440 0 0 {name=p1 sig_type=std_logic lab=cg10}
N 3420 530 3420 560 {
lab=vcas}
C {devices/lab_pin.sym} 3420 560 0 0 {name=p2 sig_type=std_logic lab=vcas}
N 3420 500 3450 500 {
lab=vss}
C {devices/lab_pin.sym} 3450 500 0 0 {name=p3 sig_type=std_logic lab=vss}
C {symbols/pfet_03v3.sym} 3400 300 0 0 {name=MPsw10
L=0.3u
W=20u
m=1
nf=1
model=pfet_03v3
spiceprefix=X
}
N 3380 300 3350 300 {
lab=mode100}
C {devices/lab_pin.sym} 3350 300 0 0 {name=p0 sig_type=std_logic lab=mode100}
N 3420 270 3420 240 {
lab=vcas}
C {devices/lab_pin.sym} 3420 240 0 0 {name=p1 sig_type=std_logic lab=vcas}
N 3420 330 3420 360 {
lab=cg10}
C {devices/lab_pin.sym} 3420 360 0 0 {name=p2 sig_type=std_logic lab=cg10}
N 3420 300 3450 300 {
lab=avdd}
C {devices/lab_pin.sym} 3450 300 0 0 {name=p3 sig_type=std_logic lab=avdd}
C {symbols/pfet_03v3.sym} 3400 100 0 0 {name=MPoff10
L=0.3u
W=10u
m=1
nf=1
model=pfet_03v3
spiceprefix=X
}
N 3380 100 3350 100 {
lab=mode10}
C {devices/lab_pin.sym} 3350 100 0 0 {name=p0 sig_type=std_logic lab=mode10}
N 3420 70 3420 40 {
lab=avdd}
C {devices/lab_pin.sym} 3420 40 0 0 {name=p1 sig_type=std_logic lab=avdd}
N 3420 130 3420 160 {
lab=cg10}
C {devices/lab_pin.sym} 3420 160 0 0 {name=p2 sig_type=std_logic lab=cg10}
N 3420 100 3450 100 {
lab=avdd}
C {devices/lab_pin.sym} 3450 100 0 0 {name=p3 sig_type=std_logic lab=avdd}
