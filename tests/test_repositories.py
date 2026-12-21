from pathlib import Path

from arch_installer import system


def test_enable_multilib_uncomments_only_official_section(tmp_path, monkeypatch):
    config = tmp_path / "pacman.conf"
    config.write_text(
        "[options]\n"
        "Architecture = auto\n\n"
        "#[multilib]\n"
        "#Include = /etc/pacman.d/mirrorlist\n\n"
        "[core]\n"
        "Include = /etc/pacman.d/mirrorlist\n"
    )
    monkeypatch.setattr(system, "Path", lambda _: config)

    system._enable_multilib()

    updated = config.read_text()
    assert "[multilib]\nInclude = /etc/pacman.d/mirrorlist" in updated
    assert "#[multilib]" not in updated
    assert "[core]\nInclude = /etc/pacman.d/mirrorlist" in updated


def test_enable_multilib_refuses_to_guess_missing_section(tmp_path, monkeypatch):
    config = tmp_path / "pacman.conf"
    original = "[options]\n"
    config.write_text(original)
    monkeypatch.setattr(system, "Path", lambda _: config)

    try:
        system._enable_multilib()
    except RuntimeError as exc:
        assert "Could not safely locate" in str(exc)
    else:
        raise AssertionError("Missing multilib section must fail closed.")
    assert config.read_text() == original
