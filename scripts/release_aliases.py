#!/usr/bin/env python3
"""Select immutable and stable OCI tags for a release version."""

import re
import sys


VERSION_RE = re.compile(
    r"^(?P<major>[0-9]+)\.(?P<minor>[0-9]+)\.(?P<patch>[0-9]+)"
    r"(?P<suffix>-[0-9A-Za-z.-]+)?$"
)
STABLE_TAG_RE = re.compile(
    r"^v(?P<major>[0-9]+)\.(?P<minor>[0-9]+)\.(?P<patch>[0-9]+)$"
)


def version_key(match):
    return tuple(int(match.group(part)) for part in ("major", "minor", "patch"))


def select_aliases(version, tags):
    match = VERSION_RE.fullmatch(version)
    if match is None:
        raise ValueError(f"invalid release version: {version}")

    # Prereleases never advance stable aliases.
    if match.group("suffix"):
        return [version]

    stable_tags = []
    for tag in tags:
        tag_match = STABLE_TAG_RE.fullmatch(tag)
        if tag_match is not None:
            stable_tags.append(version_key(tag_match))

    # An older stable release may be published immutably, but it must not
    # move X.Y, X, or latest backwards. With no stable tags, this is the first
    # stable release and all aliases may be initialized.
    if stable_tags and version_key(match) < max(stable_tags):
        return [version]

    major, minor, _ = version_key(match)
    return [version, f"{major}.{minor}", str(major), "latest"]


def main(argv=None):
    args = sys.argv[1:] if argv is None else argv
    if not args:
        print("usage: release_aliases.py VERSION [TAG ...]", file=sys.stderr)
        return 2
    try:
        selected = select_aliases(args[0], args[1:])
    except ValueError as error:
        print(str(error), file=sys.stderr)
        return 2
    print("\n".join(selected))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
