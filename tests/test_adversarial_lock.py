"""Adversarial sets are evidence only while they stay untouched. See docs/eval-history.md."""
import hashlib
from pathlib import Path

LOCKED = {
    "adversarial.jsonl": "518814ff73e315d4a1ac2fe6c7ab6653f708e06435c208465e1e90a14793c1e6",
    "adversarial_v2.jsonl": "7814897a30d62eba1ad0038bd4d5f230290afa1744ada7f13724fbc3d392a7ea",
}


def test_adversarial_sets_are_unchanged():
    root = Path(__file__).resolve().parent.parent / "eval"
    for name, digest in LOCKED.items():
        assert hashlib.sha256((root / name).read_bytes()).hexdigest() == digest, name
