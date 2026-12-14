"""Vorbis comments: общий разбор для Vorbis, OpusTags и FLAC."""

MAX_FIELDS = 64
MAX_FIELD_BYTES = 4096


def _le32(data, pos):
    if pos < 0 or pos + 4 > len(data):
        return -1
    return (data[pos] | (data[pos + 1] << 8)
            | (data[pos + 2] << 16) | (data[pos + 3] << 24))


def parse_comments(data, start=0, end=None, max_fields=MAX_FIELDS):
    """Разобрать блок комментариев; вернуть `{"title": ...}` или None."""
    if end is None:
        end = len(data)
    if start < 0 or start >= end:
        return None
    pos = start
    vendor_len = _le32(data, pos)
    if vendor_len < 0 or pos + 4 + vendor_len > end:
        return None
    pos += 4 + vendor_len
    count = _le32(data, pos)
    if count < 0:
        return None
    pos += 4
    fields = {}
    limit = count if count < max_fields else max_fields
    for _ in range(limit):
        if pos + 4 > end:
            break
        length = _le32(data, pos)
        if length < 0 or pos + 4 + length > end:
            break
        pos += 4
        if 0 < length <= MAX_FIELD_BYTES:
            seg_start = pos
            seg_end = pos + length
            eq = -1
            for index in range(seg_start, seg_end):
                if data[index] == 0x3D:
                    eq = index
                    break
            if eq > seg_start:
                key = bytes(
                    data[seg_start:eq]).decode("ascii", "replace").strip().upper()
                if key in ("TITLE", "ARTIST", "STREAMTITLE"):
                    value = bytes(
                        data[eq + 1:seg_end]).decode(
                            "utf-8", "replace").strip()
                    if value and key not in fields:
                        fields[key] = value
        pos += length
    title = fields.get("TITLE", "")
    artist = fields.get("ARTIST", "")
    streamtitle = fields.get("STREAMTITLE", "")
    if title:
        value = (artist + " - " + title) if artist else title
        return {"title": value}
    if streamtitle:
        return {"title": streamtitle}
    if artist:
        return {"title": artist}
    return None
