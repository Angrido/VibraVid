# 29.11.26

from VibraVid.services.animeunity import scrapper


class _Response:
    def __init__(self, payload):
        self._payload = payload

    def raise_for_status(self):
        pass

    def json(self):
        return self._payload


class _ClientIgnoringStart:
    calls = 0

    def __init__(self, **_kwargs):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False

    def get(self, _url, params=None):
        type(self).calls += 1
        assert type(self).calls < 10
        return _Response({"episodes": [{"id": 1, "number": "1"}, {"id": 2, "number": "2"}]})


def test_episode_pages_stop_when_the_site_repeats_the_same_page(monkeypatch):
    monkeypatch.setattr(scrapper, "create_client", _ClientIgnoringStart)
    serie = scrapper.ScrapeSerieAnime("https://animeunity.example")
    serie.media_id = 42

    assert serie.get_count_episodes() == 2
