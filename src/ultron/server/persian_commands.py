"""Persian shortcuts that run without the model: "open X" and "write ... in Notepad".

A small local model often answers "done" without calling any tool, so the
frequent commands are matched here and the reply says what really happened.
"""

from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import time

logger = logging.getLogger(__name__)

_NOTE = r"(?:(?:نوت|نت)\s?پد|note\s?pad)"
_APPS = {
    "notepad": _NOTE,
    "telegram": r"تلگرام|telegram",
    "claude": r"کلود|کلاود|claude",
    "outlook": r"ا[وؤ]?ت\s?لوک|اوت\s?لوک|outlook",
    "chrome": r"(?:گوگل )?کروم|chrome",
    "microsoft edge": r"(?:مایکروسافت )?(?:اج|ایج)|edge",
    "calculator": r"ماشین\s?حساب|calculator",
    "excel": r"اکسل|excel",
    "word": r"ورد|word",
    "settings": r"تنظیمات(?: ویندوز)?",
    "file explorer": r"فایل اکسپلورر|file explorer",
}
# Matched anywhere in the sentence: people say "no, I closed it, open Notepad".
_OPEN = r"(?:\s+(?:را|رو))?\s+(?:باز(?:ش)?|وا(?:ش)?)\s?(?:کن|بکن)"
_END = r"(?:\s+(?:لطفا|لطفاً))?[\s.!؟?،]*$"
_NOT_A_COMMAND = re.compile(r"چطور|چجوری|چگونه|باز\s?نکن|وا\s?نکن|ننویس")

_OPEN_APP = [
    (name, re.compile(rf"(?<!\w)(?:{pat})" + _OPEN + _END, re.I))
    for name, pat in _APPS.items()
]
_BODY = r"\s+بنویس(?:ید)?\s*(?:که\s+)?[:،]?\s*(?P<text>.+)$"
_WRITE = [
    # "... notepad ... write X"
    re.compile(rf"(?<!\w){_NOTE}(?!\w).{{0,40}}?(?<!\w)" + _BODY.removeprefix(r"\s+"), re.I | re.S),
    # "write X in it"
    re.compile(r"(?<!\w)(?:توش|داخلش|تو اون)" + _BODY, re.I | re.S),
]
# Right after using Notepad, "write X" alone means Notepad. Up to two words may
# come first, because the recognizer often garbles "in it".
_FOLLOW = re.compile(r"^(?:\S+\s+){0,2}?بنویس(?:ید)?\s*(?:که\s+)?[:،]?\s*(?P<text>.+)$", re.S)
_FOLLOW_S = 180
_last_note = 0.0
_target = "notepad"  # where a bare "write X" goes

# Telegram's own "Saved Messages" chat
_SAVED = r"(?:سیو\s?(?:مسیج|مسج)(?:\s?(?:ز|ها))?|پیام\s?(?:های)?\s?ذخیره\s?شده|saved?\s?messages?)"
_SAVED_WRITE = re.compile(
    rf"{_SAVED}.{{0,60}}?(?<!\w)بنویس(?:ید)?\s*(?:که\s+)?[:،]?\s*(?P<text>.+)$", re.I | re.S
)
_SAVED_OPEN = re.compile(_SAVED + _OPEN + _END, re.I)

# process names that differ from the app name, for bringing the window forward
_WINDOW = {"word": "winword", "claude": "claude"}


def _norm(said: str) -> str:
    # one character for one character, so match positions fit the original text
    return said.translate(str.maketrans({"‌": " ", "ي": "ی", "ك": "ک"}))


def parse(said: str, note_recent: bool = False) -> tuple[str, str] | None:
    """("open", app) | ("write", text) | None."""
    original = said.strip()
    text = _norm(original)
    if _NOT_A_COMMAND.search(text):
        return None
    m = _SAVED_WRITE.search(text)
    if m:
        return "saved_write", " ".join(original[m.start("text") : m.end("text")].split())[:2000]
    if _SAVED_OPEN.search(text):
        return "saved", ""
    for pat in [*_WRITE, *([_FOLLOW] if note_recent else [])]:
        m = pat.search(text)
        if m:
            body = original[m.start("text") : m.end("text")]
            return "write", " ".join(body.split())[:2000]
    for name, pat in _OPEN_APP:
        if pat.search(text):
            return "open", name
    return None


