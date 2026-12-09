"""Qt rendering only; no GPIO, HTTP, or disk work in paint callbacks."""
from datetime import timedelta
import time
from PySide6.QtCore import Qt, QRect, QTimer
from PySide6.QtGui import QPainter, QColor, QFont, QFontMetrics, QRawFont, QFontDatabase, QImage
from PySide6.QtWidgets import QWidget
from .config import DEFAULT_APPEARANCE

def choose_font(requested=None):
    families = QFontDatabase.families(QFontDatabase.Japanese)
    sample = "東京名古屋大阪天気取得中日付晴雨戻閉"
    preferred = ["Noto Sans CJK JP", "Noto Sans JP", "IPAexGothic", "IPAGothic", "VL Gothic", "Droid Sans Fallback", "Yu Gothic", "Meiryo", "MS Gothic"]
    ordered = ([requested] if requested in families else []) + preferred + sorted(families)
    for family in dict.fromkeys(ordered):
        if family not in families:
            continue
        raw = QRawFont.fromFont(QFont(family, 24))
        if raw.isValid() and all(raw.supportsCharacter(ord(c)) for c in sample):
            return family
    raise ValueError("No Japanese font is available. Install a Japanese font and restart.")

def format_day(day):
    return f"{day.month}月{day.day}日（{'月火水木金土日'[day.weekday()]}）"

