"""Test actual entry-point lock and Ctrl+C using --simulate and temporary logs."""
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import time

ROOT=Path(__file__).resolve().parents[1]
def main():
    py=sys.executable
    env=os.environ.copy()
    env["PYTHONPATH"]=str(ROOT)
    env["PYTHONDONTWRITEBYTECODE"]="1"
    with tempfile.TemporaryDirectory(prefix="presencegate-entry-") as folder:
        root=Path(folder)
        shutil.copy(ROOT/"PresenceGate.py",root/"PresenceGate.py")
        shutil.copy(ROOT/"settings.json",root/"settings.json")
        (root/"assets").mkdir()
        (root/"assets/weather").symlink_to(ROOT/"assets/weather",target_is_directory=True)
        command=[py,"-B",str(root/"PresenceGate.py"),"--simulate","--windowed"]
        process=subprocess.Popen(command,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
        try:
            deadline=time.monotonic()+15
            ready=False
            while time.monotonic()<deadline:
                text="\n".join(f.read_text() for f in (root/"logs").glob("*.log")) if (root/"logs").exists() else ""
                if "font:" in text:ready=True;break
                if process.poll() is not None:break
                time.sleep(.1)
            assert ready,"first instance failed to initialize"
            second=subprocess.run(command,env=env,capture_output=True,text=True,timeout=10)
            print("SECOND_INSTANCE:",second.returncode,second.stderr.strip())
            assert second.returncode==1 and "already running" in second.stderr
            process.send_signal(signal.SIGINT)
            output=process.communicate(timeout=12)[0]
            print("FIRST_INSTANCE_SIGINT_EXIT:",process.returncode)
            print(output)
            assert process.returncode==130
        finally:
            if process.poll() is None:
                process.kill();process.communicate(timeout=5)
        # Lock must be reusable after normal cleanup.
        again=subprocess.Popen(command,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
        try:
            time.sleep(3)
            assert again.poll() is None,"lock was not released"
            again.send_signal(signal.SIGINT)
            output=again.communicate(timeout=12)[0]
            print("RESTART_SIGINT_EXIT:",again.returncode,output)
            assert again.returncode==130
        finally:
            if again.poll() is None:again.kill();again.communicate(timeout=5)
    print("ENTRY_VALIDATION_OK")
    return 0

if __name__=="__main__":raise SystemExit(main())
