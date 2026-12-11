"""Offline archive and ownership contract checks for the staging helper."""

from io import BytesIO
from pathlib import Path, PurePosixPath
import stat
import tarfile
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import DEFAULT, patch

from deploy import stage_codegraph as staging


class StageCodeGraphTests(unittest.TestCase):
    def test_parser_receives_captured_bytes_if_input_changes(self):
        data = b"verified fixture bytes"
        hashes = f"{staging.hashlib.sha256(data).hexdigest()}  {staging.ARCHIVE_DIR}.tar.gz\n".encode()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = root / "archive"
            sums = root / "sums"
            archive.write_bytes(data)
            sums.write_bytes(hashes)
            real_open = tarfile.open

            def parse(*, fileobj, mode):
                archive.write_bytes(b"changed after hashing")
                self.assertEqual(data, fileobj.getvalue())
                return real_open(fileobj=BytesIO(), mode=mode)

            with patch.multiple(staging, SHA256=staging.hashlib.sha256(data).hexdigest(),
                                SUMS_SHA256=staging.hashlib.sha256(hashes).hexdigest()), \
                    patch.object(staging.tarfile, "open", side_effect=parse) as opened:
                with self.assertRaises(tarfile.ReadError):
                    staging.prepare(archive, sums)
                opened.assert_called_once()

    def test_input_capture_has_size_limit(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "oversize"
            path.write_bytes(b"12345")
            with self.assertRaisesRegex(ValueError, "input_size_limit"):
                staging.capture_input(path, 4)

    def test_stage_root_and_all_ancestors_must_be_trusted(self):
        path = PurePosixPath("/var/lib/fixture/stage")
        for invalid in (None, ("/var/lib", stat.S_IFLNK | 0o755, 0),
                        ("/var/lib/fixture", stat.S_IFDIR | 0o775, 0), (str(path), stat.S_IFDIR | 0o755, 1)):
            def lstat(directory):
                if invalid and str(directory) == invalid[0]:
                    return SimpleNamespace(st_mode=invalid[1], st_uid=invalid[2], st_gid=0)
                return SimpleNamespace(st_mode=stat.S_IFDIR | 0o755, st_uid=0, st_gid=0)

            with self.subTest(invalid=invalid), patch.object(PurePosixPath, "lstat", lstat, create=True):
                if invalid is None:
                    staging.require_root_directory(path)
                else:
                    with self.assertRaisesRegex(ValueError, "unsafe_root_directory"):
                        staging.require_root_directory(path)

    def test_rejects_untrusted_archive_members(self):
        for name, kind in (("../bad", tarfile.REGTYPE),
                           ("codegraph-linux-x64/bin/link", tarfile.SYMTYPE),
                           ("codegraph-linux-x64/../bad", tarfile.REGTYPE)):
            with self.subTest(name=name):
                member = tarfile.TarInfo(name)
                member.type = kind
                with self.assertRaisesRegex(ValueError, "invalid_archive_member"):
                    staging.verify_members([member])

    def test_root_ownership_and_modes_are_required(self):
        directory = tarfile.TarInfo(".")
        directory.type = tarfile.DIRTYPE
        directory.mode = 0o755
        binary = tarfile.TarInfo("node")
        binary.mode = 0o755
        layout = {PurePosixPath("."): directory, PurePosixPath("node"): binary}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "node").touch()
            real_stat = Path.lstat
            for uid, gid, mode in ((0, 0, 0o755), (1000, 0, 0o755), (0, 1000, 0o755), (0, 0, 0o775)):
                def fake_lstat(path, *args, **kwargs):
                    result = real_stat(path, *args, **kwargs)
                    if Path(path) == root / "node":
                        return SimpleNamespace(st_mode=stat.S_IFREG | mode, st_uid=uid, st_gid=gid)
                    if Path(path) == root:
                        return SimpleNamespace(st_mode=stat.S_IFDIR | 0o755, st_uid=0, st_gid=0)
                    return result

                with self.subTest(uid=uid, gid=gid, mode=mode), patch.object(Path, "lstat", fake_lstat):
                    if (uid, gid, mode) == (0, 0, 0o755):
                        staging.check_tree(root, layout)
                    else:
                        with self.assertRaisesRegex(ValueError, "invalid_staging_owner_or_mode"):
                            staging.check_tree(root, layout)

    def test_digest_mismatch_fails_before_tar_parsing(self):
        archive = BytesIO(b"fixture")
        hashes = f"{staging.SHA256}  {staging.ARCHIVE_DIR}.tar.gz\n".encode()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "archive").write_bytes(archive.getvalue())
            (root / "sums").write_bytes(hashes)
            with self.assertRaisesRegex(ValueError, "checksum_manifest_mismatch"):
                staging.prepare(root / "archive", root / "sums")
            with patch.object(staging, "SUMS_SHA256", staging.hashlib.sha256(hashes).hexdigest()):
                with self.assertRaisesRegex(ValueError, "archive_digest_mismatch"):
                    staging.prepare(root / "archive", root / "sums")

    def test_installed_tree_must_match_archive_bytes(self):
        expected = b"verified node bytes"
        name = f"{staging.ARCHIVE_DIR}/node"
        buffer = BytesIO()
        with tarfile.open(fileobj=buffer, mode="w") as bundle:
            member = tarfile.TarInfo(name)
            member.size = len(expected)
            member.mode = 0o755
            bundle.addfile(member, BytesIO(expected))
        with tempfile.TemporaryDirectory() as tmp, tarfile.open(fileobj=BytesIO(buffer.getvalue())) as bundle:
            root = Path(tmp)
            layout = {PurePosixPath("node"): bundle.getmember(name)}
            with patch.multiple(staging, INSTALL_ROOT=root, require_linux_root=DEFAULT,
                                require_root_directory=DEFAULT, check_tree=DEFAULT) as checks:
                for content in (expected, b"tampered node bytes", b"short"):
                    (root / "node").write_bytes(content)
                    with self.subTest(content=content):
                        if content == expected:
                            staging.check_installed(bundle, layout)
                        else:
                            with self.assertRaisesRegex(ValueError, "installed_content_mismatch"):
                                staging.check_installed(bundle, layout)
                checks["require_root_directory"].assert_called_with(root)
                checks["check_tree"].assert_called_with(root, layout)
