set top $env(DESIGN_NAME)
set_multi_cpu_usage -localCpu [expr {min(2, $env(JOBS))}]
set_design_mode -process 55
read_lib $env(TIMING_LIB)
read_verilog $env(NETLIST)
set_top_module $top
source signoff.sdc
set_propagated_clock [all_clocks]
read_spef $env(SPEF)
set_analysis_mode -analysisType onChipVariation -cppr both
report_clocks > clocks.rpt
puts "CONSTRAINED_CLOCKS [sizeof_collection [all_clocks]]"
check_timing -verbose > check.rpt
report_annotated_parasitics > parasitics.rpt
report_timing -late -max_paths 20 > setup.rpt
report_timing -early -max_paths 20 > hold.rpt
report_timing_summary > summary.rpt
report_constraint -all_violators > constraints.rpt
report_analysis_coverage > coverage.rpt
report_analysis_coverage -verbose untested -sort reason > untested.rpt
report_timing -unconstrained -max_paths 100000 -path_type summary > unconstrained.rpt
set endpoints [add_to_collection [all_registers -data_pins] [all_outputs]]
report_timing -unconstrained -to $endpoints -max_paths 100000 -path_type summary > unconstrained_data.rpt
if {$env(WRITE_SDF)} {
    write_sdf -recompute_delay_calc -target_application verilog $top.$env(CORNER).sdf
}
puts STA_DONE
exit
