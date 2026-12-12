"""Exercise local identity enrollment using only a disposable Git owner and account."""

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from resources import vault


@unittest.skipUnless(os.name == "posix", "Private vault enrollment is POSIX-only")
class VaultBindingTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        account = SimpleNamespace(pw_dir=str(self.home))
        self.enterContext(patch("pwd.getpwuid", return_value=account))
        self.profile = self.home / "GitHub/Constellation/profiles/projects.json"
        self.profile.parent.mkdir(parents=True)
        self.enterContext(patch.object(vault, "PROJECTS", self.profile))
        self.receipt = self.home / vault.RECEIPT
        self.receipt.parent.mkdir(mode=0o700, parents=True)
        self.root = self.home / "synthetic-vault"
        environment = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        environment.update(HOME=str(self.home / "fake-home"),
                           CONSTELLATION_STATE_DIR=str(self.home / "redirect"))
        self.enterContext(patch.dict(os.environ, environment, clear=True))
        subprocess.run(["git", "init", "-q", str(self.root)], check=True)
        self.binding = vault.vault_binding(self.root)
        # A remount kept both directory inodes but changed the numeric device ID.
        identity = {key: [self.binding[key][0] + 1, self.binding[key][1]]
                    for key in ("owner", "git_dir")}
        self.project = {"id": "omaros", "management": "native", "root": str(self.root),
                        "filesystem_identity": identity}
        self.profile.write_text(json.dumps({"projects": [self.project]}))

    def verify(self):
        return vault.check_profile_binding(self.profile, str(self.root))

    def test_explicit_enrollment_survives_remount_without_selecting_other_profiles(self):
        with self.assertRaises(vault.HookError):
            self.verify()
        self.assertEqual(vault.bind_vault(self.root)["status"], "preview")
        self.assertFalse(self.receipt.exists())
        self.assertEqual(vault.bind_vault(self.root, apply=True)["status"], "created")
        before = self.receipt.stat()
        self.assertEqual(before.st_mode & 0o777, 0o600)
        self.assertEqual(self.verify(), self.binding)
        self.assertEqual(vault.bind_vault(self.root, apply=True)["status"], "current")
        self.assertEqual(before.st_mtime_ns, self.receipt.stat().st_mtime_ns)
        other = self.home / "other.json"
        shutil.copyfile(self.profile, other)
        with self.assertRaises(vault.HookError):
            vault.check_profile_binding(other, str(self.root))
        with patch.object(vault, "PROJECTS", other), self.assertRaises(vault.HookError):
            vault.bind_vault(self.root, apply=True)

    def test_replacing_either_directory_is_rejected_even_for_an_explicit_retry(self):
        vault.bind_vault(self.root, apply=True)
        original = self.home / "original"
        self.root.rename(original)
        self.root.mkdir()
        (original / ".git").rename(self.root / ".git")
        with self.assertRaises(vault.HookError):
            self.verify()
        with self.assertRaises(vault.HookError):
            vault.bind_vault(self.root, apply=True)
        self.root.rename(self.home / "replacement")
        original.rename(self.root)
        shutil.copytree(self.home / "replacement/.git", self.root / ".git")
        with self.assertRaises(vault.HookError):
            self.verify()

    def test_failed_creation_keeps_legacy_behavior_and_damaged_receipts_fail_closed(self):
        self.project["filesystem_identity"] = {k: self.binding[k] for k in ("owner", "git_dir")}
        self.profile.write_text(json.dumps({"projects": [self.project]}))
        self.assertEqual(self.verify(), self.binding)
        failure = patch.object(os, "fsync", side_effect=OSError("disk error"))
        with failure, self.assertRaises(OSError):
            vault.bind_vault(self.root, apply=True)
        self.assertEqual(list(self.receipt.parent.iterdir()), [])
        self.assertEqual(self.verify(), self.binding)
        vault.bind_vault(self.root, apply=True)
        self.receipt.write_text("{}")
        with self.assertRaises(vault.HookError):
            self.verify()
        with self.assertRaises(vault.HookError):
            vault.bind_vault(self.root, apply=True)
        self.assertEqual(self.receipt.read_text(), "{}")

    def test_receipt_must_remain_private_and_on_the_vault_filesystem(self):
        vault.bind_vault(self.root, apply=True)
        fstat = os.fstat

        def different_volume(descriptor):
            fields = list(fstat(descriptor))
            fields[2] += 1  # st_dev of the state directory and its receipt.
            return os.stat_result(fields)

        with patch.object(os, "fstat", different_volume), self.assertRaises(vault.HookError):
            self.verify()
        self.receipt.chmod(0o644)
        with self.assertRaises(vault.HookError):
            self.verify()
        self.receipt.chmod(0o600)
        saved = self.home / "saved"
        self.receipt.rename(saved)
        self.receipt.symlink_to(saved)
        with self.assertRaises(OSError):
            vault.bind_vault(self.root, apply=True)
        self.assertTrue(self.receipt.is_symlink())

    def test_legacy_directory_only_allows_strict_verification_without_a_receipt(self):
        self.project["filesystem_identity"] = {k: self.binding[k] for k in ("owner", "git_dir")}
        self.profile.write_text(json.dumps({"projects": [self.project]}))
        self.receipt.parent.chmod(0o755)
        self.assertEqual(self.verify(), self.binding)
        with self.assertRaisesRegex(vault.HookError, "must be private"):
            vault.bind_vault(self.root, apply=True)
        self.assertFalse(self.receipt.exists())
        self.receipt.parent.chmod(0o700)
        vault.bind_vault(self.root, apply=True)
        self.receipt.parent.chmod(0o755)
        with self.assertRaisesRegex(vault.HookError, "must be private"):
            self.verify()


if __name__ == "__main__":
    unittest.main()
