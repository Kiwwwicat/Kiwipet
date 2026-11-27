"""Win32 플랫폼 감지 (선택적) - Kiwipet.py에서 분리.

win32gui는 Windows 환경(pywin32 설치)에서만 사용 가능하다. 다른 플랫폼이거나
pywin32가 없으면 win32gui는 None, _win32_available은 False로 남는다.
"""

_win32_available = False
try:
    import win32gui

    _win32_available = True
except ImportError:
    win32gui = None
