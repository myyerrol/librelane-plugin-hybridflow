# PrimeTime searches unconstrained paths only when a query finds no constrained
# paths. Remove covered endpoints and repeat for each transition and delay.
proc inspect_endpoints {channel kind endpoints} {
    foreach delay {max min} {
        foreach edge {rise fall} {
            set pending $endpoints
            while {[sizeof_collection $pending]} {
                set paths [get_timing_paths -delay_type $delay -${edge}_to $pending \
                    -max_paths [sizeof_collection $pending] -nworst 1 -slack_lesser_than infinity]
                if {![sizeof_collection $paths]} {break}
                set reached [get_attribute $paths endpoint]
                foreach_in_collection path [filter_collection $paths {slack == INFINITY}] {
                    set start [get_object_name [get_attribute $path startpoint]]
                    set end [get_object_name [get_attribute $path endpoint]]
                    set group $kind
                    if {$kind eq "reset" && ![regexp {/(RN|SN)$} $end]} {
                        set group other
                    }
                    puts $channel "$group $start -> $end $delay $edge"
                }
                set remaining [remove_from_collection $pending $reached]
                if {[sizeof_collection $remaining] >= [sizeof_collection $pending]} {
                    error "PrimeTime returned endpoints outside the requested collection"
                }
                set pending $remaining
            }
        }
    }
}

set_app_var timing_report_unconstrained_paths true
set report [open unconstrained.rpt w]
puts $report "Class Startpoint -> Endpoint Delay Edge"
inspect_endpoints $report clock [all_registers -clock_pins]
inspect_endpoints $report reset [all_registers -async_pins]
inspect_endpoints $report data [all_registers -data_pins]
inspect_endpoints $report data [all_outputs]
close $report
set_app_var timing_report_unconstrained_paths false
