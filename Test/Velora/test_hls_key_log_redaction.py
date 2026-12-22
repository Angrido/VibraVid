# 21.12.26

import re
from pathlib import Path

import pytest

import VibraVid.core.velora as velora


@pytest.mark.parametrize("name", ["_decrypt_pipeline/hls.py", "downloader_live.py"])
def test_no_log_line_prints_a_key_in_clear(name):
    source = (Path(velora.__file__).parent / name).read_text(encoding="utf-8")

    assert not re.search(r"logger\.\w+\(.*key_data\.hex\(\)", source)
