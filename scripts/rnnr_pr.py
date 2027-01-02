"""Publish only the verified single-file formula update, including on retry."""
import json
import os
import subprocess
import sys

from bump import VERSION


def git(*args):
    return subprocess.check_output(["git", *args], text=True).strip()


def gh(*args):
    return subprocess.check_output(["gh", *args], text=True)


def publish(tag, repo):
    if not VERSION.fullmatch(tag):
        raise ValueError("expected a stable rnnr release tag")
    branch = "automation/rnnr-" + tag
    ref = "refs/heads/" + branch
    base = git("rev-parse", "HEAD")
    git("add", "--", "Formula/rnnr.rb")
    changes = git("diff", "--cached", "--name-only", "--no-renames")
    if not changes:
        print("Formula is already current.")
        return
    if changes != "Formula/rnnr.rb":
        raise ValueError("expected only the verified rnnr formula")
    tree = git("write-tree")
    title = "Bump rnnr formula to " + tag
    if git("ls-remote", "--refs", "origin", ref):
        # A previous run may have stopped after push, creation, or approval.
        git("fetch", "--no-tags", "--depth=2", "origin", ref)
        head = git("rev-parse", "FETCH_HEAD")
        if git("show", "-s", "--format=%T %P", head) != f"{tree} {base}":
            raise ValueError("existing automation branch does not match the verified tree and base")
    else:
        head = git("-c", "user.name=github-actions[bot]", "-c",
                   "user.email=41898282+github-actions[bot]@users.noreply.github.com",
                   "commit-tree", tree, "-p", base, "-m", title)
        git("push", "--force-with-lease=" + ref + ":", "origin", head + ":" + ref)

    pulls = "repos/" + repo + "/pulls"
    query = f"?state=open&base=main&head={repo.split('/')[0]}:{branch}"
    found = json.loads(gh("api", pulls + query))
    if found:
        pr, = found
    else:
        pr = json.loads(gh("api", pulls, "-f", "base=main", "-f", "head=" + branch,
                           "-f", "title=" + title, "-f",
                           "body=Verified the published CLI archive and SHA-256. Requires Formula CI."))
    for side, name, sha in (("base", "main", base), ("head", branch, head)):
        actual = pr[side]
        if (pr["state"] != "open" or actual["repo"]["full_name"] != repo
                or actual["ref"] != name or actual["sha"] != sha):
            raise ValueError("pull request no longer matches the verified formula update")
    gh("pr", "merge", str(pr["number"]), "--repo", repo, "--auto", "--squash",
       "--match-head-commit", head)


if __name__ == "__main__":
    publish(sys.argv[1], os.environ["GITHUB_REPOSITORY"])
