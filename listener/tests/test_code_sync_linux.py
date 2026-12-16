"""Real Linux file and local Git checks for scheduled code-sync."""

import io
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from contextlib import contextmanager, redirect_stderr
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from tg_triage import code_sync_service as service, code_sync_status as status
from tg_triage.code_tools import hardened_env

from .test_code_sync import APP_MASTER, BE, FE, MASTER, payload, repo_entry, repos_file


_LINUX = sys.platform == "linux"


class StateFixture:
    def setUp(self):
        self.addCleanup(os.umask, os.umask(0o027))
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="sync-"))).resolve()
        self.state_dir = self.root / "state"
        self.state_dir.mkdir(mode=0o750)
        self.state_dir.chmod(0o750)
        self.path = self.state_dir / "status.json"

    def stale(self, path):
        when = time.time() - service._DEADLINE_S - 10
        os.utime(path, (when, when))


@unittest.skipUnless(_LINUX, "Linux lock, ownership and directory fsync required")
class LinuxStateTests(StateFixture, unittest.TestCase):
    def test_real_status_publish_flushes_file_and_directory_and_sets_mode(self):
        syncs = []
        fsync = os.fsync

        def record(fd):
            syncs.append(stat.S_IFMT(os.fstat(fd).st_mode))
            fsync(fd)

        with patch.object(service.os, "fsync", side_effect=record):
            service._write_status(self.path, payload())
            service._write_status(self.path, payload({BE: {"code": "auth"}}))
        self.assertEqual(syncs, [stat.S_IFREG, stat.S_IFDIR] * 2)
        self.assertEqual(list(self.state_dir.iterdir()), [self.path])
        self.assertEqual(status.read_sync_status(self.path).repos[BE], status.RepoSync(BE, "auth", {}))
        info = self.path.stat()
        self.assertEqual(stat.S_IMODE(info.st_mode), 0o640)
        self.assertEqual((info.st_uid, info.st_gid), (os.geteuid(), os.getegid()))

    def test_single_instance_reuses_its_lock_inode(self):
        path = self.state_dir / "sync.lock"
        with service._instance_lock(self.state_dir):
            with self.assertRaises(service._AlreadyRunning):
                with service._instance_lock(self.state_dir):
                    self.fail("concurrent sync acquired the instance lock")
            inode = path.stat().st_ino
        with service._instance_lock(self.state_dir):
            self.assertEqual(path.stat().st_ino, inode)

    def test_symlinks_and_nonregular_status_are_refused(self):
        target = self.root / "unchanged"
        target.write_bytes(b"fixture only")
        (self.state_dir / "sync.lock").symlink_to(target)
        with self.assertRaises(service._InvalidConfig):
            with service._instance_lock(self.state_dir):
                self.fail("instance lock followed a symlink")
        self.path.symlink_to(target)
        with self.assertRaisesRegex(status.SyncStatusError, "^invalid$"):
            status.read_sync_status(self.path)
        self.path.unlink()
        os.mkfifo(self.path)
        with self.assertRaisesRegex(status.SyncStatusError, "^invalid$"):
            status.read_sync_status(self.path)
        self.assertEqual(target.read_bytes(), b"fixture only")

    def test_stale_cleanup_is_limited_to_old_regular_origin_locks(self):
        git_dir = self.root / ".git"
        origin = git_dir / "refs/remotes/origin"
        removed = origin / "master.lock"
        keep = [origin / "nested/master.lock", origin / "not-a-lock",
                git_dir / "refs/heads/master.lock", git_dir / "refs/remotes/upstream/master.lock",
                git_dir / "packed-refs.lock", git_dir / "logs/refs/remotes/origin/master.lock"]
        for node in [removed, *keep]:
            node.parent.mkdir(parents=True, exist_ok=True)
            node.write_bytes(b"lock fixture")
            self.stale(node)
        recent = origin / "app-master.lock"
        recent.touch()
        symlink = origin / "symbolic.lock"
        symlink.symlink_to(keep[0])
        hardlink = origin / "shared.lock"
        os.link(keep[2], hardlink)
        with redirect_stderr(io.StringIO()) as captured:
            service._remove_stale_ref_locks(git_dir, deadline=time.monotonic() + 3, cancel=threading.Event())
        self.assertFalse(removed.exists())
        self.assertTrue(all(node.exists() for node in [*keep, recent, hardlink]))
        self.assertTrue(symlink.is_symlink())
        self.assertEqual(captured.getvalue(), "code-sync: stale_ref_lock_removed\n")


