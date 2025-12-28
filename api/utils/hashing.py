"""
Cryptographic hashing and ID generation utilities.
Mirrors the functionality from the original TypeScript implementation.
"""

import hashlib
import os
import time
from typing import Tuple


def sha256(input_string: str) -> str:
    """
    Compute SHA256 hash of input string.

    Args:
        input_string: The string to hash

    Returns:
        Hexadecimal string representation of the hash
    """
    return hashlib.sha256(input_string.encode('utf-8')).hexdigest()


def hash_video_id(video_id: str, prefix_length: int = 5) -> Tuple[str, str]:
    """
    Hash a video ID and return both full hash and prefix.

    Args:
        video_id: The YouTube video ID
        prefix_length: Length of the prefix to return (default: 5)

    Returns:
        Tuple of (full_hash, prefix)
    """
    full_hash = sha256(video_id)
    prefix = full_hash[:prefix_length]
    return full_hash, prefix


def hash_user_id(user_id: str, salt: str) -> str:
    """
    Hash a user ID with a salt for privacy.

    Args:
        user_id: The user's identifier
        salt: Server-side salt

    Returns:
        Hashed user ID
    """
    return sha256(user_id + salt)


def hash_ip(ip: str) -> str:
    """
    Hash an IP address for privacy.

    Args:
        ip: The IP address

    Returns:
        Hashed IP address
    """
    return sha256(ip)


def generate_uuid7() -> str:
    """
    Generate a UUIDv7 (time-ordered UUID).

    UUIDv7 format:
    - 48 bits: Unix timestamp in milliseconds
    - 4 bits: Version (0111 = 7)
    - 12 bits: Random
    - 2 bits: Variant (10)
    - 62 bits: Random

    Returns:
        32-character hex string (no hyphens)
    """
    # Get current timestamp in milliseconds
    timestamp_ms = int(time.time() * 1000)

    # Generate random bytes
    random_bytes = os.urandom(10)

    # Build the UUID
    # First 6 bytes: timestamp (48 bits)
    uuid_bytes = bytearray(16)
    uuid_bytes[0] = (timestamp_ms >> 40) & 0xFF
    uuid_bytes[1] = (timestamp_ms >> 32) & 0xFF
    uuid_bytes[2] = (timestamp_ms >> 24) & 0xFF
    uuid_bytes[3] = (timestamp_ms >> 16) & 0xFF
    uuid_bytes[4] = (timestamp_ms >> 8) & 0xFF
    uuid_bytes[5] = timestamp_ms & 0xFF

    # Bytes 6-7: version (4 bits) + random (12 bits)
    uuid_bytes[6] = (0x70 | (random_bytes[0] & 0x0F))  # Version 7
    uuid_bytes[7] = random_bytes[1]

    # Bytes 8-15: variant (2 bits) + random (62 bits)
    uuid_bytes[8] = (0x80 | (random_bytes[2] & 0x3F))  # Variant 10
    uuid_bytes[9] = random_bytes[3]
    uuid_bytes[10] = random_bytes[4]
    uuid_bytes[11] = random_bytes[5]
    uuid_bytes[12] = random_bytes[6]
    uuid_bytes[13] = random_bytes[7]
    uuid_bytes[14] = random_bytes[8]
    uuid_bytes[15] = random_bytes[9]

    return uuid_bytes.hex()


def generate_prefixed_id(prefix: str) -> str:
    """
    Generate a prefixed UUID.

    Args:
        prefix: The prefix to use (e.g., 'air', 'usr', 'vot', 'vid')

    Returns:
        String in format "{prefix}_{uuid7}"
    """
    return f"{prefix}_{generate_uuid7()}"
