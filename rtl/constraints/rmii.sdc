# rmii.sdc -- proposed row 5's RMII timing written down as constraints, for
# the setup and hold STA that spec section 6.4 asks of rows 5, 6, 7, 21 and
# 22 at the digital corners of section 2.1. Nothing here is claimed met: the
# issue that wrote this file (#46) recorded the numbers and said so.
#
# The numbers are the basis column of row 22: RMII setup 4 ns, hold 2 ns and
# output delay 2 to 14 ns (TI AN-1405 SNLA076A for the setup and hold,
# DP83848 T2.24 and T2.25 for the output delay), against REF_CLK at 50 MHz
# +-50 ppm with a 35-65 % duty cycle (row 8). Every RMII signal is sampled,
# or launched, on the rising edge of REF_CLK (spec section 5). The SDC forms
# follow the usual mapping, with the spec's number beside each:
#   - an input setup of 4 ns is a latest arrival of 20 - 4 = 16 ns after
#     the previous edge (set_input_delay -max), and a hold of 2 ns is an
#     earliest departure of 2 ns after the edge (set_input_delay -min);
#   - to require an output 2 to 14 ns after the launch edge, use a -min
#     output delay of -2 ns (STA subtracts this delay from the hold edge)
#     and a -max output delay of 20 - 14 = 6 ns.

create_clock -name ref_clk -period 20.000 [get_ports ref_clk]
set_clock_uncertainty -setup 0.000 [get_clocks ref_clk]
set_clock_uncertainty -hold 0.000 [get_clocks ref_clk]
# The duty-cycle bound of row 8 (35-65 %) leaves at least 7 ns of each
# period for the low half; a clock that reaches the flops with that skew
# is for the clock tree to show.

# txd[1:0] and tx_en: the MAC launches them on a REF_CLK rising edge and the
# PHY samples them on one. Setup 4 ns, hold 2 ns.
set_input_delay -clock ref_clk -max 16.000 [get_ports {txd[*]}]
set_input_delay -clock ref_clk -min 2.000  [get_ports {txd[*]}]
set_input_delay -clock ref_clk -max 16.000 [get_ports tx_en]
set_input_delay -clock ref_clk -min 2.000  [get_ports tx_en]

# rxd[1:0], crs_dv and rx_er: the PHY launches them on a REF_CLK rising edge
# and the MAC samples them on one. Output delay 2 to 14 ns.
set_output_delay -clock ref_clk -max 6.000 [get_ports {rxd[*]}]
set_output_delay -clock ref_clk -min -2.000 [get_ports {rxd[*]}]
set_output_delay -clock ref_clk -max 6.000 [get_ports crs_dv]
set_output_delay -clock ref_clk -min -2.000 [get_ports crs_dv]
set_output_delay -clock ref_clk -max 6.000 [get_ports rx_er]
set_output_delay -clock ref_clk -min -2.000 [get_ports rx_er]

# The line clocks of rtl/eth_rmii.v derive from REF_CLK (DR-0001 D6): the
# 125 MHz line_clk of eth_100basetx_line and eth_100basetx_rx, and the
# 100 MHz ten_clk of eth_10baset. Their source is provisional until the
# clock multiplier record (DR-0002) fixes the cell; these are the relations
# the crossings of eth_rmii.v assume, rate-locked to ref_clk.
# OpenSTA accepts one generation method per clock. The 125 MHz clock's
# rising/falling/rising edges are 0/4/8 ns, shifted from REF_CLK's 0/10/20 ns.
create_generated_clock -name line_clk -source [get_ports ref_clk] -edges {1 2 3} -edge_shift {0 -6 -12} [get_ports line_clk]
create_generated_clock -name ten_clk  -source [get_ports ref_clk] -multiply_by 2 [get_ports ten_clk]

# Inter-domain paths are through the dual-clock FIFOs or two-stage
# synchronizers for carrier and fault levels. The clock groups false-path
# the inter-domain timing checks. CDC and synchronizer MTBF are separate
# from RMII pin timing.
set_clock_groups -asynchronous -group [get_clocks ref_clk] -group [get_clocks line_clk] -group [get_clocks ten_clk]

# speed_100 is quasi-static: it may change only between frames, and the
# block samples it through two stages. No timing is required of it.
set_false_path -from [get_ports speed_100]
