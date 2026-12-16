from pathlib import Path
import pytest

from harness import (
    build_default_harness_info,
    encrypt_payload,
    decrypt_payload,
    read_encrypted_file,
    DEFAULT_DEMO_PASSPHRASE,
)


def test_harness_encrypt_decrypt_roundtrip():
    payload = build_default_harness_info()
    env = encrypt_payload(payload, "strong-test-passphrase")
    assert env["kdf"] == "pbkdf2-hmac-sha256"
    assert env["cipher"] == "fernet-aes128-hmac-sha256"
    assert "koppakawatson-stack" not in env["ciphertext"]

    decrypted = decrypt_payload(env, "strong-test-passphrase")
    assert decrypted == payload


def test_harness_wrong_passphrase_rejected():
    env = encrypt_payload({"secret": "value"}, "correct-passphrase")
    with pytest.raises(ValueError, match="Invalid harness passphrase"):
        decrypt_payload(env, "wrong-passphrase")


def test_committed_harness_config_enc_decrypts_cleanly():
    enc_path = Path("harness_config.enc")
    assert enc_path.exists()
    data = read_encrypted_file(enc_path, DEFAULT_DEMO_PASSPHRASE)
    assert "tech_stack" in data
    assert len(data["sample_targets"]) == 5
