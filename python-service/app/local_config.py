"""Read optional local configuration without printing secrets or overriding environment."""
import os
from pathlib import Path


def load_local_config():
    path = Path(__file__).resolve().parents[1] / '.env'
    if path.is_file():
        for line in path.read_text(encoding='utf-8').splitlines():
            name, separator, value = line.strip().partition('=')
            if separator and name.startswith('AGENT_'):
                os.environ.setdefault(name, value.strip())
