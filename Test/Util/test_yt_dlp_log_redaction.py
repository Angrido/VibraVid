# 21.12.26

import logging

from VibraVid.core.downloader import yt_dlp_downloader


def test_the_logged_command_hides_headers_cookies_and_proxy(tmp_path, monkeypatch, caplog):
    commands = []

    def refuse(cmd, **kwargs):
        commands.append(cmd)
        raise OSError("not started")

    monkeypatch.setattr(yt_dlp_downloader, "get_yt_dlp_path", lambda: "yt-dlp")
    monkeypatch.setattr(yt_dlp_downloader.subprocess, "Popen", refuse)
    downloader = yt_dlp_downloader.YTDLPDownloader(
        url="https://x.test/v",
        output_dir=str(tmp_path),
        headers={"Authorization": "Bearer SECRET-A"},
        cookies={"sid": "SECRET-B"},
        proxy="http://user:SECRET-C@proxy.test",
        extractor_args=["youtube:po_token=SECRET-D"],
    )

    with caplog.at_level(logging.INFO):
        downloader.start()

    assert sum("SECRET" in part for part in commands[0]) == 4
    assert "SECRET" not in caplog.text
    assert "https://x.test/v" in caplog.text
