"""JSON storage for the shared cache, including upstream snapshots and thumbnails."""

from base64 import b64decode, b64encode
from datetime import datetime

from diskcache_community import UNKNOWN, SafeJSONDisk


class SignageDisk(SafeJSONDisk):
    # A refused or unreadable entry should trigger a refresh.
    on_error = "miss"

    def store(self, value, read, key=UNKNOWN):
        if not read:
            # Only the outer value carries a type. Nested upstream JSON stays plain data.
            if isinstance(value, tuple):
                image, mime = value
                value = ["thumbnail", b64encode(image).decode("ascii"), mime]
            elif isinstance(value, dict) and isinstance(value.get("fetched_at"), datetime):
                value = ["snapshot", value["fetched_at"].isoformat(), value["data"]]
            else:
                value = ["json", value]
        return super().store(value, read, key)

    def fetch(self, mode, filename, value, read):
        data = super().fetch(mode, filename, value, read)
        if read:
            return data
        match data:
            case ["json", payload]:
                return payload
            case ["thumbnail", str() as encoded, str() as mime]:
                return b64decode(encoded, validate=True), mime
            case ["snapshot", str() as timestamp, payload]:
                return {"fetched_at": datetime.fromisoformat(timestamp), "data": payload}
            case _:
                raise ValueError("Invalid signage cache entry")
