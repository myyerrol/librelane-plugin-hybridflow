"""Select and lock a LibreLane run for the current design."""
from contextlib import contextmanager
from datetime import datetime
import fcntl
import json
import os
from pathlib import Path
import re
import shutil
import time

from librelane.flows import FlowException


def matches(directory, config):
    try:
        saved = json.loads((directory / "resolved.json").read_text())
    except (OSError, ValueError):
        return False
    keys = ("PDK", "STD_CELL_LIBRARY", "DESIGN_NAME", "DESIGN_DIR", "ICS55_ROOT")
    return (all(saved.get(key) == config[key] for key in keys)
            and saved.get("CLASSIC_RUN") == config.get("CLASSIC_RUN"))


def new_archive(config, prefix, parent=None, sources=()):
    """Reserve the local start time before any tool writes its output."""
    parent = Path(parent or Path(config["DESIGN_DIR"]) / "runs").resolve()
    while True:
        root = parent / datetime.now().strftime(f"{prefix}_%Y-%m-%d_%H-%M-%S")
        check_output_directory(config, root)
        for source in sources:
            check_output_directory(config, root, source=source)
        try:
            root.mkdir(parents=True)
        except FileExistsError:
            time.sleep(0.2)
        else:
            return root


def run_output(root):
    """Support both archived and older flat runs."""
    return root / "out" if (root / "out").is_dir() else root


def commercial_output(config, tag, last_run, forced):
    """A fresh invocation gets an archive. Explicit runs can be resumed."""
    if forced:
        parent = Path(forced).absolute()
        if (run_output(parent) / "resolved.json").is_file():
            return run_output(parent)
    if tag or last_run:
        directory = select(config, tag, last_run, None, parent=forced)
        if directory.exists():
            return directory
        return directory / "out"
    return new_archive(config, "CXX", forced) / "out"


def select(config, tag, last_run, forced, *, require_gds=False, parent=None):
    """Use the explicit run directory or a tag under the design's runs directory."""
    if forced:
        directory = Path(forced).absolute()
        if not directory.is_dir():
            raise FlowException(f"Expected an existing directory for --force-run-dir: {directory}")
        return run_output(directory) if require_gds else directory
    root = Path(parent).absolute() if parent else Path(config["DESIGN_DIR"]).absolute() / "runs"
    if last_run:
        if tag:
            raise FlowException("Use either --last-run or --run-tag.")
        choices = (run_output(p) for p in root.glob("*") if p.is_dir() and not p.is_symlink())
        choices = (p for p in choices if matches(p, config))
        if require_gds:
            choices = (p for p in choices if any((p / "final/gds").glob("*.gds")))
        latest = max(choices, key=lambda p: p.stat().st_mtime_ns, default=None)
        if latest is None:
            if require_gds:
                raise FlowException(f"No Commercial run with a final GDS for this design in {root}.")
            raise FlowException("No previous Commercial run found for this design.")
        return latest
    if tag is not None:
        if not re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9_.-]*", tag):
            raise FlowException("Use a single directory name for --run-tag.")
        if (root / tag).is_symlink():
            raise FlowException("A run directory cannot be a symbolic link.")
        return run_output(root / tag)
    return root / datetime.now().strftime("RUN_%Y-%m-%d_%H-%M-%S")


def check_output_directory(config, directory, *, source=None):
    source = source or config.get("CLASSIC_RUN")
    if source:
        source = Path(source).resolve()
        target = directory.resolve()
        if target.is_relative_to(source) or source.is_relative_to(target):
            raise FlowException("The signoff run must be separate from the Classic input.")
    data = Path(config["ICS55_ROOT"])
    for protected in (Path(config["PDK_ROOT"]), data / "ics55-ip-cell", data / "ics55-pdk"):
        if directory.resolve().is_relative_to(protected.resolve()):
            raise FlowException(f"Choose a run directory outside {protected}.")


@contextmanager
def run_directory(config, tag, last_run, forced, overwrite):
    directory = select(config, tag, last_run, forced)
    check_output_directory(config, directory)
    if not forced and not last_run:
        while True:
            try:
                directory.mkdir(parents=True, exist_ok=tag is not None)
                break
            except FileExistsError:
                if tag is not None or not directory.parent.is_dir():
                    raise FlowException(f"Cannot create run directory at {directory}.")
                time.sleep(0.2)
                directory = select(config, tag, last_run, forced)
    if directory.is_symlink():
        raise FlowException("A run directory cannot be a symbolic link.")
    lock = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise FlowException(f"Run already in use: {directory}") from exc
        if any(directory.iterdir()):
            if not matches(directory, config) or not (directory / "flow.log").is_file():
                raise FlowException(f"Expected a matching Commercial run at {directory}.")
            if overwrite:
                # Preserve the directory inode while holding the exclusive lock.
                for child in directory.iterdir():
                    if child.is_dir() and not child.is_symlink():
                        shutil.rmtree(child)
                    else:
                        child.unlink()
        yield directory
    finally:
        os.close(lock)
