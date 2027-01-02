"""Check and store team logos and player photos."""

import os
import secrets
from typing import Optional

from werkzeug.datastructures import FileStorage

import db

# The browser shrinks photos before sending, so real uploads are far smaller.
MAX_BYTES: int = 5 * 1024 * 1024


def folder() -> str:
    """Return the upload folder, creating it when needed."""
    path = os.path.join(db.DATA_DIR, "uploads")
    os.makedirs(path, exist_ok=True)
    return path


def extension_of(content: bytes) -> Optional[str]:
    """Tell the image type from its first bytes, never from its file name."""
    if content.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if content.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if content[:4] == b"RIFF" and content[8:12] == b"WEBP":
        return "webp"
    return None


def save_image(file: FileStorage, kind: str) -> Optional[str]:
    """Store an image under a random name.

    Returns:
        str | None: The stored file name, or None if it isn't an allowed image.
    """
    return save_bytes(file.stream.read(MAX_BYTES + 1), kind)


def save_bytes(content: bytes, kind: str) -> Optional[str]:
    """Store the contents of an image under a random name, or return None if it isn't allowed."""
    extension = extension_of(content)
    if extension is None or len(content) > MAX_BYTES:
        return None
    name = f"{kind}-{secrets.token_hex(12)}.{extension}"
    # [Concept: File handling] Binary write with open(...)
    with open(os.path.join(folder(), name), "wb") as target:
        target.write(content)
    return name


def remove(name: Optional[str]) -> None:
    """Delete a stored image that is no longer used."""
    if name:
        try:
            os.remove(os.path.join(folder(), os.path.basename(name)))
        except OSError:
            pass
