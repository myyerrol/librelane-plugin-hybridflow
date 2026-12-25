set top $env(DESIGN_NAME)
set_app_var target_library [list $env(SS_DB)]
set_app_var link_library [concat "*" $target_library]
set_svf $top.svf
define_design_lib WORK -path ./work
if {[info exists env(VERILOG_INCLUDE_DIRS)]} {
    set_app_var search_path [concat $env(VERILOG_INCLUDE_DIRS) $search_path]
}
set options {}
if {[info exists env(VERILOG_DEFINES)]} {
    lappend options -define $env(VERILOG_DEFINES)
}
if {![analyze -format sverilog {*}$options $env(VERILOG_FILES)]} {exit 1}
if {[info exists env(SYNTH_PARAMETERS)]} {
    elaborate $top -parameters [join $env(SYNTH_PARAMETERS) ,]
    # DC appends parameter values to the elaborated design name.
    if {[get_object_name [current_design]] ne $top} {
        rename_design [current_design] $top
    }
} else {
    elaborate $top
}
current_design $top
if {![link]} { exit 1 }
uniquify
ungroup -all -flatten
# An RTL include directory can also contain the original OpenSTA constraints.
source ./impl.sdc
set_fix_multiple_port_nets -all -buffer_constants
check_design > check.rpt
compile -map_effort high
change_names -rules verilog -hierarchy
redirect mapped.rpt {set mapped_ok [check_design]}
puts "MAPPED_CHECK $mapped_ok"
puts "UNMAPPED_CELLS [sizeof_collection [get_cells -hierarchical -filter {is_unmapped == true}]]"
puts "CONSTRAINED_CLOCKS [sizeof_collection [all_clocks]]"
report_qor > qor.rpt
report_area > area.rpt
report_timing -max_paths 10 > timing.rpt
report_timing -delay_type min -max_paths 10 > hold.rpt
report_power > power.rpt
report_constraint -all_violators > constraints.rpt
write -format ddc -hierarchy -output $top.ddc
write -format verilog -hierarchy -output $top.v
write_sdc -nosplit $top.sdc
set_svf -off
puts DC_DONE
exit
