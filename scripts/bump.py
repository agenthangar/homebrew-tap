#!/usr/bin/env python3
"""Verify published release assets and update their tap formula."""

import argparse
import gzip
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
from string import Template
import sys
import tarfile
import tempfile
import unicodedata
from urllib.request import urlopen
import zlib

VERSION = re.compile(r"v(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\Z")
SHA_LINE = re.compile(r'^  sha256 "([0-9a-f]{64})"$', re.M)
ROOT = Path(__file__).resolve().parent.parent
FORMULA = ROOT / "Formula/t.rb"
RNNR_FORMULA = ROOT / "Formula/rnnr.rb"
RNNR_TEMPLATE = ROOT / "scripts/rnnr.rb.in"
MAX_ARCHIVE = 64 * 1024 * 1024
MAX_MEMBERS = 2000
PYTHON_SHEBANG = re.compile(rb"#! ?/usr/bin/(?:env )?python3(?:\.[0-9]{1,2})?\n")
PYTHON_COMMANDS = ("bin/t", "bin/rnnr", "bin/rn", "bin/ai-usage")
# Independently pin capability 1's install.sh preflight and shell dependencies.
# Never source a downloaded installer in the privileged release writer.
INSTALL_EXECUTABLES = (
    "install.sh", "bin/t-session-start", "bin/t-workflow-hook", "bin/claude-stamp-tmux",
    "bin/cursor-beam", "bin/nosleep",
)
INSTALL_FILES = """
    t.plugin.zsh local.zsh.example ui/fzf.sh scripts/install-release.py LICENSE README.md
    zsh/setup.py zsh/detach_formula.py zsh/rnnr.zsh zsh/peer.zsh zsh/lifecycle.zsh
    zsh/nosleep.zsh zsh/nosleep-fallback.zsh zsh/config.zsh zsh/agent.zsh zsh/worktree.zsh
    zsh/share.zsh zsh/sessions.zsh zsh/remote.zsh zsh/resume.zsh zsh/shim.zsh
    claude/settings.json.example claude/commands/tpush.md claude/commands/tpop.md
    codex/prompts/tpush.md codex/prompts/tpop.md
    share/runners/broker.yml share/runners/sweeper.yml share/runners/ec2-dispatch.py
    share/runners/ec2-bootstrap.sh share/runners/ec2-mac-bootstrap.sh share/runners/ec2-mac-dispatch.py
    libexec/vendor/SHA256SUMS libexec/vendor/tomli-LICENSE libexec/vendor/tomli/__init__.py
    libexec/vendor/tomli/_parser.py libexec/vendor/tomli/_re.py libexec/vendor/tomli/_types.py
    libexec/vendor/tomli/py.typed libexec/mlx-models.json libexec/local-models.json
    libexec/nosleep_config.py libexec/nosleep_hotspot.py libexec/nosleep_wifi.py libexec/nosleep_wifi.swift
    libexec/nosleep_credentials.py libexec/nosleep_credentials.swift libexec/t_codex_tab.swift
    libexec/t_issue_policy.txt libexec/task-router/index.js libexec/ai_usage.py
""".split() + [f"libexec/t_{module}.py" for module in """
    core dev remote mcp_policy mcp_setup workflow_install workflow_hook workflow_sessions
    workflow workflow_context workflow_sync design_system channel openevals models model_library
    session_inference session_log bridge picker_unified dashboard inference_activity watch_activity watch_jobs origin
    assignment_host opencode_assignment task_router desktop_resume runtime runtime_dispatch progress
    shell_setup onboarding discovery toml codex_socket opencode_inference opencode_workflow issue
    resume_source lifecycle managed_agent codex_store codex_ownership history candidates config_path
    session_cache cache_file cache_rollout cache_session_restart live_inventory session_scope
    session_discovery session_details transcript_io picker_filters picker_viewport picker_theme repos
    local_worker local_setup local_models local_inference offline runners runner_job runner_host
    run_inspect watch runner_setup runner_ec2 runner_placement runner_capacity share share_sessions
    share_context share_flow share_launch share_ui background recovery auto_recovery close_queue
""".split()]


def release_base(formula):
    return f"https://github.com/agenthangar/{formula}/releases"


def _url_line(formula):
    base = re.escape(release_base(formula))
    return re.compile(rf'^  url "{base}/download/(v[0-9]+\.[0-9]+\.[0-9]+)/{formula}\.tar\.gz"$', re.M)


