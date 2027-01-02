"""Exercise the actual PR branch and tree checks with a local Git remote."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "scripts"), *sys.path]):
    import rnnr_pr as writer


REPO = "example/homebrew-tap"
TAG = "v9.8.7"
BRANCH = "automation/rnnr-" + TAG


@contextmanager
def repository():
    with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {
        "HOME": folder, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
    }):
        before = Path.cwd()
        os.chdir(folder)
        try:
            writer.git("init", "--bare", "-q", "remote")
            writer.git("init", "-q", "-b", "main", "tap")
            os.chdir("tap")
            writer.git("remote", "add", "origin", str(Path(folder) / "remote"))
            writer.git("config", "user.email", "test@example.invalid")
            writer.git("config", "user.name", "Fixture")
            writer.git("commit", "-qm", "base", "--allow-empty")
            Path("Formula").mkdir()
            Path("Formula/rnnr.rb").write_text("verified release\n")
            yield
        finally:
            os.chdir(before)


class FormulaWriterTests(unittest.TestCase):
    def setUp(self):
        repo = repository()
        repo.__enter__()
        self.addCleanup(repo.__exit__, None, None, None)
        self.merges = []
        self.pr = None

    def api(self, *args):
        if args[:2] == ("pr", "merge"):
            self.merges.append(args)
            return ""
        self.assertEqual(args[0], "api")
        if "?" in args[1]:
            self.assertIn("head=example:" + BRANCH, args[1])
            return json.dumps([self.pr] if self.pr else [])
        self.assertIn("head=" + BRANCH, args)
        self.assertIsNone(self.pr)
        self.pr = dict(number=37, state="open",
                       head=dict(ref=BRANCH, repo=dict(full_name=REPO), sha=writer.git("rev-parse", "origin/" + BRANCH)),
                       base=dict(ref="main", repo=dict(full_name=REPO), sha=writer.git("rev-parse", "HEAD")))
        return json.dumps(self.pr)

    def publish(self):
        with patch.object(writer, "gh", self.api):
            writer.publish(TAG, REPO)

    def test_retry_uses_exact_verified_branch_and_head(self):
        self.publish()
        self.publish()
        head = self.pr["head"]["sha"]
        self.assertEqual(writer.git("show", head + ":Formula/rnnr.rb"), "verified release")
        self.assertEqual(self.merges, [("pr", "merge", "37", "--repo", REPO, "--auto", "--squash",
                                        "--match-head-commit", head)] * 2)

    def test_other_pr_or_changed_head_is_never_approved(self):
        self.publish()
        for side in ("head", "base"):
            for field, value in (("ref", "renamed"), ("repo", {"full_name": "fork/homebrew-tap"}), ("sha", "0" * 40)):
                with self.subTest(side=side, field=field), patch.dict(self.pr[side], {field: value}):
                    with self.assertRaisesRegex(ValueError, "pull request"):
                        self.publish()
        with patch.dict(self.pr, state="closed"), self.assertRaisesRegex(ValueError, "pull request"):
            self.publish()
        self.assertEqual(len(self.merges), 1)

    def test_retry_after_push_creates_a_pr_on_the_same_commit(self):
        def interrupted(*args):
            if args[:1] == ("api",) and "?" not in args[1]:
                raise ConnectionError("interrupted before creation")
            return self.api(*args)

        with patch.object(writer, "gh", interrupted), self.assertRaises(ConnectionError):
            writer.publish(TAG, REPO)
        head = writer.git("rev-parse", "origin/" + BRANCH)
        self.assertFalse(self.merges)
        self.publish()
        self.assertEqual(self.merges[0][-1], head)

    def test_old_branch_cannot_override_new_formula_or_base(self):
        self.publish()
        Path("Formula/rnnr.rb").write_text("changed release\n")
        with self.assertRaisesRegex(ValueError, "verified tree"):
            self.publish()
        writer.git("reset", "-q", "HEAD")
        writer.git("commit", "--allow-empty", "-qm", "main moved")
        Path("Formula/rnnr.rb").write_text("verified release\n")
        with self.assertRaisesRegex(ValueError, "verified tree"):
            self.publish()
        self.assertEqual(len(self.merges), 1)

    def test_extra_staged_file_is_never_pushed(self):
        Path("unrelated").touch()
        writer.git("add", "unrelated")
        with self.assertRaisesRegex(ValueError, "only the verified"):
            self.publish()
        self.assertFalse(writer.git("ls-remote", "origin"))
