#!/usr/bin/env python3
"""Local-only measurement of reclaimable old AI image Git objects.
Never pushes, changes remote refs, or edits an existing checkout.
"""
import argparse, hashlib, json, os, re, shutil, subprocess, sys, tempfile, time
from pathlib import Path

URL="https://github.com/fabricelop/europapress-rss.git"
PREFIXES=("trends/generated-images/","ttittulares/generated-images/",
          "v2/ttendencias/generated-images/","v2/ttittulares/images/")
V1=re.compile(rb"^(trends|ttittulares)/generated-images/[^/]+-ai[0-9]+(?:-[a-z0-9]+)*\.(png|jpe?g|webp|gif|avif)$",re.I)
V2=re.compile(rb"^v2/(?:ttendencias/generated-images/trv2-|ttittulares/images/ttn2-)[0-9a-f]{24}(?:-r[0-9]+-[0-9a-f]{24}\.(?:png|jpe?g|webp|gif|avif)|\.image)$",re.I)
ZERO=b"0"*40

def ai(path):
    return bool(V1.fullmatch(path) or V2.fullmatch(path))

def git(root,*args):
    return subprocess.check_output(["git","-C",str(root),*args])

def parse_raw(line):
    """Read ordinary or combined Git raw diff, ignoring inherited merge data."""
    meta,sep,path=line.partition(b"\t")
    if not sep: raise RuntimeError("Missing raw path")
    n=len(meta)-len(meta.lstrip(b":"))
    fields=meta[n:].split()
    if n<1 or len(fields)!=2*n+3: raise RuntimeError("Unexpected raw metadata")
    mode=fields[n]
    parents=fields[n+1:2*n+1]
    sha=fields[2*n+1]
    if not re.fullmatch(rb"[0-9a-f]{40}",sha): raise RuntimeError("Unexpected object id")
    if mode not in (b"100644",b"100755") or sha==ZERO: return None
    # For a merge, inheriting the same bytes at the same path from one
    # parent does not create a new image. A genuine merge-created version
    # differs from every parent, and receives the merge timestamp.
    if sha in parents: return None
    return sha,path

def history(root,paths=()):
    cmd=["git","-C",str(root),"log","--all","--root","--full-history",
         "--raw","--no-abbrev","--no-renames","--diff-merges=combined",
         "--format=@%ct","--no-color","--",*paths]
    with subprocess.Popen(cmd,stdout=subprocess.PIPE) as p:
        stamp=None
        for line in p.stdout:
            line=line.rstrip(b"\r\n")
            if line.startswith(b"@") and line[1:].isdigit():
                stamp=int(line[1:]); continue
            if not line.startswith(b":"): continue
            if stamp is None: raise RuntimeError("Missing commit timestamp")
            parsed=parse_raw(line)
            if parsed:
                sha,path=parsed
                yield stamp,sha,path
        if p.wait()!=0: raise RuntimeError("Git history scan failed")

def object_bytes(root):
    return sum(p.stat().st_size for p in (root/"objects").rglob("*") if p.is_file())

