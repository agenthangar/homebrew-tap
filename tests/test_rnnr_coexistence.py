"""Exercise the CI sequence before a published rnnr formula is available."""

from contextlib import ExitStack
import importlib.util
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / "scripts/check-rnnr-coexistence.py"
spec = importlib.util.spec_from_file_location("check_rnnr_coexistence", SCRIPT)
coexistence = importlib.util.module_from_spec(spec)
spec.loader.exec_module(coexistence)

T = "agenthangar/tap/t"
DOTFILES = "agenthangar/tap/dotfiles"
RNNR = "agenthangar/tap/rnnr"
COMMANDS = {
    T: ("t", "nosleep"),
    DOTFILES: ("dots", "dotfiles-setup"),
    RNNR: ("rnnr",),
}


class CoexistenceTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.installed = set()
        self.rnnr_installs = []
        self.tested = []
        self.install(T)
        self.install(DOTFILES)
        stack.enter_context(patch.dict(os.environ, PATH=str(self.bin)))
        stack.enter_context(patch.object(coexistence.subprocess, "check_output", self.brew_prefix))
        stack.enter_context(patch.object(coexistence, "brew", self.brew))

    def prefix(self, formula):
        return self.root / "opt" / formula.rsplit("/", 1)[1]

    def install(self, formula):
        self.assertNotIn(formula, self.installed)
        if formula == DOTFILES:
            self.assertIn(T, self.installed, "dotfiles depends on t")
        if formula == RNNR:
            self.rnnr_installs.append(self.installed.copy())
        for command in COMMANDS[formula]:
            executable = self.prefix(formula) / "bin" / command
            executable.parent.mkdir(parents=True, exist_ok=True)
            executable.touch()
            executable.chmod(0o755)
            (self.bin / command).symlink_to(executable)
        self.installed.add(formula)

    def brew_prefix(self, args, *, text):
        self.assertTrue(text)
        self.assertEqual(args[:-1], ["brew", "--prefix", "--installed"])
        formula = args[-1]
        if formula not in self.installed:
            raise subprocess.CalledProcessError(1, args)
        return f"{self.prefix(formula)}\n"

    def brew(self, action, *args):
        formula = args[-1]
        if action == "install":
            self.assertEqual(args[:-1], ("--build-from-source", "--formula"))
            self.install(formula)
        elif action == "uninstall":
            self.assertEqual(args[:-1], ("--formula",))
            if formula == T and DOTFILES in self.installed:
                raise subprocess.CalledProcessError(1, ["brew", action, *args])
            self.installed.remove(formula)
            for command in COMMANDS[formula]:
                (self.bin / command).unlink()
        elif action == "test":
            self.assertIn(formula, self.installed)
            self.tested.append((formula, len(self.rnnr_installs), self.installed.copy()))
        else:
            self.fail(f"Unexpected brew command: {action} {args}")

    def test_installs_in_both_orders_and_tests_each_survivor(self):
        coexistence.check()

        self.assertEqual(self.rnnr_installs, [{T, DOTFILES}, set()])
        self.assertEqual(self.tested, [
            (RNNR, 1, {T, DOTFILES, RNNR}),
            (RNNR, 1, {RNNR}),
            (RNNR, 2, {RNNR}),
            (T, 2, {T, DOTFILES}),
            (DOTFILES, 2, {T, DOTFILES}),
        ])
        self.assertEqual(self.installed, {T, DOTFILES})

    def test_rejects_a_link_taken_over_by_rnnr(self):
        def brew_with_collision(action, *args):
            self.brew(action, *args)
            if action == "install" and args[-1] == RNNR:
                (self.bin / "t").unlink()
                (self.bin / "t").symlink_to(self.prefix(RNNR) / "bin" / "rnnr")

        with patch.object(coexistence, "brew", brew_with_collision):
            with self.assertRaisesRegex(RuntimeError, r"t resolves to .*expected .*?/bin/t"):
                coexistence.check()

    def test_published_cask_download_and_survival_in_both_orders(self):
        app = self.root / "rnnr.app"
        backend = app / "Contents/Resources/backend/bin/rn"
        link = self.bin / "rn"
        events = []

        def brew_with_cask(action, *args):
            if args != ("--cask", RNNR):
                return self.brew(action, *args)
            events.append((action, RNNR in self.installed))
            if action == "install":
                backend.parent.mkdir(parents=True)
                backend.touch(mode=0o755)
                link.symlink_to(backend)
            elif action == "uninstall":
                link.unlink()
                backend.unlink()
                for folder in backend.parents:
                    folder.rmdir()
                    if folder == app:
                        break
            else:
                self.assertEqual(action, "fetch")

        with patch.object(coexistence, "APP", app), patch.object(coexistence, "brew", brew_with_cask):
            coexistence.check(with_cask=True)
        self.assertEqual(events, [
            ("fetch", False), ("install", False), ("uninstall", True),
            ("install", True), ("uninstall", False),
        ])
        self.assertEqual(self.installed, {T, DOTFILES})
        self.assertFalse(link.is_symlink())
