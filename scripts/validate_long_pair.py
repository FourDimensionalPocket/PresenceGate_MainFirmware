"""Run approved 15-minute tests sequentially with no physical GPIO/HTTP."""
import os,subprocess,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
env=os.environ.copy()
for line in subprocess.check_output(["systemctl","--user","show-environment"],text=True).splitlines():
    key,_,value=line.partition("=")
    if key in ("DISPLAY","WAYLAND_DISPLAY","XDG_RUNTIME_DIR","XDG_SESSION_TYPE","XDG_CURRENT_DESKTOP","XAUTHORITY"):
        env[key]=value
env["PYTHONDONTWRITEBYTECODE"]="1"
result=0
for category in ("SUNNY","RAIN"):
    output=ROOT/"test/artifacts/20261208-t014-15min"/category.lower()
    command=[sys.executable,"-B",str(ROOT/"scripts/validate_simulation.py"),
             "--seconds","900","--weather",category,"--output",str(output)]
    print("START",category,flush=True)
    run=subprocess.run(command,cwd=ROOT,env=env,timeout=960)
    print("END",category,"exit",run.returncode,flush=True)
    result=max(result,abs(run.returncode))
raise SystemExit(result)
