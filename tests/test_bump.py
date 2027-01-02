"""Offline checks for the maintainer release bump command."""

from contextlib import redirect_stderr, redirect_stdout
import gzip
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import call, patch

SCRIPT = Path(__file__).resolve().parent.parent / "scripts/bump.py"
spec = importlib.util.spec_from_file_location("bump", SCRIPT)
bump = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bump)
FORMULA = Path(__file__).resolve().parent.parent / "Formula/t.rb"


def release(version="v0.3.0", capability="1"):
    output = io.BytesIO()
    with tarfile.open(fileobj=output, mode="w:gz") as tar:
        for name, content in ((".t-release-version", version), (".t-install-version", capability)):
            data = (content + "\n").encode()
            member = tarfile.TarInfo("t/" + name)
            member.size = len(data)
            tar.addfile(member, io.BytesIO(data))
    archive = output.getvalue()
    digest = hashlib.sha256(archive).hexdigest()
    return archive, (digest + "  t.tar.gz\n").encode(), digest


class BumpTests(unittest.TestCase):
    def test_verifies_archive_checksum_version_and_capability(self):
        archive, sums, digest = release()
        self.assertEqual(bump.verify(archive, sums, "v0.3.0"), ("v0.3.0", digest))
        with self.assertRaisesRegex(ValueError, "mismatch"):
            bump.verify(archive + b"tampered", sums)
        with self.assertRaisesRegex(ValueError, "unexpected release version"):
            bump.verify(archive, sums, "v0.4.0")
        bad, sums, _ = release(capability="2")
        with self.assertRaisesRegex(ValueError, "capability"):
            bump.verify(bad, sums)

    def test_rewrites_only_formula_release_fields(self):
        original = FORMULA.read_text()
        updated = bump.rewrite_formula(original, "v0.3.0", "a" * 64)
        self.assertIn('releases/download/v0.3.0/t.tar.gz', updated)
        self.assertIn('  sha256 "' + "a" * 64 + '"', updated)
        self.assertEqual(bump.rewrite_formula(updated, "v0.3.0", "a" * 64), updated)
        self.assertEqual(original.replace(bump.URL_LINE.search(original).group(), "")
                         .replace(bump.SHA_LINE.search(original).group(), ""),
                         updated.replace(bump.URL_LINE.search(updated).group(), "")
                         .replace(bump.SHA_LINE.search(updated).group(), ""))
        with self.assertRaisesRegex(ValueError, "exactly one"):
            bump.rewrite_formula(original + '\n  sha256 "' + "b" * 64 + '"\n', "v0.3.0", "a" * 64)

    def test_dry_run_uses_published_assets_without_writing(self):
        archive, sums, _ = release()
        with tempfile.TemporaryDirectory() as directory:
            formula = Path(directory) / "t.rb"
            formula.write_text(FORMULA.read_text())
            before = formula.read_bytes()
            urls = []

            def fetched(url):
                urls.append(url)
                return archive if url.endswith("t.tar.gz") else sums

            with patch.object(bump, "FORMULA", formula), patch.object(bump, "download", fetched):
                self.assertEqual(bump.main(["--version", "v0.3.0", "--dry-run"]), 0)
            self.assertEqual(formula.read_bytes(), before)
            self.assertEqual(urls, [
                "https://github.com/agenthangar/t/releases/download/v0.3.0/t.tar.gz",
                "https://github.com/agenthangar/t/releases/download/v0.3.0/SHA256SUMS",
            ])


RNNR_TAG = "v42.7.10"
PYTHON_SCRIPT = b"#!/usr/bin/env python3\nprint('fixture')\n"


def rnnr_member(name, data=b"", mode=0o644, *, kind=tarfile.REGTYPE, link=""):
    member = tarfile.TarInfo(name)
    member.mode = mode
    member.type = kind
    member.linkname = link
    member.size = len(data)
    return member, io.BytesIO(data)


def rnnr_checksums(archive):
    digest = hashlib.sha256(archive).hexdigest()
    return (digest + "  rnnr.tar.gz\n").encode()


