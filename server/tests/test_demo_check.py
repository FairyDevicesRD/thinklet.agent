"""scripts/demo_check.py の scripted モード(Gemini なし)が、全ステップ成功すること。"""

import argparse
import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load_demo_check():
    spec = importlib.util.spec_from_file_location("demo_check", ROOT / "scripts" / "demo_check.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["demo_check"] = mod
    spec.loader.exec_module(mod)
    return mod


async def test_scripted_demo_scenarios_all_pass(tmp_path, capsys):
    demo = load_demo_check()
    args = argparse.Namespace(
        mode="scripted",
        url=None,
        allow_replace=False,
        only=None,
        report=str(tmp_path / "report.md"),
        thinklet_id=None,
        thinklet_token="change-me",
        esp32_id=None,
        esp32_token="change-me-too",
    )
    code = await demo.amain(args)
    out = capsys.readouterr().out
    assert code == 0, out
    report = (tmp_path / "report.md").read_text(encoding="utf-8")
    assert "失敗 0" in report and "PASS" in report and "FAIL" not in report
    # 3 つのシナリオが、すべて走った
    assert all(name in report for name in ("THINKLET", "ESP32", "デバイス間操作"))
