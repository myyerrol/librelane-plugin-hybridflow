"""Archive and check one Classic run or compare two independent layouts."""
from datetime import datetime
from pathlib import Path

import click
import cloup
from librelane.flows import FlowError, FlowException
from librelane.flows.cli import cloup_flow_opts

from .flows import CommercialSignoff, CommercialSignoffDiff
from .flows.signoff_archive import archive, check_snapshot, classic_config, classic_metadata


def run_signoff(source, design_dir, force_run_dir, *, source_b=None, **pdk_options):
    started = datetime.now()
    source = source.resolve()
    metadata = classic_metadata(source)
    if force_run_dir is None:
        design_dir = design_dir or Path(metadata["DESIGN_DIR"])
        if not design_dir.is_dir():
            raise ValueError("Archived design directory unavailable. Set --design-dir or --force-run-dir.")
        force_run_dir = design_dir / "runs"

    values = classic_config(metadata)
    if source_b is not None:
        values["CLASSIC_RUN_A"] = str(source)
        values["CLASSIC_RUN_B"] = str(source_b.resolve())
        flow = CommercialSignoffDiff(values, design_dir=str(source.parent), **pdk_options)
        return flow.start(_force_run_dir=force_run_dir, started=started)

    values["CLASSIC_RUN"] = str(source)
    flow = CommercialSignoff(values, design_dir=str(source.parent), **pdk_options)
    root = archive([source], force_run_dir.resolve(), flow.config, started)
    return check_snapshot(flow, root / "src" / source.name, root / "out")


RUN_PATH = click.Path(exists=True, file_okay=False, path_type=Path)


@cloup.command()
@cloup_flow_opts(config_options=False, run_options=False, sequential_flow_controls=False,
                 accept_config_files=False, volare_by_default=False)
@cloup.option("--signoff-src", type=RUN_PATH, help="Completed Classic RUN_* directory to copy and check.")
@cloup.option("--signoff-src-a", type=RUN_PATH, help="Classic RUN_* directory for layout A.")
@cloup.option("--signoff-src-b", type=RUN_PATH, help="Distinct Classic RUN_* directory for layout B.")
@cloup.option("--design-dir", type=RUN_PATH,
              help="Design directory for runs/. Defaults to the first Classic DESIGN_DIR.")
@cloup.option("--force-run-dir", type=click.Path(file_okay=False, path_type=Path),
              help="Parent directory for the new SIGNOFF_* or SIGNOFF-DIFF_* archive.")
def cli(signoff_src, signoff_src_a, signoff_src_b, design_dir, force_run_dir, **pdk_options):
    """Check a Classic layout or compare two layouts with CommercialSignoff."""
    try:
        if signoff_src and not (signoff_src_a or signoff_src_b):
            run_signoff(signoff_src, design_dir, force_run_dir, **pdk_options)
        elif not signoff_src and signoff_src_a and signoff_src_b:
            if signoff_src_a.resolve().name == signoff_src_b.resolve().name:
                raise click.UsageError("The two Classic run directory names must be different.")
            run_signoff(signoff_src_a, design_dir, force_run_dir, source_b=signoff_src_b, **pdk_options)
        else:
            raise click.UsageError("Use --signoff-src alone or both --signoff-src-a and --signoff-src-b.")
    except (OSError, ValueError, KeyError, FlowException) as exc:
        raise click.ClickException(str(exc)) from exc
    except FlowError as exc:
        click.echo(str(exc), err=True)
        raise click.exceptions.Exit(2) from exc


if __name__ == "__main__":
    cli()
