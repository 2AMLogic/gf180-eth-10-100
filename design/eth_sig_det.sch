v {xschem version=3.1.0 file_version=1.2}

}
G {}
K {}
V {}
S {}
E {}
T {eth_sig_det -- 100BASE-TX signal detect: window comparator on the RX pins (spec row 18; issue #67)} 0 -260 0 0 0.3 0.3 {layer=15}
T {MFP / MFN follow the pins (nfet_06v0, DR-0001 D9); MRH / MRL are identical followers of AVDD and AVDD - Vth.} 0 -230 0 0 0.3 0.3 {layer=15}
T {XCP: dp low while v(rxp) - v(rxn) > +Vth. XCN: dn low while v(rxp) - v(rxn) < -Vth.} 0 -205 0 0 0.3 0.3 {layer=15}
T {sel low selects vron (assert threshold), sel high vroff (release threshold): amplitude hysteresis.} 0 -180 0 0 0.3 0.3 {layer=15}
T {Time filtering is digital (rtl/eth_signal_detect.v). Ideal placeholders: the current sources, vron, vroff.} 0 -155 0 0 0.3 0.3 {layer=15}
C {devices/iopin.sym} 0 0 0 0 {name=p_rxp lab=rxp}
C {devices/iopin.sym} 0 40 0 0 {name=p_rxn lab=rxn}
C {devices/iopin.sym} 0 80 0 0 {name=p_avdd lab=avdd}
C {devices/iopin.sym} 0 120 0 0 {name=p_vss lab=vss}
C {devices/ipin.sym} 0 160 0 0 {name=p_vron lab=vron}
C {devices/ipin.sym} 0 200 0 0 {name=p_vroff lab=vroff}
C {devices/ipin.sym} 0 240 0 0 {name=p_sel lab=sel}
C {devices/opin.sym} 0 280 0 0 {name=p_dp lab=dp}
C {devices/opin.sym} 0 320 0 0 {name=p_dn lab=dn}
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
C {devices/isource.sym} 500 240 0 0 {name=IFP
value=100u
}
N 500 210 500 180 {
lab=fp}
C {devices/lab_pin.sym} 500 180 0 0 {name=p_fp sig_type=std_logic lab=fp}
N 500 270 500 300 {
lab=vss}
C {devices/lab_pin.sym} 500 300 0 0 {name=p_vss sig_type=std_logic lab=vss}
C {symbols/nfet_06v0.sym} 640 40 0 0 {name=MFN
L=0.7u
W=20u
nf=1
m=1
model=nfet_06v0
spiceprefix=X
}
N 620 40 590 40 {
lab=rxn}
C {devices/lab_pin.sym} 590 40 0 0 {name=p0 sig_type=std_logic lab=rxn}
N 660 10 660 -20 {
lab=avdd}
C {devices/lab_pin.sym} 660 -20 0 0 {name=p1 sig_type=std_logic lab=avdd}
N 660 70 660 100 {
lab=fn}
C {devices/lab_pin.sym} 660 100 0 0 {name=p2 sig_type=std_logic lab=fn}
N 660 40 690 40 {
lab=vss}
C {devices/lab_pin.sym} 690 40 0 0 {name=p3 sig_type=std_logic lab=vss}
C {devices/isource.sym} 740 240 0 0 {name=IFN
value=100u
}
N 740 210 740 180 {
lab=fn}
C {devices/lab_pin.sym} 740 180 0 0 {name=p_fn sig_type=std_logic lab=fn}
N 740 270 740 300 {
lab=vss}
C {devices/lab_pin.sym} 740 300 0 0 {name=p_vss sig_type=std_logic lab=vss}
C {symbols/nfet_06v0.sym} 880 40 0 0 {name=MRH
L=0.7u
W=20u
nf=1
m=1
model=nfet_06v0
spiceprefix=X
}
N 860 40 830 40 {
lab=avdd}
C {devices/lab_pin.sym} 830 40 0 0 {name=p0 sig_type=std_logic lab=avdd}
N 900 10 900 -20 {
lab=avdd}
C {devices/lab_pin.sym} 900 -20 0 0 {name=p1 sig_type=std_logic lab=avdd}
N 900 70 900 100 {
lab=frh}
C {devices/lab_pin.sym} 900 100 0 0 {name=p2 sig_type=std_logic lab=frh}
N 900 40 930 40 {
lab=vss}
C {devices/lab_pin.sym} 930 40 0 0 {name=p3 sig_type=std_logic lab=vss}
C {devices/isource.sym} 980 240 0 0 {name=IRH
value=100u
}
N 980 210 980 180 {
lab=frh}
C {devices/lab_pin.sym} 980 180 0 0 {name=p_frh sig_type=std_logic lab=frh}
N 980 270 980 300 {
lab=vss}
C {devices/lab_pin.sym} 980 300 0 0 {name=p_vss sig_type=std_logic lab=vss}
C {symbols/nfet_06v0.sym} 1120 40 0 0 {name=MRL
L=0.7u
W=20u
nf=1
m=1
model=nfet_06v0
spiceprefix=X
}
N 1100 40 1070 40 {
lab=vr}
C {devices/lab_pin.sym} 1070 40 0 0 {name=p0 sig_type=std_logic lab=vr}
N 1140 10 1140 -20 {
lab=avdd}
C {devices/lab_pin.sym} 1140 -20 0 0 {name=p1 sig_type=std_logic lab=avdd}
N 1140 70 1140 100 {
lab=frl}
C {devices/lab_pin.sym} 1140 100 0 0 {name=p2 sig_type=std_logic lab=frl}
N 1140 40 1170 40 {
lab=vss}
C {devices/lab_pin.sym} 1170 40 0 0 {name=p3 sig_type=std_logic lab=vss}
C {devices/isource.sym} 1220 240 0 0 {name=IRL
value=100u
}
N 1220 210 1220 180 {
lab=frl}
C {devices/lab_pin.sym} 1220 180 0 0 {name=p_frl sig_type=std_logic lab=frl}
N 1220 270 1220 300 {
lab=vss}
C {devices/lab_pin.sym} 1220 300 0 0 {name=p_vss sig_type=std_logic lab=vss}
C {symbols/pfet_03v3.sym} 1460 40 0 0 {name=MSON
L=0.35u
W=4u
nf=1
m=1
model=pfet_03v3
spiceprefix=X
}
N 1440 40 1410 40 {
lab=sel}
C {devices/lab_pin.sym} 1410 40 0 0 {name=p0 sig_type=std_logic lab=sel}
N 1480 10 1480 -20 {
lab=vron}
C {devices/lab_pin.sym} 1480 -20 0 0 {name=p1 sig_type=std_logic lab=vron}
N 1480 70 1480 100 {
lab=vr}
C {devices/lab_pin.sym} 1480 100 0 0 {name=p2 sig_type=std_logic lab=vr}
N 1480 40 1510 40 {
lab=avdd}
C {devices/lab_pin.sym} 1510 40 0 0 {name=p3 sig_type=std_logic lab=avdd}
C {symbols/pfet_03v3.sym} 1660 40 0 0 {name=MSOF
L=0.35u
W=4u
nf=1
m=1
model=pfet_03v3
spiceprefix=X
}
N 1640 40 1610 40 {
lab=selb}
C {devices/lab_pin.sym} 1610 40 0 0 {name=p0 sig_type=std_logic lab=selb}
N 1680 10 1680 -20 {
lab=vroff}
C {devices/lab_pin.sym} 1680 -20 0 0 {name=p1 sig_type=std_logic lab=vroff}
N 1680 70 1680 100 {
lab=vr}
C {devices/lab_pin.sym} 1680 100 0 0 {name=p2 sig_type=std_logic lab=vr}
N 1680 40 1710 40 {
lab=avdd}
C {devices/lab_pin.sym} 1710 40 0 0 {name=p3 sig_type=std_logic lab=avdd}
C {rx_inv.sym} 1900 40 0 0 {name=XSEL

}
N 1800 40 1770 40 {
lab=sel}
C {devices/lab_pin.sym} 1770 40 0 0 {name=p0 sig_type=std_logic lab=sel}
N 1900 -30 1900 -60 {
lab=avdd}
C {devices/lab_pin.sym} 1900 -60 0 0 {name=p1 sig_type=std_logic lab=avdd}
N 2000 40 2030 40 {
lab=selb}
C {devices/lab_pin.sym} 2030 40 0 0 {name=p2 sig_type=std_logic lab=selb}
N 1900 110 1900 140 {
lab=vss}
C {devices/lab_pin.sym} 1900 140 0 0 {name=p3 sig_type=std_logic lab=vss}
C {rx_slicer.sym} 2300 100 0 0 {name=XCP

}
N 2180 10 2150 -20 {
lab=fp}
C {devices/lab_pin.sym} 2150 -20 0 0 {name=p0 sig_type=std_logic lab=fp}
N 2180 70 2150 40 {
lab=fn}
C {devices/lab_pin.sym} 2150 40 0 0 {name=p1 sig_type=std_logic lab=fn}
N 2180 130 2150 160 {
lab=frh}
C {devices/lab_pin.sym} 2150 160 0 0 {name=p2 sig_type=std_logic lab=frh}
N 2180 190 2150 220 {
lab=frl}
C {devices/lab_pin.sym} 2150 220 0 0 {name=p3 sig_type=std_logic lab=frl}
N 2300 -50 2300 -80 {
lab=avdd}
C {devices/lab_pin.sym} 2300 -80 0 0 {name=p4 sig_type=std_logic lab=avdd}
N 2420 100 2450 100 {
lab=dp}
C {devices/lab_pin.sym} 2450 100 0 0 {name=p5 sig_type=std_logic lab=dp}
N 2300 250 2300 280 {
lab=vss}
C {devices/lab_pin.sym} 2300 280 0 0 {name=p6 sig_type=std_logic lab=vss}
C {rx_slicer.sym} 2700 100 0 0 {name=XCN

}
N 2580 10 2550 -20 {
lab=fn}
C {devices/lab_pin.sym} 2550 -20 0 0 {name=p0 sig_type=std_logic lab=fn}
N 2580 70 2550 40 {
lab=fp}
C {devices/lab_pin.sym} 2550 40 0 0 {name=p1 sig_type=std_logic lab=fp}
N 2580 130 2550 160 {
lab=frh}
C {devices/lab_pin.sym} 2550 160 0 0 {name=p2 sig_type=std_logic lab=frh}
N 2580 190 2550 220 {
lab=frl}
C {devices/lab_pin.sym} 2550 220 0 0 {name=p3 sig_type=std_logic lab=frl}
N 2700 -50 2700 -80 {
lab=avdd}
C {devices/lab_pin.sym} 2700 -80 0 0 {name=p4 sig_type=std_logic lab=avdd}
N 2820 100 2850 100 {
lab=dn}
C {devices/lab_pin.sym} 2850 100 0 0 {name=p5 sig_type=std_logic lab=dn}
N 2700 250 2700 280 {
lab=vss}
C {devices/lab_pin.sym} 2700 280 0 0 {name=p6 sig_type=std_logic lab=vss}
