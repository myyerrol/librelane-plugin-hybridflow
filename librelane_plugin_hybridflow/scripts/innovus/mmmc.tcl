create_library_set -name slow -timing [list $::env(SS_LIB)]
create_library_set -name fast -timing [list $::env(FF_LIB)]
create_rc_corner -name rcmax -cap_table $::env(SS_RC) -T 125
create_rc_corner -name rcmin -cap_table $::env(FF_RC) -T -40
create_delay_corner -name late -library_set slow -rc_corner rcmax
create_delay_corner -name early -library_set fast -rc_corner rcmin
create_constraint_mode -name func -sdc_files [list [file normalize innovus.sdc]]
create_analysis_view -name setup -constraint_mode func -delay_corner late
create_analysis_view -name hold -constraint_mode func -delay_corner early
set_analysis_view -setup setup -hold hold
