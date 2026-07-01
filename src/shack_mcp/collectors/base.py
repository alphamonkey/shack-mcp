"""Collector contract: long-running daemons that own hardware and write the DB.

Every collector (including replay) heartbeats into collector_heartbeats so
`shack status` and the shack://status MCP resource can report liveness, and
stops cleanly on SIGTERM (systemd's shutdown signal).
"""

import os
import signal

from shack_mcp.store.db import heartbeat


class Collector:
    name = "base"

    def __init__(self, conn):
        self.conn = conn
        self._stop = False

    def stop(self, *_args) -> None:
        self._stop = True

    def install_signal_handlers(self) -> None:
        signal.signal(signal.SIGTERM, self.stop)
        signal.signal(signal.SIGINT, self.stop)

    def heartbeat(self, state: dict | None = None) -> None:
        heartbeat(self.conn, self.name, pid=os.getpid(), state=state)

    def work(self) -> int:
        """Do the collector's job. Returns a unit count (frames, spots...)."""
        raise NotImplementedError

    def run(self) -> int:
        """Entry point for daemon use: signals + heartbeats around work()."""
        self.install_signal_handlers()
        self.heartbeat({"phase": "starting"})
        n = self.work()
        self.heartbeat({"phase": "stopped", "units": n})
        return n
