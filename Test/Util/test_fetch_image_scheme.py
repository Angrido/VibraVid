# 21.12.26

from VibraVid.utils import http_client


def test_a_poster_address_cannot_read_a_local_file(tmp_path):
    secret = tmp_path / "login.toml"
    secret.write_text("password", encoding="utf-8")

    assert http_client.fetch_image_bytes(secret.as_uri()) is None
