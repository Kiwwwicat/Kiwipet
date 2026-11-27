"""Win32 플랫폼 감지 (선택적) + 창 위 착지 판정 - Kiwipet.py에서 분리.

win32gui는 Windows 환경(pywin32 설치)에서만 사용 가능하다. 다른 플랫폼이거나
pywin32가 없으면 win32gui는 None, _win32_available은 False로 남는다.
"""

import os

_win32_available = False
try:
    import win32gui

    _win32_available = True
except ImportError:
    win32gui = None


def _enum_landing_window_rects():
    """착지 후보 윈도우 rect 목록 (left, top, right, bottom)
    제외: 이 앱 자신의 창, 숨김/클로킹 창, 최소화 창, 최대화/전체화면 크기 창"""
    if not _win32_available:
        return []
    try:
        import win32process
        import win32api
    except ImportError:
        return []

    import ctypes

    own_pid = os.getpid()
    rects = []

    def is_cloaked(hwnd):
        # 다른 가상 데스크톱 / 백그라운드 UWP 앱 등 보이지 않는 창
        try:
            cloaked = ctypes.c_int(0)
            ctypes.windll.dwmapi.DwmGetWindowAttribute(
                hwnd, 14, ctypes.byref(cloaked), ctypes.sizeof(cloaked)
            )  # 14 = DWMWA_CLOAKED
            return cloaked.value != 0
        except Exception:
            return False

    def enum_callback(hwnd, results):
        try:
            if not win32gui.IsWindowVisible(hwnd) or win32gui.IsIconic(hwnd):
                return True
            left, top, right, bottom = win32gui.GetWindowRect(hwnd)
            # 최소 크기 필터 + 최소화 좌표(-32000) 제외
            if right - left <= 100 or bottom - top <= 50 or left <= -32000:
                return True
            # 이 앱 자신의 창 제외 (캐릭터/메인창/다이얼로그)
            if win32process.GetWindowThreadProcessId(hwnd)[1] == own_pid:
                return True
            if ctypes.windll.user32.IsZoomed(hwnd):  # 최대화 창 (win32gui에는 IsZoomed 없음)
                return True
            # 작업 영역을 덮는 전체화면 크기 창 제외 (바탕화면, 전체화면 앱 등)
            mon = win32api.MonitorFromWindow(hwnd, 2)  # MONITOR_DEFAULTTONEAREST
            w_left, w_top, w_right, w_bottom = win32api.GetMonitorInfo(mon)["Work"]
            if (
                left <= w_left
                and top <= w_top
                and right >= w_right
                and bottom >= w_bottom
            ):
                return True
            if is_cloaked(hwnd):
                return True
            results.append((left, top, right, bottom))
        except Exception:
            pass
        return True

    try:
        win32gui.EnumWindows(enum_callback, rects)
    except Exception:
        return []
    return rects


def _find_landing_window_top(rects, center_x, prev_bottom, new_bottom, floor_bottom):
    """낙하 중 착지할 윈도우 상단(화면 y) 찾기 - 교차 판정
    이전 프레임에 발이 창 상단보다 위(prev_bottom <= top)였고
    이번 프레임에 상단에 닿거나 아래(top <= new_bottom)로 내려간 창 중 가장 위의 것"""
    if new_bottom <= prev_bottom:
        return None
    best_top = None
    for left, top, right, bottom in rects:
        if not (left < center_x < right):
            continue
        if top >= floor_bottom:  # 바닥(작업표시줄)보다 아래 창은 무시
            continue
        if prev_bottom <= top <= new_bottom:
            if best_top is None or top < best_top:
                best_top = top
    return best_top


def _find_supporting_window_top(rects, center_x, feet_y, tolerance=10):
    """윈도우 위에 서 있을 때 발밑을 받치고 있는 창 상단(화면 y) 찾기"""
    best_top = None
    for left, top, right, bottom in rects:
        if not (left < center_x < right):
            continue
        if abs(top - feet_y) <= tolerance:
            if best_top is None or abs(top - feet_y) < abs(best_top - feet_y):
                best_top = top
    return best_top
