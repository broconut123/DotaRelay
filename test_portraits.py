import base64
import io
import os
import tempfile
import time
import unittest
from unittest.mock import patch
from PIL import Image
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
from app.main import QApplication,Window,ChatMessage,QLabel,Qt
from pathlib import Path

class PortraitTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])
        buf=io.BytesIO()
        Image.new('RGB',(42,26),'#fa0183').save(buf,'PNG')
        cls.icon=base64.b64encode(buf.getvalue()).decode()

    def test_late_and_cached(self):
        with tempfile.TemporaryDirectory() as tmp, patch('app.main.DATA',Path(tmp)), patch('app.main.Bridge.start'), patch('app.main.Bridge.send') as send:
            w=Window(True)
            self.addCleanup(w.close)
            w.fields['portraits'].setChecked(True)
            w.bridge.uid='test'
            w.match='123'
            def message(pid):
                w.pending+=1
                w.show_message((ChatMessage('назад',pid,'team','123'),'back','ru',w.cfg,time.monotonic()))
            message(0)
            message(1)
            w.store_icons((w.icon_epoch,{0:self.icon,1:self.icon},''))
            self.assertEqual(w.feed.toHtml().count('<img'),2)
            message(0)
            self.assertEqual(w.feed.toHtml().count('<img'),3)
            body=base64.b64decode(send.call_args.args[0].split()[-1]).decode()
            self.assertEqual(body.count('<img'),3)
            hud=QLabel()
            hud.setTextFormat(Qt.RichText)
            hud.setText(body)
            hud.adjustSize()
            pixels=hud.grab().toImage()
            self.assertTrue(any(pixels.pixelColor(x,y).name()=='#fa0183' for y in range(pixels.height()) for x in range(pixels.width())))
            w.reset_icons()
            w.store_icons((w.icon_epoch-1,{0:self.icon},''))
            self.assertFalse(w.icons)
