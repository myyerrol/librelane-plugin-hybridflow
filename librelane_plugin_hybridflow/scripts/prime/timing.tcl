set options {}
if {[info exists env(ANALYZE_SI)] && $env(ANALYZE_SI)} {
    set with_si 1
    set_app_var timing_save_pin_arrival_and_slack true
    lappend options -crosstalk_delta -transition_time -input_pins -nets
}
source $env(SCRIPTS)/prime/design.tcl
check_timing -verbose > check.rpt
report_clock > clocks.rpt
report_analysis_coverage > coverage.rpt
report_constraint -all_violators -nosplit > constraints.rpt
report_global_timing -significant_digits 6 > summary.rpt
foreach {mode delay} {setup max hold min} {
    report_timing {*}$options -delay_type $delay -max_paths 20 -slack_lesser_than infinity \
        -significant_digits 6 -nosplit > $mode.rpt
    set worst [get_timing_paths -delay_type $delay -max_paths 1]
    if {![sizeof_collection $worst]} {exit 1}
    puts "WORST_SLACK $mode [get_attribute $worst slack]"
}
if {[info exists with_si]} {
    if {!$si_enable_analysis} {exit 1}
    report_si_bottleneck -slack_lesser_than 1e6 -all_nets -max -significant_digits 6 -nosplit > late.rpt
    report_si_bottleneck -slack_lesser_than 1e6 -all_nets -min -significant_digits 6 -nosplit > early.rpt
    foreach {view delay} {late -max early -min} {
        set input [open $view.rpt]
        set victims 0
        redirect $view.aggressors.rpt {
            puts "Crosstalk delay details for the highest-ranked internal nets"
            while {[gets $input line] >= 0 && $victims < 5} {
                if {![regexp {^\s+(\S+)\s+(-?[0-9]+\.[0-9]+)\s*$} $line -> net cost]} {continue}
                set pins [get_pins -quiet -of_objects [get_nets -quiet [list $net]]]
                set driver [filter_collection $pins {direction == out}]
                set receivers [filter_collection $pins {direction == in}]
                if {[sizeof_collection $driver] != 1 || ![sizeof_collection $receivers]} {continue}
                puts "Victim $net"
                foreach_in_collection receiver $receivers {
                    report_delay_calculation -from $driver -to $receiver $delay -crosstalk -nosplit
                }
                incr victims
            }
        }
        close $input
    }
    check_noise -verbose -nosplit > check_noise.rpt
    update_noise
    report_noise -all_violators -nosplit > noise.rpt
    report_noise -verbose -slack_lesser_than 1 -nworst_pins 10 -nosplit > sources.rpt
    puts SI_DONE
} else {
    report_analysis_coverage -status_details untested -nosplit > untested.rpt
    foreach rule {max_transition max_capacitance max_fanout} {
        report_constraint -$rule -all_violators -nosplit > $rule.rpt
    }
    source $env(SCRIPTS)/prime/unconstrained.tcl
    if {$env(STA_TOOL) eq "PrimeTime"} {
        # Preserve asynchronous arcs and negative checks for VCS back-annotation.
        set_app_var sdf_always_include_preset_clear_arcs true
        write_sdf -version 3.0 -context verilog -include {SETUPHOLD RECREM} \
            -input_port_nets -output_port_nets -significant_digits 6 $top.$env(CORNER).sdf
    }
}
puts PRIMETIME_DONE
exit
