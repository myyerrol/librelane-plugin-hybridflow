set_app_var power_enable_analysis true
set_app_var power_analysis_mode averaged
source $env(SCRIPTS)/prime/design.tcl
if {$env(ACTIVITY_VCD) ne ""} {
    read_vcd -strip_path $env(DUT_SCOPE) $env(ACTIVITY_VCD)
}
update_power
report_switching_activity > activity.rpt
report_power -unit uW -significant_digits 6 -nosplit > power.rpt
report_power -hierarchy -unit uW -significant_digits 6 -nosplit > hierarchy.rpt
puts PRIMEPOWER_DONE
exit
