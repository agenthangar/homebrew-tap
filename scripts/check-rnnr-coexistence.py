"""Exercise both orders in a disposable Homebrew with t and dotfiles installed."""

import argparse
from pathlib import Path
import shutil
import subprocess


T = "agenthangar/tap/t"
DOTFILES = "agenthangar/tap/dotfiles"
RNNR = "agenthangar/tap/rnnr"
APP = Path("/Applications/rnnr.app")
COMMANDS = {
    T: ("t", "nosleep"),
    DOTFILES: ("dots", "dotfiles-setup"),
    RNNR: ("rnnr",),
}


def brew(*args):
    subprocess.run(["brew", *args], check=True)


def check_links(*formulas):
    for formula in formulas:
        prefix = Path(subprocess.check_output(
            ["brew", "--prefix", "--installed", formula], text=True,
        ).strip())
        for command in COMMANDS[formula]:
            expected = prefix / "bin" / command
            actual = shutil.which(command)
            if not actual or not expected.is_file() or not expected.samefile(actual):
                raise RuntimeError(f"{command} resolves to {actual!r}; expected {expected} from {formula}")


def check_unlinked(*formulas):
    for formula in formulas:
        for command in COMMANDS[formula]:
            if path := shutil.which(command):
                raise RuntimeError(f"{command} is still on PATH at {path}")


def check_cask(installed):
    actual = shutil.which("rn")
    expected = APP / "Contents/Resources/backend/bin/rn"
    if installed:
        if not actual or not expected.is_file() or not expected.samefile(actual):
            raise RuntimeError(f"rn resolves to {actual!r}; expected {expected} from the cask")
    elif actual or APP.exists() or APP.is_symlink():
        raise RuntimeError(f"Expected an empty app location and no rn; found {APP} or {actual!r}")


def check(*, with_cask=False):
    check_links(T, DOTFILES)
    check_unlinked(RNNR)
    if with_cask:
        check_cask(False)
        brew("fetch", "--cask", RNNR)
        brew("install", "--cask", RNNR)
        check_cask(True)
        check_unlinked(RNNR)
    brew("install", "--build-from-source", "--formula", RNNR)
    if with_cask:
        check_cask(True)
        check_links(T, DOTFILES, RNNR)
        brew("uninstall", "--cask", RNNR)
        check_cask(False)
    check_links(T, DOTFILES, RNNR)
    brew("test", RNNR)

    # Remove t's dependent first so Homebrew can enforce its normal dependency checks.
    brew("uninstall", "--formula", DOTFILES)
    brew("uninstall", "--formula", T)
    check_unlinked(T, DOTFILES)
    check_links(RNNR)
    brew("test", RNNR)

    # Build rnnr again with neither original formula installed.
    brew("uninstall", "--formula", RNNR)
    check_unlinked(RNNR)
    brew("install", "--build-from-source", "--formula", RNNR)
    check_unlinked(T, DOTFILES)
    check_links(RNNR)
    brew("test", RNNR)

    if with_cask:
        brew("install", "--cask", RNNR)
        check_cask(True)
        check_links(RNNR)
    brew("install", "--build-from-source", "--formula", T)
    brew("install", "--build-from-source", "--formula", DOTFILES)
    check_links(T, DOTFILES, RNNR)
    brew("uninstall", "--formula", RNNR)
    check_unlinked(RNNR)
    if with_cask:
        check_cask(True)
        brew("uninstall", "--cask", RNNR)
        check_cask(False)
    check_links(T, DOTFILES)
    brew("test", T)
    brew("test", DOTFILES)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cask", action="store_true", help="verify the published Mac image in both orders")
    check(with_cask=parser.parse_args().cask)
