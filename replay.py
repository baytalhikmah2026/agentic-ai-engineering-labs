"""Runs on the GitHub machine: replays the commands of plan.json against the lab checkpoints of ../project.

One shell per lab, like one terminal: variables and the folder carry over from block to block. Before a lab its checkpoint is
checked out, so the files are there; files the commands made earlier (.env, data) stay. Writes result/*.json and result/*.txt.
"""
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
PLAN = json.loads((HERE / "plan.json").read_text(encoding="utf-8"))
RESULT = ROOT / "result"
BUDGET = 40 * 60  # seconds; the job stops at 45 minutes, and the result must be uploaded before that
KEEP = 6000  # characters of output kept per block
START = time.time()
WINDOWS = os.name == "nt"


def project() -> Path:
    """The folder gets the project's real name, because labs and Compose use it."""
    target = ROOT / PLAN["project"]
    if not target.exists():
        (ROOT / "project").rename(target)
    return target


def clip(text: str) -> str:
    text = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", text).replace("\r\n", "\n")
    text = "\n".join(line.rsplit("\r", 1)[-1] for line in text.split("\n"))
    return text if len(text) <= KEEP else text[:KEEP // 3] + "\n[...]\n" + text[-2 * KEEP // 3:]


def children(pid: int) -> list:
    out = subprocess.run(["pgrep", "-P", str(pid)], capture_output=True, text=True).stdout.split()
    return [c for p in out for c in (*children(int(p)), int(p))]


def bash_script(blocks: list, box: Path) -> str:
    lines = ["set -E", "shopt -s expand_aliases"]
    for k, b in enumerate(blocks):
        (box / f"{k}.sh").write_text(b["code"] + "\n", encoding="utf-8", newline="\n")
        lines += [f"touch '{box}/{k}.start'",
                  f"trap 'printf \"%s\\n\" \"$? $BASH_COMMAND\" >> \"{box}/{k}.err\"' ERR",
                  f"source '{box}/{k}.sh' > '{box}/{k}.out' 2>&1 < /dev/null",
                  f"__c=$?; trap - ERR; echo $__c > '{box}/{k}.code'"]
    return "\n".join(lines) + "\n"


def ps_script(blocks: list, box: Path) -> str:
    lines = []
    for k, b in enumerate(blocks):
        (box / f"{k}.ps1").write_text(b["code"] + "\n", encoding="utf-8-sig")
        lines += [f"New-Item -ItemType File '{box}\\{k}.start' -Force | Out-Null", "$global:LASTEXITCODE = 0", "$Error.Clear()",
                  f". '{box}\\{k}.ps1' *> '{box}\\{k}.out'",
                  f"$c = $LASTEXITCODE; if ($c -eq 0 -and $Error.Count) {{ $c = 1; $Error[0] | Out-String | Set-Content '{box}\\{k}.err' }}",
                  f"Set-Content '{box}\\{k}.code' $c"]
    return "\n".join(lines) + "\n"


def read(path: Path) -> str:
    if not path.exists():
        return ""
    raw = path.read_bytes()
    return raw.decode("utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8", errors="replace")


def run_blocks(name: str, blocks: list, cwd: Path) -> list:
    """All blocks in one shell; a block that takes too long loses its programs, and the shell goes on with the next."""
    box = ROOT / "_box" / name
    shutil.rmtree(box, ignore_errors=True)
    box.mkdir(parents=True)
    script = box / ("all.ps1" if WINDOWS else "all.sh")
    script.write_text((ps_script if WINDOWS else bash_script)(blocks, box), encoding="utf-8-sig" if WINDOWS else "utf-8")
    env = {**os.environ, "PATH": f"{Path.home()}/.local/bin{os.pathsep}{os.environ['PATH']}", "NO_COLOR": "1", "PAGER": "cat",
           "GIT_PAGER": "cat", "COMPOSE_PROGRESS": "plain", "PYTHONIOENCODING": "utf-8"}
    env.pop("CI", None)  # a learner's terminal does not have it
    env.update({k: os.path.expandvars(v) for k, v in PLAN.get("env", {}).items()})
    cmd = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)] if WINDOWS else ["bash", str(script)]
    shell = subprocess.Popen(cmd, cwd=cwd, env=env, stdin=subprocess.DEVNULL)
    slow, began, ended = set(), {}, {}
    while shell.poll() is None or not began:
        for k, b in enumerate(blocks):
            if (box / f"{k}.start").exists():
                began.setdefault(k, time.time())
            if (box / f"{k}.code").exists():
                ended.setdefault(k, time.time())
            elif k in began and k not in slow and time.time() - began[k] > b.get("timeout", 300):
                slow.add(k)
                if WINDOWS:
                    subprocess.run(["taskkill", "/T", "/F", "/PID", str(shell.pid)], capture_output=True)
                for pid in ([] if WINDOWS else children(shell.pid)):
                    try:
                        os.kill(pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
        if time.time() - START > BUDGET:
            for pid in ([] if WINDOWS else children(shell.pid)):
                try:
                    os.kill(pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            shell.kill()
            break
        if shell.poll() is not None:
            break
        time.sleep(0.3)
    shell.wait()
    rows = []
    for k, b in enumerate(blocks):
        code = read(box / f"{k}.code").strip().lstrip("\ufeff")
        started = (box / f"{k}.start").exists()
        rows.append({"id": b["id"], "code": int(code) if code else None, "slow": k in slow, "ran": started,
                     "seconds": round(ended.get(k, time.time()) - began[k], 1) if k in began else 0,
                     "failed": [l for l in read(box / f"{k}.err").splitlines() if l][:3], "output": clip(read(box / f"{k}.out"))})
    return rows


def save(name: str, data: dict) -> None:
    RESULT.mkdir(exist_ok=True)
    (RESULT / f"{name}.json").write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


def overlay(folder: Path, n: int) -> None:
    for o in PLAN.get("overlay", []):
        if o["from"] <= n <= o.get("to", 100):
            path = folder / o["path"]
            text = path.read_text(encoding="utf-8")
            if o["find"] not in text:
                raise SystemExit(f"overlay text not found in {o['path']} at lab {n}")
            path.write_text(text.replace(o["find"], o["replace"]), encoding="utf-8")


def to_tag(folder: Path, tag: str) -> str:
    done = subprocess.run(["git", "checkout", "-q", "-f", tag], cwd=folder, capture_output=True, text=True)
    return done.stderr.strip() if done.returncode else ""


def free_gb() -> float:
    return round(shutil.disk_usage(ROOT).free / 1e9, 1)


def commands(key: str, lines: list, timeout: int = 900) -> list:
    return [{"id": f"{key}-{i}", "code": c, "timeout": timeout} for i, c in enumerate(lines, 1)]


def main() -> int:
    mode, folder = sys.argv[1], project()
    if mode == "suite":
        tag = sys.argv[2]
        overlay(folder, int(tag.split("-")[1]))
        rows = run_blocks("suite", commands("setup", PLAN["suite"].get("setup", [])) +
                          commands("suite", PLAN["suite"]["run"], 1800), folder)
        save("suite", {"tag": tag, "rows": rows, "free_gb": free_gb(), "seconds": round(time.time() - START)})
        return int(any(r["code"] != 0 for r in rows))
    labs, bad = (PLAN["windows"] if mode == "windows" else PLAN["labs"]), False
    setup = PLAN.get("setup_windows" if mode == "windows" else "setup", [])
    if setup:
        to_tag(folder, f"lab-{max(labs[0]['n'] - 1, 1):02d}")
        rows = run_blocks("setup", commands("setup", setup), folder)
        save("lab-000", {"n": 0, "rows": rows, "free_gb": free_gb()})
    for lab in labs:
        if time.time() - START > BUDGET:
            save(f"lab-{lab['n']:03d}", {"n": lab["n"], "rows": [], "error": "time was up"})
            continue
        error = to_tag(folder, f"lab-{lab['n']:02d}")
        overlay(folder, lab["n"])
        rows = [] if error or not lab["blocks"] else run_blocks(f"lab-{lab['n']:03d}", lab["blocks"], folder)
        save(f"lab-{lab['n']:03d}", {"n": lab["n"], "rows": rows, "error": error, "free_gb": free_gb()})
        bad |= bool(error) or any(r["code"] != 0 for r in rows)
        print(f"lab {lab['n']}: {sum(r['code'] == 0 for r in rows)}/{len(rows)} blocks fine, {free_gb()} GB free", flush=True)
    return int(bad)


if __name__ == "__main__":
    sys.exit(main())
