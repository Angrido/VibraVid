# 20.12.26

import pytest

from VibraVid.setup.binary_paths import binary_paths


class _CutResponse:
    headers = {"content-length": "1000"}
    closed = False

    def raise_for_status(self):
        pass

    def iter_content(self, chunk_size):
        yield b"x" * 400

    def close(self):
        self.closed = True


class _Client:
    def __init__(self, response):
        self.response = response

    def get(self, url, stream):
        return self.response


def test_truncated_binary_download_is_rejected(tmp_path):
    response = _CutResponse()

    with pytest.raises(OSError, match="400 of 1000"):
        binary_paths._download_with_progress(_Client(response), "https://x/ffmpeg", str(tmp_path / "ffmpeg.tmp"), "ffmpeg", "ffmpeg")

    assert response.closed
