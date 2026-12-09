"""Hardware-free xcb smoke/performance check; writes only under --output."""
import argparse
import csv
import statistics
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))

def fake_weather(conn,command):
    category=os.environ.get("PRESENCE_GATE_TEST_WEATHER","SUNNY")
    conn.send({"kind":"weather_done","id":command["id"],"weather":category,"label":"晴れ" if category=="SUNNY" else "雨"})
    conn.close()

def usage(pid):
    try:
        text=Path(f"/proc/{pid}/stat").read_text().split(") ",1)[1].split()
        ticks=int(text[11])+int(text[12])
        rss=int(text[21])*os.sysconf("SC_PAGE_SIZE")
        return ticks/os.sysconf("SC_CLK_TCK"),rss
    except (OSError,ValueError,IndexError):
        return 0,0

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",required=True,type=Path)
    parser.add_argument("--seconds",type=float,default=15)
    parser.add_argument("--weather",choices=("SUNNY","RAIN"),default="SUNNY")
    args=parser.parse_args()
    if args.seconds<=0:parser.error("--seconds must be positive")
    os.environ["PRESENCE_GATE_TEST_WEATHER"]=args.weather
    output=args.output.resolve()
    output.mkdir(parents=True,exist_ok=True)
    os.environ["QT_QPA_PLATFORM"]="xcb"
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication
    from presence_gate.runtime import Runtime
    app=QApplication([])
    with tempfile.TemporaryDirectory(prefix="presencegate-validation-") as folder:
        root=Path(folder)
        shutil.copy(ROOT/"settings.json",root/"settings.json")
        (root/"assets").mkdir()
        (root/"assets/weather").symlink_to(ROOT/"assets/weather",target_is_directory=True)
        runtime=Runtime(app,root,simulate=True,weather_target=fake_weather)
        state={"stage":0,"started":time.monotonic(),"video_started":None,"frames":0}
        samples=[]
        telemetry=(output/"telemetry.csv").open("w",newline="",encoding="utf-8")
        writer=csv.writer(telemetry)
        writer.writerow(("elapsed_s","cpu_s","sum_rss_bytes","frames","mode"))
        jitter={}
        heartbeat={"last":None,"max_ms":0,"count":0}
        def beat():
            now=time.monotonic()
            if state["stage"]==4 and heartbeat["last"] is not None:
                late=max(0,round((now-heartbeat["last"]-.02)*1000))
                jitter[late]=jitter.get(late,0)+1
                heartbeat["max_ms"]=max(heartbeat["max_ms"],late)
                heartbeat["count"]+=1
            heartbeat["last"]=now
        beat_timer=QTimer();beat_timer.timeout.connect(beat);beat_timer.start(20)
        def percentile(fraction):
            target=heartbeat["count"]*fraction
            count=0
            for late,n in sorted(jitter.items()):
                count+=n
                if count>=target:return late
            return None
        errors=[]
        original=runtime.receive
        def receive(key,message):
            if key=="media" and message["kind"]=="frame":
                state["frames"]+=1;state["last_frame"]=time.monotonic()
            original(key,message)
        runtime.receive=receive
        def snapshot(name):
            runtime.window.grab().save(str(output/f"{name}.png"))
        def monitor():
            now=time.monotonic()
            if now-state["started"]>args.seconds+35:
                errors.append("validation timeout");runtime.begin_quit(1);return
            m=runtime.machine
            if not m:
                if runtime.boot_error:
                    errors.append(runtime.boot_error);runtime.request_exit()
                return
            if m.mode in ("fault","error"):
                errors.append(m.error);runtime.request_exit();return
            stage=state["stage"]
            if stage==0 and m.mode=="wait":
                snapshot("wait");state["stage"]=1;runtime.event({"kind":"pressed"})
            elif stage==1 and m.mode=="location" and not m.moving:
                snapshot("location");state["stage"]=2;runtime.event({"kind":"pressed"})
            elif stage==2 and m.mode=="date":
                snapshot("date");state["stage"]=3;runtime.event({"kind":"pressed"})
            elif stage==3 and m.mode=="video" and not m.moving:
                state["stage"]=4;state["video_started"]=now;state["keepalive"]=now+30;state["next_sample"]=now;state["next_progress"]=now+15
                snapshot("video")
            elif stage==4:
                if now>=state["keepalive"]:
                    runtime.event({"kind":"rotate","delta":1})
                    state["keepalive"]=now+30
                if m.mode!="video":
                    errors.append(f"unexpected mode {m.mode}");runtime.request_exit();return
                if now-state.get("last_frame",now)>5:
                    errors.append("validation guard: no frame for 5s");runtime.request_exit();return
                if now>=state["next_sample"]:
                    total_cpu,total_rss=usage(os.getpid())
                    for worker in runtime.workers.values():
                        cpu,rss=usage(worker.process.pid);total_cpu+=cpu;total_rss+=rss
                    samples.append((now,total_cpu,total_rss))
                    writer.writerow((round(now-state["video_started"],3),total_cpu,total_rss,state["frames"],m.mode))
                    telemetry.flush()
                    state["next_sample"]=now+1
                if now>=state["next_progress"]:
                    progress={"weather":args.weather,"elapsed_s":round(now-state["video_started"],1),
                              "frames":state["frames"],"rss_mib":samples[-1][2]/1024**2,
                              "heartbeat_max_late_ms":heartbeat["max_ms"],"errors":errors}
                    (output/"progress.json").write_text(json.dumps(progress,indent=2)+"\n",encoding="utf-8")
                    print("PROGRESS",json.dumps(progress),flush=True)
                    state["next_progress"]=now+15
                if now-state["video_started"]>=args.seconds:
                    snapshot("video-end")
                    state["stage"]=5;runtime.event({"kind":"pressed"})
            elif stage==5 and m.mode=="wait":
                state["stage"]=6;runtime.request_exit()
        timer=QTimer();timer.timeout.connect(monitor);timer.start(100)
        result=app.exec();timer.stop();beat_timer.stop();telemetry.close()
        cpu_pct=(100*(samples[-1][1]-samples[0][1])/(samples[-1][0]-samples[0][0])) if len(samples)>1 else None
        stable=[s[2]/1024**2 for s in samples if s[0]-state["video_started"]>=60]
        first_window=stable[:60]
        last_window=stable[-60:]
        summary={"weather":args.weather,"exit":result,"stage":state["stage"],"errors":errors,
                 "platform":"xcb","size":[runtime.window.width(),runtime.window.height()],
                 "font":runtime.window.family,"frames_received":state["frames"],
                 "video_seconds":args.seconds,
                 "sampled_seconds":samples[-1][0]-samples[0][0] if len(samples)>1 else 0,
                 "rss_after_warmup_first60s_median_mib":statistics.median(first_window) if first_window else None,
                 "rss_last60s_median_mib":statistics.median(last_window) if last_window else None,
                 "heartbeat_count":heartbeat["count"],"heartbeat_late_p95_ms":percentile(.95),
                 "heartbeat_late_p99_ms":percentile(.99),"heartbeat_max_late_ms":heartbeat["max_ms"],"aggregate_cpu_percent":cpu_pct,
                 "max_sum_rss_mib":max((s[2] for s in samples),default=0)/1024**2,
                 "rss_first_mib":samples[0][2]/1024**2 if samples else None,
                 "rss_last_mib":samples[-1][2]/1024**2 if samples else None,
                 "note":"GPIO/HTTP simulated; synthetic rotation every 30s keeps video active; RSS sum double-counts shared pages; limited-duration run"}
        (output/"summary.json").write_text(json.dumps(summary,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
        if (root/"logs").exists():shutil.copytree(root/"logs",output/"logs",dirs_exist_ok=True)
        print(json.dumps(summary,ensure_ascii=False,indent=2))
        return 1 if errors or result or state["stage"]!=6 else 0

if __name__=="__main__":raise SystemExit(main())
