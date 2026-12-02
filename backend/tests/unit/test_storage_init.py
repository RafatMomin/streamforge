from app.storage import init as storage_init


def test_creates_bucket_idempotently(aws):
    assert storage_init.main(attempts=1, delay=0) == 0
    assert storage_init.main(attempts=1, delay=0) == 0  # already exists: still fine
    aws.ping()


def test_gives_up_when_storage_never_comes_up(monkeypatch):
    class Down:
        bucket = "x"

        def ensure_bucket(self):
            raise ConnectionError("storage down")

    monkeypatch.setattr(storage_init, "get_storage", lambda: Down())
    assert storage_init.main(attempts=2, delay=0) == 1
