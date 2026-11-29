"""Validate optional provider line timing without claiming acoustic alignment."""

from __future__ import annotations

import re

from vc_ktv.pipeline import LEADING_CREDIT, clean_lyric_text
from vc_ktv.rendering.karaoke import LINE_STAMP, parse_lrc, seconds


def provider_timeline(raw: str, confirmed: str) -> str | None:
    """Return canonical line-timed LRC only if every confirmed lyric line is timed.

    Untimed metadata/credits may be omitted. An untimed *sung* line, a
    malformed sequence, or different lyrics must NOT silently gain timings.
    """
    if not raw or not confirmed:
        return None
    offsets = re.findall(r"\[offset\s*:\s*([+-]?\d+)\s*\]", raw, re.I)
    if len(set(offsets)) > 1:
        return None
    provider_offset = int(offsets[0]) / 1000 if offsets else 0
    try:
        records = parse_lrc(raw)
    except ValueError:
        return None
    if len(records) < 2:
        return None
    # Ignore standalone timestamps: providers use them for instrumental gaps.
    # They are not lyric records, and parse_lrc intentionally skips them.
    # Still reject reordered/duplicate timestamps on sung lyric lines; leading
    # production credits do not need distinct timestamps.
    starts = []
    started = False
    for line in raw.splitlines():
        text = line.strip()
        line_starts = []
        while match := LINE_STAMP.match(text):
            line_starts.append(_timestamp(match.group(1)))
            text = text[match.end() :]
        if text.strip() and line_starts:
            if not started and LEADING_CREDIT.match(text.strip()):
                continue
            started = True
            starts.extend(line_starts)
    started, sung_records = False, []
    for row in records:
        if not started and LEADING_CREDIT.match(row["text"].strip()):
            continue
        started = True
        sung_records.append(row)
    if len(starts) != len(sung_records) or any(
        b <= a for a, b in zip(starts, starts[1:], strict=False)
    ):
        return None
    cleaned = clean_lyric_text(raw)
    if cleaned != confirmed:
        return None
    normalized = []
    for row in sung_records:
        value = row["text"].strip()
        if not value or row["start"] + provider_offset < 0:
            return None
        # Enhanced LRC carries at least as much information as line LRC.
        # Reuse its reliable line start rather than rejecting the entire song.
        normalized.append(f"[{_stamp(row['start'] + provider_offset)}]{value}")
    if (
        len(normalized) < 2
        or "\n".join(line.split("]", 1)[1] for line in normalized) != confirmed
    ):
        return None
    return "\n".join(normalized)


def project_provider_timeline(raw: str, original_text: str, selected: list[int]) -> str:
    """Project selected source lines onto their actual LRC stamps, never retime them."""
    all_lines = clean_lyric_text(raw, keep_leading_credits=True).splitlines()
    if all_lines != original_text.splitlines():
        raise ValueError("校正歌词与原始来源不匹配")
    stamped = []
    for raw_line in raw.splitlines():
        display = clean_lyric_text(raw_line, keep_leading_credits=True)
        if not display:
            continue
        rows = parse_lrc(raw_line) if LINE_STAMP.match(raw_line.strip()) else []
        if len(rows) > 1 or (rows and rows[0]["text"].strip() != display):
            raise ValueError("来源歌词包含无法校正的时间标签")
        stamped.append(rows[0]["start"] if rows else None)
    if len(stamped) != len(all_lines):
        raise ValueError("来源歌词行数与时间轴不匹配")
    if any(stamped[index] is None for index in selected):
        raise ValueError("保留的歌词中有无时间戳行，请改用普通歌词对齐")
    offsets = re.findall(r"\[offset\s*:\s*([+-]?\d+)\s*\]", raw, re.I)
    if len(set(offsets)) > 1:
        raise ValueError("来源包含冲突的全局偏移")
    provider_offset = int(offsets[0]) / 1000 if offsets else 0
    return "\n".join(
        f"[{_stamp(stamped[index] + provider_offset)}]{all_lines[index]}"
        for index in selected
    )


def _timestamp(stamp: str) -> float:
    match = re.fullmatch(r"(\d{1,3}):([0-5]\d)(?:\.(\d{1,3}))?", stamp)
    if not match:
        raise ValueError("invalid timestamp")
    return seconds(match.groups())


def _stamp(seconds: float) -> str:
    value = round(seconds * 100)
    return f"{value // 6000:02d}:{value // 100 % 60:02d}.{value % 100:02d}"


PROVIDER_BOUNDARY_TOLERANCE = 10
PROVIDER_LINE_MAX_SECONDS = 8


def provider_intervals(
    timed_lrc: str, offset_ms: int, duration: float
) -> list[tuple[float, float, str]]:
    """Clip minor boundary differences without shifting or stretching the song."""
    # Canonical provider LRC has one line per timestamp. Keep input order
    # here because parse_lrc sorts timestamps.
    records = [
        row
        for line in timed_lrc.splitlines()
        if line.strip()
        for row in parse_lrc(line)
    ]
    if len(records) < 2 or any(row["units"] for row in records):
        raise ValueError("来源需要至少两行逐句时间轴")
    offset = offset_ms / 1000
    times = [row["start"] + offset for row in records]
    if any(b <= a for a, b in zip(times, times[1:], strict=False)):
        raise ValueError("来源 LRC 时间戳重复或倒退")
    if (
        duration <= 0
        or times[0] < -PROVIDER_BOUNDARY_TOLERANCE
        or times[-1] > duration + PROVIDER_BOUNDARY_TOLERANCE
    ):
        raise ValueError("来源 LRC 时间轴超出视频边界；请检查翻唱版本和偏移")
    # Output uses centiseconds. Check boundaries at that precision as well
    # so rounding cannot produce a line exactly at or beyond media end.
    times = [round(t * 100) / 100 for t in times]
    if any(b <= a for a, b in zip(times, times[1:], strict=False)):
        raise ValueError("来源 LRC 时间戳重复或倒退")
    clipped = []
    for i, (t, row) in enumerate(zip(times, records, strict=True)):
        if t >= duration:
            break
        next_start = times[i + 1] if i + 1 < len(times) else duration
        end = min(next_start, t + PROVIDER_LINE_MAX_SECONDS, duration)
        if end <= 0 or (t < 0 and i + 1 == len(times)):
            continue
        clipped.append((max(0.0, t), end, row["text"]))
    if not clipped:
        raise ValueError("来源 LRC 时间轴超出视频边界；请检查翻唱版本和偏移")
    return clipped


def intervals_lrc(intervals: list[tuple[float, float, str]]) -> str:
    return "\n".join(f"[{_stamp(start)}]{text}" for start, _, text in intervals)


def offset_timeline(timed_lrc: str, offset_ms: int, duration: float) -> str:
    return intervals_lrc(provider_intervals(timed_lrc, offset_ms, duration))
