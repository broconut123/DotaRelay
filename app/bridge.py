"""One KDE process, serialized request/reply traffic, and asynchronous focus events."""
import queue
import secrets
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from PySide6.QtCore import QObject, Signal, QTimer
from .config import ROOT
from .engine import compose, clean_text

class Bridge(QObject):
    status = Signal(str)
    trigger = Signal(str)
    focus = Signal(str)
    lost = Signal()
    result = Signal(str)
    finished = Signal()

    def __init__(self):
        super().__init__()
        self.uid = ''
        self.generation = 0
        self.enabled = self.closed = self.busy = False
        self.proc = None
        self.lock = threading.Lock()
        self.serial = threading.Lock()
        self.worker = ThreadPoolExecutor(1)
        self.lost.connect(self.recover)
        self.finished.connect(self.unlock)
        self.failures = 0

    def start(self):
        if self.closed:
            return
        try:
            self.proc = subprocess.Popen([str(ROOT/'relay-kde')], text=True,
                                         stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        except OSError:
            self.recover()
            return
        self.answers = queue.Queue()
        threading.Thread(target=self.read, args=(self.proc,self.answers), daemon=True).start()
        self.configure(self.enabled)

    def recover(self):
        if not self.closed:
            self.failures += 1
            self.status.emit('Reconnecting KDE helper')
            QTimer.singleShot(min(15000,500*2**min(self.failures,5)),self.start)

    def read(self, proc, answers):
        for line in proc.stdout:
            kind, _, data = line.strip().partition(' ')
            if kind == 'focus':
                self.uid = data
                self.generation += 1
                self.focus.emit(data)
            elif kind == 'trigger':
                self.trigger.emit(data)
            elif kind in ('status','ok','cancel'):
                answers.put(line.strip())
            elif kind == 'ready':
                self.failures = 0
                self.status.emit('KDE connected')
            else:
                self.status.emit('Shortcut unavailable' if kind=='failed' else 'KDE unavailable')
        self.uid = ''
        self.generation += 1
        answers.put('cancel')
        self.lost.emit()

    def send(self, line):
        with self.lock:
            if not self.proc or self.proc.poll() is not None:
                return False
            try:
                self.proc.stdin.write(line+'\n')
                self.proc.stdin.flush()
                return True
            except (OSError,ValueError):
                return False

    def request(self,line):
        with self.serial:
            answers = self.answers
            proc = self.proc
            if self.send(line):
                try:
                    return answers.get(timeout=.8)
                except queue.Empty:
                    if proc.poll() is None:
                        proc.terminate()
            raise ValueError('KDE helper disconnected')

    def configure(self, enabled):
        self.enabled = enabled
        self.generation += 1
        self.send('config Ctrl+Return Ctrl+F8' if enabled else 'config')

    def reply(self,uid,fn,autosend):
        if self.busy or not self.enabled or not uid or uid!=self.uid:
            return
        self.busy = True
        self.worker.submit(self.run,Game(self,uid),fn,autosend)

    def run(self,game,fn,autosend):
        try:
            text = compose(game,fn,autosend)
            self.result.emit(('Sent · ' if autosend else 'Draft · ')+text)
        except ValueError as exc:
            self.result.emit(str(exc) if type(exc) is ValueError else 'Translation unavailable')
        except Exception:
            self.result.emit('Translation unavailable · check draft')
        finally:
            try:
                game.restore()
            finally:
                self.finished.emit()

    def unlock(self):
        self.busy = False

    def close(self):
        self.closed = True
        self.generation += 1
        self.worker.shutdown(wait=False,cancel_futures=True)
        if self.proc and self.proc.poll() is None:
            self.proc.stdin.close()
            try:
                self.proc.wait(timeout=1)
            except subprocess.TimeoutExpired:
                self.proc.terminate()

class Game:
    def __init__(self,bridge,uid):
        self.bridge, self.uid = bridge, uid
        self.generation = bridge.generation
        self.deadline = time.monotonic()+8
        self.original = self.owned = None

    def check(self):
        if (self.generation!=self.bridge.generation or self.uid!=self.bridge.uid or
                time.monotonic()>self.deadline or not self.bridge.enabled):
            raise ValueError('Draft cancelled · focus or timing changed')

    def press(self,key):
        self.check()
        if self.bridge.request(key+' '+self.uid)!='ok':
            raise ValueError('Dota lost focus')

    @staticmethod
    def clip(text=None):
        get = text is None
        args = ['wl-paste','-n','-t','text'] if get else ['wl-copy','-t','text/plain;charset=utf-8']
        r = subprocess.run(args,input=None if get else text.encode(),timeout=1,
                           stdout=subprocess.PIPE if get else subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL,check=True)
        if get:
            return r.stdout.decode()

    def put(self,value):
        self.check()
        self.clip(value)
        self.owned = value
        if self.clip()!=value:
            raise ValueError('Clipboard changed')

    def copy(self):
        self.check()
        if self.owned is None:
            try:
                self.original = self.clip()
            except subprocess.CalledProcessError:
                types = subprocess.run(['wl-paste','-l'],capture_output=True,timeout=1)
                if b'image/png' in types.stdout.splitlines():
                    self.original = subprocess.run(
                        ['wl-paste','-n','-t','image/png'],capture_output=True,
                        timeout=2,check=True).stdout
                elif types.stdout:
                    raise ValueError('Clipboard contains non-text data')
        elif self.clip()!=self.owned:
            raise ValueError('Clipboard changed')
        marker = secrets.token_hex(16)
        self.put(marker)
        self.press('a')
        self.press('c')
        for wait in (.015,.025,.04,.07,.12,.2,.3):
            time.sleep(wait)
            self.check()
            try:
                value = self.clip()
            except subprocess.CalledProcessError:
                continue
            if clean_text(value)!=marker:
                self.owned = value
                if clean_text(value).strip():
                    return value
        raise ValueError('No chat text copied')

    def paste(self,text):
        self.put(text)
        self.press('a')
        if self.clip()!=text:
            raise ValueError('Clipboard changed')
        self.press('v')
        time.sleep(.15)

    def restore(self):
        try:
            if self.owned is not None and self.clip()==self.owned:
                if self.original is None:
                    subprocess.run(['wl-copy','--clear'],timeout=1)
                elif isinstance(self.original,bytes):
                    subprocess.run(['wl-copy','-t','image/png'],input=self.original,
                                   stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                                   timeout=2,check=True)
                else:
                    self.clip(self.original)
        except (OSError,subprocess.SubprocessError,UnicodeError):
            pass
