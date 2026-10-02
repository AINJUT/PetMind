import hashlib

from image_data import TEST_JPEG
from petmind.storage import S3StorageProvider


class Body:
    def __init__(self, content):
        self.content = content
        self.closed = False

    def iter_chunks(self, chunk_size):
        yield self.content[:2]
        yield self.content[2:]

    def close(self):
        self.closed = True


class Client:
    def __init__(self, content, declared_hash):
        self.body = Body(content)
        self.declared_hash = declared_hash

    def head_object(self, **kwargs):
        return {"ContentLength": len(self.body.content), "Metadata": {"sha256": self.declared_hash}}

    def get_object(self, **kwargs):
        return {"Body": self.body}


def media(content):
    return type("Media", (), {
        "object_key": "users/u/cats/c/media/m.jpg",
        "byte_size": len(content),
        "sha256": hashlib.sha256(content).hexdigest(),
        "content_type": "image/jpeg",
    })()


def storage(client):
    instance = S3StorageProvider.__new__(S3StorageProvider)
    instance.bucket = "test"
    instance.client = client
    return instance


def test_s3_verification_checks_actual_object_bytes():
    expected = media(TEST_JPEG)
    client = Client(TEST_JPEG[:-1] + b"X", expected.sha256)
    assert storage(client).verify_uploaded(expected) is False
    assert client.body.closed is True


def test_s3_verification_accepts_matching_bytes():
    expected = media(TEST_JPEG)
    client = Client(TEST_JPEG, expected.sha256)
    assert storage(client).verify_uploaded(expected) is True
    assert client.body.closed is True
