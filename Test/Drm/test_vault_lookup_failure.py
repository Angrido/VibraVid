# 20.12.26

import sqlite3

from VibraVid.core.drm.manager import DRMManager

KID = "0123456789abcdef0123456789abcdef"
KEY = "fedcba9876543210fedcba9876543210"


class _BrokenVault:
    name = "local"

    def get_keys_by_kids(self, *_):
        raise sqlite3.OperationalError("database is locked")


class _WorkingVault:
    name = "remote"

    def get_keys_by_kids(self, *_):
        return [f"{KID}:{KEY}"]


def test_a_failing_vault_falls_through_to_the_next_one():
    manager = DRMManager.__new__(DRMManager)
    manager._vaults = [_BrokenVault(), _WorkingVault()]

    keys, source, _ = manager._db_lookup([KID], "https://license.example/wv", "widevine")

    assert keys == [f"{KID}:{KEY}"]
    assert source == "remote"
