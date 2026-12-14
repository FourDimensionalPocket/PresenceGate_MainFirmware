"""Nonblocking Qt supervisor. Only explicit --simulate uses a fake GPIO worker."""
import multiprocessing as mp
from multiprocessing.shared_memory import SharedMemory
from pathlib import Path
from queue import Queue, Empty, Full
import signal
import sys
import threading
import time
from PySide6.QtCore import QTimer
from PySide6.QtGui import QImage
from .config import load_config
from .weather_worker import weather_worker
from .media_worker import media_worker, FRAME_BYTES, WIDTH, HEIGHT
from .logging_worker import logging_worker
from .state_machine import Machine
from .frame_watchdog import FrameWatchdog
from .ui import GateWindow
from .demo import demo_weather_worker

def config_worker(conn, path):
    try:
        try:
            conn.send({"kind":"config", "config":load_config(path)})
        except Exception as exc:
            conn.send({"kind":"config_error", "error":str(exc)})
    finally:
        conn.close()

def simulated_gpio(conn):
    """No import of lgpio and no GPIO access."""
    conn.send({"kind":"gpio_ready"})
    move=None
    try:
        while True:
            while conn.poll():
                cmd=conn.recv()
                if cmd["kind"]=="release":
                    conn.send({"kind":"released","id":cmd["id"]});return
                if cmd["kind"]=="move":
                    move=(cmd["id"],time.monotonic()+.15)
                if cmd["kind"]=="disable":
                    move=None
            if move and time.monotonic()>=move[1]:
                conn.send({"kind":"move_done","id":move[0]});move=None
            time.sleep(.002)
    except (EOFError,BrokenPipeError):
        pass
    finally:
        conn.close()

def worker_entry(target, child, args):
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    target(child, *args)

class Worker:
    def __init__(self, context, target, *args):
        self.conn, child = context.Pipe()
        self.process = context.Process(target=worker_entry,args=(target,child,args),daemon=True)
        self.process.start()
        child.close()
        self.outbox=Queue(maxsize=128)
        self.inbox=Queue(maxsize=128)
        self.error=None
        self.retired=False
        self.sender=threading.Thread(target=self._send,daemon=True)
        self.sender.start()
        self.receiver=threading.Thread(target=self._receive,daemon=True)
        self.receiver.start()
    def _receive(self):
        try:
            while not self.retired:
                message=self.conn.recv()
                if isinstance(message,dict):
                    message["_received_at"]=time.monotonic()
                while not self.retired:
                    try:
                        self.inbox.put(message,timeout=.1)
                        break
                    except Full:
                        continue
        except (OSError,EOFError):
            pass
    def _send(self):
        try:
            while True:
                command=self.outbox.get()
                if command is None:return
                self.conn.send(command)
        except (OSError,EOFError) as exc:
            if not self.retired:self.error=str(exc)
    def send(self, command):
        if self.retired:return False
        try:
            self.outbox.put_nowait(command)
            return True
        except Full:
            self.error="ワーカー送信キューが満杯です"
            return False
    def retire(self):
        if self.retired:return
        self.retired=True
        try:self.outbox.put_nowait(None)
        except Full:pass
        if self.process.is_alive():self.process.terminate()
        # Reaping happens without blocking the GUI.
        threading.Thread(target=self._reap,daemon=True).start()
    def _reap(self):
        self.process.join(.5)
        if self.process.is_alive():
            self.process.kill();self.process.join(.5)
        self.conn.close()

