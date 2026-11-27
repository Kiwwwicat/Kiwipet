"""앱 진입점 - main()/아이콘 부트스트랩 (Kiwipet.py에서 분리)."""

import sys
import os
import tempfile
import platform
import time

from PyQt5.QtWidgets import QApplication, QMessageBox
from PyQt5.QtCore import Qt, QLockFile
from PyQt5.QtGui import QFont, QPixmap, QPainter, QColor, QPainterPath, QIcon

from kiwipet.theme import load_pretendard_font
from kiwipet.ui.main_window import MainWindow


_LOCK_RETRY_COUNT = 10  # 락 획득 실패 시 재시도 횟수
_LOCK_RETRY_INTERVAL = 0.5  # 재시도 간격(초)


def _acquire_instance_lock(lock, retries=_LOCK_RETRY_COUNT, interval=_LOCK_RETRY_INTERVAL):
    """단일 인스턴스 락 획득. 실패하면 interval 간격으로 최대 retries회 재시도
    (재시작 시 종료 중인 이전 프로세스가 락을 놓을 때까지 기다림)"""
    if lock.tryLock(0):
        return True
    for attempt in range(retries):
        time.sleep(interval)
        if lock.tryLock(0):
            print(f"[단일 인스턴스] 락 획득 (재시도 {attempt + 1}회)")
            return True
    return False


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("Kiwipet")

    # 단일 인스턴스 방지 (중복 실행 시 캐릭터가 겹쳐서 나오는 문제 방지)
    lock_file_path = os.path.join(tempfile.gettempdir(), "kiwipet.lock")
    single_instance_lock = QLockFile(lock_file_path)
    single_instance_lock.setStaleLockTime(0)
    if not _acquire_instance_lock(single_instance_lock):
        QMessageBox.warning(None, "Kiwipet", "Kiwipet이 이미 실행 중입니다.")
        sys.exit(0)
    app._single_instance_lock = single_instance_lock  # 앱 수명 동안 참조 유지

    # Pretendard 폰트 로드 시도
    pretendard_loaded = load_pretendard_font()

    if pretendard_loaded:
        # Pretendard 폰트 사용 (DemiBold weight)
        font = QFont("Pretendard", 10)
        font.setWeight(QFont.Bold)  # 700
        print("[폰트] Pretendard Bold 적용")
    else:
        # Fallback: 시스템 폰트
        if platform.system() == "Darwin":
            font = QFont("Apple SD Gothic Neo", 10)
        else:
            font = QFont("맑은 고딕", 10)
        print("[폰트] 시스템 폰트 사용")

    app.setFont(font)

    # 앱 아이콘 설정 (모든 윈도우에 적용)
    app_icon = load_app_icon()
    if app_icon:
        app.setWindowIcon(app_icon)

    window = MainWindow()
    window.show()

    sys.exit(app.exec())


