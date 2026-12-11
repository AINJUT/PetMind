import hashlib
import hmac
from functools import lru_cache
import time
import warnings
from io import BytesIO
from pathlib import Path
from typing import Dict

from fastapi import HTTPException, status
from PIL import Image

from .config import get_settings
from .models import MediaAsset


IMAGE_FORMATS = {"image/jpeg": "JPEG", "image/png": "PNG", "image/webp": "WEBP"}
MAX_IMAGE_PIXELS = 16_000_000


def valid_image_bytes(data: bytes, content_type: str) -> bool:
    expected_format = IMAGE_FORMATS.get(content_type)
    if not expected_format:
        return False
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(BytesIO(data), formats=[expected_format]) as image:
                if image.format != expected_format or image.width * image.height > MAX_IMAGE_PIXELS:
                    return False
                if image.width < 1 or image.height < 1 or getattr(image, "n_frames", 1) != 1:
                    return False
                image.verify()
            with Image.open(BytesIO(data), formats=[expected_format]) as image:
                image.load()
        return True
    except Exception:
        return False


class StorageProvider:
    def read_bytes(self, media: MediaAsset) -> bytes:
        raise NotImplementedError

    def upload_descriptor(self, media: MediaAsset, raw_upload_token: str) -> Dict:
        raise NotImplementedError

    def verify_uploaded(self, media: MediaAsset) -> bool:
        raise NotImplementedError

    def delete(self, media: MediaAsset):
        self.delete_key(media.object_key)

    def delete_key(self, object_key: str):
        raise NotImplementedError

    def list_keys(self):
        raise NotImplementedError

    def health(self) -> bool:
        raise NotImplementedError

    def download_descriptor(self, media: MediaAsset) -> Dict:
        raise NotImplementedError


class LocalStorageProvider(StorageProvider):
    def __init__(self):
        settings = get_settings()
        self.root = Path(settings.local_storage_root).resolve()
        self.base_url = settings.public_api_base_url.rstrip("/")

    def path_for(self, media: MediaAsset) -> Path:
        path = (self.root / media.object_key).resolve()
        if self.root not in path.parents:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="invalid object key")
        return path

    def read_bytes(self, media: MediaAsset) -> bytes:
        with self.path_for(media).open("rb") as source:
            return source.read(media.byte_size + 1)

    def upload_descriptor(self, media: MediaAsset, raw_upload_token: str) -> Dict:
        return {
            "status": "ready",
            "method": "PUT",
            "url": "{}/api/v1/media/{}/content?upload_token={}".format(self.base_url, media.id, raw_upload_token),
            "headers": {"Content-Type": media.content_type},
            "expires_in": 900,
        }

    def verify_uploaded(self, media: MediaAsset) -> bool:
        path = self.path_for(media)
        if not path.exists() or path.stat().st_size != media.byte_size:
            return False
        content = path.read_bytes()
        digest = hashlib.sha256(content).hexdigest()
        return hmac.compare_digest(digest, media.sha256) and valid_image_bytes(content, media.content_type)

    def delete(self, media: MediaAsset):
        self.delete_key(media.object_key)

    def delete_key(self, object_key: str):
        class ObjectRef:
            pass
        ref = ObjectRef()
        ref.object_key = object_key
        path = self.path_for(ref)
        if path.exists():
            path.unlink()

    def list_keys(self):
        if not self.root.exists():
            return []
        return [
            path.relative_to(self.root).as_posix()
            for path in self.root.rglob("*")
            if path.is_file() and not path.name.endswith(".upload")
        ]

    def health(self) -> bool:
        self.root.mkdir(parents=True, exist_ok=True)
        return self.root.is_dir()

    def download_descriptor(self, media: MediaAsset) -> Dict:
        expires = int(time.time()) + 300
        message = "{}.{}".format(media.id, expires).encode("utf-8")
        token = hmac.new(
            get_settings().provider_callback_secret.encode("utf-8"), message, hashlib.sha256
        ).hexdigest()
        return {
            "method": "GET",
            "url": "{}/internal/v1/media/{}/content?expires={}&download_token={}".format(
                self.base_url, media.id, expires, token
            ),
            "headers": {},
            "expires_in": 300,
        }


