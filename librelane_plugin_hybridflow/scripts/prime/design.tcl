set top $env(DESIGN_NAME)
set_app_var link_path [list * $env(TIMING_DB)]
read_verilog $env(NETLIST)
if {![link_design $top]} {exit 1}
source signoff.sdc
set_propagated_clock [all_clocks]
puts "CONSTRAINED_CLOCKS [sizeof_collection [all_clocks]]"
if {[info exists with_si]} {
    set_app_var si_enable_analysis true
    read_parasitics -keep_capacitive_coupling -format spef $env(SPEF)
} else {
    read_parasitics -format spef $env(SPEF)
}
update_timing
report_annotated_parasitics -check -list_not_annotated > parasitics.rpt
