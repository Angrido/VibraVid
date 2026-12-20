# 20.12.26

import pytest

from VibraVid.core.velora.subtitle import _UNSAFE_FILENAME_CHARS


@pytest.mark.parametrize(("language", "stem"), [("pt/br", "pt-br"), ("en:us", "en-us"), ("it_forced", "it_forced")])
def test_subtitle_stem_has_no_path_or_stream_separators(language, stem):
    assert _UNSAFE_FILENAME_CHARS.sub("-", language) == stem