class GateWindow(QWidget):
    def __init__(self, exit_callback, painted_callback, *, demo=False, input_callback=None):
        super().__init__()
        self.demo=demo
        self.input_callback=input_callback
        self.setWindowTitle("PresenceGate - DEMO" if demo else "PresenceGate")
        if not demo:
            self.setCursor(Qt.BlankCursor)
        self.resize(600, 1024)
        self.exit_callback, self.painted_callback = exit_callback, painted_callback
        self.appearance = DEFAULT_APPEARANCE
        self.family = ""
        self.machine = None
        self.image = QImage()
        self.paint_id = None
        self.problem = ""
        self.warning = ""
        self.error_text = ""
        self.setFocusPolicy(Qt.StrongFocus)
        self.repaint_timer = QTimer(self)
        self.repaint_timer.timeout.connect(self.update)
        self.repaint_timer.start(100)

    def configure(self, config):
        family = choose_font(config.appearance.get("font_family"))
        self.appearance = config.appearance
        self.family = family
        return family

    def set_frame(self, image, ident, first=False):
        self.image = image
        if first:
            self.paint_id = ident
        self.update()

    def clear_media(self):
        self.image = QImage()
        self.paint_id = None
        self.update()

    def closeEvent(self, event):
        event.ignore()
        self.exit_callback(0)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self.exit_callback(0)
        elif self.demo and self.input_callback:
            if event.key() in (Qt.Key_Return,Qt.Key_Enter):
                if not event.isAutoRepeat():
                    self.input_callback({"kind":"pressed","at":time.monotonic()})
                event.accept()
            elif event.key() in (Qt.Key_Left,Qt.Key_Up,Qt.Key_Right,Qt.Key_Down):
                delta=-1 if event.key() in (Qt.Key_Left,Qt.Key_Up) else 1
                self.input_callback({"kind":"rotate","delta":delta,"at":time.monotonic()})
                event.accept()
            else:
                event.ignore()
        else:
            event.ignore()

    def draw_text(self, painter, rect, text, role="guide", color="text", shrink=False, scroll=False):
        if self.demo:
            for original,replacement in {
                "スイッチを押して開始":"Enterキーで開始",
                "回して場所を選択":"方向キーで場所を選択",
                "回して日付を選択":"方向キーで日付を選択",
                "押して決定":"Enterで決定",
                "スイッチを押すと終了":"Enterキーで終了",
                "スイッチを押すと待機へ戻ります":"Enterキーで待機へ戻ります",
                "ドア動作中です。お待ちください":"ドア動作を模擬しています",
                "天気を取得しています":"天気を取得しています",
            }.items():
                text=text.replace(original,replacement)
        size = self.appearance["font_sizes"][role]
        flags = Qt.TextWordWrap | Qt.AlignHCenter | Qt.AlignVCenter
        if scroll:
            flags = Qt.TextWordWrap | Qt.AlignLeft | Qt.AlignTop
        font = QFont(self.family)
        font.setPixelSize(size)
        metrics = QFontMetrics(font)
        bound = metrics.boundingRect(QRect(0,0,rect.width(),100000),flags,text)
        if shrink:
            while size > 8 and (bound.height() > rect.height() or
                               any(metrics.horizontalAdvance(word) > rect.width() for word in text.split())):
                size -= 1
                font.setPixelSize(size)
                metrics = QFontMetrics(font)
                bound = metrics.boundingRect(QRect(0,0,rect.width(),100000),flags,text)
        painter.save()
        painter.setClipRect(rect)
        painter.setFont(font)
        painter.setPen(QColor(self.appearance["colors"][color]))
        if scroll and bound.height() > rect.height():
            distance = bound.height() - rect.height()
            # Ping-pong scroll of details only. Guides stay fixed.
            phase = (time.monotonic() * 24) % (2 * (distance + 80))
            offset = min(distance, max(0, phase if phase <= distance+80 else 2*(distance+80)-phase))
            target = QRect(rect.x(),rect.y()-int(offset),rect.width(),bound.height())
        else:
            target = rect
        painter.drawText(target, flags, text)
        painter.restore()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.scale(self.width()/600, self.height()/1024)
        painter.fillRect(QRect(0,0,600,1024),QColor(self.appearance["colors"]["background"]))
        m = self.machine
        busy = bool(m and m.moving)
        video = not self.image.isNull() and m and m.mode in ("loading","video")
        if video:
            painter.drawImage(QRect(0,0,600,1024),self.image)
            overlay = self.appearance["overlay"]
            color = QColor(self.appearance["colors"]["overlay"])
            color.setAlphaF(overlay["opacity"])
            top = overlay["top_height"]
            bottom = overlay["bottom_height"]
            painter.fillRect(QRect(0,0,600,top),color)
            painter.fillRect(QRect(0,1024-bottom,600,bottom),color)
            location = m.config.locations[m.location].name
            text = f"{location}  {format_day(m.selected_date)}\n{m.weather}"
            self.draw_text(painter,QRect(24,56 if self.warning else 8,552,max(80,top-64 if self.warning else top-16)),
                           text,"video_info",shrink=True)
            guide = "ドア動作中です。お待ちください" if busy else "スイッチを押すと終了"
            self.draw_text(painter,QRect(24,1024-max(80,bottom),552,max(80,bottom)),guide,shrink=True)
        elif self.problem or not m:
            self.draw_text(painter,QRect(24,100,552,140),("Startup error" if "No Japanese font" in self.problem else "起動エラー") if self.problem else "起動しています","selected","error" if self.problem else "text",True)
            self.draw_text(painter,QRect(32,260,536,500),self.problem,"candidate",scroll=True)
            if self.problem:
                self.draw_text(painter,QRect(24,840,552,120),"Press Esc or Ctrl+C to exit" if "No Japanese font" in self.problem else "Esc または Ctrl+C で終了",shrink=True)
        elif m.mode in ("wait","loading","shutdown","done"):
            message = {"wait":"スイッチを押して開始","loading":"天気を取得しています",
                       "shutdown":"終了しています","done":"終了しました"}[m.mode]
            self.draw_text(painter,QRect(24,330,552,200),message,"selected",shrink=True)
            if m.mode == "loading":
                self.draw_text(painter,QRect(24,550,552,170),
                               f"{m.config.locations[m.location].name}\n{format_day(m.selected_date)}","candidate",shrink=True)
        elif m.mode in ("location","date"):
            if m.mode == "location":
                locs=m.config.locations
                selected=locs[m.location].name
                before=locs[(m.location-1)%len(locs)].name if len(locs)>1 else ""
                after=locs[(m.location+1)%len(locs)].name if len(locs)>1 else ""
                guide="回して場所を選択\n押して決定"
            else:
                selected=format_day(m.selected_date)+"\n"+("今日" if not m.day_offset else f"{m.day_offset}日後")
                before=format_day(m.selected_date-timedelta(days=1)) if m.day_offset>0 else ""
                after=format_day(m.selected_date+timedelta(days=1)) if m.day_offset<15 else ""
                guide="回して日付を選択\n押して決定"
            self.draw_text(painter,QRect(24,220,552,130),before,"candidate","secondary",True)
            self.draw_text(painter,QRect(24,380,552,240),selected,"selected",shrink=True)
            self.draw_text(painter,QRect(24,650,552,130),after,"candidate","secondary",True)
            self.draw_text(painter,QRect(24,840,552,140),"ドア動作中です。お待ちください" if busy else guide,shrink=True)
        else:
            self.draw_text(painter,QRect(24,80,552,140),"制御異常" if m.mode=="fault" else "エラー","selected","error",True)
            self.draw_text(painter,QRect(32,250,536,520),m.error,"candidate",scroll=True)
            guide = ("Esc または Ctrl+C で終了" if m.mode=="fault" else
                     "ドア動作中です。お待ちください" if busy else "スイッチを押すと待機へ戻ります")
            self.draw_text(painter,QRect(24,840,552,140),guide,shrink=True)
        if self.warning:
            painter.fillRect(QRect(0,0,600,48),QColor("#000000"))
            self.draw_text(painter,QRect(24,0,552,48),self.warning,"guide","warning",True)
        painter.end()
        if video and self.paint_id is not None:
            ident,self.paint_id = self.paint_id,None
            QTimer.singleShot(0,lambda:self.painted_callback(ident))
