set top $env(DESIGN_NAME)
set phase $env(PHASE)
set suffix $env(CELL_SUFFIX)
setMultiCpuUsage -localCpu [expr {min(4, $env(JOBS))}]

proc connect_power {} {
    foreach {net pin} {VDD VDD VDD VNW VSS VSS VSS VPW} {
        globalNetConnect $net -type pgpin -pin $pin -inst * -override
    }
    globalNetConnect VDD -type tiehi
    globalNetConnect VSS -type tielo
}

if {$phase ne "floorplan"} {
    set archive [file tail $env(CHECKPOINT)]
    file copy $env(CHECKPOINT) $archive
    restoreDesign $archive $top
    setAnalysisMode -analysisType onChipVariation -cppr both
}

if {$phase in {placement cts routing}} {
    setOptMode -fixFanoutLoad true
}
source [file join $env(SCRIPTS) innovus $phase.tcl]
if {$phase in {placement cts routing}} {
    report_area > area.rpt
    report_power -outfile power.rpt
}
if {$phase ne "rcx"} {
    saveDesign $phase.enc -tgz
}
puts INNOVUS_DONE
exit
