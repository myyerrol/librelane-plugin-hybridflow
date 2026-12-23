setExtractRCMode -engine postRoute -effortLevel low
extractRC
rcOut -rc_corner rcmax -spef $top.max.spef
rcOut -rc_corner rcmin -spef $top.min.spef
timeDesign -postRoute -outDir setup
timeDesign -postRoute -hold -outDir hold
