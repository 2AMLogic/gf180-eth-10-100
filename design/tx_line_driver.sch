v {xschem version=3.1.0 file_version=1.2}

}
G {}
K {}
V {}
S {}
E {}
T {tx_line_driver -- current-mode 10/100BASE-TX line driver (DR-0001 D8, D10; issue #48)} 0 -230 0 0 0.3 0.3 {layer=15}
T {Current sinks at one primary pin at a time; the transformer center tap is at avdd off chip.} 0 -205 0 0 0.3 0.3 {layer=15}
T {The sinks' drains are the pins (txp / txn); their gates are switched by the pre-drivers (vgp / vgn)} 0 -90 0 0 0.3 0.3 {layer=15}
T {through the mode gates: vgp100 / vgn100 when mode10 is low, vgp10 / vgn10 when it is high.} 0 -65 0 0 0.3 0.3 {layer=15}
T {iref100 / iref10 also carry the mode: the bias generator supplies only the live mode's current.} 0 -40 0 0 0.3 0.3 {layer=15}
T {iref100 / iref10: one ideal reference current in, one per mode; exactly one is live (the bias} 0 -180 0 0 0.3 0.3 {layer=15}
T {generator, out of scope, selects the mode).  Each diode-connected unit sets its mode's VGS; every} 0 -155 0 0 0.3 0.3 {layer=15}
T {bank is a ratio of unit devices.  t100_* / t10_*: two independent 6-bit trim words.} 0 -130 0 0 0.3 0.3 {layer=15}
T {en=0 turns both output switches off whatever pon / non / the trim words hold.} 0 -105 0 0 0.3 0.3 {layer=15}
C {devices/iopin.sym} 0 0 0 0 {name=p_txp lab=txp}
C {devices/iopin.sym} 0 40 0 0 {name=p_txn lab=txn}
C {devices/ipin.sym} 0 80 0 0 {name=p_avdd lab=avdd}
C {devices/ipin.sym} 0 120 0 0 {name=p_vss lab=vss}
C {devices/ipin.sym} 0 160 0 0 {name=p_en lab=en}
C {devices/ipin.sym} 0 200 0 0 {name=p_mode10 lab=mode10}
C {devices/ipin.sym} 0 240 0 0 {name=p_pon lab=pon}
C {devices/ipin.sym} 0 280 0 0 {name=p_non lab=non}
C {devices/ipin.sym} 0 320 0 0 {name=p_t100_0 lab=t100_0}
C {devices/ipin.sym} 0 360 0 0 {name=p_t100_1 lab=t100_1}
C {devices/ipin.sym} 0 400 0 0 {name=p_t100_2 lab=t100_2}
C {devices/ipin.sym} 0 440 0 0 {name=p_t100_3 lab=t100_3}
C {devices/ipin.sym} 0 480 0 0 {name=p_t100_4 lab=t100_4}
C {devices/ipin.sym} 0 520 0 0 {name=p_t100_5 lab=t100_5}
C {devices/ipin.sym} 0 560 0 0 {name=p_t10_0 lab=t10_0}
C {devices/ipin.sym} 0 600 0 0 {name=p_t10_1 lab=t10_1}
C {devices/ipin.sym} 0 640 0 0 {name=p_t10_2 lab=t10_2}
C {devices/ipin.sym} 0 680 0 0 {name=p_t10_3 lab=t10_3}
C {devices/ipin.sym} 0 720 0 0 {name=p_t10_4 lab=t10_4}
C {devices/ipin.sym} 0 760 0 0 {name=p_t10_5 lab=t10_5}
C {devices/iopin.sym} 0 800 0 0 {name=p_iref100 lab=iref100}
C {devices/iopin.sym} 0 840 0 0 {name=p_iref10 lab=iref10}
C {symbols/nfet_06v0.sym} 320 60 0 0 {name=Mref100
L=2u
W=50u
nf=1
m=4
model=nfet_06v0
spiceprefix=X
}
N 300 60 270 60 {
lab=iref100}
C {devices/lab_pin.sym} 270 60 0 0 {name=p0 sig_type=std_logic lab=iref100}
N 340 30 340 0 {
lab=iref100}
C {devices/lab_pin.sym} 340 0 0 0 {name=p1 sig_type=std_logic lab=iref100}
N 340 90 340 120 {
lab=vss}
C {devices/lab_pin.sym} 340 120 0 0 {name=p2 sig_type=std_logic lab=vss}
N 340 60 370 60 {
lab=vss}
C {devices/lab_pin.sym} 370 60 0 0 {name=p3 sig_type=std_logic lab=vss}
C {symbols/cap_mim_2f0fF.sym} 420 60 0 0 {name=Cbyp100
W=112u
L=112u
model=cap_mim_2f0_m3m4_noshield
spiceprefix=X
m=1
}
N 420 30 420 0 {
lab=iref100}
C {devices/lab_pin.sym} 420 0 0 0 {name=p net lab=iref100}
N 420 90 420 120 {
lab=vss}
C {devices/lab_pin.sym} 420 120 0 0 {name=p net lab=vss}
C {symbols/nfet_06v0.sym} 320 240 0 0 {name=Mref10
L=2u
W=62.5u
nf=1
m=8
model=nfet_06v0
spiceprefix=X
}
N 300 240 270 240 {
lab=iref10}
C {devices/lab_pin.sym} 270 240 0 0 {name=p0 sig_type=std_logic lab=iref10}
N 340 210 340 180 {
lab=iref10}
C {devices/lab_pin.sym} 340 180 0 0 {name=p1 sig_type=std_logic lab=iref10}
N 340 270 340 300 {
lab=vss}
C {devices/lab_pin.sym} 340 300 0 0 {name=p2 sig_type=std_logic lab=vss}
N 340 240 370 240 {
lab=vss}
C {devices/lab_pin.sym} 370 240 0 0 {name=p3 sig_type=std_logic lab=vss}
C {symbols/cap_mim_2f0fF.sym} 420 240 0 0 {name=Cbyp10
W=112u
L=112u
model=cap_mim_2f0_m3m4_noshield
spiceprefix=X
m=1
}
N 420 210 420 180 {
lab=iref10}
C {devices/lab_pin.sym} 420 180 0 0 {name=p net lab=iref10}
N 420 270 420 300 {
lab=vss}
C {devices/lab_pin.sym} 420 300 0 0 {name=p net lab=vss}
C {symbols/nfet_06v0.sym} 560 60 0 0 {name=MNsr100
L=2u
W=70u
nf=1
m=30
model=nfet_06v0
spiceprefix=X
}
N 540 60 510 60 {
lab=iref100}
C {devices/lab_pin.sym} 510 60 0 0 {name=p0 sig_type=std_logic lab=iref100}
N 580 30 580 0 {
lab=pbn}
C {devices/lab_pin.sym} 580 0 0 0 {name=p1 sig_type=std_logic lab=pbn}
N 580 90 580 120 {
lab=vss}
C {devices/lab_pin.sym} 580 120 0 0 {name=p2 sig_type=std_logic lab=vss}
N 580 60 610 60 {
lab=vss}
C {devices/lab_pin.sym} 610 60 0 0 {name=p3 sig_type=std_logic lab=vss}
C {symbols/nfet_06v0.sym} 560 240 0 0 {name=MNsr10
L=2u
W=70u
nf=1
m=30
model=nfet_06v0
spiceprefix=X
}
N 540 240 510 240 {
lab=iref10}
C {devices/lab_pin.sym} 510 240 0 0 {name=p0 sig_type=std_logic lab=iref10}
N 580 210 580 180 {
lab=pbn}
C {devices/lab_pin.sym} 580 180 0 0 {name=p1 sig_type=std_logic lab=pbn}
N 580 270 580 300 {
lab=vss}
C {devices/lab_pin.sym} 580 300 0 0 {name=p2 sig_type=std_logic lab=vss}
N 580 240 610 240 {
lab=vss}
C {devices/lab_pin.sym} 610 240 0 0 {name=p3 sig_type=std_logic lab=vss}
C {symbols/pfet_03v3.sym} 760 60 0 0 {name=MPbn
L=1u
W=100u
nf=1
m=48
model=pfet_03v3
spiceprefix=X
}
N 740 60 710 60 {
lab=pbn}
C {devices/lab_pin.sym} 710 60 0 0 {name=p0 sig_type=std_logic lab=pbn}
N 780 30 780 0 {
lab=avdd}
C {devices/lab_pin.sym} 780 0 0 0 {name=p1 sig_type=std_logic lab=avdd}
N 780 90 780 120 {
lab=pbn}
C {devices/lab_pin.sym} 780 120 0 0 {name=p2 sig_type=std_logic lab=pbn}
N 780 60 810 60 {
lab=avdd}
C {devices/lab_pin.sym} 810 60 0 0 {name=p3 sig_type=std_logic lab=avdd}
C {symbols/nfet_06v0.sym} 760 240 0 0 {name=Moff100p
L=2u
W=50u
nf=1
m=36
model=nfet_06v0
spiceprefix=X
}
N 740 240 710 240 {
lab=vgp100}
C {devices/lab_pin.sym} 710 240 0 0 {name=p0 sig_type=std_logic lab=vgp100}
N 780 210 780 180 {
lab=txp}
C {devices/lab_pin.sym} 780 180 0 0 {name=p1 sig_type=std_logic lab=txp}
N 780 270 780 300 {
lab=vss}
C {devices/lab_pin.sym} 780 300 0 0 {name=p2 sig_type=std_logic lab=vss}
N 780 240 810 240 {
lab=vss}
C {devices/lab_pin.sym} 810 240 0 0 {name=p3 sig_type=std_logic lab=vss}
C {symbols/nfet_06v0.sym} 960 240 0 0 {name=Moff100n
L=2u
W=50u
nf=1
m=36
model=nfet_06v0
spiceprefix=X
}
N 940 240 910 240 {
lab=vgn100}
C {devices/lab_pin.sym} 910 240 0 0 {name=p0 sig_type=std_logic lab=vgn100}
N 980 210 980 180 {
lab=txn}
C {devices/lab_pin.sym} 980 180 0 0 {name=p1 sig_type=std_logic lab=txn}
N 980 270 980 300 {
lab=vss}
C {devices/lab_pin.sym} 980 300 0 0 {name=p2 sig_type=std_logic lab=vss}
N 980 240 1010 240 {
lab=vss}
C {devices/lab_pin.sym} 1010 240 0 0 {name=p3 sig_type=std_logic lab=vss}
C {symbols/nfet_06v0.sym} 1160 240 0 0 {name=Moff10p
L=2u
W=62.5u
nf=1
m=72
model=nfet_06v0
spiceprefix=X
}
N 1140 240 1110 240 {
lab=vgp10}
C {devices/lab_pin.sym} 1110 240 0 0 {name=p0 sig_type=std_logic lab=vgp10}
N 1180 210 1180 180 {
lab=txp}
C {devices/lab_pin.sym} 1180 180 0 0 {name=p1 sig_type=std_logic lab=txp}
N 1180 270 1180 300 {
lab=vss}
C {devices/lab_pin.sym} 1180 300 0 0 {name=p2 sig_type=std_logic lab=vss}
N 1180 240 1210 240 {
lab=vss}
C {devices/lab_pin.sym} 1210 240 0 0 {name=p3 sig_type=std_logic lab=vss}
C {symbols/nfet_06v0.sym} 1360 240 0 0 {name=Moff10n
L=2u
W=62.5u
nf=1
m=72
model=nfet_06v0
spiceprefix=X
}
N 1340 240 1310 240 {
lab=vgn10}
C {devices/lab_pin.sym} 1310 240 0 0 {name=p0 sig_type=std_logic lab=vgn10}
N 1380 210 1380 180 {
lab=txn}
C {devices/lab_pin.sym} 1380 180 0 0 {name=p1 sig_type=std_logic lab=txn}
N 1380 270 1380 300 {
lab=vss}
C {devices/lab_pin.sym} 1380 300 0 0 {name=p2 sig_type=std_logic lab=vss}
N 1380 240 1410 240 {
lab=vss}
C {devices/lab_pin.sym} 1410 240 0 0 {name=p3 sig_type=std_logic lab=vss}
C {symbols/pfet_06v0.sym} 1560 60 0 0 {name=MPmode
L=0.55u
W=60u
nf=1
m=1
model=pfet_06v0
spiceprefix=X
}
N 1540 60 1510 60 {
lab=mode10}
C {devices/lab_pin.sym} 1510 60 0 0 {name=p0 sig_type=std_logic lab=mode10}
N 1580 30 1580 0 {
lab=avdd}
C {devices/lab_pin.sym} 1580 0 0 0 {name=p1 sig_type=std_logic lab=avdd}
N 1580 90 1580 120 {
lab=mode100}
C {devices/lab_pin.sym} 1580 120 0 0 {name=p2 sig_type=std_logic lab=mode100}
N 1580 60 1610 60 {
lab=avdd}
C {devices/lab_pin.sym} 1610 60 0 0 {name=p3 sig_type=std_logic lab=avdd}
C {symbols/nfet_06v0.sym} 1560 240 0 0 {name=MNmode
L=0.7u
W=20u
nf=1
m=1
model=nfet_06v0
spiceprefix=X
}
N 1540 240 1510 240 {
lab=mode10}
C {devices/lab_pin.sym} 1510 240 0 0 {name=p0 sig_type=std_logic lab=mode10}
N 1580 210 1580 180 {
lab=mode100}
C {devices/lab_pin.sym} 1580 180 0 0 {name=p1 sig_type=std_logic lab=mode100}
N 1580 270 1580 300 {
lab=vss}
C {devices/lab_pin.sym} 1580 300 0 0 {name=p2 sig_type=std_logic lab=vss}
N 1580 240 1610 240 {
lab=vss}
C {devices/lab_pin.sym} 1610 240 0 0 {name=p3 sig_type=std_logic lab=vss}
C {symbols/nfet_06v0.sym} 1560 420 0 0 {name=MPas100p
L=0.7u
W=100u
nf=1
m=16
model=nfet_06v0
spiceprefix=X
}
N 1540 420 1510 420 {
lab=mode100}
C {devices/lab_pin.sym} 1510 420 0 0 {name=p0 sig_type=std_logic lab=mode100}
N 1580 390 1580 360 {
lab=vgp100}
C {devices/lab_pin.sym} 1580 360 0 0 {name=p1 sig_type=std_logic lab=vgp100}
N 1580 450 1580 480 {
lab=vgp}
C {devices/lab_pin.sym} 1580 480 0 0 {name=p2 sig_type=std_logic lab=vgp}
N 1580 420 1610 420 {
lab=vss}
C {devices/lab_pin.sym} 1610 420 0 0 {name=p3 sig_type=std_logic lab=vss}
C {symbols/nfet_06v0.sym} 1760 420 0 0 {name=MPas100n
L=0.7u
W=100u
nf=1
m=16
model=nfet_06v0
spiceprefix=X
}
N 1740 420 1710 420 {
lab=mode100}
C {devices/lab_pin.sym} 1710 420 0 0 {name=p0 sig_type=std_logic lab=mode100}
N 1780 390 1780 360 {
lab=vgn100}
C {devices/lab_pin.sym} 1780 360 0 0 {name=p1 sig_type=std_logic lab=vgn100}
N 1780 450 1780 480 {
lab=vgn}
C {devices/lab_pin.sym} 1780 480 0 0 {name=p2 sig_type=std_logic lab=vgn}
N 1780 420 1810 420 {
lab=vss}
C {devices/lab_pin.sym} 1810 420 0 0 {name=p3 sig_type=std_logic lab=vss}
C {symbols/nfet_06v0.sym} 1960 420 0 0 {name=MPas10p
L=0.7u
W=100u
nf=1
m=40
model=nfet_06v0
spiceprefix=X
}
N 1940 420 1910 420 {
lab=mode10}
C {devices/lab_pin.sym} 1910 420 0 0 {name=p0 sig_type=std_logic lab=mode10}
N 1980 390 1980 360 {
lab=vgp10}
C {devices/lab_pin.sym} 1980 360 0 0 {name=p1 sig_type=std_logic lab=vgp10}
N 1980 450 1980 480 {
lab=vgp}
C {devices/lab_pin.sym} 1980 480 0 0 {name=p2 sig_type=std_logic lab=vgp}
N 1980 420 2010 420 {
lab=vss}
C {devices/lab_pin.sym} 2010 420 0 0 {name=p3 sig_type=std_logic lab=vss}
C {symbols/nfet_06v0.sym} 2160 420 0 0 {name=MPas10n
L=0.7u
W=100u
nf=1
m=40
model=nfet_06v0
spiceprefix=X
}
N 2140 420 2110 420 {
lab=mode10}
C {devices/lab_pin.sym} 2110 420 0 0 {name=p0 sig_type=std_logic lab=mode10}
N 2180 390 2180 360 {
lab=vgn10}
C {devices/lab_pin.sym} 2180 360 0 0 {name=p1 sig_type=std_logic lab=vgn10}
N 2180 450 2180 480 {
lab=vgn}
C {devices/lab_pin.sym} 2180 480 0 0 {name=p2 sig_type=std_logic lab=vgn}
N 2180 420 2210 420 {
lab=vss}
C {devices/lab_pin.sym} 2210 420 0 0 {name=p3 sig_type=std_logic lab=vss}
C {symbols/nfet_06v0.sym} 1560 600 0 0 {name=MPd100p
L=0.7u
W=20u
nf=1
m=1
model=nfet_06v0
spiceprefix=X
}
N 1540 600 1510 600 {
lab=mode10}
C {devices/lab_pin.sym} 1510 600 0 0 {name=p0 sig_type=std_logic lab=mode10}
N 1580 570 1580 540 {
lab=vgp100}
C {devices/lab_pin.sym} 1580 540 0 0 {name=p1 sig_type=std_logic lab=vgp100}
N 1580 630 1580 660 {
lab=vss}
C {devices/lab_pin.sym} 1580 660 0 0 {name=p2 sig_type=std_logic lab=vss}
N 1580 600 1610 600 {
lab=vss}
C {devices/lab_pin.sym} 1610 600 0 0 {name=p3 sig_type=std_logic lab=vss}
C {symbols/nfet_06v0.sym} 1760 600 0 0 {name=MPd100n
L=0.7u
W=20u
nf=1
m=1
model=nfet_06v0
spiceprefix=X
}
N 1740 600 1710 600 {
lab=mode10}
C {devices/lab_pin.sym} 1710 600 0 0 {name=p0 sig_type=std_logic lab=mode10}
N 1780 570 1780 540 {
lab=vgn100}
C {devices/lab_pin.sym} 1780 540 0 0 {name=p1 sig_type=std_logic lab=vgn100}
N 1780 630 1780 660 {
lab=vss}
C {devices/lab_pin.sym} 1780 660 0 0 {name=p2 sig_type=std_logic lab=vss}
N 1780 600 1810 600 {
lab=vss}
C {devices/lab_pin.sym} 1810 600 0 0 {name=p3 sig_type=std_logic lab=vss}
C {symbols/nfet_06v0.sym} 1960 600 0 0 {name=MPd10p
L=0.7u
W=20u
nf=1
m=1
model=nfet_06v0
spiceprefix=X
}
N 1940 600 1910 600 {
lab=mode100}
C {devices/lab_pin.sym} 1910 600 0 0 {name=p0 sig_type=std_logic lab=mode100}
N 1980 570 1980 540 {
lab=vgp10}
C {devices/lab_pin.sym} 1980 540 0 0 {name=p1 sig_type=std_logic lab=vgp10}
N 1980 630 1980 660 {
lab=vss}
C {devices/lab_pin.sym} 1980 660 0 0 {name=p2 sig_type=std_logic lab=vss}
N 1980 600 2010 600 {
lab=vss}
C {devices/lab_pin.sym} 2010 600 0 0 {name=p3 sig_type=std_logic lab=vss}
C {symbols/nfet_06v0.sym} 2160 600 0 0 {name=MPd10n
L=0.7u
W=20u
nf=1
m=1
model=nfet_06v0
spiceprefix=X
}
N 2140 600 2110 600 {
lab=mode100}
C {devices/lab_pin.sym} 2110 600 0 0 {name=p0 sig_type=std_logic lab=mode100}
N 2180 570 2180 540 {
lab=vgn10}
C {devices/lab_pin.sym} 2180 540 0 0 {name=p1 sig_type=std_logic lab=vgn10}
N 2180 630 2180 660 {
lab=vss}
C {devices/lab_pin.sym} 2180 660 0 0 {name=p2 sig_type=std_logic lab=vss}
N 2180 600 2210 600 {
lab=vss}
C {devices/lab_pin.sym} 2210 600 0 0 {name=p3 sig_type=std_logic lab=vss}
C {symbols/pfet_06v0.sym} 1560 800 0 0 {name=MPasp100p
L=0.55u
W=100u
nf=1
m=16
model=pfet_06v0
spiceprefix=X
}
N 1540 800 1510 800 {
lab=mode10}
C {devices/lab_pin.sym} 1510 800 0 0 {name=p0 sig_type=std_logic lab=mode10}
N 1580 770 1580 740 {
lab=vgp}
C {devices/lab_pin.sym} 1580 740 0 0 {name=p1 sig_type=std_logic lab=vgp}
N 1580 830 1580 860 {
lab=vgp100}
C {devices/lab_pin.sym} 1580 860 0 0 {name=p2 sig_type=std_logic lab=vgp100}
N 1580 800 1610 800 {
lab=avdd}
C {devices/lab_pin.sym} 1610 800 0 0 {name=p3 sig_type=std_logic lab=avdd}
C {symbols/pfet_06v0.sym} 1760 800 0 0 {name=MPasp100n
L=0.55u
W=100u
nf=1
m=16
model=pfet_06v0
spiceprefix=X
}
N 1740 800 1710 800 {
lab=mode10}
C {devices/lab_pin.sym} 1710 800 0 0 {name=p0 sig_type=std_logic lab=mode10}
N 1780 770 1780 740 {
lab=vgn}
C {devices/lab_pin.sym} 1780 740 0 0 {name=p1 sig_type=std_logic lab=vgn}
N 1780 830 1780 860 {
lab=vgn100}
C {devices/lab_pin.sym} 1780 860 0 0 {name=p2 sig_type=std_logic lab=vgn100}
N 1780 800 1810 800 {
lab=avdd}
C {devices/lab_pin.sym} 1810 800 0 0 {name=p3 sig_type=std_logic lab=avdd}
C {symbols/pfet_06v0.sym} 1960 800 0 0 {name=MPasp10p
L=0.55u
W=100u
nf=1
m=40
model=pfet_06v0
spiceprefix=X
}
N 1940 800 1910 800 {
lab=mode100}
C {devices/lab_pin.sym} 1910 800 0 0 {name=p0 sig_type=std_logic lab=mode100}
N 1980 770 1980 740 {
lab=vgp}
C {devices/lab_pin.sym} 1980 740 0 0 {name=p1 sig_type=std_logic lab=vgp}
N 1980 830 1980 860 {
lab=vgp10}
C {devices/lab_pin.sym} 1980 860 0 0 {name=p2 sig_type=std_logic lab=vgp10}
N 1980 800 2010 800 {
lab=avdd}
C {devices/lab_pin.sym} 2010 800 0 0 {name=p3 sig_type=std_logic lab=avdd}
C {symbols/pfet_06v0.sym} 2160 800 0 0 {name=MPasp10n
L=0.55u
W=100u
nf=1
m=40
model=pfet_06v0
spiceprefix=X
}
N 2140 800 2110 800 {
lab=mode100}
C {devices/lab_pin.sym} 2110 800 0 0 {name=p0 sig_type=std_logic lab=mode100}
N 2180 770 2180 740 {
lab=vgn}
C {devices/lab_pin.sym} 2180 740 0 0 {name=p1 sig_type=std_logic lab=vgn}
N 2180 830 2180 860 {
lab=vgn10}
C {devices/lab_pin.sym} 2180 860 0 0 {name=p2 sig_type=std_logic lab=vgn10}
N 2180 800 2210 800 {
lab=avdd}
C {devices/lab_pin.sym} 2210 800 0 0 {name=p3 sig_type=std_logic lab=avdd}
C {txdrv_bit.sym} 2600 60 0 0 {name=XB100p0
w=50u
l=2u
pw=3.125u
pm=4
cnt=1
}
N 2500 90 2470 120 {
lab=vgp100}
C {devices/lab_pin.sym} 2470 120 0 0 {name=p0 sig_type=std_logic lab=vgp100}
N 2500 60 2470 60 {
lab=t100_0}
C {devices/lab_pin.sym} 2470 60 0 0 {name=p1 sig_type=std_logic lab=t100_0}
N 2700 60 2730 60 {
lab=txp}
C {devices/lab_pin.sym} 2730 60 0 0 {name=p2 sig_type=std_logic lab=txp}
N 2600 -10 2600 -40 {
lab=avdd}
C {devices/lab_pin.sym} 2600 -40 0 0 {name=p3 sig_type=std_logic lab=avdd}
N 2600 130 2600 160 {
lab=vss}
C {devices/lab_pin.sym} 2600 160 0 0 {name=p4 sig_type=std_logic lab=vss}
C {txdrv_bit.sym} 2880 60 0 0 {name=XB100p1
w=50u
l=2u
pw=6.25u
pm=4
cnt=2
}
N 2780 90 2750 120 {
lab=vgp100}
C {devices/lab_pin.sym} 2750 120 0 0 {name=p0 sig_type=std_logic lab=vgp100}
N 2780 60 2750 60 {
lab=t100_1}
C {devices/lab_pin.sym} 2750 60 0 0 {name=p1 sig_type=std_logic lab=t100_1}
N 2980 60 3010 60 {
lab=txp}
C {devices/lab_pin.sym} 3010 60 0 0 {name=p2 sig_type=std_logic lab=txp}
N 2880 -10 2880 -40 {
lab=avdd}
C {devices/lab_pin.sym} 2880 -40 0 0 {name=p3 sig_type=std_logic lab=avdd}
N 2880 130 2880 160 {
lab=vss}
C {devices/lab_pin.sym} 2880 160 0 0 {name=p4 sig_type=std_logic lab=vss}
C {txdrv_bit.sym} 3160 60 0 0 {name=XB100p2
w=50u
l=2u
pw=12.5u
pm=4
cnt=4
}
N 3060 90 3030 120 {
lab=vgp100}
C {devices/lab_pin.sym} 3030 120 0 0 {name=p0 sig_type=std_logic lab=vgp100}
N 3060 60 3030 60 {
lab=t100_2}
C {devices/lab_pin.sym} 3030 60 0 0 {name=p1 sig_type=std_logic lab=t100_2}
N 3260 60 3290 60 {
lab=txp}
C {devices/lab_pin.sym} 3290 60 0 0 {name=p2 sig_type=std_logic lab=txp}
N 3160 -10 3160 -40 {
lab=avdd}
C {devices/lab_pin.sym} 3160 -40 0 0 {name=p3 sig_type=std_logic lab=avdd}
N 3160 130 3160 160 {
lab=vss}
C {devices/lab_pin.sym} 3160 160 0 0 {name=p4 sig_type=std_logic lab=vss}
C {txdrv_bit.sym} 3440 60 0 0 {name=XB100p3
w=50u
l=2u
pw=25u
pm=4
cnt=8
}
N 3340 90 3310 120 {
lab=vgp100}
C {devices/lab_pin.sym} 3310 120 0 0 {name=p0 sig_type=std_logic lab=vgp100}
N 3340 60 3310 60 {
lab=t100_3}
C {devices/lab_pin.sym} 3310 60 0 0 {name=p1 sig_type=std_logic lab=t100_3}
N 3540 60 3570 60 {
lab=txp}
C {devices/lab_pin.sym} 3570 60 0 0 {name=p2 sig_type=std_logic lab=txp}
N 3440 -10 3440 -40 {
lab=avdd}
C {devices/lab_pin.sym} 3440 -40 0 0 {name=p3 sig_type=std_logic lab=avdd}
N 3440 130 3440 160 {
lab=vss}
C {devices/lab_pin.sym} 3440 160 0 0 {name=p4 sig_type=std_logic lab=vss}
C {txdrv_bit.sym} 3720 60 0 0 {name=XB100p4
w=50u
l=2u
pw=50u
pm=4
cnt=16
}
N 3620 90 3590 120 {
lab=vgp100}
C {devices/lab_pin.sym} 3590 120 0 0 {name=p0 sig_type=std_logic lab=vgp100}
N 3620 60 3590 60 {
lab=t100_4}
C {devices/lab_pin.sym} 3590 60 0 0 {name=p1 sig_type=std_logic lab=t100_4}
N 3820 60 3850 60 {
lab=txp}
C {devices/lab_pin.sym} 3850 60 0 0 {name=p2 sig_type=std_logic lab=txp}
N 3720 -10 3720 -40 {
lab=avdd}
C {devices/lab_pin.sym} 3720 -40 0 0 {name=p3 sig_type=std_logic lab=avdd}
N 3720 130 3720 160 {
lab=vss}
C {devices/lab_pin.sym} 3720 160 0 0 {name=p4 sig_type=std_logic lab=vss}
C {txdrv_bit.sym} 4000 60 0 0 {name=XB100p5
w=50u
l=2u
pw=100u
pm=4
cnt=32
}
N 3900 90 3870 120 {
lab=vgp100}
C {devices/lab_pin.sym} 3870 120 0 0 {name=p0 sig_type=std_logic lab=vgp100}
N 3900 60 3870 60 {
lab=t100_5}
C {devices/lab_pin.sym} 3870 60 0 0 {name=p1 sig_type=std_logic lab=t100_5}
N 4100 60 4130 60 {
lab=txp}
C {devices/lab_pin.sym} 4130 60 0 0 {name=p2 sig_type=std_logic lab=txp}
N 4000 -10 4000 -40 {
lab=avdd}
C {devices/lab_pin.sym} 4000 -40 0 0 {name=p3 sig_type=std_logic lab=avdd}
N 4000 130 4000 160 {
lab=vss}
C {devices/lab_pin.sym} 4000 160 0 0 {name=p4 sig_type=std_logic lab=vss}
C {txdrv_bit.sym} 2600 340 0 0 {name=XB100n0
w=50u
l=2u
pw=3.125u
pm=4
cnt=1
}
N 2500 370 2470 400 {
lab=vgn100}
C {devices/lab_pin.sym} 2470 400 0 0 {name=p0 sig_type=std_logic lab=vgn100}
N 2500 340 2470 340 {
lab=t100_0}
C {devices/lab_pin.sym} 2470 340 0 0 {name=p1 sig_type=std_logic lab=t100_0}
N 2700 340 2730 340 {
lab=txn}
C {devices/lab_pin.sym} 2730 340 0 0 {name=p2 sig_type=std_logic lab=txn}
N 2600 270 2600 240 {
lab=avdd}
C {devices/lab_pin.sym} 2600 240 0 0 {name=p3 sig_type=std_logic lab=avdd}
N 2600 410 2600 440 {
lab=vss}
C {devices/lab_pin.sym} 2600 440 0 0 {name=p4 sig_type=std_logic lab=vss}
C {txdrv_bit.sym} 2880 340 0 0 {name=XB100n1
w=50u
l=2u
pw=6.25u
pm=4
cnt=2
}
N 2780 370 2750 400 {
lab=vgn100}
C {devices/lab_pin.sym} 2750 400 0 0 {name=p0 sig_type=std_logic lab=vgn100}
N 2780 340 2750 340 {
lab=t100_1}
C {devices/lab_pin.sym} 2750 340 0 0 {name=p1 sig_type=std_logic lab=t100_1}
N 2980 340 3010 340 {
lab=txn}
C {devices/lab_pin.sym} 3010 340 0 0 {name=p2 sig_type=std_logic lab=txn}
N 2880 270 2880 240 {
lab=avdd}
C {devices/lab_pin.sym} 2880 240 0 0 {name=p3 sig_type=std_logic lab=avdd}
N 2880 410 2880 440 {
lab=vss}
C {devices/lab_pin.sym} 2880 440 0 0 {name=p4 sig_type=std_logic lab=vss}
C {txdrv_bit.sym} 3160 340 0 0 {name=XB100n2
w=50u
l=2u
pw=12.5u
pm=4
cnt=4
}
N 3060 370 3030 400 {
lab=vgn100}
C {devices/lab_pin.sym} 3030 400 0 0 {name=p0 sig_type=std_logic lab=vgn100}
N 3060 340 3030 340 {
lab=t100_2}
C {devices/lab_pin.sym} 3030 340 0 0 {name=p1 sig_type=std_logic lab=t100_2}
N 3260 340 3290 340 {
lab=txn}
C {devices/lab_pin.sym} 3290 340 0 0 {name=p2 sig_type=std_logic lab=txn}
N 3160 270 3160 240 {
lab=avdd}
C {devices/lab_pin.sym} 3160 240 0 0 {name=p3 sig_type=std_logic lab=avdd}
N 3160 410 3160 440 {
lab=vss}
C {devices/lab_pin.sym} 3160 440 0 0 {name=p4 sig_type=std_logic lab=vss}
C {txdrv_bit.sym} 3440 340 0 0 {name=XB100n3
w=50u
l=2u
pw=25u
pm=4
cnt=8
}
N 3340 370 3310 400 {
lab=vgn100}
C {devices/lab_pin.sym} 3310 400 0 0 {name=p0 sig_type=std_logic lab=vgn100}
N 3340 340 3310 340 {
lab=t100_3}
C {devices/lab_pin.sym} 3310 340 0 0 {name=p1 sig_type=std_logic lab=t100_3}
N 3540 340 3570 340 {
lab=txn}
C {devices/lab_pin.sym} 3570 340 0 0 {name=p2 sig_type=std_logic lab=txn}
N 3440 270 3440 240 {
lab=avdd}
C {devices/lab_pin.sym} 3440 240 0 0 {name=p3 sig_type=std_logic lab=avdd}
N 3440 410 3440 440 {
lab=vss}
C {devices/lab_pin.sym} 3440 440 0 0 {name=p4 sig_type=std_logic lab=vss}
C {txdrv_bit.sym} 3720 340 0 0 {name=XB100n4
w=50u
l=2u
pw=50u
pm=4
cnt=16
}
N 3620 370 3590 400 {
lab=vgn100}
C {devices/lab_pin.sym} 3590 400 0 0 {name=p0 sig_type=std_logic lab=vgn100}
N 3620 340 3590 340 {
lab=t100_4}
C {devices/lab_pin.sym} 3590 340 0 0 {name=p1 sig_type=std_logic lab=t100_4}
N 3820 340 3850 340 {
lab=txn}
C {devices/lab_pin.sym} 3850 340 0 0 {name=p2 sig_type=std_logic lab=txn}
N 3720 270 3720 240 {
lab=avdd}
C {devices/lab_pin.sym} 3720 240 0 0 {name=p3 sig_type=std_logic lab=avdd}
N 3720 410 3720 440 {
lab=vss}
C {devices/lab_pin.sym} 3720 440 0 0 {name=p4 sig_type=std_logic lab=vss}
C {txdrv_bit.sym} 4000 340 0 0 {name=XB100n5
w=50u
l=2u
pw=100u
pm=4
cnt=32
}
N 3900 370 3870 400 {
lab=vgn100}
C {devices/lab_pin.sym} 3870 400 0 0 {name=p0 sig_type=std_logic lab=vgn100}
N 3900 340 3870 340 {
lab=t100_5}
C {devices/lab_pin.sym} 3870 340 0 0 {name=p1 sig_type=std_logic lab=t100_5}
N 4100 340 4130 340 {
lab=txn}
C {devices/lab_pin.sym} 4130 340 0 0 {name=p2 sig_type=std_logic lab=txn}
N 4000 270 4000 240 {
lab=avdd}
C {devices/lab_pin.sym} 4000 240 0 0 {name=p3 sig_type=std_logic lab=avdd}
N 4000 410 4000 440 {
lab=vss}
C {devices/lab_pin.sym} 4000 440 0 0 {name=p4 sig_type=std_logic lab=vss}
C {txdrv_bit.sym} 2600 620 0 0 {name=XB10p0
w=62.5u
l=2u
pw=3.125u
pm=12
cnt=2
}
N 2500 650 2470 680 {
lab=vgp10}
C {devices/lab_pin.sym} 2470 680 0 0 {name=p0 sig_type=std_logic lab=vgp10}
N 2500 620 2470 620 {
lab=t10_0}
C {devices/lab_pin.sym} 2470 620 0 0 {name=p1 sig_type=std_logic lab=t10_0}
N 2700 620 2730 620 {
lab=txp}
C {devices/lab_pin.sym} 2730 620 0 0 {name=p2 sig_type=std_logic lab=txp}
N 2600 550 2600 520 {
lab=avdd}
C {devices/lab_pin.sym} 2600 520 0 0 {name=p3 sig_type=std_logic lab=avdd}
N 2600 690 2600 720 {
lab=vss}
C {devices/lab_pin.sym} 2600 720 0 0 {name=p4 sig_type=std_logic lab=vss}
C {txdrv_bit.sym} 2880 620 0 0 {name=XB10p1
w=62.5u
l=2u
pw=6.25u
pm=12
cnt=4
}
N 2780 650 2750 680 {
lab=vgp10}
C {devices/lab_pin.sym} 2750 680 0 0 {name=p0 sig_type=std_logic lab=vgp10}
N 2780 620 2750 620 {
lab=t10_1}
C {devices/lab_pin.sym} 2750 620 0 0 {name=p1 sig_type=std_logic lab=t10_1}
N 2980 620 3010 620 {
lab=txp}
C {devices/lab_pin.sym} 3010 620 0 0 {name=p2 sig_type=std_logic lab=txp}
N 2880 550 2880 520 {
lab=avdd}
C {devices/lab_pin.sym} 2880 520 0 0 {name=p3 sig_type=std_logic lab=avdd}
N 2880 690 2880 720 {
lab=vss}
C {devices/lab_pin.sym} 2880 720 0 0 {name=p4 sig_type=std_logic lab=vss}
C {txdrv_bit.sym} 3160 620 0 0 {name=XB10p2
w=62.5u
l=2u
pw=12.5u
pm=12
cnt=8
}
N 3060 650 3030 680 {
lab=vgp10}
C {devices/lab_pin.sym} 3030 680 0 0 {name=p0 sig_type=std_logic lab=vgp10}
N 3060 620 3030 620 {
lab=t10_2}
C {devices/lab_pin.sym} 3030 620 0 0 {name=p1 sig_type=std_logic lab=t10_2}
N 3260 620 3290 620 {
lab=txp}
C {devices/lab_pin.sym} 3290 620 0 0 {name=p2 sig_type=std_logic lab=txp}
N 3160 550 3160 520 {
lab=avdd}
C {devices/lab_pin.sym} 3160 520 0 0 {name=p3 sig_type=std_logic lab=avdd}
N 3160 690 3160 720 {
lab=vss}
C {devices/lab_pin.sym} 3160 720 0 0 {name=p4 sig_type=std_logic lab=vss}
C {txdrv_bit.sym} 3440 620 0 0 {name=XB10p3
w=62.5u
l=2u
pw=25u
pm=12
cnt=16
}
N 3340 650 3310 680 {
lab=vgp10}
C {devices/lab_pin.sym} 3310 680 0 0 {name=p0 sig_type=std_logic lab=vgp10}
N 3340 620 3310 620 {
lab=t10_3}
C {devices/lab_pin.sym} 3310 620 0 0 {name=p1 sig_type=std_logic lab=t10_3}
N 3540 620 3570 620 {
lab=txp}
C {devices/lab_pin.sym} 3570 620 0 0 {name=p2 sig_type=std_logic lab=txp}
N 3440 550 3440 520 {
lab=avdd}
C {devices/lab_pin.sym} 3440 520 0 0 {name=p3 sig_type=std_logic lab=avdd}
N 3440 690 3440 720 {
lab=vss}
C {devices/lab_pin.sym} 3440 720 0 0 {name=p4 sig_type=std_logic lab=vss}
C {txdrv_bit.sym} 3720 620 0 0 {name=XB10p4
w=62.5u
l=2u
pw=50u
pm=12
cnt=32
}
N 3620 650 3590 680 {
lab=vgp10}
C {devices/lab_pin.sym} 3590 680 0 0 {name=p0 sig_type=std_logic lab=vgp10}
N 3620 620 3590 620 {
lab=t10_4}
C {devices/lab_pin.sym} 3590 620 0 0 {name=p1 sig_type=std_logic lab=t10_4}
N 3820 620 3850 620 {
lab=txp}
C {devices/lab_pin.sym} 3850 620 0 0 {name=p2 sig_type=std_logic lab=txp}
N 3720 550 3720 520 {
lab=avdd}
C {devices/lab_pin.sym} 3720 520 0 0 {name=p3 sig_type=std_logic lab=avdd}
N 3720 690 3720 720 {
lab=vss}
C {devices/lab_pin.sym} 3720 720 0 0 {name=p4 sig_type=std_logic lab=vss}
C {txdrv_bit.sym} 4000 620 0 0 {name=XB10p5
w=62.5u
l=2u
pw=100u
pm=12
cnt=64
}
N 3900 650 3870 680 {
lab=vgp10}
C {devices/lab_pin.sym} 3870 680 0 0 {name=p0 sig_type=std_logic lab=vgp10}
N 3900 620 3870 620 {
lab=t10_5}
C {devices/lab_pin.sym} 3870 620 0 0 {name=p1 sig_type=std_logic lab=t10_5}
N 4100 620 4130 620 {
lab=txp}
C {devices/lab_pin.sym} 4130 620 0 0 {name=p2 sig_type=std_logic lab=txp}
N 4000 550 4000 520 {
lab=avdd}
C {devices/lab_pin.sym} 4000 520 0 0 {name=p3 sig_type=std_logic lab=avdd}
N 4000 690 4000 720 {
lab=vss}
C {devices/lab_pin.sym} 4000 720 0 0 {name=p4 sig_type=std_logic lab=vss}
C {txdrv_bit.sym} 2600 900 0 0 {name=XB10n0
w=62.5u
l=2u
pw=3.125u
pm=12
cnt=2
}
N 2500 930 2470 960 {
lab=vgn10}
C {devices/lab_pin.sym} 2470 960 0 0 {name=p0 sig_type=std_logic lab=vgn10}
N 2500 900 2470 900 {
lab=t10_0}
C {devices/lab_pin.sym} 2470 900 0 0 {name=p1 sig_type=std_logic lab=t10_0}
N 2700 900 2730 900 {
lab=txn}
C {devices/lab_pin.sym} 2730 900 0 0 {name=p2 sig_type=std_logic lab=txn}
N 2600 830 2600 800 {
lab=avdd}
C {devices/lab_pin.sym} 2600 800 0 0 {name=p3 sig_type=std_logic lab=avdd}
N 2600 970 2600 1000 {
lab=vss}
C {devices/lab_pin.sym} 2600 1000 0 0 {name=p4 sig_type=std_logic lab=vss}
C {txdrv_bit.sym} 2880 900 0 0 {name=XB10n1
w=62.5u
l=2u
pw=6.25u
pm=12
cnt=4
}
N 2780 930 2750 960 {
lab=vgn10}
C {devices/lab_pin.sym} 2750 960 0 0 {name=p0 sig_type=std_logic lab=vgn10}
N 2780 900 2750 900 {
lab=t10_1}
C {devices/lab_pin.sym} 2750 900 0 0 {name=p1 sig_type=std_logic lab=t10_1}
N 2980 900 3010 900 {
lab=txn}
C {devices/lab_pin.sym} 3010 900 0 0 {name=p2 sig_type=std_logic lab=txn}
N 2880 830 2880 800 {
lab=avdd}
C {devices/lab_pin.sym} 2880 800 0 0 {name=p3 sig_type=std_logic lab=avdd}
N 2880 970 2880 1000 {
lab=vss}
C {devices/lab_pin.sym} 2880 1000 0 0 {name=p4 sig_type=std_logic lab=vss}
C {txdrv_bit.sym} 3160 900 0 0 {name=XB10n2
w=62.5u
l=2u
pw=12.5u
pm=12
cnt=8
}
N 3060 930 3030 960 {
lab=vgn10}
C {devices/lab_pin.sym} 3030 960 0 0 {name=p0 sig_type=std_logic lab=vgn10}
N 3060 900 3030 900 {
lab=t10_2}
C {devices/lab_pin.sym} 3030 900 0 0 {name=p1 sig_type=std_logic lab=t10_2}
N 3260 900 3290 900 {
lab=txn}
C {devices/lab_pin.sym} 3290 900 0 0 {name=p2 sig_type=std_logic lab=txn}
N 3160 830 3160 800 {
lab=avdd}
C {devices/lab_pin.sym} 3160 800 0 0 {name=p3 sig_type=std_logic lab=avdd}
N 3160 970 3160 1000 {
lab=vss}
C {devices/lab_pin.sym} 3160 1000 0 0 {name=p4 sig_type=std_logic lab=vss}
C {txdrv_bit.sym} 3440 900 0 0 {name=XB10n3
w=62.5u
l=2u
pw=25u
pm=12
cnt=16
}
N 3340 930 3310 960 {
lab=vgn10}
C {devices/lab_pin.sym} 3310 960 0 0 {name=p0 sig_type=std_logic lab=vgn10}
N 3340 900 3310 900 {
lab=t10_3}
C {devices/lab_pin.sym} 3310 900 0 0 {name=p1 sig_type=std_logic lab=t10_3}
N 3540 900 3570 900 {
lab=txn}
C {devices/lab_pin.sym} 3570 900 0 0 {name=p2 sig_type=std_logic lab=txn}
N 3440 830 3440 800 {
lab=avdd}
C {devices/lab_pin.sym} 3440 800 0 0 {name=p3 sig_type=std_logic lab=avdd}
N 3440 970 3440 1000 {
lab=vss}
C {devices/lab_pin.sym} 3440 1000 0 0 {name=p4 sig_type=std_logic lab=vss}
C {txdrv_bit.sym} 3720 900 0 0 {name=XB10n4
w=62.5u
l=2u
pw=50u
pm=12
cnt=32
}
N 3620 930 3590 960 {
lab=vgn10}
C {devices/lab_pin.sym} 3590 960 0 0 {name=p0 sig_type=std_logic lab=vgn10}
N 3620 900 3590 900 {
lab=t10_4}
C {devices/lab_pin.sym} 3590 900 0 0 {name=p1 sig_type=std_logic lab=t10_4}
N 3820 900 3850 900 {
lab=txn}
C {devices/lab_pin.sym} 3850 900 0 0 {name=p2 sig_type=std_logic lab=txn}
N 3720 830 3720 800 {
lab=avdd}
C {devices/lab_pin.sym} 3720 800 0 0 {name=p3 sig_type=std_logic lab=avdd}
N 3720 970 3720 1000 {
lab=vss}
C {devices/lab_pin.sym} 3720 1000 0 0 {name=p4 sig_type=std_logic lab=vss}
C {txdrv_bit.sym} 4000 900 0 0 {name=XB10n5
w=62.5u
l=2u
pw=100u
pm=12
cnt=64
}
N 3900 930 3870 960 {
lab=vgn10}
C {devices/lab_pin.sym} 3870 960 0 0 {name=p0 sig_type=std_logic lab=vgn10}
N 3900 900 3870 900 {
lab=t10_5}
C {devices/lab_pin.sym} 3870 900 0 0 {name=p1 sig_type=std_logic lab=t10_5}
N 4100 900 4130 900 {
lab=txn}
C {devices/lab_pin.sym} 4130 900 0 0 {name=p2 sig_type=std_logic lab=txn}
N 4000 830 4000 800 {
lab=avdd}
C {devices/lab_pin.sym} 4000 800 0 0 {name=p3 sig_type=std_logic lab=avdd}
N 4000 970 4000 1000 {
lab=vss}
C {devices/lab_pin.sym} 4000 1000 0 0 {name=p4 sig_type=std_logic lab=vss}
C {txdrv_pre.sym} 1720 1300 0 0 {name=XPDp

}
N 1600 1360 1570 1390 {
lab=en}
C {devices/lab_pin.sym} 1570 1390 0 0 {name=p0 sig_type=std_logic lab=en}
N 1600 1300 1570 1300 {
lab=pon}
C {devices/lab_pin.sym} 1570 1300 0 0 {name=p1 sig_type=std_logic lab=pon}
N 1720 1210 1720 1180 {
lab=avdd}
C {devices/lab_pin.sym} 1720 1180 0 0 {name=p2 sig_type=std_logic lab=avdd}
N 1720 1390 1720 1420 {
lab=vss}
C {devices/lab_pin.sym} 1720 1420 0 0 {name=p3 sig_type=std_logic lab=vss}
N 1840 1360 1870 1390 {
lab=iref100}
C {devices/lab_pin.sym} 1870 1390 0 0 {name=p4 sig_type=std_logic lab=iref100}
N 1840 1390 1870 1420 {
lab=iref10}
C {devices/lab_pin.sym} 1870 1420 0 0 {name=p5 sig_type=std_logic lab=iref10}
N 1840 1300 1870 1300 {
lab=pbn}
C {devices/lab_pin.sym} 1870 1300 0 0 {name=p6 sig_type=std_logic lab=pbn}
N 1600 1240 1570 1210 {
lab=vgp}
C {devices/lab_pin.sym} 1570 1210 0 0 {name=p7 sig_type=std_logic lab=vgp}
C {txdrv_pre.sym} 2200 1300 0 0 {name=XPDn

}
N 2080 1360 2050 1390 {
lab=en}
C {devices/lab_pin.sym} 2050 1390 0 0 {name=p0 sig_type=std_logic lab=en}
N 2080 1300 2050 1300 {
lab=non}
C {devices/lab_pin.sym} 2050 1300 0 0 {name=p1 sig_type=std_logic lab=non}
N 2200 1210 2200 1180 {
lab=avdd}
C {devices/lab_pin.sym} 2200 1180 0 0 {name=p2 sig_type=std_logic lab=avdd}
N 2200 1390 2200 1420 {
lab=vss}
C {devices/lab_pin.sym} 2200 1420 0 0 {name=p3 sig_type=std_logic lab=vss}
N 2320 1360 2350 1390 {
lab=iref100}
C {devices/lab_pin.sym} 2350 1390 0 0 {name=p4 sig_type=std_logic lab=iref100}
N 2320 1390 2350 1420 {
lab=iref10}
C {devices/lab_pin.sym} 2350 1420 0 0 {name=p5 sig_type=std_logic lab=iref10}
N 2320 1300 2350 1300 {
lab=pbn}
C {devices/lab_pin.sym} 2350 1300 0 0 {name=p6 sig_type=std_logic lab=pbn}
N 2080 1240 2050 1210 {
lab=vgn}
C {devices/lab_pin.sym} 2050 1210 0 0 {name=p7 sig_type=std_logic lab=vgn}
C {symbols/cap_mim_2f0fF.sym} 1720 1500 0 0 {name=Cslewp
W=90u
L=90u
model=cap_mim_2f0_m3m4_noshield
spiceprefix=X
m=1
}
N 1720 1470 1720 1440 {
lab=vgp}
C {devices/lab_pin.sym} 1720 1440 0 0 {name=p net lab=vgp}
N 1720 1530 1720 1560 {
lab=vss}
C {devices/lab_pin.sym} 1720 1560 0 0 {name=p net lab=vss}
C {symbols/cap_mim_2f0fF.sym} 2200 1500 0 0 {name=Cslewn
W=90u
L=90u
model=cap_mim_2f0_m3m4_noshield
spiceprefix=X
m=1
}
N 2200 1470 2200 1440 {
lab=vgn}
C {devices/lab_pin.sym} 2200 1440 0 0 {name=p net lab=vgn}
N 2200 1530 2200 1560 {
lab=vss}
C {devices/lab_pin.sym} 2200 1560 0 0 {name=p net lab=vss}
