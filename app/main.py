import base64
import html
import json
import sqlite3
import sys
import time
from collections import Counter, deque
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QIcon, QTextCursor
from PySide6.QtWidgets import (QApplication, QWidget, QLabel, QPushButton, QComboBox,
    QCheckBox, QSpinBox, QVBoxLayout, QHBoxLayout, QFrame, QTextBrowser, QLineEdit)
from .config import ROOT, DATA
from .bridge import Bridge
from .engine import translate, portraits
from .gsi import GSIServer, ChatMessage

STYLE = """
QWidget {background:#10161e;color:#e4ebf2;font:10.5pt "Noto Sans";}
QLabel {background:transparent;}
QLabel#title {font:700 20pt "Noto Sans";}
QLabel#hint {color:#a7b7c9;font-size:9.5pt;}
QLabel#section {color:#67dfc0;font:bold 9pt "Noto Sans";letter-spacing:1px;}
QFrame#panel, QTextBrowser {background:#19232f;border:1px solid #2a3949;border-radius:12px;}
QCheckBox {background:transparent;spacing:9px;padding:3px;}
QComboBox,QSpinBox,QLineEdit,QPushButton {background:#233344;border:1px solid #344961;
border-radius:7px;padding:7px 10px;}
QPushButton:hover {background:#30455a;}
QPushButton#primary {color:#10231f;background:#6be1c2;font-weight:bold;}
QPushButton#primary:hover {background:#8fead1;}
QTextBrowser {padding:12px;font-size:11pt;}
QCheckBox::indicator {width:14px;height:14px;border:1px solid #71869b;border-radius:4px;background:#10161e;}
QCheckBox::indicator:checked {background:#6be1c2;border:3px solid #365e5d;width:10px;height:10px;}
"""
LANG = {'en':'English','ru':'Russian','es':'Spanish','de':'German','fr':'French',
        'pt':'Portuguese','uk':'Ukrainian','zh-CN':'Chinese','tr':'Turkish','pl':'Polish'}
def label(text,kind=''):
    item = QLabel(text)
    item.setObjectName(kind)
    item.setWordWrap(True)
    return item

def button(text,fn,primary=False):
    obj = QPushButton(text)
    if primary:
        obj.setObjectName('primary')
    obj.clicked.connect(fn)
    return obj

def row(layout,*items):
    line = QHBoxLayout()
    for widget in items:
        if widget is None:
            line.addStretch()
        else:
            line.addWidget(widget)
    layout.addLayout(line)