def load_app_icon():
    """앱 아이콘 로드 (kiwipet_6 SVG 내장)"""
    try:
        from PyQt5.QtSvg import QSvgRenderer

        # kiwipet_6 SVG (내장)
        kiwipet_svg = """<svg width="24" height="24" viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg">
<path d="M10 7H11V8H13V7H14V6H18V7H19V8H20V13H19V14H18V15H17V16H16V17H15V18H14V19H13V20H11V19H10V18H9V17H8V16H7V15H6V14H5V13H4V8H5V7H6V6H10V7Z" fill="#D5E8DF"/>
<path d="M13 20V21H11V20H13Z" fill="#9DD4BA"/>
<path d="M11 20H10V19H11V20Z" fill="#9DD4BA"/>
<path d="M14 20H13V19H14V20Z" fill="#9DD4BA"/>
<path d="M10 19H9V18H10V19Z" fill="#9DD4BA"/>
<path d="M15 19H14V18H15V19Z" fill="#9DD4BA"/>
<path d="M9 18H8V17H9V18Z" fill="#9DD4BA"/>
<path d="M16 18H15V17H16V18Z" fill="#9DD4BA"/>
<path d="M8 17H7V16H8V17Z" fill="#9DD4BA"/>
<path d="M17 17H16V16H17V17Z" fill="#9DD4BA"/>
<path d="M7 16H6V15H7V16Z" fill="#9DD4BA"/>
<path d="M18 16H17V15H18V16Z" fill="#9DD4BA"/>
<path d="M6 15H5V14H6V15Z" fill="#9DD4BA"/>
<path d="M19 15H18V14H19V15Z" fill="#9DD4BA"/>
<path d="M5 14H4V13H5V14Z" fill="#9DD4BA"/>
<path d="M20 14H19V13H20V14Z" fill="#9DD4BA"/>
<path d="M4 13H3V8H4V13Z" fill="#9DD4BA"/>
<path d="M21 13H20V8H21V13Z" fill="#9DD4BA"/>
<path d="M5 8H4V7H5V8Z" fill="#9DD4BA"/>
<path d="M13 8H11V7H13V8Z" fill="#9DD4BA"/>
<path d="M20 8H19V7H20V8Z" fill="#9DD4BA"/>
<path d="M6 7H5V6H6V7Z" fill="#9DD4BA"/>
<path d="M11 7H10V6H11V7Z" fill="#9DD4BA"/>
<path d="M14 7H13V6H14V7Z" fill="#9DD4BA"/>
<path d="M19 7H18V6H19V7Z" fill="#9DD4BA"/>
<path d="M10 6H6V5H10V6Z" fill="#9DD4BA"/>
<path d="M18 6H14V5H18V6Z" fill="#9DD4BA"/>
<path d="M13 13H14V14H10V13H11V12H13V13Z" fill="#63BA91"/>
<path d="M9 12H8V10H9V12Z" fill="#63BA91"/>
<path d="M15 10H16V12H15V10Z" fill="#63BA91"/>
</svg>"""

        icon = QIcon()

        # SVG 렌더러 생성
        renderer = QSvgRenderer(kiwipet_svg.encode("utf-8"))

        if renderer.isValid():
            # 여러 크기로 렌더링
            for size in [16, 24, 32, 48, 64, 128, 256]:
                pixmap = QPixmap(size, size)
                pixmap.fill(QColor(0, 0, 0, 0))  # 투명 배경

                painter = QPainter(pixmap)
                renderer.render(painter)
                painter.end()

                icon.addPixmap(pixmap)

            print("[앱 아이콘] kiwipet_6 SVG 로드 성공")
            return icon
        else:
            print("[앱 아이콘] SVG 렌더링 실패, 기본 아이콘 사용")
            return create_default_app_icon()

    except Exception as e:
        print(f"[앱 아이콘 오류] {e}")
        return create_default_app_icon()


def create_default_app_icon():
    """기본 앱 아이콘 생성 - 하트 모양 (SVG 실패 시 fallback)"""
    try:
        icon = QIcon()

        # 여러 크기로 아이콘 생성
        for size in [16, 24, 32, 48, 64, 128]:
            pixmap = QPixmap(size, size)
            pixmap.fill(QColor(0, 0, 0, 0))  # 완전 투명 배경

            painter = QPainter(pixmap)
            painter.setRenderHint(QPainter.Antialiasing)

            # 스케일 계산
            scale = size / 25.0

            # 하트 모양 그리기 (민트색)
            path = QPainterPath()
            # 하트 곡선
            cx, cy = 12.5 * scale, 10 * scale
            path.moveTo(cx, cy + 3 * scale)
            # 왼쪽 반원
            path.cubicTo(
                cx - 6 * scale,
                cy - 3 * scale,
                cx - 10 * scale,
                cy + 5 * scale,
                cx,
                cy + 12 * scale,
            )
            # 오른쪽 반원
            path.cubicTo(
                cx + 10 * scale,
                cy + 5 * scale,
                cx + 6 * scale,
                cy - 3 * scale,
                cx,
                cy + 3 * scale,
            )

            painter.setBrush(QColor("#AAC9B8"))
            painter.setPen(Qt.NoPen)
            painter.drawPath(path)

            painter.end()
            icon.addPixmap(pixmap)

        return icon
    except Exception as e:
        print(f"[기본 아이콘 생성 오류] {e}")
        return None
