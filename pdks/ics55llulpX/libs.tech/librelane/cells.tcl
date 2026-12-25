# Shared 9-track cell views and operating conditions.
set scl $::env(STD_CELL_LIBRARY)
set cell [file join $::env(ICS55_ROOT) ics55-ip-cell ICsprout_55LLULP1225_STD_260818 $scl 0.1]
set suffix 9T[string range $scl end-2 end]
set ::env(CELL_SUFFIX) $suffix
set base ICsprout55_$suffix
set ::env(CELL_LEFS) [list [file join $cell lef ${base}_basic.lef]]
set ::env(CELL_GDS) [list [file join $cell gds ${base}_basic.gds]]
set ::env(CELL_VERILOG_MODELS) [list [file join $cell verilog ${base}_basic.v]]
set ::env(CELL_CDLS) [list [file join $cell cdl ${base}_basic.cdl]]
set slow [file join $cell lib ${base}_ss_v1p08_125c_basic_nldm]
set fast [file join $cell lib ${base}_ff_v1p32_-40c_basic_nldm]
set typical [file join $cell lib ${base}_tt_v1p2_25c_basic_nldm]
set ::env(TT_DB) $typical.db
dict set ::env(LIB) TT [list $typical.lib]
dict set ::env(LIB) SS_RCbest [list $slow.lib]
dict set ::env(LIB) FF_RCworst [list $fast.lib]
set ::env(SS_DB) $slow.db
set ::env(FF_DB) $fast.db
dict set ::env(LIB) SS [list $slow.lib]
dict set ::env(LIB) FF [list $fast.lib]

set ::env(PLACE_SITE) SC9T_site
set ::env(SCL_POWER_PINS) "VDD VNW"
set ::env(SCL_GROUND_PINS) "VSS VPW"
set ::env(FILL_CELLS) FILL*_$suffix
set ::env(DECAP_CELLS) FILLCAP*_$suffix
set ::env(CELL_PAD_EXCLUDE) "FILL* TAP*"
set ::env(WELLTAP_CELL) TAPX1_$suffix
set ::env(DIODE_CELL) ANTENNAX1_$suffix/A
set ::env(SYNTH_DRIVING_CELL) BUFX2_$suffix/Y
set ::env(SYNTH_CLK_DRIVING_CELL) CLKBUFX2_$suffix/Y
set ::env(SYNTH_TIEHI_CELL) TIEHIX1_$suffix/Y
set ::env(SYNTH_TIELO_CELL) TIELOX1_$suffix/Y
set ::env(SYNTH_BUFFER_CELL) BUFX2_$suffix/A/Y
set excluded [file join $::env(PDK_ROOT) $::env(PDK) libs.tech librelane exclude.txt]
set ::env(SYNTH_EXCLUDED_CELL_FILE) $excluded
set ::env(PNR_EXCLUDED_CELL_FILE) $excluded
set ::env(OUTPUT_CAP_LOAD) 10
set ::env(MAX_FANOUT_CONSTRAINT) 16
set ::env(CLOCK_UNCERTAINTY_CONSTRAINT) 0.25
set ::env(CLOCK_TRANSITION_CONSTRAINT) 0.15
set ::env(TIME_DERATING_CONSTRAINT) 5
set ::env(IO_DELAY_CONSTRAINT) 20
