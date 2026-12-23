setNanoRouteMode -routeInsertAntennaDiode true
setNanoRouteMode -routeAntennaCellName ANTENNAX1_$suffix
routeDesign
setExtractRCMode -engine postRoute -effortLevel low
optDesign -postRoute -setup -hold
addFiller -cell [list FILL32_$suffix FILL16_$suffix FILL8_$suffix FILL4_$suffix FILL2_$suffix FILL1_$suffix] -prefix FILL
connect_power
verify_drc -report drc.rpt
# VNW/VPW sit on non-routing implant layers. Calibre checks their device connections.
verifyConnectivity -type all -noSoftPGConnect -report connectivity.rpt
saveNetlist $top.v
saveNetlist $top.pg.v -includePowerGround -exportTopPGNets
defOut -netlist -routing $top.def
streamOut $top.gds -mapFile $env(MAP) -merge $env(CELL_GDS) -units 1000 -mode ALL
