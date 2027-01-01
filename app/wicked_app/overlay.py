from __future__ import annotations

import ctypes
import os
import subprocess
import time
import traceback
from ctypes import wintypes
from pathlib import Path
from typing import Callable

from PIL import Image, ImageChops


GAME_TITLE = "NoRestForTheWicked"
WINDOW_CLASS = "WickedOverlay"
EDGE_PATHS = tuple(
    Path(os.environ.get(root, "")) / "Microsoft" / "Edge" / "Application" / "msedge.exe"
    for root in ("ProgramFiles(x86)", "ProgramFiles")
)
WINDOW_BORDER = 120  # a hidden Edge window shows a bit less than its height
CELL_WIDTH, CELL_HEIGHT, SHEET_COLUMNS, SHEET_CARDS = 400, 800, 4, 12
DESIGN_HEIGHT = 1080  # the card has its normal size on a screen of this height

WS_POPUP = 0x80000000
WS_EX_TOPMOST, WS_EX_TRANSPARENT, WS_EX_TOOLWINDOW, WS_EX_LAYERED, WS_EX_NOACTIVATE = 0x8, 0x20, 0x80, 0x80000, 0x08000000
SW_HIDE, SW_SHOWNOACTIVATE = 0, 4
ULW_ALPHA, AC_SRC_ALPHA = 2, 1
PM_REMOVE = 1
QS_ALLINPUT = 0x04FF
WM_HOTKEY = 0x0312
MOD_NOREPEAT = 0x4000
VK_F7, VK_F8, VK_F9 = 0x76, 0x77, 0x78
BOTH_STICKS = 0x0040 | 0x0080
CONTROLLERS = 4
SECONDS_BETWEEN_CONTROLLER_SEARCHES = 3.0
IN_PICTURES, NOT_IN_PICTURES = 0x0, 0x11
COPY_WITH_LAYERED_WINDOWS = 0x40CC0020
SECONDS_TO_LEAVE_THE_PICTURE = 0.05
PER_MONITOR_AWARE_V2 = ctypes.c_void_p(-4)

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

draw_in_window: Callable[[str, float, int, int], Image.Image] | None = None  # the app window sets this, see card_drawer.py

WindowProcedure = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)


class WindowClass(ctypes.Structure):
    _fields_ = [
        ("style", wintypes.UINT),
        ("procedure", WindowProcedure),
        ("class_extra", ctypes.c_int),
        ("window_extra", ctypes.c_int),
        ("instance", wintypes.HINSTANCE),
        ("icon", wintypes.HANDLE),
        ("cursor", wintypes.HANDLE),
        ("background", wintypes.HANDLE),
        ("menu_name", wintypes.LPCWSTR),
        ("class_name", wintypes.LPCWSTR),
    ]


class ControllerState(ctypes.Structure):
    _fields_ = [("packet", wintypes.DWORD), ("buttons", wintypes.WORD), ("triggers", ctypes.c_ubyte * 2), ("sticks", ctypes.c_short * 4)]


class BlendFunction(ctypes.Structure):
    _fields_ = [("operation", ctypes.c_ubyte), ("flags", ctypes.c_ubyte), ("alpha", ctypes.c_ubyte), ("format", ctypes.c_ubyte)]


class BitmapHeader(ctypes.Structure):
    _fields_ = [
        ("size", wintypes.DWORD),
        ("width", wintypes.LONG),
        ("height", wintypes.LONG),
        ("planes", wintypes.WORD),
        ("bits", wintypes.WORD),
        ("compression", wintypes.DWORD),
        ("image_size", wintypes.DWORD),
        ("x_density", wintypes.LONG),
        ("y_density", wintypes.LONG),
        ("colours_used", wintypes.DWORD),
        ("colours_important", wintypes.DWORD),
    ]


def _declare(library: ctypes.WinDLL, name: str, result: object, *arguments: object) -> None:
    function = getattr(library, name)
    function.restype, function.argtypes = result, arguments


