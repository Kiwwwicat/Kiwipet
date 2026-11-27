"""앱 기준 경로 해석 (Kiwipet.py에서 분리).

이 모듈을 호출하는 코드가 패키지 안 어디에 있는지와 무관하게, 항상
"실행 중인 exe가 있는 폴더" 또는 "진입 스크립트(Kiwipet.py)와 같은 폴더"를
반환한다. kiwipet/theme.py의 load_pretendard_font()가 쓰는 것과 같은
__main__ 모듈 기반 패턴(__file__ 없으면 sys.argv[0])을 공용화했다.

MainWindow가 kiwipet/ui/main_window.py로 옮겨간 뒤에도 config_file 등의
경로가 그 파일이 위치한 폴더가 아니라 원래 의미(exe 옆 / 진입 스크립트 옆)를
그대로 가리키도록 이 헬퍼를 사용한다.
"""

import sys
import os
import re


def _entry_file():
    main_file = getattr(sys.modules.get("__main__"), "__file__", None) or sys.argv[0]
    return os.path.abspath(main_file)


def app_dir():
    """실행 파일(exe) 또는 진입 스크립트가 위치한 폴더."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(_entry_file())


def entry_script():
    """개발 모드(비-frozen)에서 진입 스크립트(Kiwipet.py)의 절대 경로."""
    return _entry_file()


_IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp")


def safe_image_ext(ext):
    """설정/백업 파일에서 읽은 확장자를 파일명에 쓰기 전에 검증한다.

    허용 목록에 없는 값(경로 구분자가 섞인 값 포함)은 ".png"로 바꾼다.
    """
    ext = str(ext) if ext is not None else ""
    return ext if ext.lower() in _IMAGE_EXTS else ".png"


def safe_name_part(value):
    """설정/백업 파일에서 읽은 값을 파일명 일부로 쓸 때 영숫자, _, - 만 남긴다."""
    cleaned = re.sub(r"[^A-Za-z0-9_-]", "_", str(value))[:64]
    return cleaned or "_"
