"""Physical door validation. Requires operator-confirmed closed door and idle GPIO."""
import argparse
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import time
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--operator-confirmed-closed",action="store_true",required=True)
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    output=args.output.resolve();output.mkdir(parents=True,exist_ok=True)
    os.environ["QT_QPA_PLATFORM"]="xcb"
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication
    from presence_gate.runtime import Runtime
    app=QApplication([])
    with tempfile.TemporaryDirectory(prefix="presencegate-hardware-") as folder:
        root=Path(folder);shutil.copy(ROOT/"settings.json",root/"settings.json")
        (root/"assets").mkdir()
        (root/"assets/weather").symlink_to(ROOT/"assets/weather",target_is_directory=True)
        runtime=Runtime(app,root,simulate=False)
        state={"stage":0,"start":time.monotonic(),"video_start":None,"reported":None}
        errors=[];transitions=[];move_commands=[]
        original=runtime.send
        def send(key,command):
            if key=="gpio" and command["kind"]=="move":
                move_commands.append(command["angle"])
                print("MOTOR_COMMAND:",command["angle"],"rpm:",command["rpm"],flush=True)
            return original(key,command)
        runtime.send=send
        def monitor():
            now=time.monotonic()
            m=runtime.machine
            if not m:
                if runtime.boot_error and not errors:
                    errors.append(runtime.boot_error);runtime.request_exit()
                elif now-state["start"]>60 and runtime.boot_exit is None:
                    errors.append("startup timeout");runtime.request_exit()
                return
            current=(m.mode,m.door,m.moving)
            if current!=state["reported"]:
                transitions.append({"at":round(now-state["start"],3),"mode":m.mode,"door_estimate":m.door,
                                    "moving":m.moving})
                state["reported"]=current
                print("STATE:",current,flush=True)
            if m.mode in ("fault","error"):
                if not errors:errors.append(m.error)
                runtime.request_exit();return
            if now-state["start"]>60 and not m.exit_requested:
                errors.append("validation exceeded 60s");runtime.request_exit();return
            stage=state["stage"]
            if stage==0 and m.mode=="wait":
                state["stage"]=1;runtime.event({"kind":"pressed"})
            elif stage==1 and m.mode=="location" and not m.moving:
                state["stage"]=2;runtime.event({"kind":"pressed"})
            elif stage==2 and m.mode=="date":
                state["stage"]=3;runtime.event({"kind":"pressed"})
            elif stage==3 and m.mode=="video" and not m.moving:
                state["stage"]=4;state["video_start"]=now
                runtime.window.grab().save(str(output/"video.png"))
            elif stage==4 and now-state["video_start"]>=3:
                state["stage"]=5;runtime.event({"kind":"pressed"})
            elif stage==5 and m.mode=="wait":
                state["stage"]=6;runtime.request_exit()
        timer=QTimer();timer.timeout.connect(monitor);timer.start(100)
        result=app.exec();timer.stop()
        summary={"exit":result,"stage":state["stage"],"errors":errors,
                 "move_commands":move_commands,"transitions":transitions,
                 "door_estimate":runtime.machine.door if runtime.machine else "unknown",
                 "physical_position_measured":False,"encoder_inputs":"software-injected; physical encoder untested",
                 "weather":"real API","gpio":"real lgpio"}
        (output/"summary.json").write_text(json.dumps(summary,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
        if (root/"logs").exists():shutil.copytree(root/"logs",output/"logs",dirs_exist_ok=True)
        print(json.dumps(summary,ensure_ascii=False,indent=2),flush=True)
        return 1 if errors or result or state["stage"]!=6 or move_commands!=[-120,120,-120,120] else 0

if __name__=="__main__":raise SystemExit(main())