@unittest.skipUnless(_LINUX, "Linux real local Git fetch required")
class LinuxFetchTests(StateFixture, unittest.TestCase):
    def setUp(self):
        super().setUp()
        git = shutil.which("git")
        self.assertIsNotNone(git, "Git is required for the real sync fixture")
        self.git = Path(git).resolve()
        self.home = self.root / "home"
        self.home.mkdir(mode=0o700)
        self.env = hardened_env(home=self.home)
        self.upstream, self.author, self.clone = (self.root / name for name in ("bare", "author", "clone"))
        self.git_run(self.root, "init", "--bare", "--initial-branch=master", str(self.upstream))
        self.git_run(self.root, "init", "--initial-branch=master", str(self.author))
        self.commit("base")
        self.git_run(self.author, "branch", "app-master")
        self.git_run(self.author, "push", str(self.upstream), "master", "app-master")
        self.git_run(self.root, "clone", str(self.upstream), str(self.clone))
        self.clone.chmod(0o750)
        self.git_run(self.clone, "config", "core.sharedRepository", "0640")
        self.git_dir = self.clone / ".git"
        (self.git_dir / "logs").mkdir(exist_ok=True)
        for path in (self.git_dir, *self.git_dir.rglob("*")):
            mode = stat.S_IMODE(path.stat().st_mode)
            path.chmod(0o2750 if path.is_dir() else mode & ~0o022)
        production, = service.load_repos(repos_file({FE: repo_entry(FE, self.clone)}))
        credentials = self.root / "fake-credentials"
        credentials.touch(mode=0o600)
        self.sync = service._GitSync((replace(production, url=self.upstream.as_uri()),),
                                     home=self.home, credentials=credentials, git=self.git, protocol="file")

    def git_run(self, cwd, *args):
        return subprocess.run([str(self.git), "-c", "user.name=Sync Fixture", "-c",
                               "user.email=sync@example.invalid", *args],
                              cwd=cwd, env=self.env, capture_output=True, check=True, timeout=10).stdout

    def commit(self, contents):
        (self.author / "tracked.txt").write_text(contents, encoding="ascii")
        self.git_run(self.author, "add", "tracked.txt")
        self.git_run(self.author, "commit", "--no-gpg-sign", "-m", contents)
        return self.git_run(self.author, "rev-parse", "HEAD").decode("ascii").strip()

    def refs(self):
        # Compare symbolic targets, not their changing resolved SHAs.
        raw = self.git_run(self.clone, "for-each-ref", "--format=%(refname)%09%(objectname)%09%(symref)")
        entries = (line.split("\t") for line in raw.decode("ascii").splitlines())
        return {ref: ("ref: " + symref if symref else sha) for ref, sha, symref in entries}

    @contextmanager
    def narrow_git_writes(self):
        # This is DAC, not a reproduction of systemd's mount namespace. Run as
        # non-root to enforce it. Root still checks the actual Git side effects.
        allowed = {"objects", "refs", "logs"}
        protected = [self.clone, self.git_dir]
        protected.extend(self.git_dir / name for name in ("HEAD", "index", "config", "packed-refs"))
        hooks = self.git_dir / "hooks"
        protected.extend([hooks, *hooks.rglob("*")])
        protected.extend(path for path in self.clone.iterdir() if path != self.git_dir)
        prior = {}
        try:
            for path in protected:
                if path.exists():
                    prior[path] = stat.S_IMODE(path.stat().st_mode)
                    path.chmod(prior[path] & ~0o222)
            if os.geteuid() != 0:
                self.assertTrue(all(not os.access(path, os.W_OK) for path in prior))
                self.assertTrue(all(os.access(self.git_dir / name, os.W_OK) for name in allowed))
            yield
        finally:
            for path, mode in prior.items():
                path.chmod(mode)

    def run_sync(self):
        with service._instance_lock(self.state_dir):
            self.assertEqual(service._run_once(self.sync, self.path, threading.Event()), 0)
        return status.read_sync_status(self.path)

    def test_real_fetch_under_narrow_git_writes_moves_only_explicit_remote_refs(self):
        master = self.commit("new master")
        self.git_run(self.author, "tag", "do-not-follow")
        self.git_run(self.author, "switch", "app-master")
        app = self.commit("new app")
        self.git_run(self.author, "push", str(self.upstream), "master", "app-master", "do-not-follow")

        self.git_run(self.clone, "config", "remote.origin.url", str(self.root / "not-the-upstream"))
        self.git_run(self.clone, "config", "remote.origin.fetch", "+refs/heads/*:refs/heads/*")
        self.git_run(self.clone, "config", "fetch.prune", "true")
        self.git_run(self.clone, "config", "fetch.pruneTags", "true")
        self.git_run(self.clone, "update-ref", "refs/remotes/origin/keep-stale", "HEAD")
        self.git_run(self.clone, "branch", "keep-local")
        self.git_run(self.clone, "tag", "keep-local-tag")
        tracked = self.clone / "tracked.txt"
        tracked.write_bytes(b"staged local change")
        self.git_run(self.clone, "add", "tracked.txt")
        tracked.write_bytes(b"unstaged local change")
        untracked = self.clone / "untracked.txt"
        untracked.write_bytes(b"untracked")
        stale = self.git_dir / "refs/remotes/origin/master.lock"
        stale.write_bytes(b"old in-flight lock")
        self.stale(stale)

        immutable = [self.git_dir / name for name in ("HEAD", "index", "config", "packed-refs")]
        immutable += [tracked, untracked, *self.git_dir.glob("hooks/*")]
        immutable = [path for path in immutable if path.is_file()]

        def snapshot():
            return {path: (path.read_bytes(), path.stat().st_mtime_ns) for path in immutable}

        before = snapshot()
        before_git_entries = {path.name for path in self.git_dir.iterdir()}
        refs = self.refs()
        self.assertNotEqual(refs[MASTER], master)
        self.assertNotEqual(refs[APP_MASTER], app)

        with self.narrow_git_writes(), redirect_stderr(io.StringIO()) as captured:
            result = self.run_sync()
        self.assertEqual(result.repos, {FE: status.RepoSync(FE, "ok", {MASTER: master, APP_MASTER: app})})
        self.assertEqual(captured.getvalue(), "code-sync: stale_ref_lock_removed\n")
        self.assertFalse(stale.exists())
        refs.update({MASTER: master, APP_MASTER: app})
        self.assertEqual(self.refs(), refs)
        self.assertEqual(snapshot(), before)
        self.assertEqual({p.name for p in self.clone.iterdir()}, {".git", "tracked.txt", "untracked.txt"})
        self.assertEqual({p.name for p in self.git_dir.iterdir()}, before_git_entries)
        self.assertFalse((self.git_dir / "FETCH_HEAD").exists())
        self.assertEqual(self.git_run(self.clone, "cat-file", "-t", app).strip(), b"commit")

    def test_symbolic_destination_records_invalid_repo_without_moving_local_refs(self):
        self.commit("upstream change")
        self.git_run(self.author, "push", str(self.upstream), "master")
        self.git_run(self.clone, "symbolic-ref", MASTER, "refs/heads/master")
        before = self.refs()
        with self.narrow_git_writes():
            self.assertEqual(self.run_sync().repos, {FE: status.RepoSync(FE, "invalid_repo", {})})
        self.assertEqual(self.refs(), before)
        self.assertFalse((self.git_dir / "FETCH_HEAD").exists())
