import pytest

from copilot.kb import KnowledgeBase
from copilot.pipeline import Copilot


@pytest.fixture(scope="session")
def kb():
    return KnowledgeBase()


@pytest.fixture(scope="session")
def bot(kb):
    return Copilot(kb=kb)
