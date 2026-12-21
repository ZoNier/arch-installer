import io
import logging

from arch_installer import runner


def test_stream_output_captures_and_logs_child_output(monkeypatch, caplog):
    class FakeProcess:
        def __init__(self, *args, **kwargs):
            self.stdout = io.StringIO("resolving dependencies...\\ninstalling package...\\n")
            self.stdin = None

        def wait(self):
            return 0

    monkeypatch.setattr(runner.subprocess, "Popen", FakeProcess)
    with caplog.at_level(logging.INFO, logger="arch_installer"):
        result = runner.run(["pacstrap", "-K", "/mnt", "base"], stream_output=True)

    assert result.returncode == 0
    assert "resolving dependencies..." in result.stdout
    assert "installing package..." in result.stdout
    assert "resolving dependencies..." in caplog.text
