"""Extend the LibreLane 3.0.19 entry point during plugin discovery."""
from functools import wraps
import json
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


def hybrid_options(command):
    @cloup.option_group(
        "CommercialVsClassicSignoff",
        cloup.option("--ccs-typ", type=click.Choice(["single", "double"]), help="Check one or two Classic runs."),
        cloup.option("--ccs-src", type=RUN, help="Classic run for single mode."),
        cloup.option("--ccs-src-a", type=RUN, help="First Classic run for double mode."),
        cloup.option("--ccs-src-b", type=RUN, help="Second Classic run for double mode."),
    )
    @wraps(command)
    def dispatch(*args, ccs_typ, ccs_src, ccs_src_a, ccs_src_b, **kwargs):
        flow = (kwargs.get("flow_name") or "").lower()
        if flow == SIGNOFF:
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