def _show(app: str) -> bool:
    """Bring the app's window to the front; False when Windows won't."""
    import uiautomation as auto

    from ultron.server import desktop_control as dc

    with auto.UIAutomationInitializerInThread():
        for _ in range(20):
            win = dc._window(app)
            if win is not None and dc.focus(win.NativeWindowHandle):
                return True
            time.sleep(0.25)
    return False


def _open_store_app(app: str) -> bool:
    """Microsoft Store apps have no Start Menu shortcut; ask Windows for them."""
    ps = "[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-StartApps | ConvertTo-Json"
    out = subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps],
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=20,
        check=False,
    ).stdout
    apps = json.loads(out or "[]")
    for entry in apps if isinstance(apps, list) else [apps]:
        if app in entry["Name"].lower() and "uninstall" not in entry["Name"].lower():
            os.startfile("shell:AppsFolder\\" + entry["AppID"])
            return True
    return False


def _open(app: str) -> bool:
    from ultron.server import pc_control

    result = pc_control.run("open_app", {"name": app}, f"open {app}")
    if not result.startswith("I couldn't"):
        return True
    if _open_store_app(app):
        return True
    if app == "telegram":  # portable copy: it still registers the tg: link type
        try:
            os.startfile("tg://")
            return True
        except OSError:
            pass
    return False


def _write(text: str) -> str:
    from ultron.server import desktop_control as dc

    _open("notepad")
    time.sleep(1.0)
    if not _show("notepad"):
        return "نتوانستم پنجرهٔ Notepad را جلو بیاورم، برای همین چیزی ننوشتم."
    dc.press("ctrl+n")  # a new tab, so nothing already open gets changed
    time.sleep(0.8)
    if not _show("notepad"):
        return "پنجرهٔ Notepad از جلو رفت، برای همین چیزی ننوشتم."
    dc.type_text(text)
    return "متن را در Notepad تایپ کردم."


def _saved(text: str) -> str:
    """Open Saved Messages and optionally type a draft. Never presses Enter."""
    from ultron.server import desktop_control as dc

    if not _open("telegram"):
        return "تلگرام را روی این کامپیوتر پیدا نکردم."
    time.sleep(1.5)
    if not _show("telegram"):
        return "نتوانستم پنجرهٔ تلگرام را جلو بیاورم، برای همین کاری نکردم."
    dc.press("ctrl+0")  # Telegram Desktop: jump to Saved Messages
    time.sleep(0.8)
    if not text:
        return "Saved Messages را باز کردم."
    if not _show("telegram"):
        return "پنجرهٔ تلگرام از جلو رفت، برای همین چیزی ننوشتم."
    dc.type_text(text)
    return "متن را در کادر پیام نوشتم ولی نفرستادم. ببینید در Saved Messages است و خودتان Enter بزنید."


def handle(said: str, desktop: bool) -> str | None:
    """Run a Persian shortcut; None leaves the message to the model."""
    global _last_note, _target
    found = parse(said, time.time() - _last_note < _FOLLOW_S)
    if not found:
        return None
    kind, value = found
    if not desktop:
        return None
    if kind == "write" and _target == "saved" and not re.search(_NOTE, _norm(said), re.I):
        kind = "saved_write"
    try:
        if kind in ("saved", "saved_write"):
            reply = _saved(value)
            _last_note, _target = time.time(), "saved"
        elif kind == "write":
            reply = _write(value)
            _last_note, _target = time.time(), "notepad"
        elif not _open(value):
            reply = f"برنامهٔ {value} را روی این کامپیوتر پیدا نکردم."
        else:
            if value == "notepad":
                _last_note, _target = time.time(), "notepad"
            time.sleep(1.0)
            reply = (
                f"{value} باز شد."
                if _show(_WINDOW.get(value, value))
                else f"فرمان باز کردن {value} را دادم، ولی پنجره‌اش را جلو ندیدم."
            )
    except Exception as exc:
        logger.warning("Persian command %s failed", kind, exc_info=True)
        reply = f"انجام نشد: {exc}"
    logger.warning("Persian command %s -> %s", kind, reply)
    return reply
