# Timing defaults for a project with a clock and no project SDC.
if {[info exists ::env(CLOCK_PORT)] && [llength $::env(CLOCK_PORT)]} {
    set port [lindex $::env(CLOCK_PORT) 0]
    create_clock -name $port -period $::env(CLOCK_PERIOD) [get_ports $port]
    set data_inputs [remove_from_collection [all_inputs] [get_ports $port]]
} else {
    set port __VIRTUAL_CLK__
    create_clock -name $port -period $::env(CLOCK_PERIOD)
    set data_inputs [all_inputs]
}
set delay [expr {$::env(CLOCK_PERIOD) * $::env(IO_DELAY_CONSTRAINT) / 100.0}]
set_input_delay $delay -clock $port $data_inputs
set_output_delay $delay -clock $port [all_outputs]
set_load [expr {$::env(OUTPUT_CAP_LOAD) / 1000.0}] [all_outputs]
set_clock_uncertainty $::env(CLOCK_UNCERTAINTY_CONSTRAINT) [get_clocks $port]
set_clock_transition $::env(CLOCK_TRANSITION_CONSTRAINT) [get_clocks $port]
