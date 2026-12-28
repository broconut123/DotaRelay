import base64
import io
import os
import re
import subprocess
import tempfile
import time
from pathlib import Path
from PIL import Image, ImageStat
from . import translator

# Offline callouts work even on a fresh installation without a model.
CALLS = dict(line.split('|') for line in """back|назад
go back|отходите
retreat|отступаем
help|помогите
help me|помоги мне
push mid|пушим мид
push top|пушим топ
push bot|пушим бот
defend base|защищаем базу
defend high ground|защищаем хг
go rosh|идём на рошана
roshan|рошан
smoke|смок
buy wards|купи варды
need vision|нужен обзор
ward here|поставь вард здесь
wait|подождите
wait for me|подождите меня
wait for ult|ждём ульт
no mana|нет маны
no buyback|нет выкупа
missing mid|мид ушёл
fight|дерёмся
don't fight|не деритесь
farm|фармим
group up|собираемся
good game|хорошая игра
thanks|спасибо
well played|хорошо сыграно
yes|да
no|нет""".splitlines())
REVERSE = {v:k for k,v in CALLS.items()}

def translate(text, target, offline=False, reply=False):
    if not offline:
        translator._local.reply = reply
        return translator.translate_chat(text, target)
    source = 'ru' if re.search('[а-яё]', text.lower()) else 'en'
    if source == target:
        return text, source
    key = text.lower().strip(' !?.')
    hit = (REVERSE if source == 'ru' else CALLS).get(key)
    if hit and target in ('en','ru'):
        return hit, source
    try:
        from argostranslate.translate import translate as local_translate
        return local_translate(text, source, target), source
    except Exception:
        raise ValueError('No offline model for this phrase') from None

def clean_text(text):
    # Strip only boundary terminators. Embedded line breaks and NULs are unsafe.
    text = text.rstrip('\x00\r\n').removeprefix('\ufeff')
    return text.replace('\u00a0',' ').replace('\u202f',' ')

def check_draft(text, label='Draft'):
    if not text.strip():
        raise ValueError(label+' is empty')
    if text.lstrip().startswith(('/', '!')):
        raise ValueError(label+' looks like a command')
    if len(text.encode()) > 240:
        raise ValueError(label+' exceeds 240 bytes')
    for c in text:
        if not c.isprintable():
            raise ValueError(f'{label} contains unsupported character U+{ord(c):04X}')

def compose(game, translate_fn, autosend):
    source = clean_text(game.copy())
    check_draft(source)
    # A second copy reduces the risk of translating an unrelated clipboard change.
    if clean_text(game.copy()) != source:
        raise ValueError('Draft changed')
    result, lang = translate_fn(source.strip())
    result = clean_text(result).strip(' ')
    check_draft(result,'Translation')
    if lang == '?' or result.casefold() == source.strip().casefold():
        raise ValueError('Translation unchanged')
    if clean_text(game.copy()) != source:
        raise ValueError('Draft changed')
    game.paste(result)
    if autosend:
        if clean_text(game.copy()) != result:
            raise ValueError('Check the draft in chat')
        game.press('Return')
    return result

def portraits(focused):
    if not focused():
        return {}
    with tempfile.TemporaryDirectory(dir=os.environ.get('XDG_RUNTIME_DIR')) as tmp:
        path = Path(tmp)/'frame.png'
        subprocess.run(['spectacle','-i','-b','-n','-a','-e','-S','-o',str(path)],
                       timeout=4, check=True, stderr=subprocess.DEVNULL)
        if not focused():
            return {}
        result = {}
        with Image.open(path) as frame:
            w,h = frame.size
            scale = h/1080
            for i in range(10):
                mid = w/2 + ((-386 if i<5 else 137) + 62*(i%5))*scale
                tile = frame.crop(tuple(map(round,(mid-28*scale,5*scale,mid+28*scale,39*scale))))
                stat = ImageStat.Stat(tile.convert('L'))
                if stat.mean[0] > 18 and stat.stddev[0] > 14:
                    buf = io.BytesIO()
                    tile.resize((42,26)).save(buf,'PNG')
                    result[i] = base64.b64encode(buf.getvalue()).decode()
        return result
