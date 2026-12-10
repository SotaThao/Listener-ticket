"""Verify or stage the attested Linux x64 CodeGraph bundle from a local file."""

import argparse
import hashlib
from io import BytesIO
import os
from pathlib import Path, PurePosixPath
import platform
import shutil
import stat
import tarfile
import tempfile

ARCHIVE_DIR = "codegraph-linux-x64"
SHA256 = "55910bef8053997c5ffd0224e87d6543a498f0ad7ac320458fb33df662217a16"
SUMS_SHA256 = "2b401007ae65f8e79592bd42ec23207ff703fe3195cabe317923e111bf90f99d"
VERSION = "1.6.7"
INSTALL_ROOT = Path("/opt/codegraph") / VERSION
MAX_ARCHIVE_BYTES = 64 * 1024 * 1024
MAX_SUMS_BYTES = 4096


def verify_members(bundle):
    layout = {}
    for member in bundle:
        source = PurePosixPath(member.name)
        if (source.is_absolute() or source.parts[:1] != (ARCHIVE_DIR,)
                or any(part == ".." or "\\" in part for part in source.parts)
                or not (member.isfile() or member.isdir())
                or member.mode not in (0o644, 0o755)):
            raise ValueError("invalid_archive_member")
        relative = source.relative_to(ARCHIVE_DIR)
        if relative in layout:
            raise ValueError("duplicate_archive_member")
        layout[relative] = member
    root = layout.get(PurePosixPath("."))
    if not root or not root.isdir() or root.mode != 0o755:
        raise ValueError("invalid_archive_layout")
    for name in ("node", "bin/codegraph", "lib/dist/bin/codegraph.js", "lib/kernel/codegraph-kernel.node"):
        member = layout.get(PurePosixPath(name))
        if not member or not member.isfile() or (name in ("node", "bin/codegraph") and member.mode != 0o755):
            raise ValueError("invalid_archive_layout")
    return layout


def check_tree(root, layout):
    if {path.relative_to(root).as_posix() for path in root.rglob("*")} != {
        path.as_posix() for path in layout if path.parts
    }:
        raise ValueError("invalid_staging_layout")
    for relative, member in layout.items():
        item = (root / relative).lstat()
        correct_type = stat.S_ISDIR(item.st_mode) if member.isdir() else stat.S_ISREG(item.st_mode)
        if (not correct_type or item.st_uid != 0 or item.st_gid != 0
                or stat.S_IMODE(item.st_mode) != member.mode):
            raise ValueError("invalid_staging_owner_or_mode")


def require_linux_root():
    if platform.system() != "Linux" or platform.machine() != "x86_64" or os.geteuid() != 0:
        raise ValueError("staging_requires_linux_x86_64_root")


def require_root_directory(path):
    if path.anchor != "/" or ".." in path.parts:
        raise ValueError("invalid_root_directory_path")
    for directory in (*reversed(path.parents), path):
        info = directory.lstat()
        if (not stat.S_ISDIR(info.st_mode) or info.st_uid != 0 or info.st_gid != 0
                or info.st_mode & 0o022):
            raise ValueError("unsafe_root_directory")


def stage_tree(bundle, layout, root):
    require_linux_root()
    root = root.absolute()
    if root == Path("/") or root.is_relative_to("/opt"):
        raise ValueError("invalid_stage_root")
    require_root_directory(root)
    if any(root.iterdir()):
        raise ValueError("stage_root_must_be_empty")
    parent = root / "opt" / "codegraph"
    for path in (parent.parent, parent):
        path.mkdir(mode=0o755)
        os.chown(path, 0, 0, follow_symlinks=False)
        path.chmod(0o755)
    with tempfile.TemporaryDirectory(dir=parent) as staging:
        version = Path(staging) / VERSION
        for relative, member in sorted(layout.items(), key=lambda item: len(item[0].parts)):
            path = version / relative
            if member.isdir():
                path.mkdir()
            else:
                with bundle.extractfile(member) as source, path.open("xb") as target:
                    shutil.copyfileobj(source, target)
            os.chown(path, 0, 0, follow_symlinks=False)
            path.chmod(member.mode)
        check_tree(version, layout)
        version.rename(parent / VERSION)


def capture_input(path, limit):
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    flags |= getattr(os, "O_BINARY", 0)
    with os.fdopen(os.open(path, flags), "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode):
            raise ValueError("invalid_input_file")
        if info.st_size > limit:
            raise ValueError("input_size_limit")
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError("input_size_limit")
    return data


def check_installed(bundle, layout):
    require_linux_root()
    require_root_directory(INSTALL_ROOT)
    check_tree(INSTALL_ROOT, layout)
    for relative, member in layout.items():
        if member.isfile():
            with bundle.extractfile(member) as expected, (INSTALL_ROOT / relative).open("rb") as installed:
                if (os.fstat(installed.fileno()).st_size != member.size
                        or hashlib.file_digest(installed, "sha256").digest()
                        != hashlib.file_digest(expected, "sha256").digest()):
                    raise ValueError("installed_content_mismatch")


def prepare(archive, sums, stage_root=None, *, verify_installed=False):
    # Authenticate the exact inputs before parsing the archive. The pinned
    # digest comes from the upstream attestation for release v1.6.7.
    hashes = capture_input(sums, MAX_SUMS_BYTES)
    if (hashlib.sha256(hashes).hexdigest() != SUMS_SHA256
            or f"{SHA256}  {ARCHIVE_DIR}.tar.gz".encode() not in hashes.splitlines()):
        raise ValueError("checksum_manifest_mismatch")
    data = capture_input(archive, MAX_ARCHIVE_BYTES)
    if hashlib.sha256(data).hexdigest() != SHA256:
        raise ValueError("archive_digest_mismatch")
    with tarfile.open(fileobj=BytesIO(data), mode="r:gz") as bundle:
        layout = verify_members(bundle)
        if stage_root is not None:
            stage_tree(bundle, layout, stage_root)
        elif verify_installed:
            check_installed(bundle, layout)
    return len(layout)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("sums", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--stage-root", type=Path)
    mode.add_argument("--check-installed", action="store_true")
    args = parser.parse_args()
    try:
        count = prepare(args.archive, args.sums, args.stage_root, verify_installed=args.check_installed)
    except (OSError, ValueError, tarfile.TarError) as exc:
        print(str(exc))
        return 1
    print(f"{VERSION} linux-x86_64 members={count} sha256={SHA256}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