URL_LINE = _url_line("t")
RNNR_URL_LINE = _url_line("rnnr")


def download(url):
    with urlopen(url, timeout=30) as response:
        data = response.read(MAX_ARCHIVE + 1)
    if len(data) > MAX_ARCHIVE:
        raise ValueError("release asset exceeds 64 MiB")
    return data


def _marker(tar, name, limit):
    members = [member for member in tar.getmembers() if member.name == "t/" + name]
    if len(members) != 1 or not members[0].isfile() or members[0].size > limit:
        raise ValueError("release archive has no unique regular " + name)
    file = tar.extractfile(members[0])
    if file is None:
        raise ValueError("cannot read " + name)
    return file.read().decode("ascii").strip()


def _unpack_gzip(archive):
    # Bound decompression before tarfile parses any extended headers.
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(archive)) as compressed:
            contents = compressed.read(MAX_ARCHIVE + 1)
    except (OSError, EOFError, zlib.error) as error:
        raise ValueError("invalid rnnr gzip archive") from error
    if len(contents) > MAX_ARCHIVE:
        raise ValueError("rnnr archive contents exceed 64 MiB")
    return contents


def _member_key(name):
    return unicodedata.normalize("NFC", name).casefold()


def _verify_rnnr_members(tar, contents):
    members = {}
    for member in tar:
        if len(members) == MAX_MEMBERS:
            raise ValueError("rnnr archive has too many members")
        name = member.name
        parts = name.split("/")
        key = _member_key(name)
        if (parts[0] != "t" or (len(parts) == 1 and not member.isdir())
                or any(part in ("", ".", "..") for part in parts)
                or "\\" in name or "\0" in name or len(name) > 4096 or key in members):
            raise ValueError("unsafe or duplicate rnnr archive path: " + name)
        if len(parts) > 1 and parts[1].casefold() in (".t-homebrew", ".t-beta-channel", ".rnnr-app-backend"):
            raise ValueError("rnnr archive must not supply " + parts[1])
        if (member.type not in (tarfile.REGTYPE, tarfile.AREGTYPE, tarfile.DIRTYPE)
                or member.sparse is not None or member.mode & 0o7000 or member.size < 0):
            raise ValueError("rnnr archive has an unsupported member: " + name)
        members[key] = member
    end = memoryview(contents)[tar.offset:]
    if len(end) < 2 * tarfile.BLOCKSIZE or any(end):
        raise ValueError("invalid end of rnnr archive")
    for key, member in members.items():
        for parent in PurePosixPath(key).parents:
            ancestor = members.get(str(parent))
            if ancestor is not None and not ancestor.isdir():
                raise ValueError("rnnr archive has a file as a parent: " + member.name)
    for command in PYTHON_COMMANDS:
        name = "t/" + command
        member = members.get(_member_key(name))
        if (member is None or member.name != name or not member.isfile()
                or (member.mode & 0o500) != 0o500):
            raise ValueError("rnnr archive needs a regular executable " + name)
        with tar.extractfile(member) as file:
            if not PYTHON_SHEBANG.fullmatch(file.readline(128)):
                raise ValueError("rnnr archive needs a Python 3 shebang in " + name)
    for asset in (*INSTALL_EXECUTABLES, *INSTALL_FILES):
        name = "t/" + asset
        member = members.get(_member_key(name))
        mode = 0o500 if asset in INSTALL_EXECUTABLES else 0o400
        if (not member or member.name != name or not member.isfile() or not member.size
                or member.mode & mode != mode):
            raise ValueError("missing or unusable rnnr installer asset: " + name)


def verify(archive, sums, expected_version=None, *, formula="t"):
    asset = f"{formula}.tar.gz"
    checksum = re.compile(rf"([0-9a-fA-F]{{64}})[ \t]+\*?{re.escape(asset)}\Z")
    matches = [match.group(1).lower() for line in sums.decode("ascii").splitlines()
               if (match := checksum.fullmatch(line.strip()))]
    if len(matches) != 1:
        raise ValueError(f"SHA256SUMS must name {asset} exactly once")
    digest = hashlib.sha256(archive).hexdigest()
    if digest != matches[0]:
        raise ValueError(f"{asset} SHA-256 mismatch")
    contents, mode = (_unpack_gzip(archive), "r:") if formula == "rnnr" else (archive, "r:gz")
    with tarfile.open(fileobj=io.BytesIO(contents), mode=mode) as tar:
        if formula == "rnnr":
            _verify_rnnr_members(tar, contents)
        version = _marker(tar, ".t-release-version", 32)
        capability = _marker(tar, ".t-install-version", 8)
    if not VERSION.fullmatch(version) or (expected_version and version != expected_version):
        raise ValueError("invalid or unexpected release version")
    if capability != "1":
        raise ValueError("unsupported installer capability")
    return version, digest