def rnnr_release(version=RNNR_TAG, capability="1", *, omit=(), extra=()):
    entries = (
        rnnr_member("t/.t-release-version", (version + "\n").encode()),
        rnnr_member("t/.t-install-version", (capability + "\n").encode()),
        *(rnnr_member(f"t/{name}", PYTHON_SCRIPT, 0o755)
          for name in ("bin/t", "bin/rnnr", "bin/rn", "bin/ai-usage")),
        *(rnnr_member(f"t/{name}", b"#!/bin/sh\n", 0o755) for name in
          ("install.sh", "bin/t-workflow-hook", "bin/t-session-start", "bin/nosleep",
           "bin/claude-stamp-tmux", "bin/cursor-beam")),
        *(rnnr_member(f"t/{name}", b"fixture\n") for name in bump.INSTALL_FILES),
    )
    output = io.BytesIO()
    with tarfile.open(fileobj=output, mode="w:gz") as tar:
        for member, data in entries:
            if member.name not in omit:
                tar.addfile(member, data)
        for member, data in extra:
            tar.addfile(member, data)
    archive = output.getvalue()
    return archive, rnnr_checksums(archive)


class RnnrBumpTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.formula = Path(directory.name) / "rnnr.rb"
        formula = patch.object(bump, "RNNR_FORMULA", self.formula)
        formula.start()
        self.addCleanup(formula.stop)

    def run_bump(self, assets, tag=RNNR_TAG, *options, **overrides):
        metadata = dict(tag_name=tag, immutable=True, draft=False, prerelease=False,
                        published_at="2026-12-31T00:00:00Z")
        metadata.update(overrides)
        with patch.object(bump, "download", side_effect=[json.dumps(metadata).encode(), *assets]) as downloaded:
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()) as errors:
                result = bump.main(["--formula", "rnnr", "--version", tag, *options])
        return result, errors.getvalue(), downloaded.call_args_list

    def test_requires_immutable_published_stable_release_before_asset_download(self):
        for invalid in (dict(immutable=False), dict(immutable=None), dict(draft=True),
                        dict(prerelease=True), dict(published_at=None), dict(tag_name="v42.7.1")):
            with self.subTest(invalid=invalid):
                result, errors, urls = self.run_bump([], **invalid)
                self.assertEqual(result, 1)
                self.assertIn("immutable published stable", errors)
                self.assertEqual(len(urls), 1)
                self.assertFalse(self.formula.exists())

    def test_creates_formula_only_after_verification(self):
        assets = rnnr_release(extra=(rnnr_member("t", mode=0o755, kind=tarfile.DIRTYPE),))
        result, errors, urls = self.run_bump(assets, RNNR_TAG, "--dry-run")
        self.assertEqual(result, 0, errors)
        self.assertFalse(self.formula.exists())
        base = f"https://github.com/agenthangar/rnnr/releases/download/{RNNR_TAG}"
        self.assertEqual(urls, [call(f"https://api.github.com/repos/agenthangar/rnnr/releases/tags/{RNNR_TAG}"),
                                call(f"{base}/rnnr.tar.gz"), call(f"{base}/SHA256SUMS")])

        result, errors, _ = self.run_bump(assets)
        self.assertEqual(result, 0, errors)
        formula = self.formula.read_text()
        self.assertIn(f'  url "{base}/rnnr.tar.gz"', formula)
        self.assertIn('  sha256 "' + hashlib.sha256(assets[0]).hexdigest() + '"', formula)
        self.assertIn('formula:     "agenthangar/tap/rnnr"', formula)
        self.assertIn('opt_libexec: opt_libexec.to_s', formula)
        self.assertIn('brew:        (HOMEBREW_PREFIX/"bin/brew").to_s', formula)
        caveats = formula.split("  def caveats\n", 1)[1].split("  end\n", 1)[0]
        self.assertIn('"#{opt_libexec}/bin/rnnr" system integrate', caveats)
        self.assertLess(caveats.index("rnnr mcp status"), caveats.index('"#{opt_libexec}/install.sh" --uninstall'))
        self.assertLess(caveats.index("--uninstall"), caveats.index("brew uninstall --formula agenthangar/tap/rnnr"))
        self.assertIn('DEV_REPOS[example]=\\"$HOME\\"', formula)
        self.assertIn(
            'rewrite_shebang detected_python_shebang, libexec/"bin/t", libexec/"bin/rnnr", libexec/"bin/rn",'
            '\n                     libexec/"bin/ai-usage"',
            formula,
        )
        links = [line.strip() for line in formula.splitlines() if "install_symlink" in line]
        self.assertEqual(links, ['bin.install_symlink libexec/"bin/rnnr"'])

    def test_updates_only_the_existing_release_pins(self):
        old_tag = "v42.7.9"
        result, errors, _ = self.run_bump(rnnr_release(old_tag), old_tag)
        self.assertEqual(result, 0, errors)
        initial = self.formula.read_text()
        assets = rnnr_release()
        result, errors, _ = self.run_bump(assets)
        self.assertEqual(result, 0, errors)
        updated = self.formula.read_text()
        self.assertEqual(updated, initial.replace(old_tag, RNNR_TAG, 1).replace(
            bump.SHA_LINE.search(initial).group(1), hashlib.sha256(assets[0]).hexdigest(), 1))
        with patch.object(bump, "_write_formula") as write:
            result, errors, _ = self.run_bump(assets)
            self.assertEqual(result, 0, errors)
            write.assert_not_called()

    def test_refuses_downgrades_and_changed_digest_for_the_same_tag(self):
        result, errors, _ = self.run_bump(rnnr_release())
        self.assertEqual(result, 0, errors)
        original = self.formula.read_bytes()
        old_tag = "v42.7.9"
        result, errors, _ = self.run_bump(rnnr_release(old_tag), old_tag)
        self.assertEqual(result, 1)
        self.assertIn("refusing to downgrade", errors)
        changed = rnnr_release(extra=(rnnr_member("t/file", b"changed"),))
        result, errors, _ = self.run_bump(changed)
        self.assertEqual(result, 1)
        self.assertIn("refusing to change the published digest", errors)
        self.assertEqual(self.formula.read_bytes(), original)

    def test_requires_an_exact_cli_release_tag_before_downloading(self):
        with patch.object(bump, "download") as download, redirect_stderr(io.StringIO()):
            for args in ([], ["--version", "rnnr-v42.7.10"], ["--version", "v42.7.10-beta.1"]):
                with self.subTest(args=args), self.assertRaises(SystemExit) as error:
                    bump.main(["--formula", "rnnr", *args])
                self.assertEqual(error.exception.code, 2)
        download.assert_not_called()
        self.assertFalse(self.formula.exists())

    def test_refuses_unpublished_or_unverified_assets_before_creating_formula(self):
        archive, sums = rnnr_release()
        cases = (
            ([OSError("archive unavailable")], "archive unavailable"),
            ([archive, OSError("checksum unavailable")], "checksum unavailable"),
            ((archive, sums + sums), "exactly once"),
            ((archive, sums.replace(b"rnnr.tar.gz", b"t.tar.gz")), "exactly once"),
            ((archive + b"changed", sums), "SHA-256 mismatch"),
            (rnnr_release("v42.7.11"), "unexpected release version"),
            (rnnr_release(capability="2"), "installer capability"),
            (rnnr_release(omit=("t/.t-install-version",)), "regular .t-install-version"),
        )
        for assets, error in cases:
            with self.subTest(error=error):
                result, errors, _ = self.run_bump(assets)
                self.assertEqual(result, 1)
                self.assertIn(error, errors)
                self.assertFalse(self.formula.exists())

    def test_refuses_unusable_commands_and_unsafe_archive_members(self):
        cases = (
            (rnnr_release(omit=("t/LICENSE",), extra=(rnnr_member("t/license", b"fixture\n"),)), "t/LICENSE"),
            (rnnr_release(extra=(rnnr_member("t/readme.md", b"fixture\n"),)), "unsafe or duplicate"),
            (rnnr_release(omit=("t/install.sh",)), "t/install.sh"),
            (rnnr_release(omit=("t/install.sh",), extra=(rnnr_member("t/install.sh", b"#!/bin/sh\n"),)),
             "t/install.sh"),
            (rnnr_release(omit=("t/zsh/setup.py",)), "t/zsh/setup.py"),
            (rnnr_release(omit=("t/zsh/detach_formula.py",)), "t/zsh/detach_formula.py"),
            (rnnr_release(omit=("t/libexec/t_workflow.py",)), "t/libexec/t_workflow.py"),
            (rnnr_release(omit=("t/libexec/t_session_log.py",)), "t/libexec/t_session_log.py"),
            (rnnr_release(omit=("t/libexec/t_origin.py",)), "t/libexec/t_origin.py"),
            (rnnr_release(omit=("t/libexec/ai_usage.py",)), "t/libexec/ai_usage.py"),
            (rnnr_release(omit=("t/bin/ai-usage",)), "regular executable t/bin/ai-usage"),
            (rnnr_release(omit=("t/libexec/t_progress.py",)), "t/libexec/t_progress.py"),
            (rnnr_release(omit=("t/libexec/task-router/index.js",)), "t/libexec/task-router/index.js"),
            (rnnr_release(omit=("t/share/runners/broker.yml",)), "t/share/runners/broker.yml"),
            (rnnr_release(omit=("t/share/runners/ec2-mac-bootstrap.sh",)), "t/share/runners/ec2-mac-bootstrap.sh"),
            (rnnr_release(omit=("t/share/runners/ec2-mac-dispatch.py",)), "t/share/runners/ec2-mac-dispatch.py"),
            (rnnr_release(omit=("t/libexec/t_runtime.py",)), "t/libexec/t_runtime.py"),
            (rnnr_release(omit=("t/bin/t-session-start",)), "t/bin/t-session-start"),
            (rnnr_release(omit=("t/zsh/rnnr.zsh",), extra=(rnnr_member("t/zsh/rnnr.zsh"),)),
             "t/zsh/rnnr.zsh"),
            (rnnr_release(extra=(rnnr_member("t/.t-beta-channel"),)), ".t-beta-channel"),
            (rnnr_release(extra=(rnnr_member("t/.rnnr-app-backend"),)), ".rnnr-app-backend"),
            (rnnr_release(omit=("t/bin/rn",)), "regular executable t/bin/rn"),
            (rnnr_release(omit=("t/bin/rn",), extra=(rnnr_member("t/bin/rn", PYTHON_SCRIPT),)),
             "regular executable t/bin/rn"),
            (rnnr_release(omit=("t/bin/t",), extra=(rnnr_member("t/bin/t", b"#!/bin/sh\n", 0o755),)),
             "Python 3 shebang in t/bin/t"),
            (rnnr_release(extra=(rnnr_member("rnnr/file"),)), "unsafe or duplicate"),
            (rnnr_release(extra=(rnnr_member("t/../escape"),)), "unsafe or duplicate"),
            (rnnr_release(extra=(rnnr_member("t/.t-release-version", b"duplicate"),)), "unsafe or duplicate"),
            (rnnr_release(extra=(rnnr_member("t/bin/RN", PYTHON_SCRIPT, 0o755),)), "unsafe or duplicate"),
            (rnnr_release(extra=(rnnr_member("t/bin"),)), "file as a parent"),
            (rnnr_release(extra=(rnnr_member("t/.t-homebrew"),)), "must not supply .t-homebrew"),
            (rnnr_release(extra=(rnnr_member("t/file", kind=tarfile.SYMTYPE, link="../outside"),)),
             "unsupported member"),
            (rnnr_release(omit=("t/bin/rnnr",),
                          extra=(rnnr_member("t/bin/rnnr", kind=tarfile.LNKTYPE, link="t/bin/t"),)),
             "unsupported member"),
        )
        for assets, error in cases:
            with self.subTest(error=error):
                result, errors, _ = self.run_bump(assets)
                self.assertEqual(result, 1)
                self.assertIn(error, errors)
                self.assertFalse(self.formula.exists())

    def test_refuses_truncated_gzip_and_hidden_trailing_tar_contents(self):
        archive, _ = rnnr_release()
        cases = (
            (archive[:-4], "invalid rnnr gzip archive"),
            (archive + gzip.compress(b"extra"), "invalid end of rnnr archive"),
        )
        for corrupted, error in cases:
            with self.subTest(error=error):
                result, errors, _ = self.run_bump((corrupted, rnnr_checksums(corrupted)))
                self.assertEqual(result, 1)
                self.assertIn(error, errors)
                self.assertFalse(self.formula.exists())


if __name__ == "__main__":
    unittest.main()