_POINT, _SIZE, _RECT, _MSG = (ctypes.POINTER(kind) for kind in (wintypes.POINT, wintypes.SIZE, wintypes.RECT, wintypes.MSG))
_declare(kernel32, "GetModuleHandleW", wintypes.HMODULE, wintypes.LPCWSTR)
_declare(user32, "SetThreadDpiAwarenessContext", ctypes.c_void_p, ctypes.c_void_p)
_declare(user32, "RegisterClassW", wintypes.ATOM, ctypes.POINTER(WindowClass))
_declare(user32, "UnregisterClassW", wintypes.BOOL, wintypes.LPCWSTR, wintypes.HINSTANCE)
_declare(user32, "DefWindowProcW", ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
_declare(
    user32, "CreateWindowExW", wintypes.HWND, wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
)
_declare(user32, "DestroyWindow", wintypes.BOOL, wintypes.HWND)
_declare(user32, "ShowWindow", wintypes.BOOL, wintypes.HWND, ctypes.c_int)
_declare(user32, "FindWindowW", wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR)
_declare(user32, "GetForegroundWindow", wintypes.HWND)
_declare(user32, "SetWindowDisplayAffinity", wintypes.BOOL, wintypes.HWND, wintypes.DWORD)
_declare(user32, "GetCursorPos", wintypes.BOOL, _POINT)
_declare(user32, "GetWindowRect", wintypes.BOOL, wintypes.HWND, _RECT)
_declare(user32, "GetDC", wintypes.HDC, wintypes.HWND)
_declare(user32, "ReleaseDC", ctypes.c_int, wintypes.HWND, wintypes.HDC)
_declare(
    user32, "UpdateLayeredWindow", wintypes.BOOL, wintypes.HWND, wintypes.HDC, _POINT, _SIZE, wintypes.HDC, _POINT,
    wintypes.COLORREF, ctypes.POINTER(BlendFunction), wintypes.DWORD,
)
_declare(user32, "RegisterHotKey", wintypes.BOOL, wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT)
_declare(user32, "UnregisterHotKey", wintypes.BOOL, wintypes.HWND, ctypes.c_int)
_declare(user32, "PeekMessageW", wintypes.BOOL, _MSG, wintypes.HWND, wintypes.UINT, wintypes.UINT, wintypes.UINT)
_declare(user32, "MsgWaitForMultipleObjects", wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.BOOL, wintypes.DWORD, wintypes.DWORD)
_declare(user32, "IsWindowVisible", wintypes.BOOL, wintypes.HWND)
_declare(user32, "DispatchMessageW", ctypes.c_ssize_t, _MSG)
_declare(gdi32, "CreateCompatibleDC", wintypes.HDC, wintypes.HDC)
_declare(gdi32, "DeleteDC", wintypes.BOOL, wintypes.HDC)
_declare(gdi32, "SelectObject", wintypes.HGDIOBJ, wintypes.HDC, wintypes.HGDIOBJ)
_declare(gdi32, "DeleteObject", wintypes.BOOL, wintypes.HGDIOBJ)
_declare(
    gdi32, "BitBlt", wintypes.BOOL, wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wintypes.HDC, ctypes.c_int, ctypes.c_int, wintypes.DWORD,
)
_declare(
    gdi32, "CreateDIBSection", wintypes.HBITMAP, wintypes.HDC, ctypes.POINTER(BitmapHeader), wintypes.UINT,
    ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD,
)


def find_game() -> int | None:
    return user32.FindWindowW("UnityWndClass", GAME_TITLE)


def window_rect(window: int) -> tuple[int, int, int, int]:
    rect = wintypes.RECT()
    user32.GetWindowRect(window, ctypes.byref(rect))
    return rect.left, rect.top, rect.right, rect.bottom


def is_game_in_front() -> bool:
    game = find_game()
    return game is not None and user32.GetForegroundWindow() == game


def take_picture(area: tuple[int, int, int, int]) -> Image.Image:
    """A picture of the screen without the windows of this app. Pictures that the player takes still show them."""
    own_windows = [handle for handle in list(OverlayWindow.open_windows) if user32.IsWindowVisible(handle)]
    for handle in own_windows:
        user32.SetWindowDisplayAffinity(handle, NOT_IN_PICTURES)
    try:
        if own_windows:
            time.sleep(SECONDS_TO_LEAVE_THE_PICTURE)
        return copy_screen(area)
    finally:
        for handle in own_windows:
            user32.SetWindowDisplayAffinity(handle, IN_PICTURES)


def copy_screen(area: tuple[int, int, int, int]) -> Image.Image:
    """Only this part of the screen. Pillow copies all screens first, which takes ten times as long for a small part."""
    left, top, right, bottom = area
    width, height = right - left, bottom - top
    screen = user32.GetDC(None)
    memory = gdi32.CreateCompatibleDC(screen)
    header = BitmapHeader(size=ctypes.sizeof(BitmapHeader), width=width, height=-height, planes=1, bits=32)
    pixels = ctypes.c_void_p()
    bitmap = gdi32.CreateDIBSection(memory, ctypes.byref(header), 0, ctypes.byref(pixels), None, 0)
    previous = gdi32.SelectObject(memory, bitmap)
    try:
        if not gdi32.BitBlt(memory, 0, 0, width, height, screen, left, top, COPY_WITH_LAYERED_WINDOWS):
            raise ctypes.WinError(ctypes.get_last_error())
        return Image.frombytes("RGB", (width, height), ctypes.string_at(pixels, width * height * 4), "raw", "BGRX")
    finally:
        gdi32.SelectObject(memory, previous)
        gdi32.DeleteObject(bitmap)
        gdi32.DeleteDC(memory)
        user32.ReleaseDC(None, screen)


def pointer_place() -> tuple[int, int]:
    point = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(point))
    return point.x, point.y