class Window(QWidget):
    message = Signal(object)
    translated = Signal(object)
    captured = Signal(object)
    previewed = Signal(str)

    def __init__(self,preview=False):
        super().__init__()
        self.setWindowTitle('DotaRelay')
        self.resize(940,650)
        self.setMinimumWidth(800)
        self.preview = preview
        DATA.mkdir(parents=True,exist_ok=True)
        self.path = DATA/'settings.json'
        try:
            self.cfg = json.loads(self.path.read_text())
        except (OSError, ValueError):
            self.cfg = {}
        self.fields = {}
        self.db = None
        self.bridge = Bridge()
        self.server = GSIServer(53123,self.message.emit)
        self.live = False
        self.pool = ThreadPoolExecutor(2)
        self.camera = ThreadPoolExecutor(1)
        self.pending = 0
        self.icons = {}
        self.icon_epoch = 0
        self.pending_icons = deque(maxlen=100)
        self.capture_at = 0
        self.capturing = False
        self.match = None
        self.votes = Counter()
        self.lines = deque(maxlen=4)
        self.timer = QTimer(self,singleShot=True)
        self.timer.timeout.connect(self.draw)
        self.setup()
        self.message.connect(self.incoming)
        self.translated.connect(self.show_message)
        self.captured.connect(self.store_icons)
        self.previewed.connect(self.test_result)
        self.bridge.trigger.connect(self.reply)
        self.bridge.result.connect(self.feedback)
        self.bridge.focus.connect(self.focused)
        self.bridge.status.connect(self.kde.setText)
        self.bridge.start()
        self.connect_game()
        self.health = QTimer(self,interval=3000)
        self.health.timeout.connect(self.refresh)
        self.health.start()

    def setup(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24,20,24,20)
        layout.setSpacing(14)
        self.state = label('Starting','section')
        self.kde = label('Starting KDE','hint')
        self.retry = button('Connect',self.connect_game)
        row(layout,label('DotaRelay','title'),None,self.kde,self.state,self.retry)
        body = QHBoxLayout()
        body.setSpacing(20)
        layout.addLayout(body,1)
        column = QVBoxLayout()
        body.addLayout(column,1)
        self.stats = label('Waiting for chat','hint')
        row(column,label('MATCH CHAT','section'),None,self.stats)
        self.feed = QTextBrowser()
        self.feed.document().setMaximumBlockCount(400)
        self.feed.setPlaceholderText('Translated messages will appear here.\n\nUse the sample below to preview the overlay.')
        column.addWidget(self.feed,1)
        self.sample = QLineEdit('Защищаем базу')
        self.sample.setMaxLength(240)
        self.sample.returnPressed.connect(self.test)
        self.test_btn = button('Translate sample',self.test,True)
        row(column,self.sample,self.test_btn)
        self.note = label('Samples stay out of Dota chat.','hint')
        column.addWidget(self.note)
        row(column,button('Preview overlay',self.preview_overlay),button('History',self.history),
            button('Clear view',self.clear_view),None)
        panel = QFrame()
        panel.setObjectName('panel')
        panel.setFixedWidth(312)
        body.addWidget(panel)
        box = QVBoxLayout(panel)
        box.setContentsMargins(17,16,17,16)
        box.setSpacing(8)
        def check(key,title,default):
            item = QCheckBox(title)
            item.setChecked(self.cfg.get(key,default))
            self.fields[key] = item
            item.toggled.connect(self.changed)
            box.addWidget(item)
        def lang(key,title,default):
            item = QComboBox()
            if key=='out':
                item.addItem('Team language','auto')
            for code,name in LANG.items():
                item.addItem(name,code)
            item.setCurrentIndex(max(0,item.findData(self.cfg.get(key,default))))
            self.fields[key] = item
            item.currentIndexChanged.connect(self.changed)
            row(box,label(title),None,item)
        box.addWidget(label('TRANSLATION','section'))
        lang('in','Read in','en')
        lang('out','Reply in','auto')
        check('offline','Offline only · EN / RU',False)
        self.privacy = label('','hint')
        box.addWidget(self.privacy)
        check('history','Save local history',False)
        box.addWidget(label('IN GAME','section'))
        check('draft','Ctrl+Enter or Ctrl+F8',True)
        check('send','Send after verification',False)
        box.addWidget(label('Open team or all chat, type a draft, then tap either shortcut.','hint'))
        check('hud','Show overlay',True)
        check('portraits','Capture hero portraits',False)
        def spin(key,default,low,high):
            item = QSpinBox()
            item.setRange(low,high)
            item.setValue(self.cfg.get(key,default))
            self.fields[key] = item
            item.valueChanged.connect(self.changed)
            return item
        self.icon_status = label('','hint')
        box.addWidget(self.icon_status)
        row(box,label('X %'),spin('x',30,0,100),None,label('Y %'),spin('y',55,0,100))
        row(box,label('Text pt'),spin('font',13,9,26),None,label('Sec'),spin('secs',8,2,30))
        box.addStretch()
        self.changed()

    def changed(self,*_):
        old = self.cfg
        self.cfg = {k:(w.isChecked() if isinstance(w,QCheckBox) else
                       w.currentData() if isinstance(w,QComboBox) else w.value())
                    for k,w in self.fields.items()}
        if self.cfg['offline']:
            self.privacy.setText('Local callouts or installed Argos models. No online fallback.')
        else:
            self.privacy.setText('Online chat and samples go to Google, with MyMemory as fallback.')
        if not self.preview and old!=self.cfg:
            temp = self.path.with_suffix('.tmp')
            temp.write_text(json.dumps(self.cfg,indent=2))
            temp.replace(self.path)
        if old != self.cfg:
            self.bridge.configure(self.live and self.cfg['draft'])
        if not self.cfg['hud']:
            self.lines.clear()
            self.bridge.send('hide')
        self.icon_status.setVisible(self.cfg['portraits'])
        if not self.cfg['portraits'] and old.get('portraits'):
            self.reset_icons()
        elif not old.get('portraits') or not self.icon_status.text():
            self.icon_status.setText('Waiting for in-game chat')

    def connect_game(self):
        if not self.preview and not self.live:
            try:
                self.server.start()
                self.live = True
            except OSError:
                self.note.setText('Port 53123 is busy. Close the other translator and click Connect.')
        self.bridge.configure(self.live and self.cfg['draft'])
        if self.live:
            self.note.setText('Samples stay out of Dota chat.')
        self.retry.setVisible(not self.live and not self.preview)
        self.refresh()

    def refresh(self):
        self.state.setText('PREVIEW' if not self.live else 'CONNECTED' if self.server.connected else 'LISTENING')

    def focused(self,uid):
        if not uid:
            self.lines.clear()
            self.bridge.send('hide')

    def incoming(self,msg):
        if self.pending >= 16:
            self.stats.setText('Queue full · message skipped')
            return
        if not any(c.isalpha() for c in msg.text) or len(msg.text)>512:
            return
        if self.match!=msg.match_id:
            self.reset_icons()
            self.votes.clear()
            self.match = msg.match_id
            self.capture_at = 0
        uid = self.bridge.uid
        now = time.monotonic()
        self.pending += 1
        self.pool.submit(self.process,msg,self.cfg,now)
        if self.cfg['portraits'] and msg.player_id is not None:
            if not uid:
                self.icon_status.setText('Focus Dota to capture portraits')
            elif not self.capturing and now>=self.capture_at and msg.player_id not in self.icons:
                self.capturing = True
                self.icon_status.setText('Capturing top bar…')
                self.camera.submit(self.capture,uid,self.icon_epoch)

    def clear_view(self):
        self.pending_icons.clear()
        self.feed.clear()

    def reset_icons(self):
        self.icon_epoch += 1
        self.icons.clear()
        self.pending_icons.clear()
        self.capture_at = 0
        self.lines.clear()
        self.draw()

    def capture(self,uid,epoch):
        error = 'No usable portraits · check the top bar'
        try:
            icons = portraits(lambda: self.bridge.uid==uid and self.icon_epoch==epoch)
            if self.bridge.uid!=uid:
                error = 'Focus changed · retry on next chat'
        except Exception as exc:
            icons = {}
            error = 'Capture failed · '+type(exc).__name__
        self.captured.emit((epoch,icons,error))

    def portrait_html(self,pid):
        icon = self.icons.get(pid)
        if not icon:
            return ''
        return f'<img width="42" height="26" src="data:image/png;base64,{icon}"> &nbsp;'

    def store_icons(self,data):
        self.capturing = False
        epoch,icons,error = data
        if not self.cfg['portraits'] or epoch!=self.icon_epoch:
            return
        self.capture_at = time.monotonic() + (15 if icons else 3)
        if not icons:
            self.icon_status.setText(error)
            return
        self.icons.update(icons)
        self.icon_status.setText(f'{len(self.icons)} of 10 portraits ready')
        pending = deque(maxlen=100)
        for block,pid in self.pending_icons:
            if not block.isValid():
                continue
            image = self.portrait_html(pid)
            if image:
                QTextCursor(block).insertHtml(image)
            else:
                pending.append((block,pid))
        self.pending_icons = pending
        if self.lines:
            self.draw()

    def process(self,msg,cfg,start):
        try:
            out,src = translate(msg.text,cfg['in'],cfg['offline'])
        except Exception:
            out,src = msg.text,'?'
        self.translated.emit((msg,out,src,cfg,start))

    def show_message(self,data):
        self.pending -= 1
        msg,out,src,cfg,start = data
        if msg.match_id!=self.match:
            return
        ms = round((time.monotonic()-start)*1000)
        self.stats.setText(f'{ms} ms  ·  {self.pending} queued')
        if src==cfg['in']:
            return
        if src in LANG:
            self.votes[src]+=1
        who = f'{msg.channel.upper()}  {msg.player_id+1 if msg.player_id is not None else "?"}'
        if src=='?':
            who += ' · original'
        badge = f'<b style="color:{msg.color}">{who}</b>'
        safe = html.escape(out)
        image = self.portrait_html(msg.player_id)
        self.feed.append(f'<p>{image}{badge} &nbsp; {safe}<br><span style="color:#91a5ba">{html.escape(msg.text)}</span></p>')
        if not image and self.cfg['portraits'] and msg.player_id is not None:
            self.pending_icons.append((self.feed.document().lastBlock(),msg.player_id))
        if self.bridge.uid and ms<10000:
            self.push(badge+' &nbsp; '+safe,pid=msg.player_id)
        if cfg['history'] and self.cfg['history']:
            try:
                with self.database() as db:
                    db.execute('INSERT INTO chat VALUES(?,?,?,?,?)',
                               (datetime.now().isoformat(timespec='seconds'),self.match,who,msg.text,out))
            except sqlite3.Error:
                self.note.setText('Could not save local history.')

    def database(self):
        if self.db is None:
            self.db = sqlite3.connect(DATA/'history.db',timeout=.2)
            self.db.execute('CREATE TABLE IF NOT EXISTS chat(ts,match,player,original,translation)')
        return self.db

    def history(self):
        self.pending_icons.clear()
        rows = self.database().execute('SELECT ts,player,translation FROM chat ORDER BY rowid DESC LIMIT 100').fetchall()
        self.feed.setPlainText('\n\n'.join('   '.join(r) for r in reversed(rows)) or 'No saved messages.')

    def reply(self,uid):
        target = self.cfg['out']
        if target=='auto':
            target = self.votes.most_common(1)[0][0] if self.votes else 'ru'
        offline = self.cfg['offline']
        self.bridge.reply(uid,lambda text:translate(text,target,offline,True),self.cfg['send'])

    def feedback(self,text):
        self.note.setTextFormat(Qt.PlainText)
        self.note.setText(text)
        if self.bridge.uid:
            self.push(html.escape(text))

    def push(self,line,preview=False,pid=None):
        if not preview and not self.cfg['hud']:
            return
        self.lines.append((time.monotonic()+self.cfg['secs'],line,'preview' if preview else self.bridge.uid,pid))
        self.draw()

    def draw(self):
        now = time.monotonic()
        while self.lines and self.lines[0][0]<=now:
            self.lines.popleft()
        if not self.lines:
            self.bridge.send('hide')
            return
        body = '<br>'.join(self.portrait_html(item[3])+item[1] for item in self.lines)
        payload = base64.b64encode(body.encode()).decode()
        c = self.cfg
        self.bridge.send(f"hud {self.lines[-1][2]} {c['x']} {c['y']} {c['font']} {payload}")
        self.timer.start(max(1,int((self.lines[0][0]-now)*1000)+1))

    def preview_overlay(self):
        pid = next(iter(self.icons),1)
        self.push(f'<b style="color:#66ffbf">TEAM {pid+1}</b> &nbsp; Defend base',True,pid)

    def test(self):
        text = self.sample.text().strip()
        if text and self.test_btn.isEnabled():
            self.test_btn.setEnabled(False)
            self.pool.submit(self.try_sample,text,self.cfg)

    def try_sample(self,text,cfg):
        try:
            value = translate(text,cfg['in'],cfg['offline'])[0]
        except Exception:
            value = 'No translation available'
        self.previewed.emit(value)

    def test_result(self,value):
        self.test_btn.setEnabled(True)
        self.feed.append('<b style="color:#67dfc0">SAMPLE</b> &nbsp; '+html.escape(value))

    def closeEvent(self,event):
        self.health.stop()
        self.bridge.close()
        self.server.stop()
        for pool in (self.pool,self.camera):
            pool.shutdown(wait=False,cancel_futures=True)
        if self.db:
            self.db.close()
        event.accept()

if __name__=='__main__':
    app = QApplication(sys.argv)
    app.setDesktopFileName('dotarelay')
    app.setWindowIcon(QIcon(str(ROOT/'icon.png')))
    app.setStyle('Fusion')
    app.setStyleSheet(STYLE)
    window = Window('--preview' in sys.argv)
    window.show()
    sys.exit(app.exec())
