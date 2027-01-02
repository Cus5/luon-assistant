"""창이 화면에 실제로 보이는지 알아본다. 다른 창에 완전히 가려져 있으면 움직이는 그림을 그릴 까닭이 없다."""
import sys

ROOT = 2   # GetAncestor: 맨 바깥 창
_user32 = None


def _windows():
    global _user32
    if _user32 is None:
        import ctypes
        from ctypes import wintypes
        _user32 = ctypes.windll.user32
        _user32.WindowFromPoint.restype = wintypes.HWND
        _user32.WindowFromPoint.argtypes = [wintypes.POINT]
        _user32.GetAncestor.restype = wintypes.HWND
        _user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    return _user32


def owner_at(x: int, y: int):
    """화면의 그 점에서 맨 위에 있는 창(맨 바깥 창의 번호)."""
    from ctypes import wintypes
    user32 = _windows()
    found = user32.WindowFromPoint(wintypes.POINT(int(x), int(y)))
    return user32.GetAncestor(found, ROOT) if found else None


def own(widget):
    return _windows().GetAncestor(widget.winfo_id(), ROOT)


def visible(widget, points, own=own, owner_at=owner_at) -> bool:
    """창 안의 점들 가운데 하나라도 이 창이 맨 위에 있으면 True. 알아낼 수 없으면 보이는 것으로 친다."""
    if sys.platform != "win32" and own is globals()["own"]:
        return True
    try:
        mine = own(widget)
        left, top = widget.winfo_rootx(), widget.winfo_rooty()
        return any(owner_at(left + x, top + y) == mine for x, y in points)
    except Exception:
        return True
