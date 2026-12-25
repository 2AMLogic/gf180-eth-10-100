v {xschem version=3.1.0 file_version=1.2}

}
G {}
K {}
V {}
S {}
E {}
T {bias_gen -- reference buffer and current generators (DR-0001 D12; issue #65)} 0 -330 0 0 0.3 0.3 {layer=15}
T {The OTA (MNa / MNb, PMOS mirror load) drives pbias until vfb, across R, equals vref: I = vref / R.} 0 -300 0 0 0.3 0.3 {layer=15}
T {vref sees only the gate of MNb. MPm / MPc is the cascoded master; every output is a ratio of its units.} 0 -275 0 0 0.3 0.3 {layer=15}
T {mode10 switches the unused output's cascode gate to avdd and the live one's to vcas.} 0 -250 0 0 0.3 0.3 {layer=15}
T {MNt's current comes from RT off avdd, not from the loop: there is no self-biased zero-current state.} 0 -225 0 0 0.3 0.3 {layer=15}
C {devices/iopin.sym} 0 0 0 0 {name=p_avdd lab=avdd}
C {devices/iopin.sym} 0 40 0 0 {name=p_vss lab=vss}
C {devices/ipin.sym} 0 80 0 0 {name=p_vref lab=vref}
C {devices/ipin.sym} 0 120 0 0 {name=p_mode10 lab=mode10}
C {devices/iopin.sym} 0 160 0 0 {name=p_iref100 lab=iref100}
C {devices/iopin.sym} 0 200 0 0 {name=p_iref10 lab=iref10}
C {devices/iopin.sym} 0 240 0 0 {name=p_irx lab=irx}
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
L=133.5u
m=1
}
N 900 470 900 440 {
lab=vfb}
C {devices/lab_pin.sym} 900 440 0 0 {name=p_P sig_type=std_logic lab=vfb}
N 900 530 900 560 {
lab=vss}
C {devices/lab_pin.sym} 900 560 0 0 {name=p_M sig_type=std_logic lab=vss}
N 880 500 850 500 {
lab=vss}
C {devices/lab_pin.sym} 850 500 0 0 {name=p_B sig_type=std_logic lab=vss}
C {devices/vsource.sym} 1100 500 0 0 {name=VPRB
value=0
}
N 1100 470 1100 440 {
lab=vfb}
C {devices/lab_pin.sym} 1100 440 0 0 {name=p_vfb sig_type=std_logic lab=vfb}
N 1100 530 1100 560 {
lab=vsns}
C {devices/lab_pin.sym} 1100 560 0 0 {name=p_vsns sig_type=std_logic lab=vsns}
C {symbols/cap_mim_2f0fF.sym} 1100 100 0 0 {name=CCOMP
model=cap_mim_2f0_m3m4_noshield
spiceprefix=X
m=1
W=60u
L=60u
}
N 1100 70 1100 40 {
lab=avdd}
C {devices/lab_pin.sym} 1100 40 0 0 {name=p_avdd sig_type=std_logic lab=avdd}
N 1100 130 1100 160 {
lab=pbias}
C {devices/lab_pin.sym} 1100 160 0 0 {name=p_pbias sig_type=std_logic lab=pbias}
C {symbols/pfet_03v3.sym} 1300 100 0 0 {name=MPn
L=1u
W=32u
m=1
nf=1
model=pfet_03v3
spiceprefix=X
}
N 1280 100 1250 100 {
lab=pbias}
C {devices/lab_pin.sym} 1250 100 0 0 {name=p0 sig_type=std_logic lab=pbias}
N 1320 70 1320 40 {
lab=avdd}
C {devices/lab_pin.sym} 1320 40 0 0 {name=p1 sig_type=std_logic lab=avdd}
N 1320 130 1320 160 {
lab=nbias}
C {devices/lab_pin.sym} 1320 160 0 0 {name=p2 sig_type=std_logic lab=nbias}
N 1320 100 1350 100 {
lab=avdd}
C {devices/lab_pin.sym} 1350 100 0 0 {name=p3 sig_type=std_logic lab=avdd}
C {symbols/nfet_03v3.sym} 1300 500 0 0 {name=MNn
L=2u
W=10u
m=1
nf=1
model=nfet_03v3
spiceprefix=X
}
N 1280 500 1250 500 {
lab=nbias}
C {devices/lab_pin.sym} 1250 500 0 0 {name=p0 sig_type=std_logic lab=nbias}
N 1320 470 1320 440 {
lab=nbias}
C {devices/lab_pin.sym} 1320 440 0 0 {name=p1 sig_type=std_logic lab=nbias}
N 1320 530 1320 560 {
lab=vss}
C {devices/lab_pin.sym} 1320 560 0 0 {name=p2 sig_type=std_logic lab=vss}
N 1320 500 1350 500 {
lab=vss}
C {devices/lab_pin.sym} 1350 500 0 0 {name=p3 sig_type=std_logic lab=vss}
C {symbols/nfet_03v3.sym} 1500 500 0 0 {name=MNv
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
lab=vcas}
C {devices/lab_pin.sym} 1520 440 0 0 {name=p1 sig_type=std_logic lab=vcas}
N 1520 530 1520 560 {
lab=vss}
C {devices/lab_pin.sym} 1520 560 0 0 {name=p2 sig_type=std_logic lab=vss}
N 1520 500 1550 500 {
lab=vss}
C {devices/lab_pin.sym} 1550 500 0 0 {name=p3 sig_type=std_logic lab=vss}
C {symbols/pfet_03v3.sym} 1500 100 0 0 {name=MPvc
L=1u
W=6u
m=1
nf=1
model=pfet_03v3
spiceprefix=X
}
N 1480 100 1450 100 {
lab=vcas}
C {devices/lab_pin.sym} 1450 100 0 0 {name=p0 sig_type=std_logic lab=vcas}
N 1520 70 1520 40 {
lab=avdd}
C {devices/lab_pin.sym} 1520 40 0 0 {name=p1 sig_type=std_logic lab=avdd}
N 1520 130 1520 160 {
lab=vcas}
C {devices/lab_pin.sym} 1520 160 0 0 {name=p2 sig_type=std_logic lab=vcas}
N 1520 100 1550 100 {
lab=avdd}
C {devices/lab_pin.sym} 1550 100 0 0 {name=p3 sig_type=std_logic lab=avdd}
C {symbols/pfet_03v3.sym} 1800 100 0 0 {name=MPm100
L=1u
W=32u
m=48
nf=1
model=pfet_03v3
spiceprefix=X
}
N 1780 100 1750 100 {
lab=pbias}
C {devices/lab_pin.sym} 1750 100 0 0 {name=p0 sig_type=std_logic lab=pbias}
N 1820 70 1820 40 {
lab=avdd}
C {devices/lab_pin.sym} 1820 40 0 0 {name=p1 sig_type=std_logic lab=avdd}
N 1820 130 1820 160 {
lab=n100}
C {devices/lab_pin.sym} 1820 160 0 0 {name=p2 sig_type=std_logic lab=n100}
N 1820 100 1850 100 {
lab=avdd}
C {devices/lab_pin.sym} 1850 100 0 0 {name=p3 sig_type=std_logic lab=avdd}
C {symbols/pfet_03v3.sym} 1800 300 0 0 {name=MPc100
L=0.5u
W=32u
m=48
nf=1
model=pfet_03v3
spiceprefix=X
}
N 1780 300 1750 300 {
lab=cg100}
C {devices/lab_pin.sym} 1750 300 0 0 {name=p0 sig_type=std_logic lab=cg100}
N 1820 270 1820 240 {
lab=n100}
C {devices/lab_pin.sym} 1820 240 0 0 {name=p1 sig_type=std_logic lab=n100}
N 1820 330 1820 360 {
lab=iref100}
C {devices/lab_pin.sym} 1820 360 0 0 {name=p2 sig_type=std_logic lab=iref100}
N 1820 300 1850 300 {
lab=avdd}
C {devices/lab_pin.sym} 1850 300 0 0 {name=p3 sig_type=std_logic lab=avdd}
C {symbols/pfet_03v3.sym} 2100 100 0 0 {name=MPm10
L=1u
W=32u
m=120
nf=1
model=pfet_03v3
spiceprefix=X
}
N 2080 100 2050 100 {
lab=pbias}
C {devices/lab_pin.sym} 2050 100 0 0 {name=p0 sig_type=std_logic lab=pbias}
N 2120 70 2120 40 {
lab=avdd}
C {devices/lab_pin.sym} 2120 40 0 0 {name=p1 sig_type=std_logic lab=avdd}
N 2120 130 2120 160 {
lab=n10}
C {devices/lab_pin.sym} 2120 160 0 0 {name=p2 sig_type=std_logic lab=n10}
N 2120 100 2150 100 {
lab=avdd}
C {devices/lab_pin.sym} 2150 100 0 0 {name=p3 sig_type=std_logic lab=avdd}
C {symbols/pfet_03v3.sym} 2100 300 0 0 {name=MPc10
L=0.5u
W=32u
m=120
nf=1
model=pfet_03v3
spiceprefix=X
}
N 2080 300 2050 300 {
lab=cg10}
C {devices/lab_pin.sym} 2050 300 0 0 {name=p0 sig_type=std_logic lab=cg10}
N 2120 270 2120 240 {
lab=n10}
C {devices/lab_pin.sym} 2120 240 0 0 {name=p1 sig_type=std_logic lab=n10}
N 2120 330 2120 360 {
lab=iref10}
C {devices/lab_pin.sym} 2120 360 0 0 {name=p2 sig_type=std_logic lab=iref10}
N 2120 300 2150 300 {
lab=avdd}
C {devices/lab_pin.sym} 2150 300 0 0 {name=p3 sig_type=std_logic lab=avdd}
C {symbols/pfet_03v3.sym} 2400 100 0 0 {name=MPmrx
L=1u
W=32u
m=1
nf=1
model=pfet_03v3
spiceprefix=X
}
N 2380 100 2350 100 {
lab=pbias}
C {devices/lab_pin.sym} 2350 100 0 0 {name=p0 sig_type=std_logic lab=pbias}
N 2420 70 2420 40 {
lab=avdd}
C {devices/lab_pin.sym} 2420 40 0 0 {name=p1 sig_type=std_logic lab=avdd}
N 2420 130 2420 160 {
lab=nrx}
C {devices/lab_pin.sym} 2420 160 0 0 {name=p2 sig_type=std_logic lab=nrx}
N 2420 100 2450 100 {
lab=avdd}
C {devices/lab_pin.sym} 2450 100 0 0 {name=p3 sig_type=std_logic lab=avdd}
C {symbols/pfet_03v3.sym} 2400 300 0 0 {name=MPcrx
L=0.5u
W=32u
m=1
nf=1
model=pfet_03v3
spiceprefix=X
}
N 2380 300 2350 300 {
lab=vcas}
C {devices/lab_pin.sym} 2350 300 0 0 {name=p0 sig_type=std_logic lab=vcas}
N 2420 270 2420 240 {
lab=nrx}
C {devices/lab_pin.sym} 2420 240 0 0 {name=p1 sig_type=std_logic lab=nrx}
N 2420 330 2420 360 {
lab=irx}
C {devices/lab_pin.sym} 2420 360 0 0 {name=p2 sig_type=std_logic lab=irx}
N 2420 300 2450 300 {
lab=avdd}
C {devices/lab_pin.sym} 2450 300 0 0 {name=p3 sig_type=std_logic lab=avdd}
C {symbols/nfet_03v3.sym} 2700 500 0 0 {name=MNinv
L=0.3u
W=4u
m=1
nf=1
model=nfet_03v3
spiceprefix=X
}
N 2680 500 2650 500 {
lab=mode10}
C {devices/lab_pin.sym} 2650 500 0 0 {name=p0 sig_type=std_logic lab=mode10}
N 2720 470 2720 440 {
lab=mode100}
C {devices/lab_pin.sym} 2720 440 0 0 {name=p1 sig_type=std_logic lab=mode100}
N 2720 530 2720 560 {
lab=vss}
C {devices/lab_pin.sym} 2720 560 0 0 {name=p2 sig_type=std_logic lab=vss}
N 2720 500 2750 500 {
lab=vss}
C {devices/lab_pin.sym} 2750 500 0 0 {name=p3 sig_type=std_logic lab=vss}
C {symbols/pfet_03v3.sym} 2700 100 0 0 {name=MPinv
L=0.3u
W=8u
m=1
nf=1
model=pfet_03v3
spiceprefix=X
}
N 2680 100 2650 100 {
lab=mode10}
C {devices/lab_pin.sym} 2650 100 0 0 {name=p0 sig_type=std_logic lab=mode10}
N 2720 70 2720 40 {
lab=avdd}
C {devices/lab_pin.sym} 2720 40 0 0 {name=p1 sig_type=std_logic lab=avdd}
N 2720 130 2720 160 {
lab=mode100}
C {devices/lab_pin.sym} 2720 160 0 0 {name=p2 sig_type=std_logic lab=mode100}
N 2720 100 2750 100 {
lab=avdd}
C {devices/lab_pin.sym} 2750 100 0 0 {name=p3 sig_type=std_logic lab=avdd}
C {symbols/nfet_03v3.sym} 2900 500 0 0 {name=MNsw100
L=0.3u
W=10u
m=1
nf=1
model=nfet_03v3
spiceprefix=X
}
N 2880 500 2850 500 {
lab=mode100}
C {devices/lab_pin.sym} 2850 500 0 0 {name=p0 sig_type=std_logic lab=mode100}
N 2920 470 2920 440 {
lab=cg100}
C {devices/lab_pin.sym} 2920 440 0 0 {name=p1 sig_type=std_logic lab=cg100}
N 2920 530 2920 560 {
lab=vcas}
C {devices/lab_pin.sym} 2920 560 0 0 {name=p2 sig_type=std_logic lab=vcas}
N 2920 500 2950 500 {
lab=vss}
C {devices/lab_pin.sym} 2950 500 0 0 {name=p3 sig_type=std_logic lab=vss}
C {symbols/pfet_03v3.sym} 2900 300 0 0 {name=MPsw100
L=0.3u
W=20u
m=1
nf=1
model=pfet_03v3
spiceprefix=X
}
N 2880 300 2850 300 {
lab=mode10}
C {devices/lab_pin.sym} 2850 300 0 0 {name=p0 sig_type=std_logic lab=mode10}
N 2920 270 2920 240 {
lab=vcas}
C {devices/lab_pin.sym} 2920 240 0 0 {name=p1 sig_type=std_logic lab=vcas}
N 2920 330 2920 360 {
lab=cg100}
C {devices/lab_pin.sym} 2920 360 0 0 {name=p2 sig_type=std_logic lab=cg100}
N 2920 300 2950 300 {
lab=avdd}
C {devices/lab_pin.sym} 2950 300 0 0 {name=p3 sig_type=std_logic lab=avdd}
C {symbols/pfet_03v3.sym} 2900 100 0 0 {name=MPoff100
L=0.3u
W=10u
m=1
nf=1
model=pfet_03v3
spiceprefix=X
}
N 2880 100 2850 100 {
lab=mode100}
C {devices/lab_pin.sym} 2850 100 0 0 {name=p0 sig_type=std_logic lab=mode100}
N 2920 70 2920 40 {
lab=avdd}
C {devices/lab_pin.sym} 2920 40 0 0 {name=p1 sig_type=std_logic lab=avdd}
N 2920 130 2920 160 {
lab=cg100}
C {devices/lab_pin.sym} 2920 160 0 0 {name=p2 sig_type=std_logic lab=cg100}
N 2920 100 2950 100 {
lab=avdd}
C {devices/lab_pin.sym} 2950 100 0 0 {name=p3 sig_type=std_logic lab=avdd}
C {symbols/nfet_03v3.sym} 3200 500 0 0 {name=MNsw10
L=0.3u
W=10u
m=1
nf=1
model=nfet_03v3
spiceprefix=X
}
N 3180 500 3150 500 {
lab=mode10}
C {devices/lab_pin.sym} 3150 500 0 0 {name=p0 sig_type=std_logic lab=mode10}
N 3220 470 3220 440 {
lab=cg10}
C {devices/lab_pin.sym} 3220 440 0 0 {name=p1 sig_type=std_logic lab=cg10}
N 3220 530 3220 560 {
lab=vcas}
C {devices/lab_pin.sym} 3220 560 0 0 {name=p2 sig_type=std_logic lab=vcas}
N 3220 500 3250 500 {
lab=vss}
C {devices/lab_pin.sym} 3250 500 0 0 {name=p3 sig_type=std_logic lab=vss}
C {symbols/pfet_03v3.sym} 3200 300 0 0 {name=MPsw10
L=0.3u
W=20u
m=1
nf=1
model=pfet_03v3
spiceprefix=X
}
N 3180 300 3150 300 {
lab=mode100}
C {devices/lab_pin.sym} 3150 300 0 0 {name=p0 sig_type=std_logic lab=mode100}
N 3220 270 3220 240 {
lab=vcas}
C {devices/lab_pin.sym} 3220 240 0 0 {name=p1 sig_type=std_logic lab=vcas}
N 3220 330 3220 360 {
lab=cg10}
C {devices/lab_pin.sym} 3220 360 0 0 {name=p2 sig_type=std_logic lab=cg10}
N 3220 300 3250 300 {
lab=avdd}
C {devices/lab_pin.sym} 3250 300 0 0 {name=p3 sig_type=std_logic lab=avdd}
C {symbols/pfet_03v3.sym} 3200 100 0 0 {name=MPoff10
L=0.3u
W=10u
m=1
nf=1
model=pfet_03v3
spiceprefix=X
}
N 3180 100 3150 100 {
lab=mode10}
C {devices/lab_pin.sym} 3150 100 0 0 {name=p0 sig_type=std_logic lab=mode10}
N 3220 70 3220 40 {
lab=avdd}
C {devices/lab_pin.sym} 3220 40 0 0 {name=p1 sig_type=std_logic lab=avdd}
N 3220 130 3220 160 {
lab=cg10}
C {devices/lab_pin.sym} 3220 160 0 0 {name=p2 sig_type=std_logic lab=cg10}
N 3220 100 3250 100 {
lab=avdd}
C {devices/lab_pin.sym} 3250 100 0 0 {name=p3 sig_type=std_logic lab=avdd}
