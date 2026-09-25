import hashlib
import hmac
import time
from pathlib import Path
from typing import Dict

from fastapi import HTTPException, status

from .config import get_settings
from .models import MediaAsset


class StorageProvider:
    def upload_descriptor(self, media: MediaAsset, raw_upload_token: str) -> Dict:
        raise NotImplementedError

    def verify_uploaded(self, media: MediaAsset) -> bool:
        raise NotImplementedError

    def delete(self, media: MediaAsset):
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
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        return digest == media.sha256

    def delete(self, media: MediaAsset):
        path = self.path_for(media)
        if path.exists():
            path.unlink()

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
        return item.get("ContentLength") == media.byte_size and item.get("Metadata", {}).get("sha256") == media.sha256

    def delete(self, media: MediaAsset):
        self.client.delete_object(Bucket=self.bucket, Key=media.object_key)

    def download_descriptor(self, media: MediaAsset) -> Dict:
        return {
            "method": "GET",
            "url": self.signing_client.generate_presigned_url(
                "get_object", Params={"Bucket": self.bucket, "Key": media.object_key}, ExpiresIn=300
            ),
            "headers": {},
            "expires_in": 300,
        }


def get_storage() -> StorageProvider:
    if get_settings().storage_backend == "s3":
        return S3StorageProvider()
    return LocalStorageProvider()


def verify_local_download_token(media_id: str, expires: int, token: str) -> bool:
    if expires < int(time.time()):
        return False
    message = "{}.{}".format(media_id, expires).encode("utf-8")
    expected = hmac.new(
        get_settings().provider_callback_secret.encode("utf-8"), message, hashlib.sha256
    ).hexdigest()
    return hmac.compare_digest(token, expected)