def _version_parts(version):
    return tuple(map(int, version[1:].split(".")))


def rewrite_formula(text, version, digest, *, formula="t"):
    pattern = RNNR_URL_LINE if formula == "rnnr" else URL_LINE
    urls = list(pattern.finditer(text))
    hashes = list(SHA_LINE.finditer(text))
    if len(urls) != 1 or len(hashes) != 1:
        raise ValueError(f"formula must have exactly one {formula} release URL and sha256 line")
    if formula == "rnnr":
        current = urls[0].group(1)
        if _version_parts(version) < _version_parts(current):
            raise ValueError(f"refusing to downgrade rnnr from {current} to {version}")
        if version == current and digest != hashes[0].group(1):
            raise ValueError(f"refusing to change the published digest for rnnr {version}")
    url = f'  url "{release_base(formula)}/download/{version}/{formula}.tar.gz"'
    return SHA_LINE.sub(f'  sha256 "{digest}"', pattern.sub(url, text))


def _write_formula(path, text, *, create):
    with tempfile.TemporaryDirectory(dir=path.parent) as directory:
        temporary = Path(directory) / path.name
        temporary.write_text(text, encoding="utf-8")
        if create:
            temporary.chmod(0o644)
            os.link(temporary, path)
        else:
            temporary.chmod(path.stat().st_mode & 0o777)
            temporary.replace(path)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--formula", choices=("t", "rnnr"), default="t", help="formula to maintain (default: t)")
    parser.add_argument("--version", help="published release tag vX.Y.Z (defaults to latest for t)")
    parser.add_argument("--dry-run", action="store_true", help="verify and print the formula change without writing")
    args = parser.parse_args(argv)
    if args.formula == "rnnr" and not args.version:
        parser.error("--version is required for rnnr")
    if args.version and not VERSION.fullmatch(args.version):
        parser.error("--version must be vX.Y.Z")
    releases = release_base(args.formula)
    asset = f"{args.formula}.tar.gz"
    base = f"{releases}/download/{args.version}" if args.version else f"{releases}/latest/download"
    path = RNNR_FORMULA if args.formula == "rnnr" else FORMULA
    try:
        if args.formula == "rnnr":
            metadata = json.loads(download(
                f"https://api.github.com/repos/agenthangar/rnnr/releases/tags/{args.version}"))
            if (not isinstance(metadata, dict) or metadata.get("tag_name") != args.version
                    or metadata.get("immutable") is not True or metadata.get("draft") is not False
                    or metadata.get("prerelease") is not False or not metadata.get("published_at")):
                raise ValueError("expected an immutable published stable rnnr release for " + args.version)
        archive = download(base + "/" + asset)
        sums = download(base + "/SHA256SUMS")
        version, digest = verify(archive, sums, args.version, formula=args.formula)
        url = f"{releases}/download/{version}/{asset}"
        try:
            old = path.read_text(encoding="utf-8")
        except FileNotFoundError:
            if args.formula != "rnnr":
                raise
            old = None
        if old is None:
            template = Template(RNNR_TEMPLATE.read_text(encoding="utf-8"))
            new = template.substitute(url=url, digest=digest)
        else:
            new = rewrite_formula(old, version, digest, formula=args.formula)
        if args.dry_run:
            print(f"Verified {version}: sha256 {digest}")
            print(f"Formula URL: {url}")
            print("Formula would change" if new != old else "Formula is already current")
        elif new != old:
            _write_formula(path, new, create=old is None)
            action = "Created" if old is None else "Updated"
            print(f"{action} Formula/{path.name} to {version} ({digest})")
        else:
            print(f"Formula/{path.name} is already at {version}")
    except (OSError, ValueError, KeyError, UnicodeError, tarfile.TarError) as error:
        print("tap bump: " + str(error), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
