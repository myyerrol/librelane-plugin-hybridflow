set top $env(DESIGN_NAME)
# Import only the rectangles selected by the Calibre spacing checks.
set design [layout create $env(GDS) -dt_expand]
array set targets {fill_aa 2.2 fill_poly 41.2 fill_m2 82.2 fill_m3 83.2 fill_m5 85.2 fill_top 103.2}
set db [open fill.out r]
if {[gets $db] ne "$top 1000"} {error "Unexpected top or database units"}
while {[gets $db rule] >= 0} {
    set layer $targets($rule)
    $design create layer $layer
    lassign [gets $db] count total lines
    puts "$rule $count"
    for {set i 0} {$i < $lines} {incr i} {gets $db}
    for {set i 0} {$i < $count} {incr i} {
        lassign [gets $db] type index vertices
        if {$type ne "p" || $vertices != 4} {error "Expected fill rectangle"}
        set points [concat [gets $db] [gets $db] [gets $db] [gets $db]]
        $design create polygon $top $layer {*}$points
    }
}
close $db
$design gdsout $top.gds
puts FILL_DONE
exit
