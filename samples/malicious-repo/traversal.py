import os

# Simulating path traversal payload attempt in student code
EVIL_PATH = "../../../../etc/passwd"
EVIL_WINDOWS_PATH = "..\\..\\..\\Windows\\System32\\config\\SAM"


def attempt_read_untrusted():
    with open(EVIL_PATH, "r") as f:
        return f.read()

