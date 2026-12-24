"""Archive a Classic run and check its snapshot with CommercialSignoff."""
from datetime import datetime
import json
from pathlib import Path
import re
import shutil
import time

import click
import cloup
from librelane.common import Path as File
from librelane.flows import FlowError, FlowException
from librelane.flows.cli import cloup_flow_opts

from .flows import CommercialSignoff
from .flows.runs import check_output_directory
from .report import write_report


def archive(source, parent, config, started):
    """Reserve a new directory even for concurrent checks of the same run."""
    while True:
        root = parent / started.strftime("SIGNOFF_%Y-%m-%d_%H-%M-%S")
        check_output_directory(config, root)
        try:
            root.mkdir(parents=True)
        except FileExistsError:
            if not root.is_dir():
                raise
            time.sleep(0.2)
            started = datetime.now()
        else:
            break

    snapshot = root / "src" / source.name
    output = root / "out"
    try:
        shutil.copytree(source, snapshot, symlinks=True)
        output.mkdir()
    except OSError:
        shutil.rmtree(root)
        raise
    return snapshot, output


def run_signoff(source, design_dir, force_run_dir, **pdk_options):
    started = datetime.now()
    source = source.resolve()
    if not re.fullmatch(r"RUN_[a-zA-Z0-9][a-zA-Z0-9_.-]*", source.name):
        raise ValueError("Select a Classic RUN_* directory with --signoff-src.")
    metadata = json.loads((source / "resolved.json").read_text())
    if force_run_dir is None:
        design_dir = design_dir or Path(metadata["DESIGN_DIR"])
        if not design_dir.is_dir():
            raise ValueError("Archived design directory unavailable. Set --design-dir or --force-run-dir.")
        force_run_dir = design_dir / "runs"

    # Resolve the adapter before creating any files in the requested parent.
    values = {key: metadata[key] for key in ("DESIGN_NAME", "CLOCK_PORT", "CLOCK_PERIOD") if key in metadata}
    values["CLASSIC_RUN"] = str(source)
    flow = CommercialSignoff(values, design_dir=str(source.parent), **pdk_options)
    config = flow.config
    snapshot, output = archive(source, force_run_dir.resolve(), config, started)
    click.echo(f"Signoff directory: {output.parent}")
    flow.config = config.copy(DESIGN_DIR=File(str(output)), CLASSIC_RUN=File(str(snapshot)))
    flow.design_dir = str(output)
    try:
        flow.start()
    finally:
        # LibreLane saves final metrics before raising deferred signoff violations.
        if flow.run_dir is not None:
            report = write_report(snapshot, Path(flow.run_dir))
            click.echo(f"Comparison report: {report}")


@cloup.command()
@cloup_flow_opts(config_options=False, run_options=False, sequential_flow_controls=False,
                 accept_config_files=False, volare_by_default=False)
@cloup.option("--signoff-src", required=True, type=click.Path(exists=True, file_okay=False, path_type=Path),
              help="Completed Classic RUN_* directory to copy and check.")
@cloup.option("--design-dir", type=click.Path(exists=True, file_okay=False, path_type=Path),
              help="Design directory for the default runs/ parent. Defaults to the Classic DESIGN_DIR.")
@cloup.option("--force-run-dir", type=click.Path(file_okay=False, path_type=Path),
              help="Parent directory for the new SIGNOFF_* archive.")
def cli(signoff_src, design_dir, force_run_dir, **pdk_options):
    """Compare a Classic run with commercial signoff of its final layout."""
    try:
        run_signoff(signoff_src, design_dir, force_run_dir, **pdk_options)
    except (OSError, ValueError, KeyError, FlowException) as exc:
        raise click.ClickException(str(exc)) from exc
    except FlowError as exc:
        click.echo(str(exc), err=True)
        raise click.exceptions.Exit(2) from exc


if __name__ == "__main__":
    cli()
