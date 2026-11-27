"""색 토큰 / 폰트 관련 (Kiwipet.py에서 분리)."""

import sys
import os

from PyQt5.QtGui import QFontDatabase


# 폰트 이름 설정 (나중에 QApplication 생성 후 로드)
KOREAN_FONT = "Pretendard"


def load_pretendard_font():
    """Pretendard 폰트 로드 - 내장 또는 시스템"""
    # 1. 실행 파일과 같은 경로에서 폰트 찾기
    if getattr(sys, "frozen", False):
        base_path = sys._MEIPASS
    else:
        main_file = getattr(sys.modules.get("__main__"), "__file__", None) or sys.argv[0]
        base_path = os.path.dirname(os.path.abspath(main_file))

    font_files = ["Pretendard-Medium.otf", "Pretendard-Bold.otf"]

    loaded = False
    for font_file in font_files:
        font_path = os.path.join(base_path, font_file)
        if os.path.exists(font_path):
            font_id = QFontDatabase.addApplicationFont(font_path)
            if font_id >= 0:
                loaded = True
                print(f"[폰트] {font_file} 로드 성공")
        else:
            print(f"[폰트] {font_file} 파일 없음: {font_path}")

    # 2. 시스템에 Pretendard가 설치되어 있는지 확인
    if not loaded:
        families = QFontDatabase().families()
        if "Pretendard" in families or "Pretendard Variable" in families:
            loaded = True
            print("[폰트] 시스템 Pretendard 사용")

    return loaded
