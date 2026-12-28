import json
import unittest
from unittest.mock import Mock, patch
import urllib.request
from app.gsi import GSIServer
from app.engine import compose,translate
from app.bridge import Game

class Relay(unittest.TestCase):
    def test_gsi(self):
        seen = []
        server = GSIServer(0,seen.append)
        server.start()
        self.addCleanup(server.stop)
        base = dict(event_type='chat_message',player_id=1,channel_type=11,message='back',game_time=0)
        events = [base,base,dict(base,player_id=2),dict(base,channel_type=12)]
        for match in (1,2):
            body = json.dumps(dict(map={'matchid':match},events=events)).encode()
            with urllib.request.urlopen(f'http://127.0.0.1:{server._srv.server_port}/',body,timeout=2) as response:
                self.assertEqual(response.status,200)
                response.read()
        self.assertEqual(len(seen),6)

    def test_local(self):
        with patch('app.translator.translate_chat',side_effect=AssertionError):
            self.assertEqual(translate('Защищаем базу','en',True),('defend base','ru'))
            self.assertEqual(translate('Back!','ru',True),('назад','en'))
            with self.assertRaises(ValueError):
                translate('unrecognized phrase','ru',True)

    def test_draft(self):
        for sequence,send,valid in [
                (['back','back','back','назад'],True,True),
                (['back','back','back'],False,True),
                (['back','cancelled'],True,False),
                (['back','back','back','other'],True,False),
                (['/test'],True,False),(['!test'],True,False),(['go\nnow'],True,False)]:
            game = Mock()
            game.copy.side_effect = sequence
            with self.subTest(sequence=sequence):
                fn = lambda t: translate(t,'ru',True)
                if valid:
                    self.assertEqual(compose(game,fn,send),'назад')
                else:
                    with self.assertRaises(ValueError):
                        compose(game,fn,send)
                self.assertEqual(game.press.called,valid and send)

    def test_clipboard_race(self):
        game, provider = Mock(), Mock()
        game.copy.side_effect = ['different text','back']
        with self.assertRaises(ValueError):
            compose(game,provider,False)
        provider.assert_not_called()

    def test_provider_fallback(self):
        from app import translator
        failed = Mock(side_effect=TimeoutError)
        success = Mock(return_value=('defend base','ru'))
        with patch.object(translator,'PROVIDERS',[('first',failed),('second',success)]), \
             patch.object(translator,'_cache',{}), patch.object(translator,'_cooldown',{}), \
             self.assertLogs('app.translator',level='WARNING'):
            for _ in range(2):
                self.assertEqual(translator.translate('защищаем базу','en'),('defend base','ru'))
            self.assertEqual(success.call_count,1)

    def test_focus_roundtrip(self):
        bridge = Mock(uid='id',generation=1,enabled=True)
        game = Game(bridge,'id')
        bridge.generation += 2
        with self.assertRaises(ValueError):
            game.press('Return')
        bridge.request.assert_not_called()

    def test_preserve_new_clipboard(self):
        game = Game(Mock(generation=1),'id')
        game.original,game.owned = 'old','ours'
        game.clip = Mock(return_value='new')
        game.restore()
        game.clip.assert_called_once_with()

    def test_wayland_terminators(self):
        game = Mock()
        game.copy.side_effect = ['Luna is mid\x00','Luna is mid\r\n','Luna is mid','Луна в центре\x00']
        provider = Mock(return_value=('Луна\u00a0в центре\x00','en'))
        self.assertEqual(compose(game,provider,True),'Луна в центре')
        provider.assert_called_once_with('Luna is mid')
        game.paste.assert_called_once_with('Луна в центре')

    def test_invalid_characters(self):
        for draft in ('go\x00now','go\rnow','go\nnow','\ufeff/command'):
            game = Mock()
            game.copy.return_value = draft
            with self.assertRaisesRegex(ValueError,'Draft'):
                compose(game,Mock(),True)
            game.paste.assert_not_called()
        game.copy.return_value = 'back'
        with self.assertRaisesRegex(ValueError,'Translation is empty'):
            compose(game,lambda t: ('','en'),True)

    def test_image_restore(self):
        game = Game(Mock(generation=1),'id')
        game.original,game.owned = b'png bytes','ours'
        game.clip = Mock(return_value='ours')
        with patch('app.bridge.subprocess.run') as run:
            game.restore()
            self.assertEqual(run.call_args.args[0],['wl-copy','-t','image/png'])
            self.assertEqual(run.call_args.kwargs['input'],game.original)
