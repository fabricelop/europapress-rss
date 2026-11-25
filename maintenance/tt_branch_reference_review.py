"""Check references to candidate branches; never deletes anything.
Run on Windows after TTActualidad_Auditar_Ramas.py. No full clone.
"""
import json, os, re, shutil, subprocess, sys, tempfile, urllib.parse
from pathlib import Path

REPO="fabricelop/europapress-rss"
REPORT=Path.home()/"TTActualidad-ramas-auditoria.json"
OUTPUT=Path.home()/"TTActualidad-ramas-referencias.json"
ACTIVE=("main","feature/ttactualidad-v2-clean","ttactualidad-v2-radar-live",
        "ttendencias-release","ttittulares-release","tt-control-v1",
        "control/ttactualidad-support-bridge","control/ttendencias-run-trigger",
        "control/ttittulares-cloudflare-probe","control/ttittulares-run-trigger",
        "control/ttittulares-run-trigger-v2")
SAFE=re.compile(r"^(fix|feature|feat|hotfix|perf|test|ci|diag|diagnostic|diagnostics|codex)/[A-Za-z0-9._/-]+$")
EXT={".ps1",".psm1",".bat",".cmd",".py",".js",".mjs",".cjs",".ts",".tsx",".yml",".yaml",".toml",".ini",".conf",".json",".jsonc",".xml",".vbs",".sh",".html",".md",".txt",".env"}
SKIP={"node_modules",".git","__pycache__","cache","caches","logs","log","temp","tmp","generated-images","images","assets","chromep rofile","chromeprofile","chromeprofileimages","journals","backups","archive","state","dist","build","vendor","image-only-journals"}
def run(args,cwd=None,timeout=120,allowed=(0,)):
    r=subprocess.run(args,cwd=cwd,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                     encoding="utf-8",errors="replace",timeout=timeout)
    if r.returncode not in allowed: raise RuntimeError(f"{args[0]} exit {r.returncode}")
    return r.stdout
def matches(blob,patterns):
    return [n for n,alts in patterns.items() if any(a in blob for a in alts)]
