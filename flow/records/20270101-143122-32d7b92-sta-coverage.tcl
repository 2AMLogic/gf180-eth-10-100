# Run after the generated single-clock klt sta script in the same OpenROAD session.
# Report data pins by their Q nets so renumbered cell instances can be compared.
set clk [get_name [lindex [all_clocks] 0]]
set registers [dict create]
foreach pin [all_registers -clock $clk -data_pins] {
    set cell [get_cells -of_objects $pin]
    set q [get_pins -of_objects $cell -filter "name == Q"]
    dict set registers [get_full_name $pin] [get_full_name [get_nets -of_objects $q]]
}
foreach delay {max min} {
    set timed($delay) [dict create]
    foreach path [find_timing_paths -path_delay $delay -group_path_count 20000 -endpoint_path_count 1] {
        set dest [get_full_name [get_property $path endpoint]]
        set src [get_full_name [get_property $path startpoint]]
        set name $dest
        if {[dict exists $registers $dest]} {set name [dict get $registers $dest]}
        dict set timed($delay) $dest $name
        puts "TIMED $clk $delay $dest $name $src [get_property $path slack]"
    }
    if {$clk eq "ref_clk"} {
        foreach name {txd[0] txd[1] tx_en} {
            set port [dict get $klt_ports_by_name $name]
            set paths [find_timing_paths -from $port -path_delay $delay -group_path_count 20000 -endpoint_path_count 1]
            puts "INPUT $delay $name [llength $paths] [get_property [lindex $paths 0] slack]"
        }
    }
}
if {[lsort [dict keys $timed(max)]] ne [lsort [dict keys $timed(min)]]} {
    error "$clk setup and hold endpoint sets differ"
}
dict for {pin name} $registers {
    if {![dict exists $timed(max) $pin]} {puts "UNTIMED $clk $pin $name"}
}
puts "COVERAGE $clk data_pins=[dict size $registers] timed_including_ports=[dict size $timed(max)]"