def use_real_pixels() -> None:
    """Window sizes in this thread are in screen pixels, whatever the Windows scale is."""
    user32.SetThreadDpiAwarenessContext(PER_MONITOR_AWARE_V2)


def wait_for_key(seconds: float) -> None:
    """Wait, but stop at once when a key of this thread is pressed."""
    user32.MsgWaitForMultipleObjects(0, None, False, round(seconds * 1000), QS_ALLINPUT)


def handle_messages() -> bool:
    """Handle the window messages of this thread. True when the key of this thread was pressed."""
    message, is_pressed = wintypes.MSG(), False
    while user32.PeekMessageW(ctypes.byref(message), None, 0, 0, PM_REMOVE):
        is_pressed = is_pressed or message.message == WM_HOTKEY
        user32.DispatchMessageW(ctypes.byref(message))
    return is_pressed


class HotKey:
    """One key, on one thread. Windows gives it to this app only while it listens, so it keeps working in other programs."""

    def __init__(self, key: int) -> None:
        self._key = key
        self._is_listening = False
        self.is_taken = False

    def listen(self, is_wanted: bool) -> bool:
        """False when another program already has the key."""
        if is_wanted == self._is_listening:
            return True
        self._is_listening = is_wanted
        if is_wanted:
            self.is_taken = not user32.RegisterHotKey(None, self._key, MOD_NOREPEAT, self._key)
            return not self.is_taken
        user32.UnregisterHotKey(None, self._key)
        return True

    def was_pressed(self) -> bool:
        return handle_messages()


