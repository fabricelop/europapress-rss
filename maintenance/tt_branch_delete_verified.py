"""Delete only previously audited and conservatively selected obsolete refs.
Never edits files, tags, history, Cloudflare or production branches.
"""
import argparse, hashlib, json, os, re, subprocess, sys, tempfile, time, urllib.request
from pathlib import Path

REPO="fabricelop/europapress-rss"
URL="https://github.com/"+REPO+".git"
MANIFEST="https://raw.githubusercontent.com/"+REPO+"/8204ed65174ea00574df95bdadd3b07427606af5/maintenance/branch-cleanup-audit-20261125.json"
MANIFEST_SHA="77b3d495f971a069795f8cd3a6b620d8b28196d6"
PROTECT={"fix/tt-images-no-guindilla-20261016","fix/ttactualidad-creciendo-manual-20261016","fix/ttactualidad-tremending-delete-20261016"}
EXTERNAL=re.compile(r"rain|instagram|cloudflare|vercel|ios|pilot|meta|chrome|centro-reparaciones|selorecordamos|deploy|release|run[-_]|push-trigger|listener|bridge|gateway|telegram",re.I)
SAFE=re.compile(r"^(fix|feature|feat|hotfix|perf|test|ci|diag|diagnostic|diagnostics|codex)/[A-Za-z0-9._/-]+$")
SHA=re.compile(r"^[a-f0-9]{40}$")
REPORT=Path.home()/"TTActualidad-ramas-referencias.json"
RESULT=Path.home()/"TTActualidad-ramas-borrado.json"

def run(args,timeout=180,cwd=None):
    r=subprocess.run(args,cwd=cwd,encoding="utf-8",errors="replace",stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=timeout)
    if r.returncode: raise RuntimeError(f"{args[0]} exit {r.returncode}: {r.stderr[-1200:]}")
    return r.stdout

def gh(path,paginate=False):
    args=["gh","api","--method","GET",path]
    if paginate: args.extend(["--paginate","--slurp"])
    value=json.loads(run(args,timeout=240))
    return [item for page in value for item in page] if paginate else value

