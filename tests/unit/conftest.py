import pytest
from tokenizers import Tokenizer
from tokenizers.models import WordLevel
from tokenizers.pre_tokenizers import WhitespaceSplit


@pytest.fixture
def word_tokenizer() -> Tokenizer:
    """Offline stand-in for the bge-m3 tokenizer: one token per whitespace-separated word."""
    tokenizer = Tokenizer(WordLevel({"[UNK]": 0}, unk_token="[UNK]"))
    tokenizer.pre_tokenizer = WhitespaceSplit()
    return tokenizer


@pytest.fixture
def db():
    """A fresh PostgreSQL database with the service schema, dropped afterwards. Needs TEST_DATABASE_URL: a local
    server where the tests may create databases (no network, no data of anyone's)."""
    import os
    import uuid

    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("set TEST_DATABASE_URL to a local PostgreSQL server to test the services")
    import psycopg
    from psycopg.conninfo import make_conninfo

    from services.db import Database

    name = f"vtagent_test_{uuid.uuid4().hex[:12]}"
    with psycopg.connect(url, autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{name}"')
    database = Database(make_conninfo(url, dbname=name), max_size=4)
    database.migrate()
    yield database
    database.close()
    with psycopg.connect(url, autocommit=True) as admin:
        admin.execute(f'DROP DATABASE "{name}" WITH (FORCE)')
