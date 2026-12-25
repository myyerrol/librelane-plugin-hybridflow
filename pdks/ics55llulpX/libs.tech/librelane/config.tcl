# This directory contains only the adapter. The ICsprout55 data stays external.
set adapter [file normalize [file join $::env(PDK_ROOT) $::env(PDK)]]
set source_dir [file join $adapter source]
if {![file isdirectory $source_dir]} {
    set source_dir [file normalize [file join $adapter .. .. .. .. open-pdk ics55]]
}
if {![info exists ::env(STD_CELL_LIBRARY)]} {
    set ::env(STD_CELL_LIBRARY) ICsprout55_SC9T_BASIC_SVT
}
set ::env(ICS55_ROOT) $source_dir
set ::env(VDD_PIN) VDD
set ::env(GND_PIN) VSS
set ::env(PRIMARY_GDSII_STREAMOUT_TOOL) innovus
set ::env(DEFAULT_CORNER) SS
set ::env(STA_CORNERS) "SS FF SS_RCbest FF_RCworst TT"
# Reserve room for the core ring and the process dummy patterns.
set ::env(FP_CORE_MARGINS) "9.6 9.6 9.6 9.6"
set ::env(FP_DEFAULT_UTIL) 45
set ::env(RT_MIN_LAYER) MET2
set ::env(RT_MAX_LAYER) MET5
set ::env(IO_PIN_V_LAYER) MET2
set ::env(IO_PIN_H_LAYER) MET3
set ::env(PDN_VERTICAL_LAYER) MET4
set ::env(PDN_HORIZONTAL_LAYER) MET5
foreach axis {H V} {
    set ::env(PDN_${axis}OFFSET) 5
    set ::env(PDN_${axis}WIDTH) 2
    set ::env(PDN_${axis}SPACING) 2
    set ::env(PDN_${axis}PITCH) 30
}

set tech [file join $source_dir ics55-ip-cell ICsprout_55LLULP1225_STD_260818 ICsprout55_pr_techfile innovus]
dict set ::env(TECH_LEFS) * [file join $tech techLEF 1P6M_5IM_T4M2.tf]
set ::env(MAP) [file join $tech techLEF inn_streamout_map inn_streamout_1P6M_5IM_T4M2.map]
set table [file join $tech captbl captbl ICsprout_55LLULP_StarRC_1P6M_5lc_V1p1]
set ::env(SS_RC) ${table}_RCworst.captbl
set ::env(FF_RC) ${table}_RCbest.captbl
set cal [file join $source_dir ics55-pdk ICsprout_55LLULP1225_1P6M_5Ic_1T4Mc_RDL1_v1p11 Calibre]
set ::env(RAIL_EM_MANUAL) [file join [file dirname $cal] docs {ZJCX 55nm Design Rule Manual_V1.1.9.pdf}]
set ::env(DRC) [file join $cal DRC ICsprout_CalDRC_55LLULP1225_REV1_11.drc]
set ::env(ANT) [file join $cal DRC ICsprout_CalDRC_55LLULP1225_REV1_1.ant]
set ::env(LVS) [file join $cal LVS ICsprout_CalLVS_55LLULP1225_REV1_1.lvs]
