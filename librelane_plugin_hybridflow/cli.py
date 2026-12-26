"""Extend the LibreLane 3.0.19 entry point during plugin discovery."""
from functools import wraps
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

import click
import cloup
from librelane import flows

from .flows.signoff_archive import classic_config, classic_metadata


SIGNOFF = "commercialvsclassicsignoff"
RUN = click.Path(exists=True, file_okay=False, path_type=Path, resolve_path=True)


def signoff_inputs(mode, src, src_a, src_b, files):
    if mode == "single" and src and not (src_a or src_b or files):
        return [src]
    if mode == "double" and src_a and src_b and not (src or files):
        if src_a == src_b:
            raise click.UsageError("Select two distinct Classic runs.")
        return [src_a, src_b]
    raise click.UsageError(
        "Use --ccs-typ single with --ccs-src or --ccs-typ double with "
        "--ccs-src-a and --ccs-src-b. Omit positional configuration files."
    )


def signoff_command(command, args, kwargs, sources):
    try:
        metadata = [classic_metadata(source) for source in sources]
    except (OSError, ValueError) as exc:
        raise click.UsageError(str(exc)) from exc
    values = classic_config(metadata[0])
    values["CLASSIC_RUN_A"] = str(sources[0])
    if len(sources) == 2:
        values["CLASSIC_RUN_B"] = str(sources[1])
    if not kwargs["design_dir"]:
        design = Path(metadata[0].get("DESIGN_DIR") or sources[0].parent)
        kwargs["design_dir"] = str(design if design.is_dir() else sources[0].parent)
    # The stock CLI requires a configuration filename even for archived inputs.
    with NamedTemporaryFile(mode="w", suffix=".json") as config:
        json.dump(values, config)
        config.flush()
        return command(*args, **dict(kwargs, config_files=(config.name,)))


def project_config(source, design_dir):
    try:
        metadata = classic_metadata(source)
    except (OSError, ValueError) as exc:
        raise click.UsageError(str(exc)) from exc
    location = design_dir or os.getenv("PROJECT") or metadata.get("DESIGN_DIR")
    if location:
        for name in ("config.yaml", "config.yml", "config.json", "config.tcl"):
            path = Path(location) / name
            if path.is_file():
                return str(path.resolve())
    raise click.UsageError("Set PROJECT or --design-dir to the relocated Classic design directory.")


def implementation_inputs(mode, source, kwargs):
    files = kwargs["config_files"]
    if any(item.startswith("CCA_SRC=") for item in kwargs["config_override_strings"]):
        raise click.UsageError("Select the Classic input with --cca-src.")
    if mode == "run-both" and len(files) == 1 and not source:
        return
    if mode == "run-cxx" and source and not files:
        kwargs["config_files"] = (project_config(source, kwargs["design_dir"]),)
        kwargs["config_override_strings"] = (*kwargs["config_override_strings"], f"CCA_SRC={source}")
        return
    raise click.UsageError(
        "Use --cca-typ run-both with one project configuration or --cca-typ run-cxx with --cca-src."
    )


def hybrid_options(command):
    @cloup.option_group(
        "CommercialVsClassicAll",
        cloup.option("--cca-typ", type=click.Choice(["run-both", "run-cxx"]), help="Choose implementation mode."),
        cloup.option("--cca-src", type=RUN, help="Archived Classic run for run-cxx."),
    )
    @cloup.option_group(
        "CommercialVsClassicSignoff",
        cloup.option("--ccs-typ", type=click.Choice(["single", "double"]), help="Check one or two Classic runs."),
        cloup.option("--ccs-src", type=RUN, help="Classic run for single mode."),
        cloup.option("--ccs-src-a", type=RUN, help="First Classic run for double mode."),
        cloup.option("--ccs-src-b", type=RUN, help="Second Classic run for double mode."),
    )
    @wraps(command)
    def dispatch(*args, cca_typ, cca_src, ccs_typ, ccs_src, ccs_src_a, ccs_src_b, **kwargs):
        flow = (kwargs.get("flow_name") or "").lower()
        if flow == "commercialvsclassicall":
            implementation_inputs(cca_typ, cca_src, kwargs)
        elif cca_typ or cca_src:
            raise click.UsageError("--cca-* options require --flow CommercialVsClassicAll.")
        if flow == SIGNOFF:
            if any(item.startswith(("CLASSIC_RUN_A=", "CLASSIC_RUN_B=")) for item in kwargs["config_override_strings"]):
                raise click.UsageError("Select the Classic inputs with --ccs-src options.")
            sources = signoff_inputs(ccs_typ, ccs_src, ccs_src_a, ccs_src_b, kwargs["config_files"])
            return signoff_command(command, args, kwargs, sources)
        if any((ccs_typ, ccs_src, ccs_src_a, ccs_src_b)):
            raise click.UsageError("--ccs-* options require --flow CommercialVsClassicSignoff.")
        return command(*args, **kwargs)

    return dispatch


def install():
    # LibreLane discovers flows before decorating its CLI. Version 3.0.19
    # has no per-flow option hook. Limit the extension to the main command.
    original = flows.cloup_flow_opts

    @wraps(original)
    def options(**settings):
        decorate = original(**settings)

        def apply(fn):
            command = decorate(fn)
            if fn.__name__ == "cli" and fn.__module__ in ("librelane.__main__", "__main__"):
                return hybrid_options(command)
            return command

        return apply

    flows.cloup_flow_opts = options
