set init_top_cell $top
set init_verilog $env(NETLIST)
set init_lef_file [linsert $env(CELL_LEFS) 0 $env(TECH_LEF)]
set init_mmmc_file $env(SCRIPTS)/innovus/mmmc.tcl
set init_pwr_net VDD
set init_gnd_net VSS
init_design
setAnalysisMode -analysisType onChipVariation -cppr both
source derate.tcl

connect_power
setDesignMode -process 55 -topRoutingLayer 5 -bottomRoutingLayer 2
# Reserve the perimeter for rings and the process dummy ACT/POLY patterns.
set margins $env(FP_CORE_MARGINS)
if {[info exists env(DIE_AREA)]} {
    lassign $env(DIE_AREA) x0 y0 w h
    if {[info exists env(CORE_AREA)]} {
        lassign $env(CORE_AREA) left bottom x1 y1
        set margins [list $left $bottom [expr {$w - $x1}] [expr {$h - $y1}]]
    }
    floorPlan -site $env(PLACE_SITE) -d $w $h {*}$margins
} else {
    set utilization [expr {$env(FP_CORE_UTIL) / 100.0}]
    floorPlan -site $env(PLACE_SITE) -r $env(FP_ASPECT_RATIO) $utilization {*}$margins
}
set geometry [open geometry.rpt w]
puts $geometry "die [join [dbGet top.fPlan.box]]"
puts $geometry "core [join [dbGet top.fPlan.coreBox]]"
close $geometry

if {[info exists env(IO_PIN_ORDER_CFG)]} {
    defOut -floorplan tracks.def
    set ports [open ports.txt w]
    foreach name [dbGet top.terms.name] {puts $ports $name}
    close $ports
    # Use the Python runtime libraries outside the Innovus installation.
    puts [exec /usr/bin/env -u LD_LIBRARY_PATH -u LD_PRELOAD $env(FLOW_PYTHON) -B -I $env(SCRIPTS)/innovus/pins.py 2>@1]
    set pins [open pins.tsv r]
    setPinAssignMode -pinEditInBatch true
    while {[gets $pins line] >= 0} {
        lassign [split $line "\t"] pin side layer x y width length
        set options {}
        if {$length ne ""} {lappend options -pinDepth $length}
        editPin -pin [list $pin] -side $side -layer $layer -pinWidth $width \
            -assign [list $x $y] -snap TRACK -fixedPin {*}$options
    }
    close $pins
    setPinAssignMode -pinEditInBatch false
} else {
    assignIoPins
}
addWellTap -cell TAPX1_$suffix -cellInterval 18 -prefix TAP
if {$env(PDN_CORE_RING)} {
    addRing -nets {VDD VSS} -type core_rings -follow core \
        -layer {top MET5 bottom MET5 left MET4 right MET4} -width 1.6 -spacing 0.8 -offset 0.8
}
if {$env(PDN_SKIPTRIM)} {
    setAddStripeMode -trim_stripe none
} else {
    setAddStripeMode -trim_stripe design_boundary
}
addStripe -nets {VDD VSS} -layer $env(PDN_VERTICAL_LAYER) -direction vertical -width $env(PDN_VWIDTH) \
    -spacing $env(PDN_VSPACING) -start_offset $env(PDN_VOFFSET) -set_to_set_distance $env(PDN_VPITCH)
if {$env(PDN_MULTILAYER)} {
    addStripe -nets {VDD VSS} -layer $env(PDN_HORIZONTAL_LAYER) -direction horizontal -width $env(PDN_HWIDTH) \
        -spacing $env(PDN_HSPACING) -start_offset $env(PDN_HOFFSET) -set_to_set_distance $env(PDN_HPITCH)
}
if {$env(PDN_ENABLE_RAILS)} {
    sroute -connect corePin -nets {VDD VSS} -allowLayerChange 1
}
