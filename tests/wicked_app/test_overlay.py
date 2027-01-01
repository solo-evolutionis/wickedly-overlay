import sys
from pathlib import Path

import pytest
from PIL import Image

from app.wicked_app.overlay_check import CLOCK_START, compare, is_fast_enough, read_frames


GAME, OTHER_PROGRAM = 0x5C94, 0x04D0


def _frames(path: Path, *blocks: tuple[int, int]) -> Path:
    """Ten seconds per block with an even frame rate, in the layout that tracerpt writes."""
    rows = ["  Event Name,       Type,     Event ID,        PID,           Clock-Time, Kernel(ms)", "  EventTrace,     Header,            0, 0x00005C94,   116444737000000000,          0"]
    for start, rate in blocks:
        for frame in range(rate * 10):
            clock = CLOCK_START + start * 10_000_000 + frame * 10_000_000 // rate
            rows += [f"Microsoft-Windows-DXGI, {event}, {process:#010x}, {clock}, 0" for event, process in (("Start, 42", GAME), ("Stop, 43", GAME), ("Start, 42", OTHER_PROGRAM))]
    path.write_text("\n".join(rows))
    return path


def test_the_frame_rate_is_compared_with_and_without_the_card(tmp_path):
    path = _frames(tmp_path / "frames.csv", (100, 100), (110, 50))
    result = compare(read_frames(path, GAME), [(False, 100, 110), (True, 110, 120)])

    assert (result["without"]["fps"], result["with"]["fps"]) == (100, 50)
    assert not is_fast_enough(result)
    assert is_fast_enough({"without": result["with"], "with": result["with"]})


def test_slow_frames_count_only_outside_the_normal_range_of_the_game():
    without = {"fps": 120.0, "slowest1PercentFps": 87.0, "slowestBlocks": [104.0, 79.0, 74.0, 95.0]}

    assert is_fast_enough({"without": without, "with": {"fps": 119.0, "slowest1PercentFps": 80.0}})
    assert not is_fast_enough({"without": without, "with": {"fps": 119.0, "slowest1PercentFps": 60.0}})
    assert not is_fast_enough({"without": without, "with": {"fps": 110.0, "slowest1PercentFps": 90.0}})


def test_a_recording_without_frames_gives_no_result(tmp_path):
    path = _frames(tmp_path / "frames.csv", (100, 100))
    with pytest.raises(ValueError, match="with the overlay"):
        compare(read_frames(path, GAME), [(False, 100, 110), (True, 200, 210)])


@pytest.mark.skipif(sys.platform != "win32", reason="the overlay needs Windows")
def test_the_overlay_window_takes_no_clicks_and_no_focus():
    from app.wicked_app import overlay

    before = overlay.user32.GetForegroundWindow()
    window = overlay.OverlayWindow()
    try:
        window.show(Image.new("RGBA", (4, 4), (255, 0, 0, 128)), 0, 0)
        overlay.handle_messages()
        assert overlay.window_rect(window.handle) == (0, 0, 4, 4)
        assert overlay.user32.GetForegroundWindow() == before
    finally:
        window.close()
    assert overlay._premultiplied_bgra(Image.new("RGBA", (1, 1), (255, 0, 0, 128))) == bytes((0, 0, 128, 128))


@pytest.mark.skipif(sys.platform != "win32", reason="the overlay needs Windows")
def test_both_sticks_count_once(monkeypatch):
    from app.wicked_app import overlay

    buttons = 0
    monkeypatch.setattr(overlay.BothSticks, "_buttons", lambda self: buttons)
    sticks = overlay.BothSticks()

    def press(new_buttons: int) -> bool:
        nonlocal buttons
        buttons = new_buttons
        return sticks.was_pressed()

    left_stick, right_stick = 0x0040, 0x0080
    assert [press(left_stick), press(right_stick), press(0)] == [False, False, False]
    assert [press(left_stick | right_stick), press(left_stick | right_stick)] == [True, False]
    assert [press(0), press(left_stick | right_stick)] == [False, True]


@pytest.mark.skipif(sys.platform != "win32", reason="the overlay needs Windows")
def test_the_picture_of_the_screen_leaves_out_the_windows_of_the_app():
    import time

    from PIL import Image, ImageGrab

    from app.wicked_app import overlay

    pink = (255, 0, 255)
    window = overlay.OverlayWindow()
    try:
        window.show(Image.new("RGBA", (4, 4), (*pink, 255)), 0, 0)
        time.sleep(0.2)
        assert overlay.take_picture((0, 0, 4, 4)).getpixel((1, 1)) != pink
        time.sleep(0.2)
        assert ImageGrab.grab((0, 0, 4, 4)).getpixel((1, 1)) == pink
    finally:
        window.close()
    assert not overlay.OverlayWindow.open_windows


@pytest.mark.skipif(sys.platform != "win32", reason="the overlay needs Windows")
def test_no_window_of_the_app_can_be_seen_while_another_thread_takes_a_picture(monkeypatch):
    import threading
    import time
    from types import SimpleNamespace

    from app.wicked_app import overlay

    visible, hidden_from_pictures, seen = {1}, set(), []

    def copy_screen(area):
        time.sleep(0.02)
        seen.append(visible - hidden_from_pictures)

    monkeypatch.setattr(overlay, "user32", SimpleNamespace(
        IsWindowVisible=lambda handle: handle in visible,
        SetWindowDisplayAffinity=lambda handle, wanted: hidden_from_pictures.discard(handle) if wanted == overlay.IN_PICTURES else hidden_from_pictures.add(handle),
        ShowWindow=lambda handle, how: visible.add(handle),
    ))
    monkeypatch.setattr(overlay, "copy_screen", copy_screen)
    monkeypatch.setattr(overlay.OverlayWindow, "open_windows", {1, 2})
    new_window = overlay.OverlayWindow.__new__(overlay.OverlayWindow)
    new_window.handle = 2
    threads = [threading.Thread(target=overlay.take_picture, args=((0, 0, 1, 1),)) for _ in range(2)]
    threads[0].start()
    time.sleep(0.02)
    threads[1].start()
    opening = threading.Thread(target=new_window.show_again)
    time.sleep(0.01)
    opening.start()
    for thread in (threads[0], threads[1]):
        thread.join()
    opening.join()

    assert seen == [set(), set()]
    assert (visible, hidden_from_pictures) == ({1, 2}, set())


@pytest.mark.skipif(sys.platform != "win32", reason="the overlay needs Windows")
def test_edge_draws_the_card_only_when_the_window_cannot(tmp_path, monkeypatch):
    from app.wicked_app import overlay

    red, blue = (Image.new("RGBA", (2, 2), colour) for colour in ("red", "blue"))
    monkeypatch.setattr(overlay, "_draw_page_once", lambda *_arguments: blue)
    monkeypatch.setattr(overlay, "draw_in_window", lambda *_arguments: red)
    assert overlay.draw_card("address", tmp_path, 1).getpixel((0, 0)) == (255, 0, 0, 255)

    def fail(*_arguments):
        raise TimeoutError

    for broken in (fail, None):
        monkeypatch.setattr(overlay, "draw_in_window", broken)
        assert overlay.draw_card("address", tmp_path, 1).getpixel((0, 0)) == (0, 0, 255, 255)
