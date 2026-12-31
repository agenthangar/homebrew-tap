# AgentHangar Homebrew tap

This tap distributes [t](https://github.com/agenthangar/t), a toolkit for coding-agent sessions in isolated Git worktrees and tmux, and [dotfiles](https://github.com/agenthangar/dotfiles), shell configuration and utilities.

## t

```sh
brew install agenthangar/tap/t
t
```

The package also provides the standalone macOS `nosleep` command. Run
`nosleep --help` or `nosleep config --show`; installation never starts monitoring.

The formula installs t's files under Homebrew without changing your shell or agent settings. Run `t` in a terminal for guided first-run setup: choose agents, review shell and agent integrations, discover existing repositories, and optionally clone selected GitHub organization repositories or add Tailscale hosts. Setup reviews changes before applying them. Open a new terminal afterward to load the shell integration.

You can also add this tap once with `brew tap agenthangar/tap`, then use `brew install t`. Rerun discovery with `t config onboard` when you add repositories or hosts. Noninteractive `t` prints help without changing settings.

To update, run `t system update` or `brew upgrade agenthangar/tap/t`. The formula is sourced from t's versioned GitHub release archive and its published SHA-256 digest.

## rnnr

Once the first verified [rnnr](https://github.com/agenthangar/rnnr) CLI release
has been added to the tap:

```sh
brew install --formula agenthangar/tap/rnnr
rnnr --version
brew upgrade --formula agenthangar/tap/rnnr
```

The formula installs `fzf` for the interactive pickers, links `rnnr` and
keeps its runtime inside the keg. The `t` formula
continues to provide `t` and `nosleep`; the separately released macOS companion
cask provides the app and `rn`.

To use the formula's shell integration after an archive or checkout install,
invoke it by its full path. Open a new terminal and check `type -a rnnr t rn`.

```sh
rnnr_prefix="$(brew --prefix --installed agenthangar/tap/rnnr)" &&
  "$rnnr_prefix/libexec/bin/rnnr" system integrate
```

Before removing an integrated formula, check `rnnr mcp status`. Move any
`sessions` registrations that use this CLI to a surviving installation. For
the Mac companion, use **Set Up rnnr… → Update Integration**. Then disconnect
the account while the formula is still installed:

```sh
rnnr_prefix="$(brew --prefix --installed agenthangar/tap/rnnr)" &&
  "$rnnr_prefix/libexec/install.sh" --uninstall &&
  brew uninstall --formula agenthangar/tap/rnnr
```

Resolve any reported custom hooks or background jobs before retrying. Open a
fresh shell afterward and reconnect your clients in the surviving app.

## dotfiles

```sh
brew tap agenthangar/tap
brew install dots
dots system integrate
```

`dots` is an alias for the `dotfiles` formula. The package contains the complete
configuration, utilities, and templates; no Git checkout is required. The first
`dots system integrate` applies that package to your account. Later
`dots system update` runs upgrade through Homebrew and reapply the installed
configuration. `dots system integrate --relink` reconciles it offline.
The original `dots`, `dots update`, and `dots install` commands remain supported.

Integration and updates also apply the packaged Rectangle shortcuts and selected
Dock, Finder, scrolling, and window-tiling preferences on macOS. Unrelated
preferences are preserved; managed keys are reapplied on each update. Install
Rectangle separately with `brew install --cask rectangle`, then open it and grant
Accessibility access. `DOTFILES_NO_MACOS=1` skips preferences. Homebrew itself
uses an isolated home for installation hooks, so account preferences are applied
by integration/update rather than by a formula post-install hook.

Existing checkout users should run the Homebrew command explicitly once:

```sh
"$(brew --prefix agenthangar/tap/dotfiles)/bin/dots" install
source ~/.zshrc
```

Setup preserves private settings and existing repositories. It replaces the old
shell symlink with a real loader and uses Homebrew's stable opt path for runtime
files. `brew upgrade dots` updates the same runtime; `brew uninstall dots` removes
it while leaving private settings intact. `dotfiles-setup` aliases `dots install`.

Every runtime release needs a formula version/commit URL/SHA-256 update. The
formula must ship all runtime assets and dependencies. Tests install the real
payload in a sandbox account without cloning or fetching any repository.

## Updating the t formula

After a new `agenthangar/t` release has both `t.tar.gz` and `SHA256SUMS`, [Update t formula](.github/workflows/update-t-formula.yml) runs when the `agenthangar/t` release workflow dispatches an event after verifying or uploading both assets. It runs `scripts/bump.py` to verify the archive and digest, then opens a PR for a changed formula and enables squash auto-merge after formula CI passes. The workflow can also be run on demand from the Actions tab. It makes no change when the formula is current.

The workflow authenticates as a GitHub App installed only on this tap, with Contents and Pull requests write permissions. Its client ID is stored in the `T_FORMULA_APP_CLIENT_ID` repository variable; its private key is stored in the `T_FORMULA_APP_PRIVATE_KEY` repository secret. The workflow's own `GITHUB_TOKEN` has read-only access.

For a failed run or manual recovery, verify a specific release before opening a PR:

```sh
python3 scripts/bump.py --version v0.3.1 --dry-run
python3 scripts/bump.py --version v0.3.1
python3 -m unittest discover -s tests
git diff -- Formula/t.rb
```

The bump script checks the release and installer markers and changes only the formula URL and digest. Publish the release assets before updating the formula so Homebrew never points to missing files.

## Updating the rnnr formula

After publishing the immutable CLI release with `rnnr.tar.gz` and `SHA256SUMS`,
`agenthangar/rnnr` dispatches `rnnr-release` with `repository: agenthangar/rnnr`
and `tag: vX.Y.Z`. [Update rnnr formula](.github/workflows/update-rnnr-formula.yml)
verifies the assets at that exact tag. The archive must contain the `t/` runtime
tree, matching version and installer markers, executable installer and hooks,
shell and runtime helpers, and the Python entry points `t`, `rnnr`, and `rn`.
Only then does the script generate `Formula/rnnr.rb` from the
template. Later bumps change its URL and digest. The workflow uses the same
tap-scoped GitHub App and squash auto-merge with Formula CI as the t updater.
The updater uses `automation/rnnr-vX.Y.Z`. A retry checks that the branch is
one commit on the reviewed base and its entire tree matches the generated
formula change. The PR head must still match when enabling auto-merge. If
`main` advanced, compare the entire branch to its original base. After confirming
it contains only the obsolete generated change, close its unmerged PR, delete
that `automation/rnnr-vX.Y.Z` branch, then dispatch the workflow again for the
same verified tag. Preserve and investigate any unrelated commits.

For manual recovery, run the workflow with the exact published CLI tag, or set
`tag` to that tag and verify locally before opening a formula PR:

```sh
python3 scripts/bump.py --formula rnnr --version "$tag" --dry-run
python3 scripts/bump.py --formula rnnr --version "$tag"
python3 -m unittest discover -s tests
git status --short -- Formula/rnnr.rb
```

The macOS companion has its own release gate. The app release process signs,
notarizes and staples the universal DMG, and generates a cask using its
versioned URL and SHA-256. Verify the published DMG against that cask and review
it in a separate `Casks/rnnr.rb` PR. Once the cask is present, macOS CI fetches
the published image, checks both installation orders and verifies the surviving
commands after each removal. On a disposable Mac, check both installation
orders, upgrades, and removal of each package: the cask's app and `rn`, the
formula's `rnnr`, and the existing `t` and `nosleep` should keep their respective
owners, and client settings should survive package changes.