class ListKeys(HotKey):
    """F7, or both sticks of the controller pressed at once. The controller is only read: the game gets the same buttons."""

    def __init__(self) -> None:
        super().__init__(VK_F7)
        self._read_controller = ctypes.WinDLL("xinput1_4").XInputGetState
        self._controller: int | None = None
        self._next_search = 0.0
        self._were_sticks_down = False

    def was_pressed(self) -> bool:
        is_key_pressed = super().was_pressed()
        are_sticks_down = self._is_listening and self._buttons() & BOTH_STICKS == BOTH_STICKS
        is_new_press = are_sticks_down and not self._were_sticks_down
        self._were_sticks_down = are_sticks_down
        return is_key_pressed or is_new_press

    def _buttons(self) -> int:
        state = ControllerState()
        if self._controller is not None and self._read_controller(self._controller, ctypes.byref(state)) == 0:
            return state.buttons
        self._controller = None
        if time.monotonic() >= self._next_search:  # asking for a controller that is not there is slow
            self._next_search = time.monotonic() + SECONDS_BETWEEN_CONTROLLER_SEARCHES
            self._controller = next((index for index in range(CONTROLLERS) if self._read_controller(index, ctypes.byref(state)) == 0), None)
        return 0


def show_over_game(address: str, work_dir: Path, seconds: float) -> None:
    """Draw a page of the app and show it at the right side of the game. It goes away when you leave the game."""
    window = OverlayWindow()
    try:
        if (game := find_game()) is None:
            return
        area = window_rect(game)
        card = draw_card(address, work_dir, card_scale(area))
        end = time.monotonic() + seconds
        if is_game_in_front():
            window.show(card, *card_place(area, card))
        while is_game_in_front() and time.monotonic() < end:
            handle_messages()
            time.sleep(0.05)
    finally:
        window.close()


def card_scale(area: tuple[int, int, int, int]) -> float:
    return (area[3] - area[1]) / DESIGN_HEIGHT


def card_place(area: tuple[int, int, int, int], card: Image.Image) -> tuple[int, int]:
    _, top, right, bottom = area
    return right - card.width - round(24 * card_scale(area)), top + (bottom - top - card.height) // 2


def list_place(area: tuple[int, int, int, int], picture: Image.Image) -> tuple[int, int]:
    left, top, _, bottom = area
    return left + round(24 * card_scale(area)), top + (bottom - top - picture.height) // 2


def draw_card(address: str, work_dir: Path, scale: float) -> Image.Image:
    return _visible_part(_draw_page(address, work_dir, scale, 800, DESIGN_HEIGHT - 40))