def main():
    if os.name!="nt": raise RuntimeError("Windows required")
    report=json.loads(REPORT.read_text(encoding="utf-8-sig"))
    if report.get("repository")!=REPO: raise RuntimeError("Wrong repository")
    rows=[r for r in report["results"] if r.get("result")=="candidate_review_external_refs"]
    names=[r["name"] for r in rows]
    if len(names)!=len(set(names)) or not all(SAFE.fullmatch(n) for n in names):
        raise RuntimeError("Invalid candidate names")
    patterns={n:{n.lower().encode(),urllib.parse.quote(n,safe="").lower().encode(),
                   n.replace("/","\\/").lower().encode()} for n in names}
    hits={n:set() for n in names}
    def check(data,source):
        for n in matches(data.lower(),patterns): hits[n].add(source)
    # Read scheduled task definitions without printing actions or credentials.
    ps=r" $ErrorActionPreference='Stop'; Get-ScheduledTask | ForEach-Object { foreach($a in $_.Actions){ [pscustomobject]@{Task=$_.TaskName; Execute=$a.Execute; Arguments=$a.Arguments; WorkingDirectory=$a.WorkingDirectory} }} | ConvertTo-Json -Depth 5 -Compress "
    tasks=json.loads(run(["powershell.exe","-NoProfile","-NonInteractive","-Command",ps]))
    if isinstance(tasks,dict): tasks=[tasks]
    if not isinstance(tasks,list) or not tasks: raise RuntimeError("No task inventory")
    for t in tasks: check(json.dumps(t,ensure_ascii=False).encode(),"scheduled_task")
    # Bounded scan of relevant local install roots. Don't read credentials,
    # browser profiles, editorial journals, or arbitrary personal files.
    local=Path(os.environ["LOCALAPPDATA"])
    roots=[p for p in local.iterdir() if p.is_dir() and re.match(r"(?i)^(ttactualidad|ttendencias|ttittulares|selorecordamos|fabcalendar|raineta)",p.name)]
    if not roots: raise RuntimeError("No local application roots found")
    scanned=0
    for root in roots:
        def fail(e): raise e
        for d,dirs,files in os.walk(root,onerror=fail,followlinks=False):
            dirs[:]=[n for n in dirs if n.lower() not in SKIP and not n.lower().startswith(("chrome","profile","backup","journal","log","cache")) and not Path(d,n).is_symlink()]
            for name in files:
                p=Path(d,name)
                if p.suffix.lower() not in EXT or p.is_symlink() or re.search(r"(?i)(secret|token|credential|password|cookie|\\.env)",name): continue
                if p.stat().st_size>2_000_000: continue
                check(p.read_bytes(),"local_app:"+root.name)
                scanned+=1
                if scanned>40000: raise RuntimeError("Local scan budget exceeded")
    print(f"LOCAL_FILES={scanned} TASK_ACTIONS={len(tasks)}",flush=True)
    # Fetch branch tips only, not history or image blobs. Limit search to
    # source/config paths. This is an incomplete review of external services.
    with tempfile.TemporaryDirectory(prefix="tt-branch-refs-") as tmp:
        url=f"https://github.com/{REPO}.git"
        run(["git","init","--quiet",tmp])
        run(["git","-C",tmp,"remote","add","origin",url])
        run(["git","-C",tmp,"config","remote.origin.promisor","true"])
        run(["git","-C",tmp,"config","remote.origin.partialclonefilter","blob:none"])
        refs=run(["git","-C",tmp,"ls-remote","--heads","origin"])
        heads={line.split("\t",1)[1][11:]:line.split("\t",1)[0] for line in refs.splitlines() if "\trefs/heads/" in line}
        if any(n not in heads for n in ACTIVE[:3]): raise RuntimeError("Active reference missing")
        wanted=[n for n in ACTIVE if n in heads]
        specs=[f"+refs/heads/{n}:refs/remotes/origin/{n}" for n in wanted]
        run(["git","-C",tmp,"fetch","--quiet","--no-tags","--depth=1","--filter=blob:none","origin",*specs],timeout=900)
        patternfile=Path(tmp)/"candidate-patterns.txt"
        patternfile.write_text("\n".join(sorted({a.decode() for aa in patterns.values() for a in aa}))+"\n",encoding="utf-8")
        for n in wanted:
            ref="refs/remotes/origin/"+n
            if run(["git","-C",tmp,"rev-parse",ref]).strip()!=heads[n]: raise RuntimeError("Branch moved during scan")
            paths=[".github","windows","apps","api","ios","desktop","no-vercel","v2","trends","ttittulares","selorecordamos","tt-control","shared","repair-center","monitoring",
                   ":(exclude,glob)**/generated-images/**"," :(exclude,glob)**/images/**".strip(),
                   ":(exclude,glob)**/state/**"," :(exclude,glob)**/archive/**".strip(),
                   ":(exclude,glob)**/node_modules/**"," :(exclude,glob)**/assets/**".strip()]
            # Git grep -l avoids printing file contents; individual matching
            # patterns are recovered by reading matching text blobs only.
            found=run(["git","-C",tmp,"grep","-I","-i","-F","-l","-f",str(patternfile),ref,"--",*paths],timeout=900,allowed=(0,1))
            for hit in found.splitlines():
                if not hit.startswith(ref+":"): raise RuntimeError("Unexpected grep output")
                path=hit[len(ref)+1:]
                data=run(["git","-C",tmp,"show",ref+":"+path],timeout=120).encode()
                check(data,"active_repo:"+n)
            print("CHECKED_BRANCH="+n,flush=True)
        changed=[n for n in names if heads.get(n)!=next(r["sha"] for r in rows if r["name"]==n)]
        for n in changed: hits[n].add("branch_changed_or_absent")
    report_out={"repository":REPO,"review_only":True,"remote_deletions":0,
                "scanned_active_refs":wanted,"scanned_local_files":scanned,
                "candidates":[{"name":n,"references":sorted(hits[n])} for n in names],
                "external_services_not_verified":True}
    OUTPUT.write_text(json.dumps(report_out,indent=2),encoding="utf-8")
    print("CANDIDATES_WITH_REFERENCES="+str(sum(bool(v) for v in hits.values())))
    print("CANDIDATES_WITHOUT_DETECTED_REFERENCES="+str(sum(not v for v in hits.values())))
    for n in names:
        if hits[n]: print("KEEP "+n+" "+",".join(sorted(hits[n])))
    print("REPORT="+str(OUTPUT))
    print("PREVIEW_ONLY=YES REMOTE_DELETIONS=0 EXTERNAL_SERVICES_NOT_VERIFIED=YES")
if __name__=="__main__":
    try: main()
    except Exception as e:
        print("ABORTED="+type(e).__name__+": "+str(e),file=sys.stderr)
        sys.exit(1)
