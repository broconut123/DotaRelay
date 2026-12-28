import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = Path(os.getenv('XDG_DATA_HOME', Path.home()/'.local/share'))/'DotaRelay'
USER_GLOSSARY_PATH = DATA/'glossary.json'

def resource_path(name):
    return ROOT/name
