"""Paths and host-only configuration shared by the delivery executors."""
import json
import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[4]
LOCAL_CONFIG = PROJECT_ROOT / '.local/zentao-project.json'
DEFAULT_CONFIG = LOCAL_CONFIG if LOCAL_CONFIG.is_file() else PROJECT_ROOT / '.agents/zentao-project.json'
CONFIG_PATH = Path(os.environ.get('ZENTAO_DELIVERY_CONFIG') or DEFAULT_CONFIG).resolve()
LOCAL_DIRECTORY = CONFIG_PATH.parent.parent / '.local'
DATABASE_PATH = Path(os.environ.get('ZENTAO_DELIVERY_DATABASE') or
                     LOCAL_DIRECTORY / 'zentao-delivery-v2/workflow.sqlite3').resolve()


def private_credentials(config):
    if 'credentials' not in config:
        return None
    credentials = config['credentials']
    if not isinstance(credentials, dict):
        raise ValueError('credentials must be a configuration object')
    return credentials


def read_credentials(config_path=None):
    path = config_path or CONFIG_PATH
    if not path.is_file():
        return None
    return private_credentials(json.loads(path.read_text(encoding='utf-8-sig')))
