#!/usr/bin/env python3
"""Validate release metadata and render notes from the changelog."""

from __future__ import annotations

import argparse
import datetime
import re
import sys
from pathlib import Path


SEMVER = re.compile(
    r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)"
    r"(?:-[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?$"
)
DATE = r"\d{4}-\d{2}-\d{2}"


class ReleaseError(ValueError):
    """An invalid release input."""


def workspace_path(path: Path) -> Path:
    workspace = Path.cwd().resolve()
    resolved = path.resolve()
    if not resolved.is_relative_to(workspace):
        raise ReleaseError(f"path must stay within workspace {workspace}: {path}")
    return resolved


def read_version(path: Path) -> str:
    path = workspace_path(path)
    version = path.read_text(encoding="utf-8").strip()
    if not SEMVER.fullmatch(version):
        raise ReleaseError(
            f"{path} must contain SemVer without a leading 'v': {version!r}"
        )
    return version


def changelog_section(path: Path, version: str) -> str:
    path = workspace_path(path)
    text = path.read_text(encoding="utf-8")
    heading = re.compile(
        r"^## \[v" + re.escape(version) + r"\] - " + DATE + r"[ \t]*$",
        re.MULTILINE,
    )
    matches = list(heading.finditer(text))
    if len(matches) != 1:
        raise ReleaseError(
            f"{path} must contain exactly one heading for v{version} with an ISO date"
        )
    
    # Validate the date is calendar-valid
    match = matches[0]
    date_str = match.group(0).split(" - ")[1].strip()
    try:
        datetime.date.fromisoformat(date_str)
    except ValueError as e:
        raise ReleaseError(
            f"{path} has an invalid calendar date for v{version}: {date_str}"
        ) from e
    
    start = match.end()
    next_heading = re.search(r"^## \[", text[start:], re.MULTILINE)
    end = start + next_heading.start() if next_heading else len(text)
    section = text[start:end].strip()
    if not section:
        raise ReleaseError(f"{path} has an empty section for v{version}")
    return section


def validated_inputs(
    version_file: Path, changelog: Path, expected_version: str | None = None
) -> tuple[str, str]:
    version = read_version(version_file)
    if expected_version is not None:
        expected = expected_version.removeprefix("v")
        if not SEMVER.fullmatch(expected) or expected != version:
            raise ReleaseError(
                f"requested version {expected_version!r} does not match VERSION {version!r}"
            )
    return version, changelog_section(changelog, version)


def write_notes(version_file: Path, changelog: Path, output: Path) -> None:
    output = workspace_path(output)
    version, section = validated_inputs(version_file, changelog)
    output.write_text(
        f"## What's changed in v{version}\n\n{section}\n", encoding="utf-8"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    for command in ("validate", "notes"):
        subparser = subparsers.add_parser(command)
        subparser.add_argument("--version-file", type=Path, required=True)
        subparser.add_argument("--changelog", type=Path, required=True)
        if command == "validate":
            subparser.add_argument("--expected-version")
        else:
            subparser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "validate":
            version, _ = validated_inputs(
                args.version_file, args.changelog, args.expected_version
            )
            print(f"Release inputs valid for v{version}")
        else:
            write_notes(args.version_file, args.changelog, args.output)
            print(f"Wrote changelog-driven notes to {args.output}")
    except (OSError, ReleaseError) as error:
        print(f"release error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
