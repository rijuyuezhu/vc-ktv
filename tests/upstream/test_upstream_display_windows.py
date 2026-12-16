"""VC-KTV integration tests for upstream karaoke display-window logic."""

from ktv_app.subtitles import display_windows, lyric_weight, sweep_midpoint
from ktv_app.timeline import Line, Style, Timeline, Unit


def make_line(line_id, text, start, end, *, display_kind="karaoke"):
    unit = Unit(
        id=f"{line_id}-unit",
        text=text,
        source_start=0,
        source_end=len(text),
        start=start,
        end=end,
    )
    return Line(
        id=line_id,
        text=text,
        display_kind=display_kind,
        start=start,
        end=end,
        units=[unit],
    )


def test_lyric_weight_counts_nfkc_alphanumeric_characters_without_casefolding():
    # NFKC expands the ligature, but case-folding sharp-s would count it twice.
    assert lyric_weight("ß ﬃ！") == 4


def test_sweep_midpoint_uses_display_character_weight():
    line = Line(
        id="line",
        text="ßA",
        start=10,
        end=14,
        units=[
            Unit(
                id="sharp-s",
                text="ß",
                source_start=0,
                source_end=1,
                start=10,
                end=12,
            ),
            Unit(
                id="letter-a",
                text="A",
                source_start=1,
                source_end=2,
                start=12,
                end=14,
            ),
        ],
    )

    # The two visible characters have equal weight, so the midpoint is their boundary.
    assert sweep_midpoint(line) == 12


def test_display_windows_calculates_each_active_midpoint_once(monkeypatch):
    lines = [
        make_line(str(index), "歌词", index * 3 + 1, index * 3 + 2)
        for index in range(4)
    ]
    lines.append(make_line("review", "待校对", 15, 16, display_kind="review"))
    timeline = Timeline(duration=20, lines=lines)
    calls = []

    def midpoint(line):
        calls.append(line.id)
        return (line.start + line.end) / 2

    monkeypatch.setattr("ktv_app.subtitles.sweep_midpoint", midpoint)
    windows = display_windows(timeline, Style(mode="double"))

    assert calls == ["0", "1", "2", "3"]
    assert [windows[str(index)]["midpoint"] for index in range(4)] == [
        1.5,
        4.5,
        7.5,
        10.5,
    ]
    assert [
        (windows[str(index)]["start"], windows[str(index)]["end"]) for index in range(4)
    ] == [(1, 4.5), (1, 7.5), (4.5, 10.5), (7.5, 11.5)]
    assert windows["review"] == {"start": 15, "end": 16, "slot": "review"}