def heads():
    data=run(["git","ls-remote","--heads",URL],timeout=180)
    return {ref.removeprefix("refs/heads/"):sha for sha,ref in (x.split("\t",1) for x in data.splitlines() if "\trefs/heads/" in x)}

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--apply",action="store_true")
    opts=p.parse_args()
    if not REPORT.is_file() or time.time()-REPORT.stat().st_mtime>86400:
        raise RuntimeError("Reference report missing or older than 24h")
    review=json.loads(REPORT.read_text(encoding="utf-8-sig"))
    if review.get("repository")!=REPO or review.get("review_only") is not True or review.get("remote_deletions")!=0:
        raise RuntimeError("Invalid reference report")
    scanned=set(review.get("scanned_active_refs",[]))
    if not {"main","feature/ttactualidad-v2-clean","ttactualidad-v2-radar-live","ttendencias-release","ttittulares-release","tt-control-v1","control/ttactualidad-support-bridge","control/ttendencias-run-trigger","control/ttittulares-cloudflare-probe","control/ttittulares-run-trigger","control/ttittulares-run-trigger-v2"}.issubset(scanned) or review.get("scanned_local_files",0)<1:
        raise RuntimeError("Incomplete reference audit")
    with urllib.request.urlopen(MANIFEST,timeout=60) as res: raw=res.read()
    if hashlib.sha1(b"blob "+str(len(raw)).encode()+b"\0"+raw).hexdigest()!=MANIFEST_SHA:
        raise RuntimeError("Manifest hash mismatch")
    manifest=json.loads(raw)
    if manifest["repository"]!=REPO or len(manifest["old_candidates"])!=87: raise RuntimeError("Manifest mismatch")
    rows=manifest["old_candidates"]
    candidates={r["name"]:r["references"] for r in review["candidates"]}
    if len(review["candidates"])!=87 or set(candidates)!={r["name"] for r in rows} or not all(isinstance(v,list) for v in candidates.values()):
        raise RuntimeError("Candidate list mismatch")
    before=gh(f"repos/{REPO}")
    if before.get("full_name")!=REPO or before.get("default_branch")!="main": raise RuntimeError("Unexpected repository")
    current=heads()
    if not scanned.issubset(current): raise RuntimeError("Active branch disappeared")
    open_prs=gh(f"repos/{REPO}/pulls?state=open&per_page=100",True)
    open_refs={p[k]["ref"] for p in open_prs for k in ("base","head")}
    # GitHub deployment records; external services are not fully observable.
    deploys=gh(f"repos/{REPO}/deployments?per_page=100")
    deploy_refs={d.get("ref") for d in deploys}
    deploy_shas={d.get("sha") for d in deploys}
    eligible=[]; kept=[]
    for row in rows:
        n,s=row["name"],row["sha"]
        if not SAFE.fullmatch(n) or not SHA.fullmatch(s) or row["base"]!="main": raise RuntimeError("Invalid manifest entry")
        reason=None
        if n in PROTECT or candidates[n]: reason="reference"
        elif EXTERNAL.search(n): reason="possible_external_dependency"
        elif n in scanned or n in open_refs: reason="active_or_open_pr"
        elif current.get(n)!=s: reason="changed_or_missing"
        elif n in deploy_refs or s in deploy_shas: reason="github_deployment"
        else:
            pr=gh(f"repos/{REPO}/pulls/{row['pr']}")
            if not (pr.get("merged_at") and pr["head"]["ref"]==n and pr["head"]["sha"]==s and pr["base"]["ref"]=="main" and pr.get("merge_commit_sha")==row["merge_commit_sha"]):
                reason="pr_not_verified"
        if reason:
            kept.append({"name":n,"reason":reason})
            print("KEEP "+n+" "+reason,flush=True)
        else:
            eligible.append({"name":n,"sha":s})
            print("ELIGIBLE "+n,flush=True)
    print("ELIGIBLE_COUNT="+str(len(eligible))+" KEPT_COUNT="+str(len(kept)),flush=True)
    if not opts.apply or not eligible:
        print("REMOTE_DELETIONS=0")
        return
    # All branch tips guarded by exact lease; all-or-none push, no rewrite.
    final_heads=heads()
    if any(final_heads.get(x["name"])!=x["sha"] for x in eligible):
        raise RuntimeError("Candidate changed before deletion")
    if not scanned.issubset(final_heads): raise RuntimeError("Active branch missing")
    print("ATOMIC_DELETE_START="+str(len(eligible)),flush=True)
    with tempfile.TemporaryDirectory(prefix="tt-branch-delete-") as tmp:
        run(["git","init","--quiet",tmp])
        args=["git","-C",tmp,"-c","credential.helper=","-c","credential.helper=!gh auth git-credential","push","--atomic"]
        for x in eligible: args.append("--force-with-lease=refs/heads/"+x["name"]+":"+x["sha"])
        args.append(URL)
        args.extend(":refs/heads/"+x["name"] for x in eligible)
        try: run(args,timeout=300)
        except Exception:
            check=heads()
            print("PUSH_FAILED_VERIFY_REMOTE_ABSENT="+str(sum(x["name"] not in check for x in eligible)),flush=True)
            raise
    after=heads()
    if any(x["name"] in after for x in eligible) or not scanned.issubset(after):
        raise RuntimeError("Remote readback did not confirm expected refs")
    size_after=gh(f"repos/{REPO}").get("size")
    result={"repository":REPO,"deleted":eligible,"kept":kept,"branch_count_before":len(current),
            "branch_count_after":len(after),"repo_size_kb_before":before.get("size"),
            "repo_size_kb_after":size_after,"storage_recovery_confirmed":False}
    RESULT.write_text(json.dumps(result,indent=2),encoding="utf-8")
    print("REMOTE_DELETIONS="+str(len(eligible)))
    print("BRANCHES_BEFORE="+str(len(current))+" BRANCHES_AFTER="+str(len(after)))
    print("REPO_SIZE_KB_BEFORE="+str(before.get("size"))+" REPO_SIZE_KB_AFTER="+str(size_after))
    print("STORAGE_RECOVERY_NOT_YET_CONFIRMED=YES")
    print("REPORT="+str(RESULT))

if __name__=="__main__":
    try: main()
    except Exception as e:
        print("ABORTED="+type(e).__name__+": "+str(e),file=sys.stderr)
        sys.exit(1)
