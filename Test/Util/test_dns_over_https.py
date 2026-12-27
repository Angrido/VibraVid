# 27.12.26

import asyncio

import pytest
from curl_cffi.const import CurlOpt

from VibraVid.utils import config_manager
from VibraVid.utils.http_client import create_async_client, create_client

DOH = "https://dns.example/dns-query"


@pytest.fixture
def doh_url(monkeypatch):
    def set_url(value):
        original = config_manager.config.get
        monkeypatch.setattr(config_manager.config, "get", lambda section, key, *args, **kwargs: value if key == "doh_url" else original(section, key, *args, **kwargs))

    return set_url


async def _async_options():
    async with create_async_client() as client:
        return client.session.curl_options


@pytest.mark.parametrize(("value", "expected"), [(DOH, DOH), (f" {DOH} ", DOH), ("", None), ("1.1.1.1", None), ("http://dns.example", None)])
def test_only_an_https_resolver_is_applied(doh_url, value, expected):
    doh_url(value)
    with create_client() as client:
        assert client.curl_options.get(CurlOpt.DOH_URL) == expected
    assert asyncio.run(_async_options()).get(CurlOpt.DOH_URL) == expected
