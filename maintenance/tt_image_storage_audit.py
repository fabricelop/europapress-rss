#!/usr/bin/env python3
"""Local disposable Git mirror simulation only; never push."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess

ROOT = (Path(os.environ["RUNNER_TEMP"]) / "tt-image-preview.git").resolve()
assert Path.cwd().resolve() == ROOT
PATTERN = r"(?i)^(trends/generated-images|ttittulares/generated-images|v2/ttendencias/generated-images|v2/ttittulares/images)/.*\.(png|jpe?g|webp|gif|avif|image)$"
IMAGE = re.compile(PATTERN.encode())

def git(*args):
    return subprocess.check_output(["git", *args])

def bytes_used():
    return int(subprocess.check_output(["du", "-sb", "."], text=True).split()[0])

def snapshot():
    result, cache = {}, {}
    for ref in git("for-each-ref", "--format=%(refname)", "refs/heads").decode().splitlines():
        tree = git("rev-parse", ref + "^{tree}").strip()
        if tree not in cache:
            entries = [e for e in git("ls-tree", "-r", "-z", ref).split(b"\0") if e]
            kept = [e for e in entries if not IMAGE.fullmatch(e.split(b"\t", 1)[1])]
            cache[tree] = (hashlib.sha256(b"\0".join(kept)).hexdigest(), len(entries)-len(kept))
        result[ref] = cache[tree]
    return result

assert git("rev-parse", "--is-bare-repository").strip() == b"true"
git("config", "push.default", "nothing")
before = bytes_used()
old = snapshot()
print("BEFORE_BYTES", before, "BRANCHES", len(old), flush=True)
# Remove all scoped image history ONLY from the disposable local mirror,
# simulating migration of the recent images to a deletable object store.
subprocess.run(["git", "filter-repo", "--force", "--invert-paths", "--path-regex", PATTERN,
                "--prune-empty", "never", "--prune-degenerate", "never"], check=True)
for remote in git("remote").decode().splitlines():
    subprocess.run(["git", "remote", "remove", remote], check=True)
subprocess.run(["git", "reflog", "expire", "--expire=now", "--all"], check=True)
subprocess.run(["git", "gc", "--prune=now"], check=True)
after = bytes_used()
new = snapshot()
assert old.keys() == new.keys(), "Branch set changed"
assert all(old[k][0] == new[k][0] and new[k][1] == 0 for k in old), "Non-image content changed"
result = {"simulation_only": True, "before_bytes": before, "after_bytes": after,
          "reclaimed_bytes": before-after, "branches_verified": len(new), "remote_writes": 0}
print("STORAGE_SIMULATION_RESULT=" + json.dumps(result), flush=True)
with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as out:
    out.write("## Local mirror simulation only\n\n" + json.dumps(result, indent=2) + "\n")
