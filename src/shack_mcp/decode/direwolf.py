"""direwolf subprocess adapter: audio in on stdin, AX.25 out on KISS TCP.

We always generate our own minimal config instead of trusting defaults:
a stray ~/direwolf.conf on an operator's machine (every ham has one)
would silently repoint the audio device or enable beaconing. Explicit
beats ambient. AGW is disabled — we speak exactly one protocol, KISS.
"""

import subprocess
import tempfile
from pathlib import Path

from shack_mcp.radio.capture import AudioCapture

DEFAULT_KISS_PORT = 8001


class DirewolfDecoder:
    def __init__(
        self,
        audio: AudioCapture,
        kiss_port: int = DEFAULT_KISS_PORT,
        executable: str = "direwolf",
    ):
        self.audio = audio
        self.kiss_port = kiss_port
        self.executable = executable
        self._proc: subprocess.Popen | None = None
        self._confdir: tempfile.TemporaryDirectory | None = None

    def config_text(self) -> str:
        return (
            "ADEVICE stdin null\n"
            "ACHANNELS 1\n"
            f"ARATE {self.audio.sample_rate}\n"
            "CHANNEL 0\n"
            "MYCALL N0CALL\n"  # receive-only; never keyed
            # direwolf 1.7 keeps default port 8001 open *in addition to* a
            # custom KISSPORT; a leading 0 clears the default. 1.7's parser
            # grumbles about the 0 in the log but honors it. Ports must be
            # 1024-49151.
            "KISSPORT 0\n"
            f"KISSPORT {self.kiss_port}\n"
            "AGWPORT 0\n"
        )

    def argv(self, config_path: str | Path) -> list[str]:
        return [self.executable, "-c", str(config_path), "-b", "16", "-t", "0"]

    def start(self) -> None:
        """Spawn audio source and direwolf, wired stdin-to-stdout."""
        self._confdir = tempfile.TemporaryDirectory(prefix="shack-direwolf-")
        conf = Path(self._confdir.name) / "direwolf.conf"
        conf.write_text(self.config_text())
        stream = self.audio.start()
        self._proc = subprocess.Popen(self.argv(conf), stdin=stream)

    def stop(self) -> None:
        if self._proc is not None:
            self._proc.terminate()
            self._proc.wait(timeout=5)
            self._proc = None
        self.audio.stop()
        if self._confdir is not None:
            self._confdir.cleanup()
            self._confdir = None
