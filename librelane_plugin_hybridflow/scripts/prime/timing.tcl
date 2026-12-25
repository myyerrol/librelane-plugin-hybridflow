source $env(SCRIPTS)/prime/design.tcl
check_timing -verbose > check.rpt
report_clock > clocks.rpt
report_analysis_coverage > coverage.rpt
report_constraint -all_violators -nosplit > constraints.rpt
report_global_timing -significant_digits 6 > summary.rpt
foreach {mode delay} {setup max hold min} {
    report_timing -delay_type $delay -max_paths 20 -slack_lesser_than infinity \
        -significant_digits 6 -nosplit > $mode.rpt
    set worst [get_timing_paths -delay_type $delay -max_paths 1]
    if {![sizeof_collection $worst]} {exit 1}
    puts "WORST_SLACK $mode [get_attribute $worst slack]"
}
puts PRIMETIME_DONE
exit
