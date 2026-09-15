"""Low-level overwrite primitives.

Every routine here writes the final pass with a tile the caller knows, so that
Section 4.7.3 verification can compare the media against an expected value
before the target is released or unlinked.
"""

import os

WRITE_CHUNK = 4 * 1024 * 1024


def _chunk_buffer(tile):
    """A write-sized buffer of the repeating tile, aligned to offset 0."""
    repeats = max(1, WRITE_CHUNK // len(tile))
    return tile * repeats


def overwrite_stream(handle, length, tile, progress=None):
    """Write the repeating tile across the first `length` bytes of a stream."""
    buffer = _chunk_buffer(tile)
    written = 0
    handle.seek(0)
    while written < length:
        block = buffer[: min(len(buffer), length - written)]
        handle.write(block)
        written += len(block)
        if progress:
            progress(written / length if length else 1.0)
    handle.flush()
    os.fsync(handle.fileno())
    return written


def overwrite_file(path, plan, progress=None):
    """Apply every pass of the plan to an existing file.

    Returns the pass labels applied and the total bytes written.
    """
    length = os.path.getsize(path)
    applied = []
    total = 0

    with open(path, "r+b") as handle:
        for index, (label, tile) in enumerate(plan.passes):
            def pass_progress(fraction, index=index, label=label):
                if progress:
                    span = 1.0 / len(plan.passes)
                    progress(index * span + fraction * span, label)

            total += overwrite_stream(handle, length, tile, pass_progress)
            applied.append(label)

    return applied, total, length


def overwrite_device(path, plan, length=None, progress=None):
    """Apply every pass of the plan across a raw block device."""
    applied = []
    total = 0

    with open(path, "r+b", buffering=0) as handle:
        if length is None:
            handle.seek(0, os.SEEK_END)
            length = handle.tell()

        for index, (label, tile) in enumerate(plan.passes):
            def pass_progress(fraction, index=index, label=label):
                if progress:
                    span = 1.0 / len(plan.passes)
                    progress(index * span + fraction * span, label)

            total += overwrite_stream(handle, length, tile, pass_progress)
            applied.append(label)

    return applied, total, length


def hash_file(path, algorithm="sha256", chunk=1024 * 1024):
    """Digest of a file's contents, recorded before sanitization."""
    import hashlib

    digest = hashlib.new(algorithm)
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(chunk), b""):
            digest.update(block)
    return digest.hexdigest()
