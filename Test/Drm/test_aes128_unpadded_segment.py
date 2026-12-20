# 20.12.26

from Cryptodome.Cipher import AES

from VibraVid.core.decryptor._segment_crypto import decrypt_aes128


def test_unpadded_segment_keeps_its_first_block_intact():
    key = bytes(range(16))
    iv = bytes(16)
    plaintext = b"G" + bytes(range(1, 64)) + b"\x00" * 32
    ciphertext = AES.new(key, AES.MODE_CBC, iv).encrypt(plaintext)

    assert decrypt_aes128(ciphertext, key, iv.hex(), 0) == plaintext
