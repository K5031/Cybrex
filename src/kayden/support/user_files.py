"""Bundled user file locations shared by modules and application bootstrap."""

import os
import shutil
from importlib.resources import files
from pathlib import Path


CONFIG_HOME = os.environ.get("XDG_CONFIG_HOME", os.path.expanduser("~/.config"))
CONFIG_DIR = os.path.join(CONFIG_HOME, "kayden")
CONFIG_PATH = os.path.join(CONFIG_DIR, "config.toml")
SYSTEM_PROMPT_PATH = os.path.join(CONFIG_DIR, "system_prompt.txt")
CHATGPT_AUTH_PATH = os.path.join(CONFIG_DIR, "chatgpt.json")

DATA_HOME = os.environ.get("XDG_DATA_HOME", os.path.expanduser("~/.local/share"))
DATA_DIR = os.environ.get("KAYDEN_DATA_DIR", os.path.join(DATA_HOME, "kayden"))
CONTINUITY_PATH = os.path.join(DATA_DIR, "continuity.sqlite3")

_PACKAGE_ROOT = Path(__file__).resolve().parents[3]
PROJECT_ROOT = str(_PACKAGE_ROOT)
if (_PACKAGE_ROOT / "pyproject.toml").is_file():
    BASE_DIR = PROJECT_ROOT
else:
    BASE_DIR = os.path.join(DATA_HOME, "kayden")

RESOURCES = files("kayden.resources")
DEFAULT_CONFIG = RESOURCES.joinpath("config.example.toml")
DEFAULT_PROMPT = RESOURCES.joinpath("default_prompt.txt")


def resolve_model_path(filename: str) -> str:
    return os.path.join(BASE_DIR, "models", filename)


def ensure_config(config_dir=CONFIG_DIR, config_path=CONFIG_PATH,
                  prompt_path=SYSTEM_PROMPT_PATH):
    os.makedirs(config_dir, exist_ok=True)
    if not os.path.exists(config_path):
        shutil.copyfile(DEFAULT_CONFIG, config_path)
    if not os.path.exists(prompt_path):
        shutil.copyfile(DEFAULT_PROMPT, prompt_path)


def load_system_prompt():
    ensure_config()
    with open(SYSTEM_PROMPT_PATH) as prompt:
        return prompt.read()
