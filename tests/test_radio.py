"""Subprocess adapters: argv/config construction is the tested surface.

Spawning is deliberately thin (a Popen call); correctness of the wiring is
covered end-to-end by test_live_chain.py against a real direwolf.
"""

from shack_mcp.decode.direwolf import DirewolfDecoder
from shack_mcp.radio.rtlfm import RtlFmCapture


class TestRtlFm:
    def test_default_argv(self):
        cap = RtlFmCapture(freq_hz=144_390_000)
        assert cap.argv() == [
            "rtl_fm", "-f", "144390000", "-M", "fm", "-s", "24000", "-",
        ]

    def test_serial_and_ppm(self):
        cap = RtlFmCapture(freq_hz=144_390_000, serial="00000102", ppm=-2)
        argv = cap.argv()
        assert argv[argv.index("-d") + 1] == "00000102"
        assert argv[argv.index("-p") + 1] == "-2"

    def test_sample_rate_exposed(self):
        # direwolf must be told the same rate; the seam carries it.
        assert RtlFmCapture(freq_hz=144_390_000).sample_rate == 24000
        assert RtlFmCapture(freq_hz=144_390_000, sample_rate=48000).sample_rate == 48000


class TestDirewolf:
    def _decoder(self, **kw):
        return DirewolfDecoder(audio=RtlFmCapture(freq_hz=144_390_000), **kw)

    def test_config_pins_stdin_audio_and_ports(self):
        conf = self._decoder(kiss_port=9101).config_text()
        assert "ADEVICE stdin null" in conf
        assert "ARATE 24000" in conf  # inherited from the capture seam
        assert "KISSPORT 9101" in conf
        assert "AGWPORT 0" in conf  # AGW off: one protocol, one port

    def test_argv_uses_generated_config(self):
        argv = self._decoder().argv("/tmp/x/direwolf.conf")
        assert argv[0] == "direwolf"
        assert argv[argv.index("-c") + 1] == "/tmp/x/direwolf.conf"
        assert "-t" in argv  # no ANSI color codes into the journal
