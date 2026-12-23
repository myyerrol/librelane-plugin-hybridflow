setPlaceMode -place_global_place_io_pins false
if {[info exists env(PL_TARGET_DENSITY_PCT)]} {
    setPlaceMode -place_global_max_density [expr {$env(PL_TARGET_DENSITY_PCT) / 100.0}]
}
place_opt_design
addTieHiLo -cell [list TIEHIX1_$suffix TIELOX1_$suffix]
