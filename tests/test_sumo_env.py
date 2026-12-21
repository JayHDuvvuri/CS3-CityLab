from __future__ import annotations

from pathlib import Path

from citylab import sumo_env


def test_sumo_home_prefers_env(monkeypatch, tmp_path):
    monkeypatch.setenv("SUMO_HOME", str(tmp_path))
    assert sumo_env.sumo_home() == tmp_path


def test_find_binary_falls_back_to_sumo_home(monkeypatch, tmp_path):
    (tmp_path / "bin").mkdir()
    exe = tmp_path / "bin" / "netconvert"
    exe.write_text("#!/bin/sh\n")
    exe.chmod(0o755)
    monkeypatch.setenv("SUMO_HOME", str(tmp_path))
    monkeypatch.setenv("PATH", "/nonexistent")
    assert sumo_env.find_binary("netconvert") == str(exe)
    assert sumo_env.find_binary("does-not-exist") is None