def draw_sheet(address: str, work_dir: Path, scale: float, count: int) -> list[Image.Image]:
    """Several cards in one picture, because one drawing is faster than twelve."""
    rows = -(-count // SHEET_COLUMNS)
    sheet = _draw_page(address, work_dir, scale, CELL_WIDTH * SHEET_COLUMNS, CELL_HEIGHT * rows + WINDOW_BORDER)
    cards = []
    for index in range(count):
        row, column = divmod(index, SHEET_COLUMNS)
        corners = (column * CELL_WIDTH, row * CELL_HEIGHT, (column + 1) * CELL_WIDTH, (row + 1) * CELL_HEIGHT)
        cards.append(_visible_part(sheet.crop([round(corner * scale) for corner in corners])))
    return cards


def _visible_part(image: Image.Image) -> Image.Image:
    if (visible := image.getchannel("A").getbbox()) is None:
        raise RuntimeError("The card is empty")
    return image.crop(visible)


def _draw_page(address: str, work_dir: Path, scale: float, width: int, height: int) -> Image.Image:
    """A page of the app as a picture with a clear background. Edge draws it when the app has no window."""
    if draw_in_window:
        try:
            return draw_in_window(address, scale, width, height)
        except Exception:  # Edge is slower, but the card still comes
            traceback.print_exc()
    image = _draw_page_once(address, work_dir, scale, width, height)
    if image.getchannel("A").getbbox() is None:  # the first start of Edge in a new folder can give an empty picture
        image = _draw_page_once(address, work_dir, scale, width, height)
    return image


def _draw_page_once(address: str, work_dir: Path, scale: float, width: int, height: int) -> Image.Image:
    edge = next((path for path in EDGE_PATHS if path.is_file()), None)
    if edge is None:
        raise RuntimeError("Microsoft Edge was not found")
    work_dir.mkdir(parents=True, exist_ok=True)
    picture = work_dir / "card.png"
    picture.unlink(missing_ok=True)
    subprocess.run(
        [
            str(edge),
            "--headless",
            "--no-first-run",
            "--disable-gpu",
            "--disable-extensions",
            "--disable-background-networking",
            "--hide-scrollbars",
            "--default-background-color=00000000",
            "--virtual-time-budget=5000",
            f"--user-data-dir={work_dir / 'edge'}",
            f"--force-device-scale-factor={scale}",
            f"--window-size={width},{height}",
            f"--screenshot={picture}",
            address,
        ],
        check=True,
        capture_output=True,
        timeout=30,
        creationflags=subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS,  # the game goes first
    )
    return Image.open(picture).convert("RGBA")


def _premultiplied_bgra(image: Image.Image) -> bytes:
    red, green, blue, alpha = image.convert("RGBA").split()
    red, green, blue = (ImageChops.multiply(colour, alpha) for colour in (red, green, blue))
    return Image.merge("RGBA", (blue, green, red, alpha)).tobytes()


class OverlayWindow:
    """A picture on top of the game. Mouse and keyboard go to the game. Use it on one thread."""

    open_windows: set[int] = set()

    def __init__(self) -> None:
        use_real_pixels()
        self._class_name = f"{WINDOW_CLASS}{id(self)}"  # a list and a card can be open together
        self._procedure = WindowProcedure(user32.DefWindowProcW)
        self._instance = kernel32.GetModuleHandleW(None)
        window_class = WindowClass(procedure=self._procedure, instance=self._instance, class_name=self._class_name)
        if not user32.RegisterClassW(ctypes.byref(window_class)):
            raise ctypes.WinError(ctypes.get_last_error())
        self.handle = user32.CreateWindowExW(
            WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOPMOST | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW,
            self._class_name, "Wicked overlay", WS_POPUP, 0, 0, 1, 1, None, None, self._instance, None,
        )
        if not self.handle:
            raise ctypes.WinError(ctypes.get_last_error())
        self.open_windows.add(self.handle)

    def show(self, image: Image.Image, left: int, top: int) -> None:
        self.prepare(image, left, top)
        self.show_again()

    def show_again(self) -> None:
        user32.ShowWindow(self.handle, SW_SHOWNOACTIVATE)

    def prepare(self, image: Image.Image, left: int, top: int) -> None:
        """Load the picture. A hidden window stays hidden."""
        screen = user32.GetDC(None)
        memory = gdi32.CreateCompatibleDC(screen)
        header = BitmapHeader(size=ctypes.sizeof(BitmapHeader), width=image.width, height=-image.height, planes=1, bits=32)
        pixels = ctypes.c_void_p()
        bitmap = gdi32.CreateDIBSection(memory, ctypes.byref(header), 0, ctypes.byref(pixels), None, 0)
        content = _premultiplied_bgra(image)
        ctypes.memmove(pixels, content, len(content))
        previous = gdi32.SelectObject(memory, bitmap)
        is_drawn = user32.UpdateLayeredWindow(
            self.handle, screen, ctypes.byref(wintypes.POINT(left, top)), ctypes.byref(wintypes.SIZE(*image.size)),
            memory, ctypes.byref(wintypes.POINT(0, 0)), 0, ctypes.byref(BlendFunction(alpha=255, format=AC_SRC_ALPHA)), ULW_ALPHA,
        )
        error = ctypes.get_last_error()
        gdi32.SelectObject(memory, previous)
        gdi32.DeleteObject(bitmap)
        gdi32.DeleteDC(memory)
        user32.ReleaseDC(None, screen)
        if not is_drawn:
            raise ctypes.WinError(error)

    def hide(self) -> None:
        user32.ShowWindow(self.handle, SW_HIDE)

    def close(self) -> None:
        self.open_windows.discard(self.handle)
        user32.DestroyWindow(self.handle)
        user32.UnregisterClassW(self._class_name, self._instance)
