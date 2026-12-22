# 21.12.26

import os
import sys
import threading
import time

import pytest

from VibraVid.core.muxing.streaming_mux import _NamedPipe


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX named pipes")
def test_a_slow_reader_still_receives_every_byte(tmp_path):
    pipe = _NamedPipe(str(tmp_path / "pipe"))
    payload = os.urandom(3_000_000)
    received = []

    def read_slowly():
        with open(pipe.path, "rb") as fh:
            time.sleep(0.3)
            received.append(fh.read())

    reader = threading.Thread(target=read_slowly, daemon=True)
    reader.start()
    assert pipe.connect()
    pipe.write(payload[:1_000_000])
    pipe.write(payload[1_000_000:])
    pipe.close()
    reader.join(timeout=20)

    assert received == [payload]
