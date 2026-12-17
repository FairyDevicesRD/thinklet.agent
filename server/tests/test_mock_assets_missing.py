"""モックサーバーは、音声アセットがないとき、分かりやすいエラーで終わる(アセットなしでも通るテスト)。"""

import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def load(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_mock_server_without_assets_tells_how_to_generate_them(tmp_path, monkeypatch):
    mock = load("mock_server")
    monkeypatch.setattr(mock, "ASSETS", tmp_path / "missing")
    with pytest.raises(SystemExit) as e:
        mock.Assets()
    msg = str(e.value)
    assert "make_mock_assets.py" in msg and "say" in msg and "ffmpeg" in msg


def test_make_mock_assets_reports_missing_tools(monkeypatch):
    gen = load("make_mock_assets")
    monkeypatch.setattr(gen.shutil, "which", lambda name: None)
    with pytest.raises(SystemExit) as e:
        gen.check_prerequisites()
    assert "say" in str(e.value) and "ffmpeg" in str(e.value)
