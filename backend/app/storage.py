"""Blob storage: local disk (default) or S3/MinIO. Keys are POSIX-style relative paths.

Pipeline steps work on local files, so `local_path()` downloads from S3 into a cache dir
when needed and `put_file()` uploads results back.
"""
import hashlib
import hmac
import shutil
import time
from pathlib import Path
from urllib.parse import quote

from .config import get_settings

settings = get_settings()


def _sign(payload: str) -> str:
    return hmac.new(settings.secret_key.encode(), payload.encode(), hashlib.sha256).hexdigest()[:32]


def sign_token(purpose: str, key: str, ttl_s: int) -> tuple[int, str]:
    # Round the expiry to a fixed window so the same file gets the *same* URL across polls;
    # a URL that changes every request makes <video> elements reload (black frames).
    exp = (int(time.time()) // ttl_s + 2) * ttl_s
    return exp, _sign(f"{purpose}|{key}|{exp}")


def verify_token(purpose: str, key: str, exp: int, sig: str) -> bool:
    if exp < time.time():
        return False
    return hmac.compare_digest(_sign(f"{purpose}|{key}|{exp}"), sig)


class LocalStorage:
    name = "local"

    def __init__(self, root: Path):
        self.root = root / "blobs"
        self.root.mkdir(parents=True, exist_ok=True)

    def path(self, key: str) -> Path:
        p = (self.root / key).resolve()
        if self.root.resolve() not in p.parents and p != self.root.resolve():
            raise ValueError("bad key")
        return p

    def local_path(self, key: str) -> Path:
        return self.path(key)

    def put_file(self, key: str, src: Path) -> str:
        dst = self.path(key)
        dst.parent.mkdir(parents=True, exist_ok=True)
        if Path(src).resolve() != dst:
            shutil.copyfile(src, dst)
        return key

    def put_bytes(self, key: str, data: bytes) -> str:
        dst = self.path(key)
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(data)
        return key

    def exists(self, key: str) -> bool:
        return bool(key) and self.path(key).exists()

    def delete(self, key: str):
        if key and self.path(key).exists():
            self.path(key).unlink()

    def size(self, key: str) -> int:
        return self.path(key).stat().st_size

    def url(self, key: str, ttl_s: int = 6 * 3600, download_name: str | None = None) -> str:
        exp, sig = sign_token("get", key, ttl_s)
        u = f"{settings.public_base_url}/media/{quote(key)}?exp={exp}&sig={sig}"
        if download_name:
            u += f"&dl={quote(download_name)}"
        return u

    def upload_url(self, key: str, ttl_s: int = 3600) -> dict:
        exp, sig = sign_token("put", key, ttl_s)
        return {"url": f"{settings.public_base_url}/uploads/{quote(key)}?exp={exp}&sig={sig}",
                "method": "PUT", "headers": {}}


class S3Storage:
    name = "s3"

    def __init__(self):
        import boto3
        self.bucket = settings.s3_bucket
        self.client = boto3.client("s3", endpoint_url=settings.s3_endpoint_url or None,
                                   region_name=settings.s3_region)
        # presigned URLs must use a host the browser can reach (e.g. MinIO behind docker networking)
        self.presigner = boto3.client("s3", endpoint_url=settings.s3_public_endpoint_url or settings.s3_endpoint_url or None,
                                      region_name=settings.s3_region)
        self.cache = settings.data_dir / "s3cache"
        self.cache.mkdir(parents=True, exist_ok=True)

    def _extra(self) -> dict:
        if settings.s3_kms_key_id:
            return {"ServerSideEncryption": "aws:kms", "SSEKMSKeyId": settings.s3_kms_key_id}
        return {"ServerSideEncryption": "AES256"} if not settings.s3_endpoint_url else {}

    def local_path(self, key: str) -> Path:
        p = self.cache / key
        if not p.exists():
            p.parent.mkdir(parents=True, exist_ok=True)
            self.client.download_file(self.bucket, key, str(p))
        return p

    def path(self, key: str) -> Path:  # scratch location for files about to be uploaded
        p = self.cache / key
        p.parent.mkdir(parents=True, exist_ok=True)
        return p

    def put_file(self, key: str, src: Path) -> str:
        self.client.upload_file(str(src), self.bucket, key, ExtraArgs=self._extra())
        cached = self.cache / key
        if Path(src).resolve() != cached.resolve():
            cached.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, cached)
        return key

    def put_bytes(self, key: str, data: bytes) -> str:
        self.client.put_object(Bucket=self.bucket, Key=key, Body=data, **self._extra())
        return key

    def exists(self, key: str) -> bool:
        if not key:
            return False
        try:
            self.client.head_object(Bucket=self.bucket, Key=key)
            return True
        except Exception:
            return False

    def delete(self, key: str):
        if key:
            self.client.delete_object(Bucket=self.bucket, Key=key)
            (self.cache / key).unlink(missing_ok=True)

    def size(self, key: str) -> int:
        return self.client.head_object(Bucket=self.bucket, Key=key)["ContentLength"]

    def url(self, key: str, ttl_s: int = 6 * 3600, download_name: str | None = None) -> str:
        params = {"Bucket": self.bucket, "Key": key}
        if download_name:
            params["ResponseContentDisposition"] = f'attachment; filename="{download_name}"'
        return self.presigner.generate_presigned_url("get_object", Params=params, ExpiresIn=ttl_s)

    def upload_url(self, key: str, ttl_s: int = 3600) -> dict:
        url = self.presigner.generate_presigned_url(
            "put_object", Params={"Bucket": self.bucket, "Key": key}, ExpiresIn=ttl_s)
        return {"url": url, "method": "PUT", "headers": {}}


storage = S3Storage() if settings.storage_backend == "s3" else LocalStorage(settings.data_dir)
