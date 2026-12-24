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
m=10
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
m=10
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
m=4
model=pfet_03v3
spiceprefix=X
}
N 740 60 710 60 {
lab=pbn}
C {devices/lab_pin.sym} 710 60 0 0 {name=p0 sig_type=std_logic lab=pbn}
N 780 30 780 0 {
lab=pbn}
C {devices/lab_pin.sym} 780 0 0 0 {name=p1 sig_type=std_logic lab=pbn}
N 780 90 780 120 {
lab=avdd}
C {devices/lab_pin.sym} 780 120 0 0 {name=p2 sig_type=std_logic lab=avdd}
N 780 60 810 60 {
lab=avdd}
C {devices/lab_pin.sym} 810 60 0 0 {name=p3 sig_type=std_logic lab=avdd}
C {symbols/nfet_06v0.sym} 760 240 0 0 {name=Moff100p
L=2u
W=50u
nf=1
m=47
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
m=47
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
m=94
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
m=94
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
C {symbols/pfet_03v3.sym} 1560 60 0 0 {name=MPmode
L=0.3u
W=4u
nf=1
m=1
model=pfet_03v3
spiceprefix=X
}
N 1540 60 1510 60 {
lab=mode10}
C {devices/lab_pin.sym} 1510 60 0 0 {name=p0 sig_type=std_logic lab=mode10}
N 1580 30 1580 0 {
lab=mode100}
C {devices/lab_pin.sym} 1580 0 0 0 {name=p1 sig_type=std_logic lab=mode100}
N 1580 90 1580 120 {
lab=avdd}
C {devices/lab_pin.sym} 1580 120 0 0 {name=p2 sig_type=std_logic lab=avdd}
N 1580 60 1610 60 {
lab=avdd}
C {devices/lab_pin.sym} 1610 60 0 0 {name=p3 sig_type=std_logic lab=avdd}
C {symbols/nfet_03v3.sym} 1560 240 0 0 {name=MNmode
L=0.3u
W=4u
nf=1
m=1
model=nfet_03v3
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
C {symbols/nfet_03v3.sym} 1560 420 0 0 {name=MPas100p
L=0.3u
W=80u
nf=1
m=1
model=nfet_03v3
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
C {symbols/nfet_03v3.sym} 1760 420 0 0 {name=MPas100n
L=0.3u
W=80u
nf=1
m=1
model=nfet_03v3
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
C {symbols/nfet_03v3.sym} 1960 420 0 0 {name=MPas10p
L=0.3u
W=80u
nf=1
m=1
model=nfet_03v3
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
C {symbols/nfet_03v3.sym} 2160 420 0 0 {name=MPas10n
L=0.3u
W=80u
nf=1
m=1
model=nfet_03v3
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
C {symbols/nfet_03v3.sym} 1560 600 0 0 {name=MPd100p
L=0.3u
W=10u
nf=1
m=1
model=nfet_03v3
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
C {symbols/nfet_03v3.sym} 1760 600 0 0 {name=MPd100n
L=0.3u
W=10u
nf=1
m=1
model=nfet_03v3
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
C {symbols/nfet_03v3.sym} 1960 600 0 0 {name=MPd10p
L=0.3u
W=10u
nf=1
m=1
model=nfet_03v3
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
C {symbols/nfet_03v3.sym} 2160 600 0 0 {name=MPd10n
L=0.3u
W=10u
nf=1
m=1
model=nfet_03v3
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
C {txdrv_bit.sym} 1720 60 0 0 {name=XB100p0
w=50u
l=2u
cnt=1
}
N 1620 90 1590 120 {
lab=vgp100}
C {devices/lab_pin.sym} 1590 120 0 0 {name=p0 sig_type=std_logic lab=vgp100}
N 1620 60 1590 60 {
lab=t100_0}
C {devices/lab_pin.sym} 1590 60 0 0 {name=p1 sig_type=std_logic lab=t100_0}
N 1820 60 1850 60 {
lab=txp}
C {devices/lab_pin.sym} 1850 60 0 0 {name=p2 sig_type=std_logic lab=txp}
N 1720 -10 1720 -40 {
lab=avdd}
C {devices/lab_pin.sym} 1720 -40 0 0 {name=p3 sig_type=std_logic lab=avdd}
N 1720 130 1720 160 {
lab=vss}
C {devices/lab_pin.sym} 1720 160 0 0 {name=p4 sig_type=std_logic lab=vss}
C {txdrv_bit.sym} 2000 60 0 0 {name=XB100p1
w=50u
l=2u
cnt=2
}
N 1900 90 1870 120 {
lab=vgp100}
C {devices/lab_pin.sym} 1870 120 0 0 {name=p0 sig_type=std_logic lab=vgp100}
N 1900 60 1870 60 {
lab=t100_1}
C {devices/lab_pin.sym} 1870 60 0 0 {name=p1 sig_type=std_logic lab=t100_1}
N 2100 60 2130 60 {
lab=txp}
C {devices/lab_pin.sym} 2130 60 0 0 {name=p2 sig_type=std_logic lab=txp}
N 2000 -10 2000 -40 {
lab=avdd}
C {devices/lab_pin.sym} 2000 -40 0 0 {name=p3 sig_type=std_logic lab=avdd}
N 2000 130 2000 160 {
lab=vss}
C {devices/lab_pin.sym} 2000 160 0 0 {name=p4 sig_type=std_logic lab=vss}
C {txdrv_bit.sym} 2280 60 0 0 {name=XB100p2
w=50u
l=2u
cnt=4
}
N 2180 90 2150 120 {
lab=vgp100}
C {devices/lab_pin.sym} 2150 120 0 0 {name=p0 sig_type=std_logic lab=vgp100}
N 2180 60 2150 60 {
lab=t100_2}
C {devices/lab_pin.sym} 2150 60 0 0 {name=p1 sig_type=std_logic lab=t100_2}
N 2380 60 2410 60 {
lab=txp}
C {devices/lab_pin.sym} 2410 60 0 0 {name=p2 sig_type=std_logic lab=txp}
N 2280 -10 2280 -40 {
lab=avdd}
C {devices/lab_pin.sym} 2280 -40 0 0 {name=p3 sig_type=std_logic lab=avdd}
N 2280 130 2280 160 {
lab=vss}
C {devices/lab_pin.sym} 2280 160 0 0 {name=p4 sig_type=std_logic lab=vss}
C {txdrv_bit.sym} 2560 60 0 0 {name=XB100p3
w=50u
l=2u
cnt=8
}
N 2460 90 2430 120 {
lab=vgp100}
C {devices/lab_pin.sym} 2430 120 0 0 {name=p0 sig_type=std_logic lab=vgp100}
N 2460 60 2430 60 {
lab=t100_3}
C {devices/lab_pin.sym} 2430 60 0 0 {name=p1 sig_type=std_logic lab=t100_3}
N 2660 60 2690 60 {
lab=txp}
C {devices/lab_pin.sym} 2690 60 0 0 {name=p2 sig_type=std_logic lab=txp}
N 2560 -10 2560 -40 {
lab=avdd}
C {devices/lab_pin.sym} 2560 -40 0 0 {name=p3 sig_type=std_logic lab=avdd}
N 2560 130 2560 160 {
lab=vss}
C {devices/lab_pin.sym} 2560 160 0 0 {name=p4 sig_type=std_logic lab=vss}
C {txdrv_bit.sym} 2840 60 0 0 {name=XB100p4
w=50u
l=2u
cnt=16
}
N 2740 90 2710 120 {
lab=vgp100}
C {devices/lab_pin.sym} 2710 120 0 0 {name=p0 sig_type=std_logic lab=vgp100}
N 2740 60 2710 60 {
lab=t100_4}
C {devices/lab_pin.sym} 2710 60 0 0 {name=p1 sig_type=std_logic lab=t100_4}
N 2940 60 2970 60 {
lab=txp}
C {devices/lab_pin.sym} 2970 60 0 0 {name=p2 sig_type=std_logic lab=txp}
N 2840 -10 2840 -40 {
lab=avdd}
C {devices/lab_pin.sym} 2840 -40 0 0 {name=p3 sig_type=std_logic lab=avdd}
N 2840 130 2840 160 {
lab=vss}
C {devices/lab_pin.sym} 2840 160 0 0 {name=p4 sig_type=std_logic lab=vss}
C {txdrv_bit.sym} 3120 60 0 0 {name=XB100p5
w=50u
l=2u
cnt=32
}
N 3020 90 2990 120 {
lab=vgp100}
C {devices/lab_pin.sym} 2990 120 0 0 {name=p0 sig_type=std_logic lab=vgp100}
N 3020 60 2990 60 {
lab=t100_5}
C {devices/lab_pin.sym} 2990 60 0 0 {name=p1 sig_type=std_logic lab=t100_5}
N 3220 60 3250 60 {
lab=txp}
C {devices/lab_pin.sym} 3250 60 0 0 {name=p2 sig_type=std_logic lab=txp}
N 3120 -10 3120 -40 {
lab=avdd}
C {devices/lab_pin.sym} 3120 -40 0 0 {name=p3 sig_type=std_logic lab=avdd}
N 3120 130 3120 160 {
lab=vss}
C {devices/lab_pin.sym} 3120 160 0 0 {name=p4 sig_type=std_logic lab=vss}
C {txdrv_bit.sym} 1720 340 0 0 {name=XB100n0
w=50u
l=2u
cnt=1
}
N 1620 370 1590 400 {
lab=vgn100}
C {devices/lab_pin.sym} 1590 400 0 0 {name=p0 sig_type=std_logic lab=vgn100}
N 1620 340 1590 340 {
lab=t100_0}
C {devices/lab_pin.sym} 1590 340 0 0 {name=p1 sig_type=std_logic lab=t100_0}
N 1820 340 1850 340 {
lab=txn}
C {devices/lab_pin.sym} 1850 340 0 0 {name=p2 sig_type=std_logic lab=txn}
N 1720 270 1720 240 {
lab=avdd}
C {devices/lab_pin.sym} 1720 240 0 0 {name=p3 sig_type=std_logic lab=avdd}
N 1720 410 1720 440 {
lab=vss}
C {devices/lab_pin.sym} 1720 440 0 0 {name=p4 sig_type=std_logic lab=vss}
C {txdrv_bit.sym} 2000 340 0 0 {name=XB100n1
w=50u
l=2u
cnt=2
}
N 1900 370 1870 400 {
lab=vgn100}
C {devices/lab_pin.sym} 1870 400 0 0 {name=p0 sig_type=std_logic lab=vgn100}
N 1900 340 1870 340 {
lab=t100_1}
C {devices/lab_pin.sym} 1870 340 0 0 {name=p1 sig_type=std_logic lab=t100_1}
N 2100 340 2130 340 {
lab=txn}
C {devices/lab_pin.sym} 2130 340 0 0 {name=p2 sig_type=std_logic lab=txn}
N 2000 270 2000 240 {
lab=avdd}
C {devices/lab_pin.sym} 2000 240 0 0 {name=p3 sig_type=std_logic lab=avdd}
N 2000 410 2000 440 {
lab=vss}
C {devices/lab_pin.sym} 2000 440 0 0 {name=p4 sig_type=std_logic lab=vss}
C {txdrv_bit.sym} 2280 340 0 0 {name=XB100n2
w=50u
l=2u
cnt=4
}
N 2180 370 2150 400 {
lab=vgn100}
C {devices/lab_pin.sym} 2150 400 0 0 {name=p0 sig_type=std_logic lab=vgn100}
N 2180 340 2150 340 {
lab=t100_2}
C {devices/lab_pin.sym} 2150 340 0 0 {name=p1 sig_type=std_logic lab=t100_2}
N 2380 340 2410 340 {
lab=txn}
C {devices/lab_pin.sym} 2410 340 0 0 {name=p2 sig_type=std_logic lab=txn}
N 2280 270 2280 240 {
lab=avdd}
C {devices/lab_pin.sym} 2280 240 0 0 {name=p3 sig_type=std_logic lab=avdd}
N 2280 410 2280 440 {
lab=vss}
C {devices/lab_pin.sym} 2280 440 0 0 {name=p4 sig_type=std_logic lab=vss}
C {txdrv_bit.sym} 2560 340 0 0 {name=XB100n3
w=50u
l=2u
cnt=8
}
N 2460 370 2430 400 {
lab=vgn100}
C {devices/lab_pin.sym} 2430 400 0 0 {name=p0 sig_type=std_logic lab=vgn100}
N 2460 340 2430 340 {
lab=t100_3}
C {devices/lab_pin.sym} 2430 340 0 0 {name=p1 sig_type=std_logic lab=t100_3}
N 2660 340 2690 340 {
lab=txn}
C {devices/lab_pin.sym} 2690 340 0 0 {name=p2 sig_type=std_logic lab=txn}
N 2560 270 2560 240 {
lab=avdd}
C {devices/lab_pin.sym} 2560 240 0 0 {name=p3 sig_type=std_logic lab=avdd}
N 2560 410 2560 440 {
lab=vss}
C {devices/lab_pin.sym} 2560 440 0 0 {name=p4 sig_type=std_logic lab=vss}
C {txdrv_bit.sym} 2840 340 0 0 {name=XB100n4
w=50u
l=2u
cnt=16
}
N 2740 370 2710 400 {
lab=vgn100}
C {devices/lab_pin.sym} 2710 400 0 0 {name=p0 sig_type=std_logic lab=vgn100}
N 2740 340 2710 340 {
lab=t100_4}
C {devices/lab_pin.sym} 2710 340 0 0 {name=p1 sig_type=std_logic lab=t100_4}
N 2940 340 2970 340 {
lab=txn}
C {devices/lab_pin.sym} 2970 340 0 0 {name=p2 sig_type=std_logic lab=txn}
N 2840 270 2840 240 {
lab=avdd}
C {devices/lab_pin.sym} 2840 240 0 0 {name=p3 sig_type=std_logic lab=avdd}
N 2840 410 2840 440 {
lab=vss}
C {devices/lab_pin.sym} 2840 440 0 0 {name=p4 sig_type=std_logic lab=vss}
C {txdrv_bit.sym} 3120 340 0 0 {name=XB100n5
w=50u
l=2u
cnt=32
}
N 3020 370 2990 400 {
lab=vgn100}
C {devices/lab_pin.sym} 2990 400 0 0 {name=p0 sig_type=std_logic lab=vgn100}
N 3020 340 2990 340 {
lab=t100_5}
C {devices/lab_pin.sym} 2990 340 0 0 {name=p1 sig_type=std_logic lab=t100_5}
N 3220 340 3250 340 {
lab=txn}
C {devices/lab_pin.sym} 3250 340 0 0 {name=p2 sig_type=std_logic lab=txn}
N 3120 270 3120 240 {
lab=avdd}
C {devices/lab_pin.sym} 3120 240 0 0 {name=p3 sig_type=std_logic lab=avdd}
N 3120 410 3120 440 {
lab=vss}
C {devices/lab_pin.sym} 3120 440 0 0 {name=p4 sig_type=std_logic lab=vss}
C {txdrv_bit.sym} 1720 620 0 0 {name=XB10p0
w=62.5u
l=2u
cnt=2
}
N 1620 650 1590 680 {
lab=vgp10}
C {devices/lab_pin.sym} 1590 680 0 0 {name=p0 sig_type=std_logic lab=vgp10}
N 1620 620 1590 620 {
lab=t10_0}
C {devices/lab_pin.sym} 1590 620 0 0 {name=p1 sig_type=std_logic lab=t10_0}
N 1820 620 1850 620 {
lab=txp}
C {devices/lab_pin.sym} 1850 620 0 0 {name=p2 sig_type=std_logic lab=txp}
N 1720 550 1720 520 {
lab=avdd}
C {devices/lab_pin.sym} 1720 520 0 0 {name=p3 sig_type=std_logic lab=avdd}
N 1720 690 1720 720 {
lab=vss}
C {devices/lab_pin.sym} 1720 720 0 0 {name=p4 sig_type=std_logic lab=vss}
C {txdrv_bit.sym} 2000 620 0 0 {name=XB10p1
w=62.5u
l=2u
cnt=4
}
N 1900 650 1870 680 {
lab=vgp10}
C {devices/lab_pin.sym} 1870 680 0 0 {name=p0 sig_type=std_logic lab=vgp10}
N 1900 620 1870 620 {
lab=t10_1}
C {devices/lab_pin.sym} 1870 620 0 0 {name=p1 sig_type=std_logic lab=t10_1}
N 2100 620 2130 620 {
lab=txp}
C {devices/lab_pin.sym} 2130 620 0 0 {name=p2 sig_type=std_logic lab=txp}
N 2000 550 2000 520 {
lab=avdd}
C {devices/lab_pin.sym} 2000 520 0 0 {name=p3 sig_type=std_logic lab=avdd}
N 2000 690 2000 720 {
lab=vss}
C {devices/lab_pin.sym} 2000 720 0 0 {name=p4 sig_type=std_logic lab=vss}
C {txdrv_bit.sym} 2280 620 0 0 {name=XB10p2
w=62.5u
l=2u
cnt=8
}
N 2180 650 2150 680 {
lab=vgp10}
C {devices/lab_pin.sym} 2150 680 0 0 {name=p0 sig_type=std_logic lab=vgp10}
N 2180 620 2150 620 {
lab=t10_2}
C {devices/lab_pin.sym} 2150 620 0 0 {name=p1 sig_type=std_logic lab=t10_2}
N 2380 620 2410 620 {
lab=txp}
C {devices/lab_pin.sym} 2410 620 0 0 {name=p2 sig_type=std_logic lab=txp}
N 2280 550 2280 520 {
lab=avdd}
C {devices/lab_pin.sym} 2280 520 0 0 {name=p3 sig_type=std_logic lab=avdd}
N 2280 690 2280 720 {
lab=vss}
C {devices/lab_pin.sym} 2280 720 0 0 {name=p4 sig_type=std_logic lab=vss}
C {txdrv_bit.sym} 2560 620 0 0 {name=XB10p3
w=62.5u
l=2u
cnt=16
}
N 2460 650 2430 680 {
lab=vgp10}
C {devices/lab_pin.sym} 2430 680 0 0 {name=p0 sig_type=std_logic lab=vgp10}
N 2460 620 2430 620 {
lab=t10_3}
C {devices/lab_pin.sym} 2430 620 0 0 {name=p1 sig_type=std_logic lab=t10_3}
N 2660 620 2690 620 {
lab=txp}
C {devices/lab_pin.sym} 2690 620 0 0 {name=p2 sig_type=std_logic lab=txp}
N 2560 550 2560 520 {
lab=avdd}
C {devices/lab_pin.sym} 2560 520 0 0 {name=p3 sig_type=std_logic lab=avdd}
N 2560 690 2560 720 {
lab=vss}
C {devices/lab_pin.sym} 2560 720 0 0 {name=p4 sig_type=std_logic lab=vss}
C {txdrv_bit.sym} 2840 620 0 0 {name=XB10p4
w=62.5u
l=2u
cnt=32
}
N 2740 650 2710 680 {
lab=vgp10}
C {devices/lab_pin.sym} 2710 680 0 0 {name=p0 sig_type=std_logic lab=vgp10}
N 2740 620 2710 620 {
lab=t10_4}
C {devices/lab_pin.sym} 2710 620 0 0 {name=p1 sig_type=std_logic lab=t10_4}
N 2940 620 2970 620 {
lab=txp}
C {devices/lab_pin.sym} 2970 620 0 0 {name=p2 sig_type=std_logic lab=txp}
N 2840 550 2840 520 {
lab=avdd}
C {devices/lab_pin.sym} 2840 520 0 0 {name=p3 sig_type=std_logic lab=avdd}
N 2840 690 2840 720 {
lab=vss}
C {devices/lab_pin.sym} 2840 720 0 0 {name=p4 sig_type=std_logic lab=vss}
C {txdrv_bit.sym} 3120 620 0 0 {name=XB10p5
w=62.5u
l=2u
cnt=64
}
N 3020 650 2990 680 {
lab=vgp10}
C {devices/lab_pin.sym} 2990 680 0 0 {name=p0 sig_type=std_logic lab=vgp10}
N 3020 620 2990 620 {
lab=t10_5}
C {devices/lab_pin.sym} 2990 620 0 0 {name=p1 sig_type=std_logic lab=t10_5}
N 3220 620 3250 620 {
lab=txp}
C {devices/lab_pin.sym} 3250 620 0 0 {name=p2 sig_type=std_logic lab=txp}
N 3120 550 3120 520 {
lab=avdd}
C {devices/lab_pin.sym} 3120 520 0 0 {name=p3 sig_type=std_logic lab=avdd}
N 3120 690 3120 720 {
lab=vss}
C {devices/lab_pin.sym} 3120 720 0 0 {name=p4 sig_type=std_logic lab=vss}
C {txdrv_bit.sym} 1720 900 0 0 {name=XB10n0
w=62.5u
l=2u
cnt=2
}
N 1620 930 1590 960 {
lab=vgn10}
C {devices/lab_pin.sym} 1590 960 0 0 {name=p0 sig_type=std_logic lab=vgn10}
N 1620 900 1590 900 {
lab=t10_0}
C {devices/lab_pin.sym} 1590 900 0 0 {name=p1 sig_type=std_logic lab=t10_0}
N 1820 900 1850 900 {
lab=txn}
C {devices/lab_pin.sym} 1850 900 0 0 {name=p2 sig_type=std_logic lab=txn}
N 1720 830 1720 800 {
lab=avdd}
C {devices/lab_pin.sym} 1720 800 0 0 {name=p3 sig_type=std_logic lab=avdd}
N 1720 970 1720 1000 {
lab=vss}
C {devices/lab_pin.sym} 1720 1000 0 0 {name=p4 sig_type=std_logic lab=vss}
C {txdrv_bit.sym} 2000 900 0 0 {name=XB10n1
w=62.5u
l=2u
cnt=4
}
N 1900 930 1870 960 {
lab=vgn10}
C {devices/lab_pin.sym} 1870 960 0 0 {name=p0 sig_type=std_logic lab=vgn10}
N 1900 900 1870 900 {
lab=t10_1}
C {devices/lab_pin.sym} 1870 900 0 0 {name=p1 sig_type=std_logic lab=t10_1}
N 2100 900 2130 900 {
lab=txn}
C {devices/lab_pin.sym} 2130 900 0 0 {name=p2 sig_type=std_logic lab=txn}
N 2000 830 2000 800 {
lab=avdd}
C {devices/lab_pin.sym} 2000 800 0 0 {name=p3 sig_type=std_logic lab=avdd}
N 2000 970 2000 1000 {
lab=vss}
C {devices/lab_pin.sym} 2000 1000 0 0 {name=p4 sig_type=std_logic lab=vss}
C {txdrv_bit.sym} 2280 900 0 0 {name=XB10n2
w=62.5u
l=2u
cnt=8
}
N 2180 930 2150 960 {
lab=vgn10}
C {devices/lab_pin.sym} 2150 960 0 0 {name=p0 sig_type=std_logic lab=vgn10}
N 2180 900 2150 900 {
lab=t10_2}
C {devices/lab_pin.sym} 2150 900 0 0 {name=p1 sig_type=std_logic lab=t10_2}
N 2380 900 2410 900 {
lab=txn}
C {devices/lab_pin.sym} 2410 900 0 0 {name=p2 sig_type=std_logic lab=txn}
N 2280 830 2280 800 {
lab=avdd}
C {devices/lab_pin.sym} 2280 800 0 0 {name=p3 sig_type=std_logic lab=avdd}
N 2280 970 2280 1000 {
lab=vss}
C {devices/lab_pin.sym} 2280 1000 0 0 {name=p4 sig_type=std_logic lab=vss}
C {txdrv_bit.sym} 2560 900 0 0 {name=XB10n3
w=62.5u
l=2u
cnt=16
}
N 2460 930 2430 960 {
lab=vgn10}
C {devices/lab_pin.sym} 2430 960 0 0 {name=p0 sig_type=std_logic lab=vgn10}
N 2460 900 2430 900 {
lab=t10_3}
C {devices/lab_pin.sym} 2430 900 0 0 {name=p1 sig_type=std_logic lab=t10_3}
N 2660 900 2690 900 {
lab=txn}
C {devices/lab_pin.sym} 2690 900 0 0 {name=p2 sig_type=std_logic lab=txn}
N 2560 830 2560 800 {
lab=avdd}
C {devices/lab_pin.sym} 2560 800 0 0 {name=p3 sig_type=std_logic lab=avdd}
N 2560 970 2560 1000 {
lab=vss}
C {devices/lab_pin.sym} 2560 1000 0 0 {name=p4 sig_type=std_logic lab=vss}
C {txdrv_bit.sym} 2840 900 0 0 {name=XB10n4
w=62.5u
l=2u
cnt=32
}
N 2740 930 2710 960 {
lab=vgn10}
C {devices/lab_pin.sym} 2710 960 0 0 {name=p0 sig_type=std_logic lab=vgn10}
N 2740 900 2710 900 {
lab=t10_4}
C {devices/lab_pin.sym} 2710 900 0 0 {name=p1 sig_type=std_logic lab=t10_4}
N 2940 900 2970 900 {
lab=txn}
C {devices/lab_pin.sym} 2970 900 0 0 {name=p2 sig_type=std_logic lab=txn}
N 2840 830 2840 800 {
lab=avdd}
C {devices/lab_pin.sym} 2840 800 0 0 {name=p3 sig_type=std_logic lab=avdd}
N 2840 970 2840 1000 {
lab=vss}
C {devices/lab_pin.sym} 2840 1000 0 0 {name=p4 sig_type=std_logic lab=vss}
C {txdrv_bit.sym} 3120 900 0 0 {name=XB10n5
w=62.5u
l=2u
cnt=64
}
N 3020 930 2990 960 {
lab=vgn10}
C {devices/lab_pin.sym} 2990 960 0 0 {name=p0 sig_type=std_logic lab=vgn10}
N 3020 900 2990 900 {
lab=t10_5}
C {devices/lab_pin.sym} 2990 900 0 0 {name=p1 sig_type=std_logic lab=t10_5}
N 3220 900 3250 900 {
lab=txn}
C {devices/lab_pin.sym} 3250 900 0 0 {name=p2 sig_type=std_logic lab=txn}
N 3120 830 3120 800 {
lab=avdd}
C {devices/lab_pin.sym} 3120 800 0 0 {name=p3 sig_type=std_logic lab=avdd}
N 3120 970 3120 1000 {
lab=vss}
C {devices/lab_pin.sym} 3120 1000 0 0 {name=p4 sig_type=std_logic lab=vss}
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
