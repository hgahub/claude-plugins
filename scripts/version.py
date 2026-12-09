#!/usr/bin/env python3
"""Check hga's release version, or bump every manifest that carries it before opening a PR."""

import argparse
import json
from pathlib import Path
import re


ROOT = Path(__file__).resolve().parents[1]
PLUGIN = Path("plugins/hga/.claude-plugin/plugin.json")
CODEX_PLUGIN = Path("plugins/hga/.codex-plugin/plugin.json")
MARKETPLACE = Path(".claude-plugin/marketplace.json")
# Every manifest that carries hga's version: Claude Code reads the first and the marketplace entry, Codex prefers
# the second (and reads the marketplace too). A release must move them together.
MANIFESTS = (PLUGIN, CODEX_PLUGIN, MARKETPLACE)


def version_tuple(version):
    if not isinstance(version, str) or not re.fullmatch(
        r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)", version
    ):
        raise ValueError(f"Expected a stable X.Y.Z version, got {version!r}")
    return tuple(map(int, version.split(".")))


def manifests(root):
    """Each manifest's path, its data, and the object inside it that holds hga's version."""
    found = []
    for path in MANIFESTS:
        data = json.loads((root / path).read_text(encoding="utf-8"))
        if path == MARKETPLACE:
            entries = [entry for entry in data["plugins"] if entry["name"] == "hga"]
            if len(entries) != 1:
                raise ValueError(f"Expected one hga entry in {path.as_posix()}")
            holder = entries[0]
        else:
            if data["name"] != "hga":
                raise ValueError(f"Expected the hga plugin in {path.as_posix()}")
            holder = data
        found.append((path, data, holder))
    version_tuple(found[0][2]["version"])
    differing = [path.as_posix() for path, _, holder in found if holder.get("version") != found[0][2]["version"]]
    if differing:
        raise ValueError(f"Manifest versions differ ({', '.join(differing)} vs {PLUGIN.as_posix()}); "
                         "reconcile them before releasing")
    return found


def check(root=ROOT, tag=None):
    version = manifests(root)[0][2]["version"]
    if tag is not None and tag != f"v{version}":
        raise ValueError(f"Tag {tag!r} must be v{version}")
    return version


def bump(version, root=ROOT):
    next_version = version_tuple(version)
    found = manifests(root)
    if next_version <= version_tuple(found[0][2]["version"]):
        raise ValueError("The new version must be greater than the current version")
    for path, data, holder in found:
        holder["version"] = version
        (root / path).write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--set", metavar="X.Y.Z", help="bump every manifest; does not commit, tag or push")
    mode.add_argument("--tag", help="also require the exact release tag vX.Y.Z")
    args = parser.parse_args()
    try:
        if args.set is not None:
            bump(args.set)
        print(f"hga version: {check(tag=args.tag)}")
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(1, f"Version check failed: {error}\n")


if __name__ == "__main__":
    main()
