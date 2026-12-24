"""Create independent signoff archives and check their Classic snapshots."""
from datetime import datetime
import json
from pathlib import Path
import re
import shutil
import time

from librelane.common import Path as File
from librelane.logging import info

from .commercial_signoff import CommercialSignoff
from .runs import check_output_directory


def classic_metadata(source):
    if not re.fullmatch(r"RUN_[a-zA-Z0-9][a-zA-Z0-9_.-]*", source.name):
        raise ValueError("Select a Classic RUN_* directory.")
    metadata = json.loads((source / "resolved.json").read_text())
    if not isinstance(metadata, dict) or not metadata.get("DESIGN_NAME"):
        raise ValueError(f"Missing DESIGN_NAME in {source / 'resolved.json'}.")
    return metadata


def classic_config(metadata):
    return {key: metadata[key] for key in ("DESIGN_NAME", "CLOCK_PORT", "CLOCK_PERIOD") if key in metadata}


def archive(sources, parent, config, started):
    """Reserve a timestamped archive and copy every input before starting EDA tools."""
    prefix = "SIGNOFF-DIFF" if len(sources) == 2 else "SIGNOFF"
    while True:
        root = parent / started.strftime(f"{prefix}_%Y-%m-%d_%H-%M-%S")
        for source in sources:
            check_output_directory(config, root, source=source)
        try:
            root.mkdir(parents=True)
        except FileExistsError:
            if not root.is_dir():
                raise
            time.sleep(0.2)
            started = datetime.now()
        else:
            break

    try:
        for source in sources:
            shutil.copytree(source, root / "src" / source.name, symlinks=True)
        (root / "out").mkdir()
    except OSError:
        shutil.rmtree(root)
        raise
    info(f"Signoff directory: {root}")
    return root


def check_snapshot(flow: CommercialSignoff, snapshot: Path, output: Path):
    flow.config = flow.config.copy(DESIGN_DIR=File(str(output)), CLASSIC_RUN=File(str(snapshot)))
    flow.design_dir = str(output)
    flow.report_path = output / "report.md"
    return flow.start()
