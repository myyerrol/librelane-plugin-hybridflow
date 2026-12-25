set top $env(DESIGN_NAME)
read_db $env(SS_DB)
if {$env(POST_ROUTE)} {
    read_verilog -r $env(MAPPED_REFERENCE)
    set_top r:/WORK/$top
} else {
    set synopsys_auto_setup true
    set_svf $env(SVF)
    set options {}
    if {[info exists env(VERILOG_INCLUDE_DIRS)]} {
        set search_path [concat $env(VERILOG_INCLUDE_DIRS) $search_path]
    }
    if {[info exists env(VERILOG_DEFINES)]} {
        lappend options -define $env(VERILOG_DEFINES)
    }
    read_sverilog -r {*}$options $env(VERILOG_FILES)
    set parameters {}
    if {[info exists env(SYNTH_PARAMETERS)]} {
        set overrides {}
        foreach parameter $env(SYNTH_PARAMETERS) {
            lappend overrides [regsub {=} $parameter {=>}]
        }
        lappend parameters -parameter [join $overrides ,]
    }
    set_top r:/WORK/$top {*}$parameters
}
read_verilog -i $env(NETLIST)
set_top i:/WORK/$top
match
report_unmatched_points > unmatched.rpt
redirect -tee verification.rpt {set equivalent [verify]}
if {!$equivalent} {
    report_failing_points > failing.rpt
    report_aborted_points > aborted.rpt
    exit 1
}
report_passing_points > passing.rpt
puts FORMALITY_DONE
exit
