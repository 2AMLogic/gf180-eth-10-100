v {xschem version=3.4.7 file_version=1.2
}
G {}
K {type=subcircuit
format="@name @pinlist @spiceprefix"
template="name=x1 "
}
V {}
S {}
E {}
T {100BASE-TX receive front end: two 6 V NMOS source followers at the pins, a source-degenerated
equalizer pair with two switched resistor-capacitor branches in parallel with the
degeneration (boost code b1 b0: 0 flat, 1 strong, 2 early, 3 both), and two MLT-3 slicers
whose reference pairs set the thresholds at v(vrefp) - v(vrefn) and its negative.
Pin-facing devices are nfet_06v0 at rail common mode (DR-0001 D9); everything after
the followers is 3.3 V thin oxide. Bias currents are ideal subcircuit parameters.} -600 -260 0 0 0.35 0.35 {}
C {devices/ipin.sym} -600 200 0 0 {name=rxp lab=rxp}
T {rxp} -660 185 0 0 0.4 0.4 {}
C {devices/ipin.sym} -600 400 0 0 {name=rxn lab=rxn}
T {rxn} -660 385 0 0 0.4 0.4 {}
C {devices/ipin.sym} -600 600 0 0 {name=avdd lab=avdd}
T {avdd} -660 585 0 0 0.4 0.4 {}
C {devices/ipin.sym} -600 800 0 0 {name=vss lab=vss}
T {vss} -660 785 0 0 0.4 0.4 {}
C {devices/ipin.sym} -600 1000 0 0 {name=vrefp lab=vrefp}
T {vrefp} -660 985 0 0 0.4 0.4 {}
C {devices/ipin.sym} -600 1200 0 0 {name=vrefn lab=vrefn}
T {vrefn} -660 1185 0 0 0.4 0.4 {}
C {devices/ipin.sym} -600 1400 0 0 {name=b0 lab=b0}
T {b0} -660 1385 0 0 0.4 0.4 {}
C {devices/ipin.sym} -600 1600 0 0 {name=b1 lab=b1}
T {b1} -660 1585 0 0 0.4 0.4 {}
C {devices/opin.sym} -600 1800 0 0 {name=eqp lab=eqp}
T {eqp} -660 1785 0 0 0.4 0.4 {}
C {devices/opin.sym} -600 2000 0 0 {name=eqn lab=eqn}
T {eqn} -660 1985 0 0 0.4 0.4 {}
C {devices/opin.sym} -600 2200 0 0 {name=sp lab=sp}
T {sp} -660 2185 0 0 0.4 0.4 {}
C {devices/opin.sym} -600 2400 0 0 {name=sn lab=sn}
T {sn} -660 2385 0 0 0.4 0.4 {}
C {nfet_06v0.sym} 0 2600 0 0 {name=MFP model=nfet_06v0 W=100u L=0.7u nf=1}
N 20 2570 60 2570 {lab=avdd}
C {devices/lab_pin.sym} 60 2570 0 0 {name=p26 lab=avdd}
N -20 2600 -60 2600 {lab=rxp}
C {devices/lab_pin.sym} -60 2600 0 1 {name=p28 lab=rxp}
N 20 2630 60 2630 {lab=fp}
C {devices/lab_pin.sym} 60 2630 0 0 {name=p30 lab=fp}
N 20 2600 40 2640 {lab=vss}
C {devices/lab_pin.sym} 40 2640 0 0 {name=p32 lab=vss}
C {nfet_06v0.sym} 0 2800 0 0 {name=MFN model=nfet_06v0 W=100u L=0.7u nf=1}
N 20 2770 60 2770 {lab=avdd}
C {devices/lab_pin.sym} 60 2770 0 0 {name=p35 lab=avdd}
N -20 2800 -60 2800 {lab=rxn}
C {devices/lab_pin.sym} -60 2800 0 1 {name=p37 lab=rxn}
N 20 2830 60 2830 {lab=fn}
C {devices/lab_pin.sym} 60 2830 0 0 {name=p39 lab=fn}
N 20 2800 40 2840 {lab=vss}
C {devices/lab_pin.sym} 40 2840 0 0 {name=p41 lab=vss}
C {devices/isource.sym} 0 3000 0 0 {name=IFP value=200u}
N 0 2970 0 2930 {lab=fp}
C {devices/lab_pin.sym} 0 2930 0 0 {name=p44 lab=fp}
N 0 3030 0 3070 {lab=vss}
C {devices/lab_pin.sym} 0 3070 0 0 {name=p46 lab=vss}
C {devices/isource.sym} 0 3200 0 0 {name=IFN value=200u}
N 0 3170 0 3130 {lab=fn}
C {devices/lab_pin.sym} 0 3130 0 0 {name=p49 lab=fn}
N 0 3230 0 3270 {lab=vss}
C {devices/lab_pin.sym} 0 3270 0 0 {name=p51 lab=vss}
C {nfet_03v3.sym} 0 3400 0 0 {name=MEP model=nfet_03v3 W=100u L=0.5u nf=1}
N 20 3370 60 3370 {lab=eqp}
C {devices/lab_pin.sym} 60 3370 0 0 {name=p54 lab=eqp}
N -20 3400 -60 3400 {lab=fp}
C {devices/lab_pin.sym} -60 3400 0 1 {name=p56 lab=fp}
N 20 3430 60 3430 {lab=esp}
C {devices/lab_pin.sym} 60 3430 0 0 {name=p58 lab=esp}
N 20 3400 40 3440 {lab=vss}
C {devices/lab_pin.sym} 40 3440 0 0 {name=p60 lab=vss}
C {nfet_03v3.sym} 0 3600 0 0 {name=MEN model=nfet_03v3 W=100u L=0.5u nf=1}
N 20 3570 60 3570 {lab=eqn}
C {devices/lab_pin.sym} 60 3570 0 0 {name=p63 lab=eqn}
N -20 3600 -60 3600 {lab=fn}
C {devices/lab_pin.sym} -60 3600 0 1 {name=p65 lab=fn}
N 20 3630 60 3630 {lab=esn}
C {devices/lab_pin.sym} 60 3630 0 0 {name=p67 lab=esn}
N 20 3600 40 3640 {lab=vss}
C {devices/lab_pin.sym} 40 3640 0 0 {name=p69 lab=vss}
C {ppolyf_u.sym} 0 3800 0 0 {name=RLP model=ppolyf_u W=1u L=5.42u }
N 0 3770 0 3730 {lab=avdd}
C {devices/lab_pin.sym} 0 3730 0 0 {name=p72 lab=avdd}
N 0 3830 0 3870 {lab=eqp}
C {devices/lab_pin.sym} 0 3870 0 0 {name=p74 lab=eqp}
N -20 3800 -60 3800 {lab=avdd}
C {devices/lab_pin.sym} -60 3800 0 1 {name=p76 lab=avdd}
C {ppolyf_u.sym} 0 4000 0 0 {name=RLN model=ppolyf_u W=1u L=5.42u }
N 0 3970 0 3930 {lab=avdd}
C {devices/lab_pin.sym} 0 3930 0 0 {name=p79 lab=avdd}
N 0 4030 0 4070 {lab=eqn}
C {devices/lab_pin.sym} 0 4070 0 0 {name=p81 lab=eqn}
N -20 4000 -60 4000 {lab=avdd}
C {devices/lab_pin.sym} -60 4000 0 1 {name=p83 lab=avdd}
C {ppolyf_u.sym} 0 4200 0 0 {name=RSA model=ppolyf_u W=1u L=2.71u }
N 0 4170 0 4130 {lab=esp}
C {devices/lab_pin.sym} 0 4130 0 0 {name=p86 lab=esp}
N 0 4230 0 4270 {lab=st}
C {devices/lab_pin.sym} 0 4270 0 0 {name=p88 lab=st}
N -20 4200 -60 4200 {lab=avdd}
C {devices/lab_pin.sym} -60 4200 0 1 {name=p90 lab=avdd}
C {ppolyf_u.sym} 0 4400 0 0 {name=RSB model=ppolyf_u W=1u L=2.71u }
N 0 4370 0 4330 {lab=esn}
C {devices/lab_pin.sym} 0 4330 0 0 {name=p93 lab=esn}
N 0 4430 0 4470 {lab=st}
C {devices/lab_pin.sym} 0 4470 0 0 {name=p95 lab=st}
N -20 4400 -60 4400 {lab=avdd}
C {devices/lab_pin.sym} -60 4400 0 1 {name=p97 lab=avdd}
C {cap_mim_2f0fF.sym} 0 4600 0 0 {name=CA1 model=cap_mim_2f0_m3m4_noshield W=8.55u L=8.55u }
N 0 4570 0 4530 {lab=esp}
C {devices/lab_pin.sym} 0 4530 0 0 {name=p100 lab=esp}
N 0 4630 0 4670 {lab=ma1}
C {devices/lab_pin.sym} 0 4670 0 0 {name=p102 lab=ma1}
C {ppolyf_u.sym} 0 4800 0 0 {name=RZA1 model=ppolyf_u W=5u L=1u }
N 0 4770 0 4730 {lab=ma1}
C {devices/lab_pin.sym} 0 4730 0 0 {name=p105 lab=ma1}
N 0 4830 0 4870 {lab=na1}
C {devices/lab_pin.sym} 0 4870 0 0 {name=p107 lab=na1}
N -20 4800 -60 4800 {lab=avdd}
C {devices/lab_pin.sym} -60 4800 0 1 {name=p109 lab=avdd}
C {nfet_03v3.sym} 0 5000 0 0 {name=SWA1 model=nfet_03v3 W=40u L=0.35u nf=1}
N 20 4970 60 4970 {lab=na1}
C {devices/lab_pin.sym} 60 4970 0 0 {name=p112 lab=na1}
N -20 5000 -60 5000 {lab=b0}
C {devices/lab_pin.sym} -60 5000 0 1 {name=p114 lab=b0}
N 20 5030 60 5030 {lab=st}
C {devices/lab_pin.sym} 60 5030 0 0 {name=p116 lab=st}
N 20 5000 40 5040 {lab=vss}
C {devices/lab_pin.sym} 40 5040 0 0 {name=p118 lab=vss}
C {cap_mim_2f0fF.sym} 0 5200 0 0 {name=CA2 model=cap_mim_2f0_m3m4_noshield W=8.55u L=8.55u }
N 0 5170 0 5130 {lab=esp}
C {devices/lab_pin.sym} 0 5130 0 0 {name=p121 lab=esp}
N 0 5230 0 5270 {lab=ma2}
C {devices/lab_pin.sym} 0 5270 0 0 {name=p123 lab=ma2}
C {ppolyf_u.sym} 0 5400 0 0 {name=RZA2 model=ppolyf_u W=1u L=1.27u }
N 0 5370 0 5330 {lab=ma2}
C {devices/lab_pin.sym} 0 5330 0 0 {name=p126 lab=ma2}
N 0 5430 0 5470 {lab=na2}
C {devices/lab_pin.sym} 0 5470 0 0 {name=p128 lab=na2}
N -20 5400 -60 5400 {lab=avdd}
C {devices/lab_pin.sym} -60 5400 0 1 {name=p130 lab=avdd}
C {nfet_03v3.sym} 0 5600 0 0 {name=SWA2 model=nfet_03v3 W=40u L=0.35u nf=1}
N 20 5570 60 5570 {lab=na2}
C {devices/lab_pin.sym} 60 5570 0 0 {name=p133 lab=na2}
N -20 5600 -60 5600 {lab=b1}
C {devices/lab_pin.sym} -60 5600 0 1 {name=p135 lab=b1}
N 20 5630 60 5630 {lab=st}
C {devices/lab_pin.sym} 60 5630 0 0 {name=p137 lab=st}
N 20 5600 40 5640 {lab=vss}
C {devices/lab_pin.sym} 40 5640 0 0 {name=p139 lab=vss}
C {cap_mim_2f0fF.sym} 0 5800 0 0 {name=CB1 model=cap_mim_2f0_m3m4_noshield W=8.55u L=8.55u }
N 0 5770 0 5730 {lab=esn}
C {devices/lab_pin.sym} 0 5730 0 0 {name=p142 lab=esn}
N 0 5830 0 5870 {lab=mb1}
C {devices/lab_pin.sym} 0 5870 0 0 {name=p144 lab=mb1}
C {ppolyf_u.sym} 0 6000 0 0 {name=RZB1 model=ppolyf_u W=5u L=1u }
N 0 5970 0 5930 {lab=mb1}
C {devices/lab_pin.sym} 0 5930 0 0 {name=p147 lab=mb1}
N 0 6030 0 6070 {lab=nb1}
C {devices/lab_pin.sym} 0 6070 0 0 {name=p149 lab=nb1}
N -20 6000 -60 6000 {lab=avdd}
C {devices/lab_pin.sym} -60 6000 0 1 {name=p151 lab=avdd}
C {nfet_03v3.sym} 0 6200 0 0 {name=SWB1 model=nfet_03v3 W=40u L=0.35u nf=1}
N 20 6170 60 6170 {lab=nb1}
C {devices/lab_pin.sym} 60 6170 0 0 {name=p154 lab=nb1}
N -20 6200 -60 6200 {lab=b0}
C {devices/lab_pin.sym} -60 6200 0 1 {name=p156 lab=b0}
N 20 6230 60 6230 {lab=st}
C {devices/lab_pin.sym} 60 6230 0 0 {name=p158 lab=st}
N 20 6200 40 6240 {lab=vss}
C {devices/lab_pin.sym} 40 6240 0 0 {name=p160 lab=vss}
C {cap_mim_2f0fF.sym} 0 6400 0 0 {name=CB2 model=cap_mim_2f0_m3m4_noshield W=8.55u L=8.55u }
N 0 6370 0 6330 {lab=esn}
C {devices/lab_pin.sym} 0 6330 0 0 {name=p163 lab=esn}
N 0 6430 0 6470 {lab=mb2}
C {devices/lab_pin.sym} 0 6470 0 0 {name=p165 lab=mb2}
C {ppolyf_u.sym} 0 6600 0 0 {name=RZB2 model=ppolyf_u W=1u L=1.27u }
N 0 6570 0 6530 {lab=mb2}
C {devices/lab_pin.sym} 0 6530 0 0 {name=p168 lab=mb2}
N 0 6630 0 6670 {lab=nb2}
C {devices/lab_pin.sym} 0 6670 0 0 {name=p170 lab=nb2}
N -20 6600 -60 6600 {lab=avdd}
C {devices/lab_pin.sym} -60 6600 0 1 {name=p172 lab=avdd}
C {nfet_03v3.sym} 0 6800 0 0 {name=SWB2 model=nfet_03v3 W=40u L=0.35u nf=1}
N 20 6770 60 6770 {lab=nb2}
C {devices/lab_pin.sym} 60 6770 0 0 {name=p175 lab=nb2}
N -20 6800 -60 6800 {lab=b1}
C {devices/lab_pin.sym} -60 6800 0 1 {name=p177 lab=b1}
N 20 6830 60 6830 {lab=st}
C {devices/lab_pin.sym} 60 6830 0 0 {name=p179 lab=st}
N 20 6800 40 6840 {lab=vss}
C {devices/lab_pin.sym} 40 6840 0 0 {name=p181 lab=vss}
C {devices/isource.sym} 0 7000 0 0 {name=IEQ value=1m}
N 0 6970 0 6930 {lab=st}
C {devices/lab_pin.sym} 0 6930 0 0 {name=p184 lab=st}
N 0 7030 0 7070 {lab=vss}
C {devices/lab_pin.sym} 0 7070 0 0 {name=p186 lab=vss}
C {nfet_03v3.sym} 0 7200 0 0 {name=MSP model=nfet_03v3 W=20u L=0.5u nf=1}
N 20 7170 60 7170 {lab=op}
C {devices/lab_pin.sym} 60 7170 0 0 {name=p189 lab=op}
N -20 7200 -60 7200 {lab=eqp}
C {devices/lab_pin.sym} -60 7200 0 1 {name=p191 lab=eqp}
N 20 7230 60 7230 {lab=spp}
C {devices/lab_pin.sym} 60 7230 0 0 {name=p193 lab=spp}
N 20 7200 40 7240 {lab=vss}
C {devices/lab_pin.sym} 40 7240 0 0 {name=p195 lab=vss}
C {nfet_03v3.sym} 0 7400 0 0 {name=MSN model=nfet_03v3 W=20u L=0.5u nf=1}
N 20 7370 60 7370 {lab=on}
C {devices/lab_pin.sym} 60 7370 0 0 {name=p198 lab=on}
N -20 7400 -60 7400 {lab=eqn}
C {devices/lab_pin.sym} -60 7400 0 1 {name=p200 lab=eqn}
N 20 7430 60 7430 {lab=snn}
C {devices/lab_pin.sym} 60 7430 0 0 {name=p202 lab=snn}
N 20 7400 40 7440 {lab=vss}
C {devices/lab_pin.sym} 40 7440 0 0 {name=p204 lab=vss}
C {devices/isource.sym} 0 7600 0 0 {name=ISP value=100u}
N 0 7570 0 7530 {lab=spp}
C {devices/lab_pin.sym} 0 7530 0 0 {name=p207 lab=spp}
N 0 7630 0 7670 {lab=vss}
C {devices/lab_pin.sym} 0 7670 0 0 {name=p209 lab=vss}
C {devices/isource.sym} 0 7800 0 0 {name=ISN value=100u}
N 0 7770 0 7730 {lab=snn}
C {devices/lab_pin.sym} 0 7730 0 0 {name=p212 lab=snn}
N 0 7830 0 7870 {lab=vss}
C {devices/lab_pin.sym} 0 7870 0 0 {name=p214 lab=vss}
C {nfet_03v3.sym} 0 8000 0 0 {name=MRP model=nfet_03v3 W=20u L=0.5u nf=1}
N 20 7970 60 7970 {lab=on}
C {devices/lab_pin.sym} 60 7970 0 0 {name=p217 lab=on}
N -20 8000 -60 8000 {lab=vrefn}
C {devices/lab_pin.sym} -60 8000 0 1 {name=p219 lab=vrefn}
N 20 8030 60 8030 {lab=rpp}
C {devices/lab_pin.sym} 60 8030 0 0 {name=p221 lab=rpp}
N 20 8000 40 8040 {lab=vss}
C {devices/lab_pin.sym} 40 8040 0 0 {name=p223 lab=vss}
C {nfet_03v3.sym} 0 8200 0 0 {name=MRN model=nfet_03v3 W=20u L=0.5u nf=1}
N 20 8170 60 8170 {lab=op}
C {devices/lab_pin.sym} 60 8170 0 0 {name=p226 lab=op}
N -20 8200 -60 8200 {lab=vrefp}
C {devices/lab_pin.sym} -60 8200 0 1 {name=p228 lab=vrefp}
N 20 8230 60 8230 {lab=rnn}
C {devices/lab_pin.sym} 60 8230 0 0 {name=p230 lab=rnn}
N 20 8200 40 8240 {lab=vss}
C {devices/lab_pin.sym} 40 8240 0 0 {name=p232 lab=vss}
C {devices/isource.sym} 0 8400 0 0 {name=IRP value=100u}
N 0 8370 0 8330 {lab=rpp}
C {devices/lab_pin.sym} 0 8330 0 0 {name=p235 lab=rpp}
N 0 8430 0 8470 {lab=vss}
C {devices/lab_pin.sym} 0 8470 0 0 {name=p237 lab=vss}
C {devices/isource.sym} 0 8600 0 0 {name=IRN value=100u}
N 0 8570 0 8530 {lab=rnn}
C {devices/lab_pin.sym} 0 8530 0 0 {name=p240 lab=rnn}
N 0 8630 0 8670 {lab=vss}
C {devices/lab_pin.sym} 0 8670 0 0 {name=p242 lab=vss}
C {pfet_03v3.sym} 0 8800 0 0 {name=PMP model=pfet_03v3 W=20u L=1u nf=1}
N 20 8770 60 8770 {lab=on}
C {devices/lab_pin.sym} 60 8770 0 0 {name=p245 lab=on}
N -20 8800 -60 8800 {lab=on}
C {devices/lab_pin.sym} -60 8800 0 1 {name=p247 lab=on}
N 20 8830 60 8830 {lab=avdd}
C {devices/lab_pin.sym} 60 8830 0 0 {name=p249 lab=avdd}
N 20 8800 40 8840 {lab=avdd}
C {devices/lab_pin.sym} 40 8840 0 0 {name=p251 lab=avdd}
C {pfet_03v3.sym} 0 9000 0 0 {name=PMN model=pfet_03v3 W=20u L=1u nf=1}
N 20 8970 60 8970 {lab=op}
C {devices/lab_pin.sym} 60 8970 0 0 {name=p254 lab=op}
N -20 9000 -60 9000 {lab=on}
C {devices/lab_pin.sym} -60 9000 0 1 {name=p256 lab=on}
N 20 9030 60 9030 {lab=avdd}
C {devices/lab_pin.sym} 60 9030 0 0 {name=p258 lab=avdd}
N 20 9000 40 9040 {lab=avdd}
C {devices/lab_pin.sym} 40 9040 0 0 {name=p260 lab=avdd}
C {nfet_03v3.sym} 0 9200 0 0 {name=NIP model=nfet_03v3 W=2u L=0.28u nf=1}
N 20 9170 60 9170 {lab=sp}
C {devices/lab_pin.sym} 60 9170 0 0 {name=p263 lab=sp}
N -20 9200 -60 9200 {lab=op}
C {devices/lab_pin.sym} -60 9200 0 1 {name=p265 lab=op}
N 20 9230 60 9230 {lab=vss}
C {devices/lab_pin.sym} 60 9230 0 0 {name=p267 lab=vss}
N 20 9200 40 9240 {lab=vss}
C {devices/lab_pin.sym} 40 9240 0 0 {name=p269 lab=vss}
C {pfet_03v3.sym} 0 9400 0 0 {name=PIP model=pfet_03v3 W=6u L=0.28u nf=1}
N 20 9370 60 9370 {lab=sp}
C {devices/lab_pin.sym} 60 9370 0 0 {name=p272 lab=sp}
N -20 9400 -60 9400 {lab=op}
C {devices/lab_pin.sym} -60 9400 0 1 {name=p274 lab=op}
N 20 9430 60 9430 {lab=avdd}
C {devices/lab_pin.sym} 60 9430 0 0 {name=p276 lab=avdd}
N 20 9400 40 9440 {lab=avdd}
C {devices/lab_pin.sym} 40 9440 0 0 {name=p278 lab=avdd}
C {nfet_03v3.sym} 0 9600 0 0 {name=MSPn model=nfet_03v3 W=20u L=0.5u nf=1}
N 20 9570 60 9570 {lab=opn}
C {devices/lab_pin.sym} 60 9570 0 0 {name=p281 lab=opn}
N -20 9600 -60 9600 {lab=eqn}
C {devices/lab_pin.sym} -60 9600 0 1 {name=p283 lab=eqn}
N 20 9630 60 9630 {lab=sppn}
C {devices/lab_pin.sym} 60 9630 0 0 {name=p285 lab=sppn}
N 20 9600 40 9640 {lab=vss}
C {devices/lab_pin.sym} 40 9640 0 0 {name=p287 lab=vss}
C {nfet_03v3.sym} 0 9800 0 0 {name=MSNn model=nfet_03v3 W=20u L=0.5u nf=1}
N 20 9770 60 9770 {lab=onn}
C {devices/lab_pin.sym} 60 9770 0 0 {name=p290 lab=onn}
N -20 9800 -60 9800 {lab=eqp}
C {devices/lab_pin.sym} -60 9800 0 1 {name=p292 lab=eqp}
N 20 9830 60 9830 {lab=snnn}
C {devices/lab_pin.sym} 60 9830 0 0 {name=p294 lab=snnn}
N 20 9800 40 9840 {lab=vss}
C {devices/lab_pin.sym} 40 9840 0 0 {name=p296 lab=vss}
C {devices/isource.sym} 0 10000 0 0 {name=ISPn value=100u}
N 0 9970 0 9930 {lab=sppn}
C {devices/lab_pin.sym} 0 9930 0 0 {name=p299 lab=sppn}
N 0 1.003e+04 0 1.007e+04 {lab=vss}
C {devices/lab_pin.sym} 0 1.007e+04 0 0 {name=p301 lab=vss}
C {devices/isource.sym} 0 10200 0 0 {name=ISNn value=100u}
N 0 1.017e+04 0 1.013e+04 {lab=snnn}
C {devices/lab_pin.sym} 0 1.013e+04 0 0 {name=p304 lab=snnn}
N 0 1.023e+04 0 1.027e+04 {lab=vss}
C {devices/lab_pin.sym} 0 1.027e+04 0 0 {name=p306 lab=vss}
C {nfet_03v3.sym} 0 10400 0 0 {name=MRPn model=nfet_03v3 W=20u L=0.5u nf=1}
N 20 1.037e+04 60 1.037e+04 {lab=onn}
C {devices/lab_pin.sym} 60 1.037e+04 0 0 {name=p309 lab=onn}
N -20 1.04e+04 -60 1.04e+04 {lab=vrefp}
C {devices/lab_pin.sym} -60 1.04e+04 0 1 {name=p311 lab=vrefp}
N 20 1.043e+04 60 1.043e+04 {lab=rppn}
C {devices/lab_pin.sym} 60 1.043e+04 0 0 {name=p313 lab=rppn}
N 20 1.04e+04 40 1.044e+04 {lab=vss}
C {devices/lab_pin.sym} 40 1.044e+04 0 0 {name=p315 lab=vss}
C {nfet_03v3.sym} 0 10600 0 0 {name=MRNn model=nfet_03v3 W=20u L=0.5u nf=1}
N 20 1.057e+04 60 1.057e+04 {lab=opn}
C {devices/lab_pin.sym} 60 1.057e+04 0 0 {name=p318 lab=opn}
N -20 1.06e+04 -60 1.06e+04 {lab=vrefn}
C {devices/lab_pin.sym} -60 1.06e+04 0 1 {name=p320 lab=vrefn}
N 20 1.063e+04 60 1.063e+04 {lab=rnnn}
C {devices/lab_pin.sym} 60 1.063e+04 0 0 {name=p322 lab=rnnn}
N 20 1.06e+04 40 1.064e+04 {lab=vss}
C {devices/lab_pin.sym} 40 1.064e+04 0 0 {name=p324 lab=vss}
C {devices/isource.sym} 0 10800 0 0 {name=IRPn value=100u}
N 0 1.077e+04 0 1.073e+04 {lab=rppn}
C {devices/lab_pin.sym} 0 1.073e+04 0 0 {name=p327 lab=rppn}
N 0 1.083e+04 0 1.087e+04 {lab=vss}
C {devices/lab_pin.sym} 0 1.087e+04 0 0 {name=p329 lab=vss}
C {devices/isource.sym} 0 11000 0 0 {name=IRNn value=100u}
N 0 1.097e+04 0 1.093e+04 {lab=rnnn}
C {devices/lab_pin.sym} 0 1.093e+04 0 0 {name=p332 lab=rnnn}
N 0 1.103e+04 0 1.107e+04 {lab=vss}
C {devices/lab_pin.sym} 0 1.107e+04 0 0 {name=p334 lab=vss}
C {pfet_03v3.sym} 0 11200 0 0 {name=PMPn model=pfet_03v3 W=20u L=1u nf=1}
N 20 1.117e+04 60 1.117e+04 {lab=onn}
C {devices/lab_pin.sym} 60 1.117e+04 0 0 {name=p337 lab=onn}
N -20 1.12e+04 -60 1.12e+04 {lab=onn}
C {devices/lab_pin.sym} -60 1.12e+04 0 1 {name=p339 lab=onn}
N 20 1.123e+04 60 1.123e+04 {lab=avdd}
C {devices/lab_pin.sym} 60 1.123e+04 0 0 {name=p341 lab=avdd}
N 20 1.12e+04 40 1.124e+04 {lab=avdd}
C {devices/lab_pin.sym} 40 1.124e+04 0 0 {name=p343 lab=avdd}
C {pfet_03v3.sym} 0 11400 0 0 {name=PMNn model=pfet_03v3 W=20u L=1u nf=1}
N 20 1.137e+04 60 1.137e+04 {lab=opn}
C {devices/lab_pin.sym} 60 1.137e+04 0 0 {name=p346 lab=opn}
N -20 1.14e+04 -60 1.14e+04 {lab=onn}
C {devices/lab_pin.sym} -60 1.14e+04 0 1 {name=p348 lab=onn}
N 20 1.143e+04 60 1.143e+04 {lab=avdd}
C {devices/lab_pin.sym} 60 1.143e+04 0 0 {name=p350 lab=avdd}
N 20 1.14e+04 40 1.144e+04 {lab=avdd}
C {devices/lab_pin.sym} 40 1.144e+04 0 0 {name=p352 lab=avdd}
C {nfet_03v3.sym} 0 11600 0 0 {name=NIPn model=nfet_03v3 W=2u L=0.28u nf=1}
N 20 1.157e+04 60 1.157e+04 {lab=sn}
C {devices/lab_pin.sym} 60 1.157e+04 0 0 {name=p355 lab=sn}
N -20 1.16e+04 -60 1.16e+04 {lab=opn}
C {devices/lab_pin.sym} -60 1.16e+04 0 1 {name=p357 lab=opn}
N 20 1.163e+04 60 1.163e+04 {lab=vss}
C {devices/lab_pin.sym} 60 1.163e+04 0 0 {name=p359 lab=vss}
N 20 1.16e+04 40 1.164e+04 {lab=vss}
C {devices/lab_pin.sym} 40 1.164e+04 0 0 {name=p361 lab=vss}
C {pfet_03v3.sym} 0 11800 0 0 {name=PIPn model=pfet_03v3 W=6u L=0.28u nf=1}
N 20 1.177e+04 60 1.177e+04 {lab=sn}
C {devices/lab_pin.sym} 60 1.177e+04 0 0 {name=p364 lab=sn}
N -20 1.18e+04 -60 1.18e+04 {lab=opn}
C {devices/lab_pin.sym} -60 1.18e+04 0 1 {name=p366 lab=opn}
N 20 1.183e+04 60 1.183e+04 {lab=avdd}
C {devices/lab_pin.sym} 60 1.183e+04 0 0 {name=p368 lab=avdd}
N 20 1.18e+04 40 1.184e+04 {lab=avdd}
C {devices/lab_pin.sym} 40 1.184e+04 0 0 {name=p370 lab=avdd}
