set_multi_cpu_usage -localCpu 2
set_design_mode -process 55
read_lib -lef [linsert $env(CELL_LEFS) 0 $env(TECH_LEF)]
read_lib $env(TIMING_LIB)
read_verilog $env(NETLIST)
set_top_module $env(DESIGN_NAME)
read_def $env(DEF_FILE)
source signoff.sdc
set_propagated_clock [all_clocks]
read_spef $env(SPEF)
set_power_analysis_mode -method static
if {$env(ACTIVITY) ne ""} {
    read_activity_file -format VCD -scope $env(SCOPE) $env(ACTIVITY)
}
set_power_output_dir static
report_power -instances [get_object_name [get_cells -hierarchical *]] -power_unit uW -outfile ./instances.rpt
puts POWER_DONE
exit