def ref_snapshot(root,removed):
    result={}; cache={}
    refs=git(root,"for-each-ref","--format=%(refname)").splitlines()
    for ref in refs:
        name=ref.decode("utf-8","surrogateescape")
        # Tags and non-commit refs also keep objects reachable. Abort rather
        # than silently ignore them if they cannot be verified as trees.
        tree=git(root,"rev-parse",name+"^{tree}").strip()
        if tree not in cache:
            h=hashlib.sha256(); kept=0; dropped=0
            for record in git(root,"ls-tree","-r","-z",name).split(b"\0"):
                if not record: continue
                meta,path=record.split(b"\t",1)
                mode,typ,sha=meta.split()
                if sha in removed:
                    if not ai(path): raise RuntimeError("Candidate referenced outside AI paths")
                    dropped+=1
                else:
                    h.update(record+b"\0"); kept+=1
            cache[tree]=(h.hexdigest(),kept,dropped)
        result[name]=cache[tree]
    return result

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--work-dir",default=tempfile.gettempdir(),help="Parent directory for disposable mirror")
    p.add_argument("--measure",action="store_true",help="Repack local copy only if candidate logical size is at least 100 MB")
    a=p.parse_args()
    work=Path(a.work_dir).resolve()
    if not work.is_dir(): raise RuntimeError("Work directory missing")
    free=shutil.disk_usage(work).free
    print("FREE_DISK_BYTES="+str(free),flush=True)
    if free < (30 if a.measure else 14)*1024**3:
        raise RuntimeError("Need at least 30 GiB free for local repack (14 GiB for inventory)")
    cutoff=int(time.time())-30*86400
    print("AUDIT_VERSION=2_COMBINED_MERGE_AGE",flush=True)
    print("CUTOFF_UTC="+time.strftime("%Y-%m-%dT%H:%M:%SZ",time.gmtime(cutoff)),flush=True)
    env=dict(os.environ,GIT_TERMINAL_PROMPT="0",GIT_LFS_SKIP_SMUDGE="1")
    output=Path.home()/"TTActualidad-imagenes-historicas-auditoria.json"
    with tempfile.TemporaryDirectory(prefix="tt-ai-storage-",dir=work) as tmp:
        root=Path(tmp)/"mirror.git"
        print("CLONING_LOCAL_MIRROR=YES",flush=True)
        subprocess.run(["git","clone","--mirror","--no-local","--quiet",URL,str(root)],env=env,check=True)
        if git(root,"rev-parse","--is-bare-repository").strip()!=b"true": raise RuntimeError("Mirror not bare")
        # Disconnect before any analysis or rewrite. Avoid remote removal
        # because clone --mirror maps refs directly; remove config only.
        git(root,"config","--remove-section","remote.origin")
        git(root,"config","push.default","nothing")
        if git(root,"remote").strip(): raise RuntimeError("Remote still configured")
        before=object_bytes(root)
        print("LOCAL_OBJECT_BYTES_BEFORE="+str(before),flush=True)
        print("SCANNING_AI_IMAGE_HISTORY=YES",flush=True)
        latest={}
        for stamp,sha,path in history(root,PREFIXES):
            if ai(path): latest[sha]=max(stamp,latest.get(sha,0))
        old={s for s,t in latest.items() if t<cutoff}
        print("OLD_AI_CANDIDATES="+str(len(old)),flush=True)
        print("CHECKING_OTHER_PATHS_AND_RECENT_REUSE=YES",flush=True)
        excluded=set()
        for stamp,sha,path in history(root):
            if sha in old and (stamp>=cutoff or not ai(path)): excluded.add(sha)
        old-=excluded
        # cat-file checks local presence and reports logical bytes. No claims
        # of actual recovery until the optional local repack completes.
        payload=b"".join(s+b"\n" for s in sorted(old))
        data=subprocess.check_output(["git","-C",str(root),"cat-file",
            "--batch-check=%(objectname) %(objecttype) %(objectsize) %(objectsize:disk)"],input=payload)
        logical=0; disk_estimate=0; verified=set()
        for line in data.splitlines():
            sha,kind,size,disk=line.split()
            if kind!=b"blob" or sha not in old: raise RuntimeError("Unexpected object type")
            logical+=int(size); disk_estimate+=int(disk); verified.add(sha)
        if verified!=old: raise RuntimeError("Incomplete object inventory")
        result={"simulation_only":True,"audit_version":2,"cutoff_epoch":cutoff,"candidate_blobs":len(old),
                "protected_blobs":len(excluded),"logical_bytes":logical,
                "packed_blob_estimate_bytes":disk_estimate,"local_object_bytes_before":before,
                "remote_writes":0,"measured_reclaim_bytes":None}
        print("OLD_AI_BLOBS_VERIFIED="+str(len(old)),flush=True)
        print("OLD_AI_LOGICAL_BYTES="+str(logical),flush=True)
        output.write_text(json.dumps(result,indent=2),encoding="utf-8")
        if a.measure and logical < 100_000_000:
            print("SKIP_REPACK_LOW_CANDIDATE_VOLUME=YES",flush=True)
        if a.measure and logical >= 100_000_000:
            print("VERIFYING_ALL_REF_TREES_BEFORE=YES",flush=True)
            expected=ref_snapshot(root,old)
            # Isolated dependency install, not the user's existing Python.
            dep=Path(tmp)/"dependency"
            subprocess.run([sys.executable,"-m","pip","install","--disable-pip-version-check",
                            "--target",str(dep),"git-filter-repo==2.47.0"],check=True)
            ids=Path(tmp)/"old-ai-blobs.txt"; ids.write_bytes(payload)
            env2=dict(env,PYTHONPATH=str(dep))
            print("LOCAL_FILTER_REPACK=YES",flush=True)
            subprocess.run([sys.executable,"-m","git_filter_repo","--force",
                            "--strip-blobs-with-ids",str(ids),"--prune-empty","never",
                            "--prune-degenerate","never"],cwd=root,env=env2,check=True)
            if git(root,"remote").strip(): raise RuntimeError("Unexpected remote")
            git(root,"reflog","expire","--expire=now","--all")
            subprocess.run(["git","-C",str(root),"gc","--prune=now"],check=True)
            observed=ref_snapshot(root,set())
            if set(expected)!=set(observed): raise RuntimeError("Local ref set changed")
            if any(expected[n][:2]!=observed[n][:2] for n in expected):
                raise RuntimeError("Unexpected non-target file change")
            after=object_bytes(root)
            result.update(local_object_bytes_after=after,measured_reclaim_bytes=before-after,
                          ref_trees_verified=len(expected))
            output.write_text(json.dumps(result,indent=2),encoding="utf-8")
        print("STORAGE_AUDIT_RESULT="+json.dumps(result),flush=True)
        print("REPORT="+str(output),flush=True)
    print("REMOTE_WRITES=0 LOCAL_TEMP_REMOVED=YES",flush=True)

if __name__=="__main__":
    try: main()
    except Exception as e:
        print("ABORTED="+type(e).__name__+": "+str(e),file=sys.stderr)
        sys.exit(1)
