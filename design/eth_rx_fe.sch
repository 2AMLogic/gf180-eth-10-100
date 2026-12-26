v {xschem version=3.1.0 file_version=1.2}

}
G {}
K {}
V {}
S {}
E {}
T {eth_rx_fe -- 100BASE-TX receive front end: continuous-time equalizer and two MLT-3 thresholds (DR-0001 D9; issue #49)} 0 -330 0 0 0.3 0.3 {layer=15}
T {MFP / MFN: nfet_06v0 followers with the RXP / RXN pins on their gates at rail common mode; fp / fn sit one VGS} 0 -300 0 0 0.3 0.3 {layer=15}
T {lower, inside the 3.3 V envelope of the nfet_03v3 equalizer pair MEP / MEN.} 0 -275 0 0 0.3 0.3 {layer=15}
T {Equalizer: RSA / RSB degenerate the pair at low frequency. Each is shunted by two switched R-C branches} 0 -250 0 0 0.3 0.3 {layer=15}
T {(RZA + CA on b0, RZB + CB on b1): a branch is open at DC and takes over above its zero, so the gain} 0 -225 0 0 0.3 0.3 {layer=15}
T {shelves up. At 31.25 MHz against 1 MHz (tt, 27 C, 3.30 V): b1 b0 = 00 flat (-0.3 dB), 01 +6.8 dB, 10 +9.3 dB,} 0 -200 0 0 0.3 0.3 {layer=15}
T {11 +10.9 dB; over the flat code's tilt that is 7.1, 9.6 and 11.2 dB against the channel's 9.1 dB.} 0 -185 0 0 0.3 0.3 {layer=15}
T {Slicers: XSLP puts eqp on inp (sp high above the positive threshold), XSLN puts eqn on inp (sn high} 0 -160 0 0 0.3 0.3 {layer=15}
T {below the negative one); both take vrefn on refp and vrefp on refn. At the equalizer output (inverted from the pins) sp is high} 0 -135 0 0 0.3 0.3 {layer=15}
T {while v(eqp) - v(eqn) < -(v(vrefp) - v(vrefn)), sn while v(eqp) - v(eqn) > +(v(vrefp) - v(vrefn)).} 0 -120 0 0 0.3 0.3 {layer=15}
T {ibias takes 50 uA from the bias generator into MBN; MTFP, MTFN, MTEQ and the slicer tails mirror it;} 0 -105 0 0 0.3 0.3 {layer=15}
T {MTEQ by 41/40 um: its 0.29 V node costs a 4:1 copy 2.4 % to channel-length modulation, and the 100 m eye} 0 -90 0 0 0.3 0.3 {layer=15}
T {follows the tail current (195 uA: no code decodes it; 200 uA: code 10 does). vrefp / vrefn arrive as ideal voltages.} 0 -75 0 0 0.3 0.3 {layer=15}
T {RBLP / RBLN (750 kohm to vss, issue #64) bleed about 2.5 uA from each output at the common mode: a cut-off output rests 65 mV below AVDD} 0 -60 0 0 0.3 0.3 {layer=15}
T {instead of at the rail, which the gate-drain feedthrough of a 2.4 V gate step lifted 17 mV past the D10 screen.} 0 -45 0 0 0.3 0.3 {layer=15}
C {devices/iopin.sym} 0 0 0 0 {name=p_rxp lab=rxp}
C {devices/iopin.sym} 0 40 0 0 {name=p_rxn lab=rxn}
C {devices/iopin.sym} 0 80 0 0 {name=p_avdd lab=avdd}
C {devices/iopin.sym} 0 120 0 0 {name=p_vss lab=vss}
C {devices/ipin.sym} 0 160 0 0 {name=p_vrefp lab=vrefp}
C {devices/ipin.sym} 0 200 0 0 {name=p_vrefn lab=vrefn}
C {devices/ipin.sym} 0 240 0 0 {name=p_b0 lab=b0}
C {devices/ipin.sym} 0 280 0 0 {name=p_b1 lab=b1}
C {devices/iopin.sym} 0 320 0 0 {name=p_eqp lab=eqp}
C {devices/iopin.sym} 0 360 0 0 {name=p_eqn lab=eqn}
C {devices/opin.sym} 0 400 0 0 {name=p_sp lab=sp}
C {devices/opin.sym} 0 440 0 0 {name=p_sn lab=sn}
C {devices/iopin.sym} 0 480 0 0 {name=p_ibias lab=ibias}
C {symbols/nfet_06v0.sym} 400 40 0 0 {name=MFP
L=0.7u
W=20u
nf=1
m=1
model=nfet_06v0
spiceprefix=X
}
N 380 40 350 40 {
lab=rxp}
C {devices/lab_pin.sym} 350 40 0 0 {name=p0 sig_type=std_logic lab=rxp}
N 420 10 420 -20 {
lab=avdd}
C {devices/lab_pin.sym} 420 -20 0 0 {name=p1 sig_type=std_logic lab=avdd}
N 420 70 420 100 {
lab=fp}
C {devices/lab_pin.sym} 420 100 0 0 {name=p2 sig_type=std_logic lab=fp}
N 420 40 450 40 {
lab=vss}
C {devices/lab_pin.sym} 450 40 0 0 {name=p3 sig_type=std_logic lab=vss}
C {symbols/nfet_06v0.sym} 600 40 0 0 {name=MFN
L=0.7u
W=20u
nf=1
m=1
model=nfet_06v0
spiceprefix=X
}
N 580 40 550 40 {
lab=rxn}
C {devices/lab_pin.sym} 550 40 0 0 {name=p0 sig_type=std_logic lab=rxn}
N 620 10 620 -20 {
lab=avdd}
C {devices/lab_pin.sym} 620 -20 0 0 {name=p1 sig_type=std_logic lab=avdd}
N 620 70 620 100 {
lab=fn}
C {devices/lab_pin.sym} 620 100 0 0 {name=p2 sig_type=std_logic lab=fn}
N 620 40 650 40 {
lab=vss}
C {devices/lab_pin.sym} 650 40 0 0 {name=p3 sig_type=std_logic lab=vss}
C {symbols/nfet_03v3.sym} 500 240 0 0 {name=MTFP
L=1u
W=40u
nf=1
m=2
model=nfet_03v3
spiceprefix=X
}
N 480 240 450 240 {
lab=ibias}
C {devices/lab_pin.sym} 450 240 0 0 {name=p0 sig_type=std_logic lab=ibias}
N 520 210 520 180 {
lab=fp}
C {devices/lab_pin.sym} 520 180 0 0 {name=p1 sig_type=std_logic lab=fp}
N 520 270 520 300 {
lab=vss}
C {devices/lab_pin.sym} 520 300 0 0 {name=p2 sig_type=std_logic lab=vss}
N 520 240 550 240 {
lab=vss}
C {devices/lab_pin.sym} 550 240 0 0 {name=p3 sig_type=std_logic lab=vss}
C {symbols/nfet_03v3.sym} 700 240 0 0 {name=MTFN
L=1u
W=40u
nf=1
m=2
model=nfet_03v3
spiceprefix=X
}
N 680 240 650 240 {
lab=ibias}
C {devices/lab_pin.sym} 650 240 0 0 {name=p0 sig_type=std_logic lab=ibias}
N 720 210 720 180 {
lab=fn}
C {devices/lab_pin.sym} 720 180 0 0 {name=p1 sig_type=std_logic lab=fn}
N 720 270 720 300 {
lab=vss}
C {devices/lab_pin.sym} 720 300 0 0 {name=p2 sig_type=std_logic lab=vss}
N 720 240 750 240 {
lab=vss}
C {devices/lab_pin.sym} 750 240 0 0 {name=p3 sig_type=std_logic lab=vss}
C {symbols/nfet_03v3.sym} 960 40 0 0 {name=MEP
L=0.5u
W=40u
nf=1
m=1
model=nfet_03v3
spiceprefix=X
}
N 940 40 910 40 {
lab=fp}
C {devices/lab_pin.sym} 910 40 0 0 {name=p0 sig_type=std_logic lab=fp}
N 980 10 980 -20 {
lab=eqp}
C {devices/lab_pin.sym} 980 -20 0 0 {name=p1 sig_type=std_logic lab=eqp}
N 980 70 980 100 {
lab=esp}
C {devices/lab_pin.sym} 980 100 0 0 {name=p2 sig_type=std_logic lab=esp}
N 980 40 1010 40 {
lab=vss}
C {devices/lab_pin.sym} 1010 40 0 0 {name=p3 sig_type=std_logic lab=vss}
C {symbols/nfet_03v3.sym} 1160 40 0 0 {name=MEN
L=0.5u
W=40u
nf=1
m=1
model=nfet_03v3
spiceprefix=X
}
N 1140 40 1110 40 {
lab=fn}
C {devices/lab_pin.sym} 1110 40 0 0 {name=p0 sig_type=std_logic lab=fn}
N 1180 10 1180 -20 {
lab=eqn}
C {devices/lab_pin.sym} 1180 -20 0 0 {name=p1 sig_type=std_logic lab=eqn}
N 1180 70 1180 100 {
lab=esn}
C {devices/lab_pin.sym} 1180 100 0 0 {name=p2 sig_type=std_logic lab=esn}
N 1180 40 1210 40 {
lab=vss}
C {devices/lab_pin.sym} 1210 40 0 0 {name=p3 sig_type=std_logic lab=vss}
C {symbols/ppolyf_u.sym} 1060 260 0 0 {name=RLP
model=ppolyf_u
spiceprefix=X
W=1u
L=36.6u
m=1
}
N 1060 230 1060 200 {
lab=avdd}
C {devices/lab_pin.sym} 1060 200 0 0 {name=p_P sig_type=std_logic lab=avdd}
N 1060 290 1060 320 {
lab=eqp}
C {devices/lab_pin.sym} 1060 320 0 0 {name=p_M sig_type=std_logic lab=eqp}
N 1040 260 1010 260 {
lab=avdd}
C {devices/lab_pin.sym} 1010 260 0 0 {name=p_B sig_type=std_logic lab=avdd}
C {symbols/ppolyf_u.sym} 1260 260 0 0 {name=RLN
model=ppolyf_u
spiceprefix=X
W=1u
L=36.6u
m=1
}
N 1260 230 1260 200 {
lab=avdd}
C {devices/lab_pin.sym} 1260 200 0 0 {name=p_P sig_type=std_logic lab=avdd}
N 1260 290 1260 320 {
lab=eqn}
C {devices/lab_pin.sym} 1260 320 0 0 {name=p_M sig_type=std_logic lab=eqn}
N 1240 260 1210 260 {
lab=avdd}
C {devices/lab_pin.sym} 1210 260 0 0 {name=p_B sig_type=std_logic lab=avdd}
C {symbols/ppolyf_u_3k.sym} 1060 420 0 0 {name=RBLP
model=ppolyf_u_3k
spiceprefix=X
W=0.8u
L=200u
m=1
}
N 1060 390 1060 360 {
lab=eqp}
C {devices/lab_pin.sym} 1060 360 0 0 {name=p_P sig_type=std_logic lab=eqp}
N 1060 450 1060 480 {
lab=vss}
C {devices/lab_pin.sym} 1060 480 0 0 {name=p_M sig_type=std_logic lab=vss}
N 1040 420 1010 420 {
lab=avdd}
C {devices/lab_pin.sym} 1010 420 0 0 {name=p_B sig_type=std_logic lab=avdd}
C {symbols/ppolyf_u_3k.sym} 1260 420 0 0 {name=RBLN
model=ppolyf_u_3k
spiceprefix=X
W=0.8u
L=200u
m=1
}
N 1260 390 1260 360 {
lab=eqn}
C {devices/lab_pin.sym} 1260 360 0 0 {name=p_P sig_type=std_logic lab=eqn}
N 1260 450 1260 480 {
lab=vss}
C {devices/lab_pin.sym} 1260 480 0 0 {name=p_M sig_type=std_logic lab=vss}
N 1240 420 1210 420 {
lab=avdd}
C {devices/lab_pin.sym} 1210 420 0 0 {name=p_B sig_type=std_logic lab=avdd}
C {symbols/ppolyf_u.sym} 1460 260 0 0 {name=RSA
model=ppolyf_u
spiceprefix=X
W=1u
L=13.8u
m=1
}
N 1460 230 1460 200 {
lab=esp}
C {devices/lab_pin.sym} 1460 200 0 0 {name=p_P sig_type=std_logic lab=esp}
N 1460 290 1460 320 {
lab=st}
C {devices/lab_pin.sym} 1460 320 0 0 {name=p_M sig_type=std_logic lab=st}
N 1440 260 1410 260 {
lab=avdd}
C {devices/lab_pin.sym} 1410 260 0 0 {name=p_B sig_type=std_logic lab=avdd}
C {symbols/ppolyf_u.sym} 1660 260 0 0 {name=RSB
model=ppolyf_u
spiceprefix=X
W=1u
L=13.8u
m=1
}
N 1660 230 1660 200 {
lab=esn}
C {devices/lab_pin.sym} 1660 200 0 0 {name=p_P sig_type=std_logic lab=esn}
N 1660 290 1660 320 {
lab=st}
C {devices/lab_pin.sym} 1660 320 0 0 {name=p_M sig_type=std_logic lab=st}
N 1640 260 1610 260 {
lab=avdd}
C {devices/lab_pin.sym} 1610 260 0 0 {name=p_B sig_type=std_logic lab=avdd}
C {symbols/cap_mim_2f0fF.sym} 1920 260 0 0 {name=CA1
model=cap_mim_2f0_m3m4_noshield
spiceprefix=X
m=1
W=45u
L=45u
}
N 1920 230 1920 200 {
lab=esp}
C {devices/lab_pin.sym} 1920 200 0 0 {name=p_esp sig_type=std_logic lab=esp}
N 1920 290 1920 320 {
lab=ma1}
C {devices/lab_pin.sym} 1920 320 0 0 {name=p_ma1 sig_type=std_logic lab=ma1}
C {symbols/ppolyf_u.sym} 1920 460 0 0 {name=RZA1
model=ppolyf_u
spiceprefix=X
W=1u
L=6.5u
m=1
}
N 1920 430 1920 400 {
lab=ma1}
C {devices/lab_pin.sym} 1920 400 0 0 {name=p_P sig_type=std_logic lab=ma1}
N 1920 490 1920 520 {
lab=na1}
C {devices/lab_pin.sym} 1920 520 0 0 {name=p_M sig_type=std_logic lab=na1}
N 1900 460 1870 460 {
lab=avdd}
C {devices/lab_pin.sym} 1870 460 0 0 {name=p_B sig_type=std_logic lab=avdd}
C {symbols/nfet_03v3.sym} 1920 700 0 0 {name=MSWA1
L=0.35u
W=40u
nf=1
m=1
model=nfet_03v3
spiceprefix=X
}
N 1900 700 1870 700 {
lab=b0}
C {devices/lab_pin.sym} 1870 700 0 0 {name=p0 sig_type=std_logic lab=b0}
N 1940 670 1940 640 {
lab=na1}
C {devices/lab_pin.sym} 1940 640 0 0 {name=p1 sig_type=std_logic lab=na1}
N 1940 730 1940 760 {
lab=st}
C {devices/lab_pin.sym} 1940 760 0 0 {name=p2 sig_type=std_logic lab=st}
N 1940 700 1970 700 {
lab=vss}
C {devices/lab_pin.sym} 1970 700 0 0 {name=p3 sig_type=std_logic lab=vss}
C {symbols/cap_mim_2f0fF.sym} 2160 260 0 0 {name=CA2
model=cap_mim_2f0_m3m4_noshield
spiceprefix=X
m=1
W=45u
L=45u
}
N 2160 230 2160 200 {
lab=esn}
C {devices/lab_pin.sym} 2160 200 0 0 {name=p_esn sig_type=std_logic lab=esn}
N 2160 290 2160 320 {
lab=ma2}
C {devices/lab_pin.sym} 2160 320 0 0 {name=p_ma2 sig_type=std_logic lab=ma2}
C {symbols/ppolyf_u.sym} 2160 460 0 0 {name=RZA2
model=ppolyf_u
spiceprefix=X
W=1u
L=6.5u
m=1
}
N 2160 430 2160 400 {
lab=ma2}
C {devices/lab_pin.sym} 2160 400 0 0 {name=p_P sig_type=std_logic lab=ma2}
N 2160 490 2160 520 {
lab=na2}
C {devices/lab_pin.sym} 2160 520 0 0 {name=p_M sig_type=std_logic lab=na2}
N 2140 460 2110 460 {
lab=avdd}
C {devices/lab_pin.sym} 2110 460 0 0 {name=p_B sig_type=std_logic lab=avdd}
C {symbols/nfet_03v3.sym} 2160 700 0 0 {name=MSWA2
L=0.35u
W=40u
nf=1
m=1
model=nfet_03v3
spiceprefix=X
}
N 2140 700 2110 700 {
lab=b0}
C {devices/lab_pin.sym} 2110 700 0 0 {name=p0 sig_type=std_logic lab=b0}
N 2180 670 2180 640 {
lab=na2}
C {devices/lab_pin.sym} 2180 640 0 0 {name=p1 sig_type=std_logic lab=na2}
N 2180 730 2180 760 {
lab=st}
C {devices/lab_pin.sym} 2180 760 0 0 {name=p2 sig_type=std_logic lab=st}
N 2180 700 2210 700 {
lab=vss}
C {devices/lab_pin.sym} 2210 700 0 0 {name=p3 sig_type=std_logic lab=vss}
C {symbols/cap_mim_2f0fF.sym} 2400 260 0 0 {name=CB1
model=cap_mim_2f0_m3m4_noshield
spiceprefix=X
m=1
W=45u
L=45u
}
N 2400 230 2400 200 {
lab=esp}
C {devices/lab_pin.sym} 2400 200 0 0 {name=p_esp sig_type=std_logic lab=esp}
N 2400 290 2400 320 {
lab=mb1}
C {devices/lab_pin.sym} 2400 320 0 0 {name=p_mb1 sig_type=std_logic lab=mb1}
C {symbols/ppolyf_u.sym} 2400 460 0 0 {name=RZB1
model=ppolyf_u
spiceprefix=X
W=1u
L=2.4u
m=1
}
N 2400 430 2400 400 {
lab=mb1}
C {devices/lab_pin.sym} 2400 400 0 0 {name=p_P sig_type=std_logic lab=mb1}
N 2400 490 2400 520 {
lab=nb1}
C {devices/lab_pin.sym} 2400 520 0 0 {name=p_M sig_type=std_logic lab=nb1}
N 2380 460 2350 460 {
lab=avdd}
C {devices/lab_pin.sym} 2350 460 0 0 {name=p_B sig_type=std_logic lab=avdd}
C {symbols/nfet_03v3.sym} 2400 700 0 0 {name=MSWB1
L=0.35u
W=40u
nf=1
m=1
model=nfet_03v3
spiceprefix=X
}
N 2380 700 2350 700 {
lab=b1}
C {devices/lab_pin.sym} 2350 700 0 0 {name=p0 sig_type=std_logic lab=b1}
N 2420 670 2420 640 {
lab=nb1}
C {devices/lab_pin.sym} 2420 640 0 0 {name=p1 sig_type=std_logic lab=nb1}
N 2420 730 2420 760 {
lab=st}
C {devices/lab_pin.sym} 2420 760 0 0 {name=p2 sig_type=std_logic lab=st}
N 2420 700 2450 700 {
lab=vss}
C {devices/lab_pin.sym} 2450 700 0 0 {name=p3 sig_type=std_logic lab=vss}
C {symbols/cap_mim_2f0fF.sym} 2640 260 0 0 {name=CB2
model=cap_mim_2f0_m3m4_noshield
spiceprefix=X
m=1
W=45u
L=45u
}
N 2640 230 2640 200 {
lab=esn}
C {devices/lab_pin.sym} 2640 200 0 0 {name=p_esn sig_type=std_logic lab=esn}
N 2640 290 2640 320 {
lab=mb2}
C {devices/lab_pin.sym} 2640 320 0 0 {name=p_mb2 sig_type=std_logic lab=mb2}
C {symbols/ppolyf_u.sym} 2640 460 0 0 {name=RZB2
model=ppolyf_u
spiceprefix=X
W=1u
L=2.4u
m=1
}
N 2640 430 2640 400 {
lab=mb2}
C {devices/lab_pin.sym} 2640 400 0 0 {name=p_P sig_type=std_logic lab=mb2}
N 2640 490 2640 520 {
lab=nb2}
C {devices/lab_pin.sym} 2640 520 0 0 {name=p_M sig_type=std_logic lab=nb2}
N 2620 460 2590 460 {
lab=avdd}
C {devices/lab_pin.sym} 2590 460 0 0 {name=p_B sig_type=std_logic lab=avdd}
C {symbols/nfet_03v3.sym} 2640 700 0 0 {name=MSWB2
L=0.35u
W=40u
nf=1
m=1
model=nfet_03v3
spiceprefix=X
}
N 2620 700 2590 700 {
lab=b1}
C {devices/lab_pin.sym} 2590 700 0 0 {name=p0 sig_type=std_logic lab=b1}
N 2660 670 2660 640 {
lab=nb2}
C {devices/lab_pin.sym} 2660 640 0 0 {name=p1 sig_type=std_logic lab=nb2}
N 2660 730 2660 760 {
lab=st}
C {devices/lab_pin.sym} 2660 760 0 0 {name=p2 sig_type=std_logic lab=st}
N 2660 700 2690 700 {
lab=vss}
C {devices/lab_pin.sym} 2690 700 0 0 {name=p3 sig_type=std_logic lab=vss}
C {symbols/nfet_03v3.sym} 1760 700 0 0 {name=MTEQ
L=1u
W=41u
nf=1
m=4
model=nfet_03v3
spiceprefix=X
}
N 1740 700 1710 700 {
lab=ibias}
C {devices/lab_pin.sym} 1710 700 0 0 {name=p0 sig_type=std_logic lab=ibias}
N 1780 670 1780 640 {
lab=st}
C {devices/lab_pin.sym} 1780 640 0 0 {name=p1 sig_type=std_logic lab=st}
N 1780 730 1780 760 {
lab=vss}
C {devices/lab_pin.sym} 1780 760 0 0 {name=p2 sig_type=std_logic lab=vss}
N 1780 700 1810 700 {
lab=vss}
C {devices/lab_pin.sym} 1810 700 0 0 {name=p3 sig_type=std_logic lab=vss}
C {symbols/nfet_03v3.sym} 1760 900 0 0 {name=MBN
L=1u
W=40u
nf=1
m=1
model=nfet_03v3
spiceprefix=X
}
N 1740 900 1710 900 {
lab=ibias}
C {devices/lab_pin.sym} 1710 900 0 0 {name=p0 sig_type=std_logic lab=ibias}
N 1780 870 1780 840 {
lab=ibias}
C {devices/lab_pin.sym} 1780 840 0 0 {name=p1 sig_type=std_logic lab=ibias}
N 1780 930 1780 960 {
lab=vss}
C {devices/lab_pin.sym} 1780 960 0 0 {name=p2 sig_type=std_logic lab=vss}
N 1780 900 1810 900 {
lab=vss}
C {devices/lab_pin.sym} 1810 900 0 0 {name=p3 sig_type=std_logic lab=vss}
C {rx_slicer.sym} 3000 300 0 0 {name=XSLP

}
N 2880 210 2850 180 {
lab=eqp}
C {devices/lab_pin.sym} 2850 180 0 0 {name=p0 sig_type=std_logic lab=eqp}
N 2880 270 2850 240 {
lab=eqn}
C {devices/lab_pin.sym} 2850 240 0 0 {name=p1 sig_type=std_logic lab=eqn}
N 2880 330 2850 360 {
lab=vrefn}
C {devices/lab_pin.sym} 2850 360 0 0 {name=p2 sig_type=std_logic lab=vrefn}
N 2880 390 2850 420 {
lab=vrefp}
C {devices/lab_pin.sym} 2850 420 0 0 {name=p3 sig_type=std_logic lab=vrefp}
N 3000 150 3000 120 {
lab=avdd}
C {devices/lab_pin.sym} 3000 120 0 0 {name=p4 sig_type=std_logic lab=avdd}
N 3120 300 3150 300 {
lab=sp}
C {devices/lab_pin.sym} 3150 300 0 0 {name=p5 sig_type=std_logic lab=sp}
N 3000 450 3000 480 {
lab=vss}
C {devices/lab_pin.sym} 3000 480 0 0 {name=p6 sig_type=std_logic lab=vss}
N 2880 450 2850 480 {
lab=ibias}
C {devices/lab_pin.sym} 2850 480 0 0 {name=p7 sig_type=std_logic lab=ibias}
C {rx_slicer.sym} 3400 300 0 0 {name=XSLN

}
N 3280 210 3250 180 {
lab=eqn}
C {devices/lab_pin.sym} 3250 180 0 0 {name=p0 sig_type=std_logic lab=eqn}
N 3280 270 3250 240 {
lab=eqp}
C {devices/lab_pin.sym} 3250 240 0 0 {name=p1 sig_type=std_logic lab=eqp}
N 3280 330 3250 360 {
lab=vrefn}
C {devices/lab_pin.sym} 3250 360 0 0 {name=p2 sig_type=std_logic lab=vrefn}
N 3280 390 3250 420 {
lab=vrefp}
C {devices/lab_pin.sym} 3250 420 0 0 {name=p3 sig_type=std_logic lab=vrefp}
N 3400 150 3400 120 {
lab=avdd}
C {devices/lab_pin.sym} 3400 120 0 0 {name=p4 sig_type=std_logic lab=avdd}
N 3520 300 3550 300 {
lab=sn}
C {devices/lab_pin.sym} 3550 300 0 0 {name=p5 sig_type=std_logic lab=sn}
N 3400 450 3400 480 {
lab=vss}
C {devices/lab_pin.sym} 3400 480 0 0 {name=p6 sig_type=std_logic lab=vss}
N 3280 450 3250 480 {
lab=ibias}
C {devices/lab_pin.sym} 3250 480 0 0 {name=p7 sig_type=std_logic lab=ibias}