class Runtime:
    def __init__(self, app, root, simulate=False, windowed=False, weather_target=weather_worker, demo=False, demo_weather=None):
        self.app,self.root=app,Path(root)
        self.demo=demo
        self.demo_weather=demo_weather
        self.weather_target=demo_weather_worker if demo and demo_weather else weather_target
        self.log_folder=self.root/"logs"/"demo" if demo else self.root/"logs"
        self.context=mp.get_context("spawn")
        self.machine=None
        self.config=None
        self.gpio_ready=False
        self.boot_error=""
        self.boot_exit=None
        self.boot_release=None
        self.sequence=0
        self.stopping_media=[]
        self.workers={}
        self.shared=None
        self.media=None
        self.first_frame=True
        self.frame_deadline=None
        self.frame_requested=False
        self.frame_watchdog=FrameWatchdog()
        self.exit_code=0
        self.closing_logs=None
        self.window=GateWindow(self.request_exit,self.painted,demo=demo,input_callback=self.event)
        if simulate or demo:
            gpio_target=simulated_gpio
        else:
            from .gpio_worker import gpio_worker
            gpio_target=gpio_worker
        self.workers["gpio"]=Worker(self.context,gpio_target)
        self.workers["config"]=Worker(self.context,config_worker,str(self.root/"settings.json"))
        self.workers["log"]=Worker(self.context,logging_worker,str(self.log_folder))
        self.log("startup"+(" DEMO (NO GPIO)" if demo else " SIMULATION (NO GPIO)" if simulate else ""))
        if demo:
            area=self.window.screen().availableGeometry()
            scale=max(.25,min(1.0,(area.width()-40)/600,(area.height()-80)/1024))
            self.window.resize(round(600*scale),round(1024*scale))
        self.window.show() if windowed else self.window.showFullScreen()
        self.window.activateWindow()
        self.window.setFocus()
        self.timer=QTimer()
        self.timer.timeout.connect(self.safe_poll)
        self.timer.start(10)
        self.previous_signal=signal.signal(signal.SIGINT,lambda *_:self.request_exit(130))

    def log(self, text, level="INFO"):
        if level=="ERROR":
            print(text,file=sys.stderr,flush=True)
        worker=self.workers.get("log")
        if worker is None and self.closing_logs is None:
            worker=Worker(self.context,logging_worker,str(self.log_folder))
            self.workers["log"]=worker
        if not worker or not worker.send({"kind":"log","text":text,"level":level}):
            self.window.warning="ログを保存できません"
            print(text,file=sys.stderr,flush=True)

    def event(self,event):
        if not self.machine:return
        self.machine.handle(event,time.monotonic())
        self.effects()

    def request_exit(self,code=0):
        if self.machine:
            self.event({"kind":"exit","code":code})
        elif self.boot_exit is None:
            self.boot_exit=code
            self.retire("config")
            self.boot_release=time.monotonic()+5
            self.send("gpio",{"kind":"release","id":-1})
        self.window.update()

    def painted(self,ident):
        self.event({"kind":"prepared","id":ident})

    def send(self,key,command):
        worker=self.workers.get(key)
        return bool(worker and worker.send(command))

    def retire(self,key):
        worker=self.workers.pop(key,None)
        if worker:worker.retire()

    def stop_media(self, graceful=False):
        worker=self.workers.pop("media",None)
        if worker:
            if graceful:
                worker.send({"kind":"stop"})
                self.stopping_media.append(worker)
            else:
                worker.retire()
        if not graceful:
            for previous in self.stopping_media:previous.retire()
            self.stopping_media=[]
        self.media=None
        self.frame_deadline=None
        self.frame_requested=False
        self.frame_watchdog.clear()
        self.window.clear_media()

    def effects(self):
        if not self.machine:return
        for effect in self.machine.take_effects():
            kind=effect["kind"]
            if kind=="log":
                self.log(effect["text"],effect.get("level","INFO"))
            elif kind in ("ena","fan","move","disable","release"):
                if kind=="move":
                    # Paint the new screen/guide before the physical move command.
                    self.window.repaint()
                if not self.send("gpio",effect) and kind not in ("disable","release"):
                    self.event({"kind":"fault","error":"GPIOワーカーに送信できません"})
                elif kind=="release" and "gpio" not in self.workers:
                    self.event({"kind":"released","id":effect["id"],"error":"GPIOワーカーがありません。解放未確認"})
            elif kind=="weather":
                if self.demo:
                    effect=dict(effect,demo_weather=self.demo_weather)
                self.retire("weather")
                self.workers["weather"]=Worker(self.context,self.weather_target,effect)
            elif kind=="prepare":
                self.stop_media()
                if self.shared is None:
                    self.shared=SharedMemory(create=True,size=FRAME_BYTES*2)
                self.media=effect["id"]
                self.first_frame=True
                self.frame_requested=True
                self.workers["media"]=Worker(self.context,media_worker,effect["path"],self.media,self.shared.name)
            elif kind=="discard_media":
                self.stop_media()
            elif kind=="stop_media":
                self.stop_media(graceful=True)
                # Parent painting is synchronous; wait until the retired child is gone.
                self.stop_ack=(effect["id"],time.monotonic())
            elif kind=="cancel":
                target=effect["target"]
                if target=="weather":self.retire("weather")
                elif target in ("prepare","stop_media"):self.stop_media()
                elif target=="release":self.retire("gpio")
                elif target=="move":self.send("gpio",{"kind":"disable"})
            elif kind=="quit":
                self.begin_quit(effect["code"])
        self.window.update()

    def begin_quit(self,code):
        if self.closing_logs is not None:return
        if code==1 and self.machine and self.machine.error:
            self.window.problem=self.machine.error
        self.exit_code=code
        self.log(f"shutdown code={code}")
        self.closing_logs=time.monotonic()+1
        # Wait up to one second to flush the final log; never hang shutdown.
        self.send("log",{"kind":"stop"})
        for key in list(self.workers):
            if key!="log":self.retire(key)

    def finish_quit(self):
        self.timer.stop()
        for key in list(self.workers):self.retire(key)
        for worker in self.stopping_media:worker.retire()
        self.stopping_media=[]
        if self.shared:
            self.shared.close();self.shared.unlink();self.shared=None
        signal.signal(signal.SIGINT,self.previous_signal)
        self.window.hide()
        self.app.exit(self.exit_code)

    def receive(self,key,message):
        kind=message["kind"]
        if key=="log":
            self.window.warning="" if message.get("ok") else "ログを保存できません"
            return
        if key=="config":
            if kind=="config_error":
                self.boot_error=message["error"]
                self.log(self.boot_error,"ERROR")
            else:
                try:
                    self.config=message["config"]
                    family=self.window.configure(self.config)
                    self.log(f"font: {family}")
                    requested=self.config.appearance.get("font_family")
                    if requested and requested!=family:
                        self.log(f"指定フォント未導入または日本語非対応: {requested} -> {family}","WARNING")
                except Exception as exc:
                    self.boot_error=str(exc)
                    self.log(self.boot_error,"ERROR")
            self.retire("config")
        elif key=="gpio":
            if kind=="gpio_ready":
                self.gpio_ready=True
            elif kind=="released" and self.machine is None:
                if message.get("error"):
                    self.window.problem=message["error"]
                    self.log(message["error"],"ERROR")
                self.begin_quit(1 if message.get("error") or self.boot_error else self.boot_exit or 0)
            elif self.machine:
                if kind=="released" and message.get("error"):
                    self.window.problem=message["error"]
                self.event(message)
            elif kind=="fault":
                self.boot_error=message["error"];self.log(self.boot_error,"ERROR")
                if self.boot_exit is not None:self.begin_quit(1)
        elif key=="media" and kind=="frame":
            if message["id"]!=self.media or not self.machine or self.machine.exit_requested:
                return
            now=time.monotonic()
            if self.frame_watchdog.pending:
                if message["id"]!=self.frame_watchdog.generation:
                    return
                received_at=message.get("_received_at",now)
                if not self.frame_watchdog.acknowledge(message["id"],received_at):
                    self.expire_frame_request(received_at)
                    return
            elif not self.first_frame:
                # Ignore duplicate/unsolicited replies; they cannot satisfy a future request.
                return
            if message.get("warning"):self.log(message["warning"],"WARNING")
            deadline=(now if self.first_frame or self.frame_deadline is None else self.frame_deadline)+message["delay"]/1000
            image=QImage(self.shared.buf[message["slot"]*FRAME_BYTES:(message["slot"]+1)*FRAME_BYTES],
                         WIDTH,HEIGHT,WIDTH*4,QImage.Format_RGB32).copy()
            # Only intermediate frames are dropped. Always display the first frame.
            if self.first_frame or deadline>now:
                self.window.set_frame(image,self.media,self.first_frame)
            self.first_frame=False
            self.frame_deadline=deadline
            self.frame_requested=False
        elif key=="media":
            self.event(message)
        elif key=="weather":
            self.retire("weather")
            self.event(message)

    def expire_frame_request(self, now):
        if not self.frame_watchdog.expired(now):
            return False
        ident=self.frame_watchdog.generation
        self.frame_watchdog.clear()
        if self.machine and ident==self.media:
            self.event({"kind":"media_error","id":ident,
                        "error":"GIF次フレーム要求から5秒間応答がありません"})
        return True

    def safe_poll(self):
        try:
            self.poll()
        except Exception as exc:
            text=f"監督処理異常: {exc}"
            print(text,file=sys.stderr,flush=True)
            if self.machine:
                self.machine.fault(text,time.monotonic())
                self.effects()
            else:
                self.boot_error=text
                self.send("gpio",{"kind":"disable"})

    def poll(self):
        now=time.monotonic()
        if self.closing_logs is not None:
            worker=self.workers.get("log")
            # Drain responses so a full response pipe cannot prevent log flushing.
            if worker:
                try:
                    while True:self.receive("log",worker.inbox.get_nowait())
                except Empty:pass
            if now>=self.closing_logs or not worker or not worker.process.is_alive():
                self.finish_quit()
            return
        incoming=[]
        for key,worker in list(self.workers.items()):
            try:
                for _ in range(128):
                    incoming.append((key,worker.inbox.get_nowait()))
            except Empty:pass
        # A GPIO fault takes precedence over an exit/normal result in the same batch.
        incoming.sort(key=lambda pair:0 if pair[1]["kind"]=="fault" else 1)
        for key,message in incoming:
            # Late messages from canceled operations are filtered by state/request IDs.
            if key in self.workers:self.receive(key,message)
        if not self.machine:
            if self.boot_error:
                self.window.problem=self.boot_error
            elif self.config and self.gpio_ready and self.boot_exit is None:
                self.machine=Machine(self.config,now)
                self.window.machine=self.machine
                self.effects()
            if self.boot_release and now>=self.boot_release:
                self.window.problem="GPIO解放が5秒を超えました。解放未確認"
                self.log(self.window.problem,"ERROR")
                self.begin_quit(1)
        else:
            self.event({"kind":"tick"})
        alive=[]
        for worker in self.stopping_media:
            if worker.process.is_alive():alive.append(worker)
            else:worker.retire()
        self.stopping_media=alive
        if hasattr(self,"stop_ack") and not self.stopping_media:
            ident,_=self.stop_ack
            del self.stop_ack
            self.event({"kind":"stopped","id":ident})
        self.expire_frame_request(time.monotonic())
        if self.media is not None and self.frame_deadline is not None and now>=self.frame_deadline and not self.frame_requested:
            if self.send("media",{"kind":"next"}):
                self.frame_requested=True
                self.frame_watchdog.request(self.media,time.monotonic())
            else:
                self.event({"kind":"media_error","id":self.media,
                            "error":"GIF次フレーム要求を送信できません"})
        for key,worker in list(self.workers.items()):
            if not worker.process.is_alive() and worker.receiver.is_alive():
                continue
            if not worker.inbox.empty():
                continue
            if worker.error or not worker.process.is_alive():
                # One-shot children may exit after sending; consumed above.
                if key=="gpio":
                    self.retire(key)
                    if self.machine and "release" not in self.machine.pending:
                        self.event({"kind":"fault","error":"GPIOワーカーが停止しました"})
                    elif self.machine:
                        ident=self.machine.pending["release"][0]
                        self.event({"kind":"released","id":ident,"error":"GPIOワーカー停止。解放未確認"})
                    elif self.boot_exit is not None:self.begin_quit(1)
                    else:self.boot_error="GPIOワーカーが停止しました"
                elif key=="media":
                    ident=self.media
                    self.retire(key)
                    self.event({"kind":"media_error","id":ident,"error":"GIFワーカーが停止しました"})
                elif key=="weather":
                    self.retire(key)
                    if self.machine and "weather" in self.machine.pending:
                        self.event({"kind":"weather_done","id":self.machine.pending["weather"][0],"error":"天気取得ワーカーが停止しました"})
                elif key=="log":
                    self.retire(key)
                    self.window.warning="ログを保存できません"
                    print("Log worker stopped",file=sys.stderr,flush=True)
                elif key=="config":
                    self.retire(key)
                    self.boot_error="設定確認ワーカーが停止しました"
        self.window.update()
