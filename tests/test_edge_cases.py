import array
import io
import math
import sys
import wave

import pytest

from freefall import redact
from freefall.act.keys import ALIASES, KEY_CODES, MODIFIER_FLAGS, MODIFIERS, flags_for, normalize_key, parse_combo
from freefall.audio.stt import pcm_to_wav
from freefall.audio.vad import rms_dbfs
from freefall.cli import _apply_key_envs, _is_loopback
from freefall.config import Config


def pcm(*samples):
    return array.array("h", samples).tobytes()


def test_silence_and_empty_input_are_the_floor():
    assert rms_dbfs(b"") == -120.0
    assert rms_dbfs(pcm(0, 0, 0, 0)) == -120.0


def test_full_scale_is_about_zero_dbfs():
    assert rms_dbfs(pcm(32767, -32767, 32767, -32767)) == pytest.approx(0.0, abs=0.01)


def test_half_the_amplitude_is_about_six_db_lower():
    assert rms_dbfs(pcm(16384, -16384) * 4) == pytest.approx(-6.02, abs=0.01)


def test_a_trailing_odd_byte_is_ignored():
    assert rms_dbfs(pcm(8000, -8000) + b"\x7f") == rms_dbfs(pcm(8000, -8000))
    assert rms_dbfs(b"\x7f") == -120.0


def test_wav_wraps_mono_16_bit_pcm():
    data = pcm(1, -2, 3, -4)
    with wave.open(io.BytesIO(pcm_to_wav(data, 16_000))) as w:
        assert (w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()) == (1, 2, 16_000, 4)
        assert w.readframes(4) == data


def test_wav_header_and_empty_clip():
    wav = pcm_to_wav(b"", 24_000)
    assert wav[:4] == b"RIFF" and wav[8:12] == b"WAVE"
    with wave.open(io.BytesIO(wav)) as w:
        assert w.getnframes() == 0 and w.getframerate() == 24_000


@pytest.mark.parametrize("url", [
    "http://localhost:11434/v1", "http://LOCALHOST/v1", "http://127.0.0.1:8000", "http://127.9.9.9",
    "http://[::1]:8000/v1", "http://api.localhost/v1",
])
def test_loopback_urls(url):
    assert _is_loopback(url)


@pytest.mark.parametrize("url", [
    "https://api.openai.com/v1", "http://192.168.1.10:8000", "http://0.0.0.0:8000", "http://localhost.example.com",
    "http://127.0.0.1.example.com", "http://10.0.0.1", "", "not a url",
])
def test_other_urls_are_not_loopback(url):
    assert not _is_loopback(url)


@pytest.fixture
def clean_redact(monkeypatch):
    monkeypatch.setattr(redact, "_extra_envs", set())


def test_key_env_pairs_put_the_name_first(clean_redact):
    cfg = Config()
    _apply_key_envs(cfg, ["OpenAI = MY_OPENAI_KEY", "gemini=G1", "gemini=G2"])
    assert cfg.key_envs["openai"][0] == "MY_OPENAI_KEY" and "OPENAI_API_KEY" in cfg.key_envs["openai"]
    assert cfg.key_envs["gemini"][:2] == ["G2", "G1"]


def test_key_env_name_is_treated_as_secret(clean_redact, monkeypatch):
    monkeypatch.setenv("MY_ODD_NAME", "plain-looking-value")
    _apply_key_envs(Config(), ["openai=MY_ODD_NAME"])
    assert "plain-looking-value" not in redact.redact("error: plain-looking-value")


def test_key_env_pairs_may_be_missing():
    cfg = Config()
    _apply_key_envs(cfg, None)
    _apply_key_envs(cfg, [])
    assert cfg.key_envs == Config().key_envs


@pytest.mark.parametrize("pair", ["openai", "openai=", ""])
def test_malformed_key_env_pairs_exit_with_the_usage(pair):
    with pytest.raises(SystemExit, match="VENDOR=ENV_NAME"):
        _apply_key_envs(Config(), [pair])


def test_every_alias_points_at_a_real_key():
    assert [a for a, target in ALIASES.items() if target not in KEY_CODES] == []


def test_every_modifier_has_a_key_code():
    assert MODIFIERS <= set(KEY_CODES)


@pytest.mark.parametrize(("name", "expected"), [
    ("A", "a"), (" cmd ", "cmd"), ("Command", "cmd"), ("⌘", "cmd"), ("esc", "escape"), ("PgDn", "pagedown"),
    ("arrowleft", "left"), ("plus", "+"), ("f12", "f12"), ("", None), ("  ", None), ("f13", None), ("hyper", None),
])
def test_normalize_key(name, expected):
    assert normalize_key(name) == expected


def test_delete_means_forward_delete_only_on_windows(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    assert normalize_key("delete") == "forwarddelete" and normalize_key("backspace") == "delete"
    monkeypatch.setattr(sys, "platform", "darwin")
    assert normalize_key("delete") == "delete" and normalize_key("del") == "forwarddelete"


@pytest.mark.parametrize(("combo", "keys"), [
    ("Cmd + Shift + T", ["cmd", "shift", "t"]),
    ("cmd+shift+", None),
    ("cmd++", ["cmd", "+"]),
    ("++", None),
    ("a++b", None),
    ("cmd+f13", None),
    ("f5", ["f5"]),
    ("", None),
])
def test_parse_combo_edges(combo, keys):
    assert parse_combo(combo) == keys


def test_flags_for_adds_up_the_modifiers():
    assert flags_for(["cmd", "shift", "t"]) == MODIFIER_FLAGS["cmd"] | MODIFIER_FLAGS["shift"]
    assert flags_for({"control", "option"}) == MODIFIER_FLAGS["control"] | MODIFIER_FLAGS["option"]


def test_flags_for_ignores_plain_keys_and_matches_left_and_right_modifiers():
    assert flags_for(["a", "return", "f1"]) == 0 and flags_for([]) == 0
    assert flags_for(["rightcmd"]) == flags_for(["cmd"])
    assert flags_for(["rightshift", "shift"]) == MODIFIER_FLAGS["shift"]
