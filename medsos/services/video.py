"""Read basic facts of an MP4/MOV video (frame rate, size, duration) without ffmpeg.

Only the ``moov`` box is read, so large files are not loaded in memory.
"""
import struct


def _boxes(buf, start, end):
    """Yield (type, payload start, box end) of the boxes in ``buf[start:end]``."""
    i = start
    while i + 8 <= end:
        size, kind = struct.unpack('>I4s', buf[i:i + 8])
        header = 8
        if size == 1:
            size = struct.unpack('>Q', buf[i + 8:i + 16])[0]
            header = 16
        elif size == 0:
            size = end - i
        if size < header:
            return
        yield kind.decode('latin-1'), i + header, i + size
        i += size


def _find(buf, start, end, path):
    for kind, a, b in _boxes(buf, start, end):
        if kind == path[0]:
            if len(path) == 1:
                yield a, b
            else:
                yield from _find(buf, a, b, path[1:])


def _read_moov(stream):
    """Return the content of the top-level ``moov`` box (it can be at the end of the file)."""
    while True:
        header = stream.read(8)
        if len(header) < 8:
            return None
        size, kind = struct.unpack('>I4s', header)
        header_size = 8
        if size == 1:
            size = struct.unpack('>Q', stream.read(8))[0]
            header_size = 16
        if kind == b'moov':
            return stream.read(size - header_size) if size else stream.read()
        if size == 0:
            return None
        stream.seek(size - header_size, 1)


def video_info(stream):
    """Return {'fps', 'width', 'height', 'duration'} of the first video track, or None."""
    try:
        moov = _read_moov(stream)
        if not moov:
            return None
        for trak in _find(moov, 0, len(moov), ['trak']):
            mdia = next(_find(moov, *trak, ['mdia']), None)
            hdlr = mdia and next(_find(moov, *mdia, ['hdlr']), None)
            if not hdlr or moov[hdlr[0] + 8:hdlr[0] + 12] != b'vide':
                continue
            mdhd = next(_find(moov, *mdia, ['mdhd']))
            if moov[mdhd[0]] == 0:
                timescale, duration = struct.unpack('>II', moov[mdhd[0] + 12:mdhd[0] + 20])
            else:
                timescale, duration = struct.unpack('>IQ', moov[mdhd[0] + 20:mdhd[0] + 32])
            stbl = next(_find(moov, *mdia, ['minf', 'stbl']))
            stts = next(_find(moov, *stbl, ['stts']))
            count = struct.unpack('>I', moov[stts[0] + 4:stts[0] + 8])[0]
            frames = sum(struct.unpack('>I', moov[stts[0] + 8 + 8 * k:stts[0] + 12 + 8 * k])[0]
                         for k in range(count))
            stsd = next(_find(moov, *stbl, ['stsd']))
            width, height = struct.unpack('>HH', moov[stsd[0] + 40:stsd[0] + 44])
            seconds = duration / timescale if timescale else 0
            return {
                'fps': frames / seconds if seconds else 0,
                'width': width,
                'height': height,
                'duration': seconds,
            }
    except (struct.error, StopIteration, ValueError):
        return None
    return None