class S3StorageProvider(StorageProvider):
    def __init__(self):
        import boto3

        settings = get_settings()
        self.bucket = settings.s3_bucket
        self.endpoint_url = settings.s3_endpoint_url.rstrip("/")
        self.public_endpoint_url = settings.s3_public_endpoint_url.rstrip("/")
        self.client = boto3.client(
            "s3",
            endpoint_url=settings.s3_endpoint_url,
            region_name=settings.s3_region,
            aws_access_key_id=settings.s3_access_key,
            aws_secret_access_key=settings.s3_secret_key,
        )
        self.signing_client = boto3.client(
            "s3",
            endpoint_url=settings.s3_public_endpoint_url,
            region_name=settings.s3_region,
            aws_access_key_id=settings.s3_access_key,
            aws_secret_access_key=settings.s3_secret_key,
        )

    def read_bytes(self, media: MediaAsset) -> bytes:
        body = self.client.get_object(Bucket=self.bucket, Key=media.object_key)["Body"]
        try:
            return body.read(media.byte_size + 1)
        finally:
            body.close()

    def upload_descriptor(self, media: MediaAsset, raw_upload_token: str) -> Dict:
        url = self.signing_client.generate_presigned_url(
            "put_object",
            Params={
                "Bucket": self.bucket,
                "Key": media.object_key,
                "ContentType": media.content_type,
                "Metadata": {"sha256": media.sha256},
            },
            ExpiresIn=900,
        )
        return {
            "status": "ready",
            "method": "PUT",
            "url": url,
            "headers": {"Content-Type": media.content_type, "x-amz-meta-sha256": media.sha256},
            "expires_in": 900,
        }

    def verify_uploaded(self, media: MediaAsset) -> bool:
        try:
            item = self.client.head_object(Bucket=self.bucket, Key=media.object_key)
        except Exception:
            return False
        if item.get("ContentLength") != media.byte_size or item.get("Metadata", {}).get("sha256") != media.sha256:
            return False
        body = None
        try:
            body = self.client.get_object(Bucket=self.bucket, Key=media.object_key)["Body"]
            digest = hashlib.sha256()
            content = bytearray()
            received = 0
            for chunk in body.iter_chunks(chunk_size=64 * 1024):
                received += len(chunk)
                if received > media.byte_size:
                    return False
                digest.update(chunk)
                content.extend(chunk)
            return (received == media.byte_size
                    and hmac.compare_digest(digest.hexdigest(), media.sha256)
                    and valid_image_bytes(content, media.content_type))
        except Exception:
            return False
        finally:
            if body is not None:
                body.close()

    def delete(self, media: MediaAsset):
        self.delete_key(media.object_key)

    def delete_key(self, object_key: str):
        self.client.delete_object(Bucket=self.bucket, Key=object_key)

    def list_keys(self):
        keys = []
        continuation = None
        while True:
            params = {"Bucket": self.bucket}
            if continuation:
                params["ContinuationToken"] = continuation
            page = self.client.list_objects_v2(**params)
            keys.extend(item["Key"] for item in page.get("Contents", []))
            if not page.get("IsTruncated"):
                return keys
            continuation = page["NextContinuationToken"]

    def health(self) -> bool:
        self.client.head_bucket(Bucket=self.bucket)
        return True

    def download_descriptor(self, media: MediaAsset) -> Dict:
        return {
            "method": "GET",
            "url": self.signing_client.generate_presigned_url(
                "get_object", Params={"Bucket": self.bucket, "Key": media.object_key}, ExpiresIn=300
            ),
            "headers": {},
            "expires_in": 300,
        }


@lru_cache(maxsize=4)
def _cached_s3_storage(endpoint_url: str, public_endpoint_url: str, region: str, bucket: str, access_key: str, secret_key: str) -> S3StorageProvider:
    return S3StorageProvider()


def get_storage() -> StorageProvider:
    settings = get_settings()
    if settings.storage_backend == "s3":
        return _cached_s3_storage(
            settings.s3_endpoint_url,
            settings.s3_public_endpoint_url,
            settings.s3_region,
            settings.s3_bucket,
            settings.s3_access_key,
            settings.s3_secret_key,
        )
    return LocalStorageProvider()


def verify_local_download_token(media_id: str, expires: int, token: str) -> bool:
    if expires < int(time.time()):
        return False
    message = "{}.{}".format(media_id, expires).encode("utf-8")
    expected = hmac.new(
        get_settings().provider_callback_secret.encode("utf-8"), message, hashlib.sha256
    ).hexdigest()
    return hmac.compare_digest(token, expected)
