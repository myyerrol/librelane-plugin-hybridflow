if {[info exists env(MAX_FANOUT_CONSTRAINT)]} {
    set_ccopt_property max_fanout $env(MAX_FANOUT_CONSTRAINT)
}
set_ccopt_property buffer_cells [list CLKBUFX2_$suffix CLKBUFX4_$suffix CLKBUFX8_$suffix]
set_ccopt_property inverter_cells [list CLKINVX2_$suffix CLKINVX4_$suffix]
create_ccopt_clock_tree_spec
clock_opt_design
optDesign -postCTS -hold
report_ccopt_clock_trees -file clocks.rpt
report_ccopt_skew_groups -file skew.rpt
