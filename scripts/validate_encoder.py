"""Operator-driven integration check; no injected GPIO inputs."""
import argparse,json,os,shutil,sys,tempfile,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--operator-confirmed-closed",action="store_true",required=True)
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    output=args.output.resolve();output.mkdir(parents=True,exist_ok=True)
    os.environ["QT_QPA_PLATFORM"]="xcb"
    from PySide6.QtWidgets import QApplication
    from PySide6.QtCore import QTimer
    from presence_gate.runtime import Runtime
    app=QApplication([])
    with tempfile.TemporaryDirectory(prefix="presencegate-encoder-") as folder:
        root=Path(folder);shutil.copy(ROOT/"settings.json",root/"settings.json")
        (root/"assets").mkdir();(root/"assets/weather").symlink_to(ROOT/"assets/weather",target_is_directory=True)
        runtime=Runtime(app,root,simulate=False)
        started=time.monotonic();events=[];states=[];state={"last":None,"video":False,"ready":False,"error":False}
        original=runtime.receive
        def receive(key,msg):
            if key=="gpio" and "at" in msg and msg["kind"] in ("rotate","pressed","released"):
                m=runtime.machine
                events.append({"at":round(time.monotonic()-started,3),"event":msg,
                               "mode_before":m.mode if m else None})
                print("PHYSICAL_INPUT:",msg["kind"],msg.get("delta",0),flush=True)
            original(key,msg)
        runtime.receive=receive
        def monitor():
            m=runtime.machine
            if not m:
                if runtime.boot_error:
                    state["error"]=True;runtime.request_exit()
                return
            current=(m.mode,m.door,m.location,m.day_offset,bool(m.moving))
            if current!=state["last"]:
                state["last"]=current;states.append({"at":round(time.monotonic()-started,3),
                    "mode":m.mode,"door_estimate":m.door,"location":m.config.locations[m.location].id,
                    "day_offset":m.day_offset,"moving":bool(m.moving)})
                print("STATE:",current,flush=True)
            if m.mode=="wait" and not state["ready"]:
                state["ready"]=True;print("READY_FOR_OPERATOR",flush=True)
            if m.mode in ("fault","error"):
                state["error"]=True
            if m.mode=="video":state["video"]=True
            if state["video"] and m.mode=="wait":
                print("CYCLE_COMPLETE_AUTO_EXIT",flush=True);runtime.request_exit()
            if time.monotonic()-started>240 and not m.exit_requested:
                print("VALIDATION_SESSION_TIMEOUT_EXIT",flush=True);runtime.request_exit()
        timer=QTimer();timer.timeout.connect(monitor);timer.start(100)
        result=app.exec();timer.stop()
        summary={"exit":result,"physical_inputs":events,"states":states,"video_seen":state["video"],
                 "error_seen":state["error"],"door_estimate":runtime.machine.door if runtime.machine else "unknown"}
        (output/"summary.json").write_text(json.dumps(summary,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
        if (root/"logs").exists():shutil.copytree(root/"logs",output/"logs",dirs_exist_ok=True)
        print("ENCODER_VALIDATION_RESULT",json.dumps(summary,ensure_ascii=False),flush=True)
        return result
if __name__=="__main__":raise SystemExit(main())
