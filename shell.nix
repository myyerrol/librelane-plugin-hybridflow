let
  libreLane = (import ../../open-eda/librelane/shell.nix).default;
in
libreLane.overrideDerivation (previous: {
  shellHook = previous.shellHook + ''
    export PYTHONPATH="$PWD''${PYTHONPATH:+:$PYTHONPATH}"
  '';
})
