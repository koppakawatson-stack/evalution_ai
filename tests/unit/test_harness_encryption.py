from pathlib import Path
import pytest

from src.common.security.path_validator import PathSecurityError
from harness import (
    PROJECT_ROOT,
    build_default_harness_info,
    encrypt_payload,
    decrypt_payload,
    read_encrypted_file,
    resolve_in_project,
    run_harness,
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


def test_harness_cannot_escape_project_root():
    inside = resolve_in_project("harness_config.enc")
    assert inside.parent == PROJECT_ROOT

    with pytest.raises(PathSecurityError):
        resolve_in_project("../outside_secret.enc")

    with pytest.raises(PathSecurityError):
        resolve_in_project("../../Windows/System32/config/SAM")

    with pytest.raises(PathSecurityError):
        run_harness({"sample_targets": ["../src"], "rubric_version": "v1.0.0"})
