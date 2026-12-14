"""메인 윈도우 (Kiwipet.py에서 분리)."""

import sys
import os
import random
import base64
import json
import time
import threading
import platform
import urllib.request
import urllib.error

from PyQt5.QtWidgets import (
    QApplication,
    QMainWindow,
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QPushButton,
    QLabel,
    QFileDialog,
    QScrollArea,
    QFrame,
    QMessageBox,
    QDialog,
    QComboBox,
    QLineEdit,
    QCheckBox,
    QGraphicsDropShadowEffect,
)
from PyQt5 import sip
from PyQt5.QtCore import Qt, QTimer, QSize
from PyQt5.QtGui import (
    QPixmap,
    QPainter,
    QColor,
    QIcon,
    QImage,
)

from kiwipet import __version__
from kiwipet.paths import app_dir, entry_script, safe_image_ext, safe_name_part
from kiwipet.theme import KOREAN_FONT
from kiwipet.icons import (
    PLACEHOLDER_SVG,
    SVG_INFO,
    SVG_QUESTION,
    SVG_KIWIPET_TITLE,
    SVG_MONITOR,
    SVG_KEY,
    SVG_BACKUP,
    render_svg_pixmap,
)
from kiwipet.ui.widgets import ToggleSwitch
from kiwipet.ui.character_widget import CharacterWidget
from kiwipet.ui.character_card import CharacterCard
from kiwipet.ui.dialogs import (
    PersonalityDialog,
    RelationshipDialog,
    BubbleColorDialog,
    ScaleDialog,
    DirectionDialog,
    DeleteConfirmDialog,
)
from kiwipet.ui.dialog_utils import make_dialog_scrollable

from kiwipet.ai import client as ai_client
from kiwipet.ai import cache as ai_cache_mod
from kiwipet.ai.client import (
    DEFAULT_GEMINI_MODEL,
    GEMINI_AUTO_MODEL,
    GEMINI_MODELS,
    KNOWN_DEAD_MODELS,
    _ApiTestBridge,
    _ModelListBridge,
    clean_api_key,
    commit_auto_model,
    get_auto_model_state,
    get_gemini_model,
    is_ai_enabled,
    label_for_model,
    list_generation_models,
    migrate_deprecated_model,
    probe_gemini_model,
    resolve_auto_model,
    set_ai_enabled,
    set_auto_model_state,
    set_gemini_api_key,
    set_gemini_model,
)
from kiwipet.ai.cache import (
    cleanup_temp_dialogues,
    get_cached_dialogue,
    get_temp_dialogue,
    is_similar_dialogue,
    sync_dialogues_to_ai_cache,
)
from kiwipet.ai.generation import (
    generate_dialogues_batch,
    generate_time_weather_dialogue,
    get_time_period,
    make_unique_names,
)

# 순차 대사 생성 큐의 모드별 스펙 (4벌 프로세서를 하나로 구동).
# preincrement: 프로세서가 dispatch 전에 인덱스를 올리고 has_more를 item으로 전달(cache/add).
#               False면 완료 tail에서 인덱스를 올린다(generate_now/uncached).
# uses_btn: 즉시생성 버튼/생성중 플래그를 다루는 모드(generate_now)만 True.
_GEN_QUEUE_SPECS = {
    "cache": {
        "queue_attr": "_ai_cache_queue", "index_attr": "_ai_cache_index",
        "preincrement": True, "has_more_key": "_has_more_cache",
        "mark_generating": True, "progress_label": "대사 생성 중...",
        "coalesce": False, "guard_callback": False,
        "uses_btn": False,
    },
    "generate_now": {
        "queue_attr": "_generate_now_queue", "index_attr": "_generate_now_index",
        "preincrement": False, "has_more_key": None,
        "mark_generating": True, "progress_label": "대사 생성 중...",
        "coalesce": True, "guard_callback": True,
        "uses_btn": True,
    },
    "uncached": {
        "queue_attr": "_uncached_queue", "index_attr": "_uncached_index",
        "preincrement": False, "has_more_key": None,
        "mark_generating": True, "progress_label": "캐시 생성 중...",
        "coalesce": False, "guard_callback": False,
        "uses_btn": False,
    },
    "add": {
        "queue_attr": "_ai_add_queue", "index_attr": "_ai_add_index",
        "preincrement": True, "has_more_key": "_has_more_add",
        "mark_generating": False, "progress_label": "대사 추가 중...",
        "coalesce": False, "guard_callback": False,
        "uses_btn": False,
    },
}


def _str_list(values):
    """설정/백업 파일에서 읽은 대사 목록 정규화: 리스트가 아니면 [], 문자열만 유지.
    (dict/None/숫자가 캐시에 들어가면 대사 표시/AI 보기 창에서 슬롯 예외 -> 강제 종료)"""
    if not isinstance(values, list):
        return []
    return [v for v in values if isinstance(v, str)]


def _str_list_dict(value):
    """{키: 대사 목록} 형태 정규화 (dict가 아니면 {})."""
    if not isinstance(value, dict):
        return {}
    return {k: _str_list(v) for k, v in value.items()}


class MainWindow(QMainWindow):
    """메인 윈도우"""

    def __init__(self):
        super().__init__()
        self.characters = []
        self.char_id_counter = 0
        self.character_data = {}  # {char_id: {'name': '', 'scale': 100, 'bubble_color': '#81C784'}}
        # save_characters()가 매 저장마다 이미지를 base64로 재인코딩하던 것을 캐시.
        # {char_id: (image_path, mtime, b64_string, image_ext)} - 경로+mtime이
        # 일치하면 재인코딩 없이 재사용. change_character_image/remove_character에서 무효화.
        self._image_b64_cache = {}
        self.relationships = {}  # {(char_id1, char_id2): 'relationship_type'}
        self.dialogues = {}  # {char_id: {'기본': [...], 'char_0': [...], ...}}
        self.gemini_api_key = ""  # Gemini API 키
        self.gemini_model = DEFAULT_GEMINI_MODEL  # Gemini 모델 (기본: 자동)
        self.ai_enabled = False  # AI 활성화 상태

        # 자동 백업 설정
        self.auto_backup_enabled = True  # 기본: 켜짐
        self.max_backups = 12  # 기본: 12개 유지
        self._last_backup_folder = ""  # 마지막 개별 백업 폴더 (설정 파일에 저장)

        # 설정 파일 손상 감지 시 이번 실행 동안 모든 저장 차단 (원본 덮어쓰기 방지)
        self._config_load_failed = False

        # 로드에 실패한 캐릭터 원본 엔트리 (다음 저장에서 조용히 지워지지 않도록 그대로 보존)
        self._unloaded_char_entries = []

        # char_id별 삭제 세대 번호. 삭제 후 같은 ID가 재사용돼도, 삭제 전에 보낸
        # AI 요청의 지연 응답이 새 캐릭터 캐시에 들어가지 않게 비교용으로 쓴다
        self._char_epochs = {}

        # 캐릭터당 최대 대사 개수 (0 = 제한 없음, 기본 500). 도달 시 자동 생성에서 제외
        self.max_ai_dialogues = 500

        # AI 대사 생성 완료 큐 (스레드 안전)
        self._ai_complete_queue = []
        self._current_ai_mode = (
            None  # 'generate_now', 'uncached', 'cache', 'single', 'add'
        )

        # 설정 파일 경로 (exe 옆에 저장) - kiwipet.paths.app_dir()가
        # frozen 여부에 따라 exe 폴더 / 진입 스크립트 폴더를 반환
        self.app_dir = app_dir()

        self.config_file = os.path.join(self.app_dir, "kiwipet_config.json")
        print(f"[초기화] 설정 파일 경로: {self.config_file}")

        self.is_minimized = False  # 최소화 상태
        self.normal_size = (550, 700)  # 기본 크기

        # 드래그 앤 드롭 활성화
        self.setAcceptDrops(True)

        self.init_ui()

        # 저장된 캐릭터 로드
        self.load_characters()

        # API 키/모델 활성화
        if self.gemini_api_key:
            set_gemini_api_key(self.gemini_api_key)
        if self.gemini_model:
            set_gemini_model(self.gemini_model)
        if self.ai_enabled:
            set_ai_enabled(True)
            # AI 대사 캐시 생성 - 5초 후 시작
            QTimer.singleShot(5000, self.generate_ai_cache)
            print("[AI] 대사 생성 5초 후 시작 예정")

        # 충돌 감지 타이머
        self.collision_timer = QTimer()
        self.collision_timer.timeout.connect(self.check_collisions)
        self.collision_timer.start(100)

        # AI 완료 큐 처리 타이머 (100ms마다 체크)
        self.ai_queue_timer = QTimer()
        self.ai_queue_timer.timeout.connect(self._process_ai_complete_queue)
        self.ai_queue_timer.start(100)

        # AI 캐시 타이머 (update_ai_timer_interval이 항상 1시간으로 설정)
        self.ai_cache_timer = QTimer()
        self.ai_cache_timer.timeout.connect(self.regenerate_ai_cache)
        self.update_ai_timer_interval()  # 초기 간격 설정

        # 임시 대사 정리 타이머 (1분마다 체크)
        self.temp_cleanup_timer = QTimer()
        self.temp_cleanup_timer.timeout.connect(self.cleanup_temp_dialogues)
        self.temp_cleanup_timer.start(60 * 1000)  # 1분

        # 자동 백업 타이머 (1시간마다)
        self.auto_backup_timer = QTimer()
        self.auto_backup_timer.timeout.connect(self.create_auto_backup)
        if self.auto_backup_enabled:
            self.auto_backup_timer.start(60 * 60 * 1000)  # 1시간

    def update_ai_timer_interval(self):
        """타이머 간격 설정 (1시간마다)"""
        interval = 1 * 60 * 60 * 1000  # 1시간
        print("[AI 타이머] 1시간 간격")
        self.ai_cache_timer.start(interval)

    def cleanup_temp_dialogues(self):
        """임시 대사 정리"""
        cleanup_temp_dialogues()

    def init_ui(self):
        self.setWindowTitle("Kiwipet")

        self.setGeometry(100, 100, 650, 750)

        # 윈도우 아이콘 설정
        self.set_window_icon()

        # 귀여운 파스텔 민트 테마 🍀
        self.setStyleSheet("""
            QMainWindow {
                background-color: #E8F5EE;
                font-family: 'Pretendard', 'Apple SD Gothic Neo', '맑은 고딕', sans-serif;
            }
            QWidget {
                font-family: 'Pretendard', 'Apple SD Gothic Neo', '맑은 고딕', sans-serif;
            }
            QPushButton {
                background-color: #8ECFB5;
                color: white;
                border: none;
                border-radius: 12px;
                padding: 12px 24px;
                font-size: 14px;
                font-weight: 700;
                font-family: 'Pretendard', 'Apple SD Gothic Neo', '맑은 고딕', sans-serif;
            }
            QPushButton:hover {
                background-color: #7BC4A8;
            }
            QPushButton:pressed {
                background-color: #6BB89B;
            }
            QLabel {
                color: #5A9C85;
                font-family: 'Pretendard', 'Apple SD Gothic Neo', '맑은 고딕', sans-serif;
            }
            QLineEdit {
                font-family: 'Pretendard', 'Apple SD Gothic Neo', '맑은 고딕', sans-serif;
            }
        """)

        central_widget = QWidget()
        self.setCentralWidget(central_widget)

        main_layout = QVBoxLayout()
        main_layout.setContentsMargins(25, 8, 25, 25)
        main_layout.setSpacing(12)

        # 상단 헤더 (i 버튼, 로고, ? 버튼)
        header_layout = QVBoxLayout()
        header_layout.setSpacing(15)

        # ===== 1행: i 버튼 (왼쪽) - 로고 (중앙) - ? 버튼 (오른쪽) =====
        top_row = QHBoxLayout()
        top_row.setContentsMargins(0, 0, 0, 0)
        top_row.setAlignment(Qt.AlignTop)

        # i 버튼 (크레딧) - 28x28, 원형, 흰색 배경, 그림자
        info_btn = QPushButton()
        info_btn.setFixedSize(28, 28)
        info_btn.setCursor(Qt.PointingHandCursor)
        info_btn.clicked.connect(self.show_credit_dialog)
        info_btn.setStyleSheet("""
            QPushButton {
                background-color: #FFFFFF;
                border: none;
                border-radius: 14px;
                padding: 1px;
            }
            QPushButton:hover {
                background-color: #F5F5F5;
            }
        """)
        # 그림자 효과
        info_shadow = QGraphicsDropShadowEffect()
        info_shadow.setBlurRadius(4)
        info_shadow.setOffset(0, 1)
        info_shadow.setColor(QColor("#BFC8C4"))
        info_btn.setGraphicsEffect(info_shadow)
        self._set_svg_icon(info_btn, SVG_INFO, 20)

        top_row.addWidget(info_btn)
        top_row.addStretch()

        # Kiwipet 로고 (중앙) - SVG 사용 (150x75px)
        title_label = QLabel()
        title_label.setAlignment(Qt.AlignCenter)

        # SVG로 타이틀 이미지 생성
        from PyQt5.QtSvg import QSvgRenderer

        svg_renderer = QSvgRenderer(SVG_KIWIPET_TITLE.encode("utf-8"))
        if svg_renderer.isValid():
            # 150x75px 크기
            target_width = 150
            target_height = 75

            title_pixmap = QPixmap(target_width, target_height)
            title_pixmap.fill(Qt.transparent)
            painter = QPainter(title_pixmap)
            svg_renderer.render(painter)
            painter.end()

            title_label.setPixmap(title_pixmap)
        else:
            title_label.setText("Kiwipet")
            title_label.setStyleSheet("""
                font-size: 28px;
                font-weight: 700; font-family: 'Pretendard', 'Apple SD Gothic Neo', '맑은 고딕', sans-serif;
                font-style: italic;
                color: #4FB98F;
                font-family: 'Pretendard', sans-serif;
            """)

        top_row.addWidget(title_label)

        top_row.addStretch()

        # ? 버튼 (튜토리얼) - 28x28, 원형, 흰색 배경, 그림자
        # ? 버튼 (튜토리얼) - 28x28, 원형, 흰색 배경, 그림자
        help_btn = QPushButton()
        help_btn.setFixedSize(28, 28)
        help_btn.setCursor(Qt.PointingHandCursor)
        help_btn.clicked.connect(self.show_tutorial)
        help_btn.setStyleSheet("""
            QPushButton {
                background-color: #FFFFFF;
                border: none;
                border-radius: 14px;
                padding: 1px;
            }
            QPushButton:hover {
                background-color: #F5F5F5;
            }
        """)
        # 그림자 효과
        help_shadow = QGraphicsDropShadowEffect()
        help_shadow.setBlurRadius(4)
        help_shadow.setOffset(0, 1)
        help_shadow.setColor(QColor("#BFC8C4"))
        help_btn.setGraphicsEffect(help_shadow)
        self._set_svg_icon(help_btn, SVG_QUESTION, 14)

        top_row.addWidget(help_btn)
        header_layout.addLayout(top_row)

        # ===== 2행: 설명 텍스트 박스 =====
        desc_box = QLabel(
            "1. 캐릭터를 추가하고 성격을 입력한 후, API를 활성화하세요.\n"
            "2. 1시간마다 자동으로 새로운 대사를 생성합니다.\n"
            "3. 캐릭터들의 관계에 따라 다양한 상호작용이 발생합니다.\n"
            "4. 생성된 대사는 성격 란에서 열람/삭제할 수 있습니다.\n"
            "5. 주기적으로 데이터를 백업하는 것을 권장합니다."
        )
        desc_box.setAlignment(Qt.AlignCenter)
        desc_box.setWordWrap(True)
        desc_box.setStyleSheet(f"""
            QLabel {{
                background-color: white;
                color: #317C75;
                font-size: 14px;
                font-weight: 700;
                padding: 15px 20px;
                border: 1px solid #C5E8D8;
                border-radius: 16px;
                font-family: {KOREAN_FONT};
                line-height: 19px;
                letter-spacing: -0.39px;
            }}
        """)
        header_layout.addWidget(desc_box)

        # ===== 3행: 상단 버튼들 (모니터, API KEY, 백업) =====
        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)

        # 환경설정 버튼
        monitor_btn = QPushButton(" 환경설정")
        monitor_btn.setFixedHeight(36)
        monitor_btn.setCursor(Qt.PointingHandCursor)
        monitor_btn.clicked.connect(self.show_settings)
        monitor_btn.setStyleSheet(f"""
            QPushButton {{
                background-color: #C5E8D8;
                color: #317C75;
                border: none;
                border-radius: 8px;
                font-size: 14px;
                font-weight: 700;
                padding: 8px 10px;
                font-family: {KOREAN_FONT};
            }}
            QPushButton:hover {{
                background-color: #B0DBC8;
            }}
        """)
        self._set_button_icon(monitor_btn, SVG_MONITOR, 16)

        # API KEY 버튼
        self.api_btn = QPushButton("API KEY")
        self.api_btn.setFixedHeight(36)
        self.api_btn.setCursor(Qt.PointingHandCursor)
        self.api_btn.clicked.connect(self.show_api_settings)
        self.api_btn.setStyleSheet(f"""
            QPushButton {{
                background-color: #C5E8D8;
                color: #317C75;
                border: none;
                border-radius: 8px;
                font-size: 14px;
                font-weight: 700;
                padding: 8px 10px;
                font-family: {KOREAN_FONT};
            }}
            QPushButton:hover {{
                background-color: #B0DBC8;
            }}
        """)
        self._set_button_icon(self.api_btn, SVG_KEY, 16)

        # 캐릭터 백업 버튼
        backup_btn = QPushButton(" 캐릭터 백업")
        backup_btn.setFixedHeight(36)
        backup_btn.setCursor(Qt.PointingHandCursor)
        backup_btn.clicked.connect(self.backup_all_characters)
        backup_btn.setStyleSheet(f"""
            QPushButton {{
                background-color: #C5E8D8;
                color: #317C75;
                border: none;
                border-radius: 8px;
                font-size: 14px;
                font-weight: 700;
                padding: 8px 10px;
                font-family: {KOREAN_FONT};
            }}
            QPushButton:hover {{
                background-color: #B0DBC8;
            }}
        """)
        self._set_button_icon(backup_btn, SVG_BACKUP, 16)

        btn_row.addWidget(monitor_btn)
        btn_row.addWidget(self.api_btn)
        btn_row.addWidget(backup_btn)
        header_layout.addLayout(btn_row)

        # 캐릭터 추가 버튼
        add_btn = QPushButton("캐릭터 추가하기")
        add_btn.clicked.connect(self.add_character)
        add_btn.setMinimumHeight(50)

        # 캐릭터 목록 스크롤 영역 - 깨끗한 흰색 배경, 더 둥글게
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet("""
            QScrollArea {
                border: 1px solid #C5E8D8;
                border-radius: 20px;
                background-color: white;
            }
            QScrollBar:vertical {
                background-color: #F0FAF5;
                width: 8px;
                border-radius: 4px;
                margin: 8px 4px;
            }
            QScrollBar::handle:vertical {
                background-color: #B8E6D0;
                border-radius: 4px;
                min-height: 30px;
            }
            QScrollBar::handle:vertical:hover {
                background-color: #8ECFB5;
            }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
                height: 0px;
            }
        """)
        scroll.viewport().setStyleSheet("background-color: white; border-radius: 18px;")

        self.scroll_content = QWidget()
        self.scroll_content.setStyleSheet(
            "background-color: white; border-radius: 18px;"
        )
        self.scroll_layout = QVBoxLayout()
        self.scroll_layout.setSpacing(12)
        self.scroll_layout.setContentsMargins(18, 18, 18, 18)
        self.scroll_layout.addStretch()
        self.scroll_content.setLayout(self.scroll_layout)
        scroll.setWidget(self.scroll_content)

        # 레이아웃 구성
        main_layout.addLayout(header_layout)
        main_layout.addWidget(add_btn)
        main_layout.addWidget(scroll, 1)

        central_widget.setLayout(main_layout)

        # 나중에 최소화할 때 사용할 위젯 저장
        self.add_btn = add_btn
        self.scroll = scroll
        self.header_layout_widget = header_layout

    def add_character(self):
        """캐릭터 추가 - 선택 다이얼로그"""
        # 선택 다이얼로그 생성
        dialog = QDialog(self)
        dialog.setWindowTitle("캐릭터 추가")
        dialog.setWindowFlags(Qt.Dialog | Qt.FramelessWindowHint)
        dialog.setFixedSize(280, 175)
        dialog.setAttribute(Qt.WA_TranslucentBackground)

        # 메인 컨테이너
        container = QWidget(dialog)
        container.setGeometry(0, 0, 280, 175)
        container.setObjectName("addCharContainer")
        container.setStyleSheet("""
            #addCharContainer {
                background: #FFF;
                border-radius: 20px;
                border: 1px solid #9DD4BA;
            }
        """)

        # X 버튼 (오른쪽 상단)
        from PyQt5.QtSvg import QSvgRenderer

        close_btn = QPushButton(container)
        close_btn.setGeometry(242, 10, 28, 28)
        close_btn.setCursor(Qt.PointingHandCursor)
        close_btn.setStyleSheet("""
            QPushButton {
                background: transparent;
                border: none;
            }
            QPushButton:hover {
                background: rgba(142, 207, 181, 0.2);
                border-radius: 4px;
            }
        """)
        # X 아이콘 SVG
        close_svg = """<svg width="20" height="20" viewBox="0 0 20 20" fill="none" xmlns="http://www.w3.org/2000/svg">
<path d="M1.25 18.75L18.75 1.25M18.75 18.75L1.25 1.25" stroke="#8ECFB5" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/>
</svg>"""
        renderer = QSvgRenderer(close_svg.encode("utf-8"))
        if renderer.isValid():
            pixmap = QPixmap(20, 20)
            pixmap.fill(Qt.transparent)
            painter = QPainter(pixmap)
            renderer.render(painter)
            painter.end()
            close_btn.setIcon(QIcon(pixmap))
            close_btn.setIconSize(QSize(20, 20))
        close_btn.clicked.connect(dialog.reject)

        layout = QVBoxLayout(container)
        layout.setContentsMargins(20, 15, 20, 20)
        layout.setSpacing(10)

        # 타이틀
        title = QLabel("캐릭터 추가")
        title.setAlignment(Qt.AlignCenter)
        title.setStyleSheet("""
            font-size: 16px;
            font-weight: 700;
            color: #317C75;
            font-family: 'Pretendard', sans-serif;
            border: none;
            background: transparent;
        """)
        layout.addWidget(title)

        # 신규 캐릭터 만들기 버튼
        new_btn = QPushButton("신규 캐릭터 만들기")
        new_btn.setMinimumHeight(42)
        new_btn.setCursor(Qt.PointingHandCursor)
        new_btn.setStyleSheet("""
            QPushButton {
                background: #C5E8D8;
                border-radius: 19px;
                color: #317C75;
                font-family: 'Pretendard', sans-serif;
                font-size: 15px;
                font-weight: 700;
                border: none;
            }
            QPushButton:hover {
                background: #B5DEC8;
            }
        """)
        new_btn.clicked.connect(lambda: self._on_add_choice(dialog, "new"))
        layout.addWidget(new_btn)

        # 기존 캐릭터 불러오기 버튼
        load_btn = QPushButton("기존 캐릭터 불러오기")
        load_btn.setMinimumHeight(42)
        load_btn.setCursor(Qt.PointingHandCursor)
        load_btn.setStyleSheet("""
            QPushButton {
                background: #A8D5BA;
                border-radius: 19px;
                color: #317C75;
                font-family: 'Pretendard', sans-serif;
                font-size: 15px;
                font-weight: 700;
                border: none;
            }
            QPushButton:hover {
                background: #98C5AA;
            }
        """)
        load_btn.clicked.connect(lambda: self._on_add_choice(dialog, "load"))
        layout.addWidget(load_btn)

        # 다이얼로그 레이아웃
        dialog_layout = QVBoxLayout(dialog)
        dialog_layout.setContentsMargins(0, 0, 0, 0)
        dialog_layout.addWidget(container)

        # X 버튼을 맨 위로
        close_btn.raise_()

        dialog.exec()
        dialog.deleteLater()  # 부모(self) 소유라 exec 후에도 잔존하는 것 방지

    def _show_app_backup_dialog(self, parent_dialog):
        """앱 전체 백업/불러오기 선택 다이얼로그"""
        self._show_app_backup_dialog_impl(parent_dialog=parent_dialog)

    def _on_add_choice(self, dialog, choice):
        """캐릭터 추가 선택 처리"""
        dialog.accept()
        if choice == "new":
            self._add_new_character()
        else:
            self._load_character_from_json()

    def _on_backup_choice(self, dialog, choice):
        """백업 선택 처리"""
        dialog.accept()
        if choice == "export":
            self._export_all_characters()
        else:
            self._import_all_characters()

    def _show_app_backup_dialog_from_batch(self, parent_dialog):
        """일괄 백업 다이얼로그에서 앱 전체 백업/불러오기 호출"""
        self._show_app_backup_dialog_impl(parent_dialog=parent_dialog)

    def _show_app_backup_dialog_standalone(self):
        """앱 전체 백업/불러오기 선택 다이얼로그 (독립형)"""
        self._show_app_backup_dialog_impl(parent_dialog=None)

    def _show_app_backup_dialog_impl(self, parent_dialog=None):
        """앱 전체 백업/불러오기 다이얼로그 본체 (3벌 통합)."""
        if parent_dialog is not None:
            parent_dialog.accept()

        dialog = QDialog(self)
        dialog.setWindowTitle("앱 전체 백업")
        dialog.setWindowFlags(Qt.Dialog | Qt.FramelessWindowHint)
        dialog.setFixedSize(280, 180)
        dialog.setAttribute(Qt.WA_TranslucentBackground)

        # 메인 컨테이너
        container = QWidget(dialog)
        container.setGeometry(0, 0, 280, 180)
        container.setObjectName("backupContainer")
        container.setStyleSheet("""
            #backupContainer {
                background: #FFF;
                border-radius: 20px;
                border: 1px solid #9DD4BA;
            }
        """)

        # X 버튼
        close_btn = QPushButton(container)
        close_btn.setGeometry(245, 10, 24, 24)
        close_btn.setCursor(Qt.PointingHandCursor)
        close_btn.setStyleSheet("""
            QPushButton {
                background: transparent;
                border: none;
            }
            QPushButton:hover {
                background: #F0F0F0;
                border-radius: 12px;
            }
        """)
        close_svg = """
        <svg width="24" height="24" viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg">
            <path d="M18 6L6 18M6 6L18 18" stroke="#888888" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>
        </svg>
        """
        close_icon = QIcon(QPixmap.fromImage(QImage.fromData(close_svg.encode())))
        close_btn.setIcon(close_icon)
        close_btn.setIconSize(QSize(20, 20))
        close_btn.clicked.connect(dialog.reject)

        layout = QVBoxLayout(container)
        layout.setContentsMargins(20, 15, 20, 20)
        layout.setSpacing(10)

        # 타이틀
        title = QLabel("앱 전체 백업/불러오기")
        title.setAlignment(Qt.AlignCenter)
        title.setStyleSheet("""
            font-size: 16px;
            font-weight: 700;
            color: #317C75;
            font-family: 'Pretendard', sans-serif;
            border: none;
            background: transparent;
        """)
        layout.addWidget(title)

        # 백업하기 버튼
        export_btn = QPushButton("백업하기")
        export_btn.setMinimumHeight(42)
        export_btn.setCursor(Qt.PointingHandCursor)
        export_btn.setStyleSheet("""
            QPushButton {
                background: #C5E8D8;
                border-radius: 19px;
                color: #317C75;
                font-family: 'Pretendard', sans-serif;
                font-size: 15px;
                font-weight: 700;
                border: none;
            }
            QPushButton:hover {
                background: #B5DEC8;
            }
        """)
        export_btn.clicked.connect(lambda: self._on_backup_choice(dialog, "export"))
        layout.addWidget(export_btn)

        # 불러오기 버튼
        import_btn = QPushButton("불러오기")
        import_btn.setMinimumHeight(42)
        import_btn.setCursor(Qt.PointingHandCursor)
        import_btn.setStyleSheet("""
            QPushButton {
                background: #A8D5BA;
                border-radius: 19px;
                color: #317C75;
                font-family: 'Pretendard', sans-serif;
                font-size: 15px;
                font-weight: 700;
                border: none;
            }
            QPushButton:hover {
                background: #98C5AA;
            }
        """)
        import_btn.clicked.connect(lambda: self._on_backup_choice(dialog, "import"))
        layout.addWidget(import_btn)

        # 다이얼로그 레이아웃
        dialog_layout = QVBoxLayout(dialog)
        dialog_layout.setContentsMargins(0, 0, 0, 0)
        dialog_layout.addWidget(container)

        dialog.exec()
        dialog.deleteLater()  # 부모(self) 소유라 exec 후에도 잔존하는 것 방지

    def _load_character_from_json(self):
        """캐릭터 불러오기 (폴더 또는 JSON 파일)"""
        import base64

        # 선택 방식 팝업
        msg = QMessageBox(self)
        msg.setWindowTitle("캐릭터 불러오기")
        msg.setText("백업 폴더 혹은 JSON 파일을 선택해주세요.")
        folder_btn = msg.addButton("폴더 선택", QMessageBox.ActionRole)
        file_btn = msg.addButton("JSON 파일 선택", QMessageBox.ActionRole)
        msg.addButton("취소", QMessageBox.RejectRole)
        msg.exec()

        clicked = msg.clickedButton()

        if clicked == folder_btn:
            # 폴더 선택
            folder_path = QFileDialog.getExistingDirectory(
                self, "캐릭터 백업 폴더 선택"
            )

            if not folder_path:
                return

            # 폴더에서 JSON 찾기 (_로 시작하는 메타 파일 제외)
            json_files = [
                f
                for f in os.listdir(folder_path)
                if f.endswith(".json") and not f.startswith("_")
            ]
            if not json_files:
                QMessageBox.warning(
                    self, "불러오기 실패", "선택한 폴더에 JSON 파일이 없습니다."
                )
                return

            # 여러 JSON 파일이 있으면 전체 불러오기
            if len(json_files) > 1:
                self._load_multiple_characters_from_folder(folder_path, json_files)
                return

            # 1개만 있으면 기존 방식으로 개별 불러오기
            json_path = os.path.join(folder_path, json_files[0])

        elif clicked == file_btn:
            # JSON 파일 선택
            json_path, _ = QFileDialog.getOpenFileName(
                self, "캐릭터 JSON 파일 선택", "", "JSON 파일 (*.json);;모든 파일 (*.*)"
            )

            if not json_path:
                return
        else:
            return

        try:
            with open(json_path, "r", encoding="utf-8") as f:
                backup_data = json.load(f)

            char_name = backup_data.get("char_name", "불러온 캐릭터")
            json_folder = os.path.dirname(json_path)

            # 이미지 찾기
            image_path = ""

            # 1. base64 이미지가 있는지 확인 (구 버전 백업)
            if backup_data.get("image_data"):
                temp_dir = os.path.join(self.app_dir, "temp_images")
                os.makedirs(temp_dir, exist_ok=True)

                import uuid

                image_ext = safe_image_ext(backup_data.get("image_ext", ".png"))
                unique_filename = f"img_{uuid.uuid4().hex[:8]}{image_ext}"
                image_path = os.path.join(temp_dir, unique_filename)

                image_bytes = base64.b64decode(backup_data["image_data"])
                with open(image_path, "wb") as f:
                    f.write(image_bytes)

            # 2. image_file 필드로 찾기
            if not image_path:
                image_file = os.path.basename(str(backup_data.get("image_file", "") or ""))
                if image_file:
                    possible_path = os.path.join(json_folder, image_file)
                    if os.path.exists(possible_path):
                        image_path = possible_path

            # 3. 같은 폴더에서 이미지 파일 자동 검색
            if not image_path:
                for f in os.listdir(json_folder):
                    if f.lower().endswith((".png", ".jpg", ".jpeg", ".gif", ".bmp")):
                        image_path = os.path.join(json_folder, f)
                        break

            # 4. 이미지가 없으면 직접 선택 요청
            if not image_path:
                QMessageBox.information(self, "이미지 필요", "이미지를 선택해주세요.")
                image_path, _ = QFileDialog.getOpenFileName(
                    self,
                    "캐릭터 이미지 선택",
                    json_folder,
                    "이미지 파일 (*.png *.jpg *.jpeg *.gif *.bmp);;모든 파일 (*.*)",
                )
                if not image_path:
                    return

            # 캐릭터 로드 완료
            self._finish_load_character(backup_data, image_path)

        except json.JSONDecodeError:
            QMessageBox.critical(self, "불러오기 실패", "올바른 JSON 파일이 아닙니다.")
        except Exception as e:
            import traceback

            print(f"[불러오기 오류] {e}")
            print(traceback.format_exc())
            QMessageBox.critical(
                self, "불러오기 실패", f"불러오기 중 오류가 발생했습니다.\n\n{str(e)}"
            )

    def _load_multiple_characters_from_folder(self, folder_path, json_files):
        """백업 폴더에서 여러 캐릭터 불러오기"""
        import shutil

        # 확인 팝업
        reply = QMessageBox.question(
            self,
            "캐릭터 불러오기",
            f"이 폴더에 {len(json_files)}개의 캐릭터가 있습니다.\n\n모두 불러오시겠습니까?",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.Yes,
        )

        if reply != QMessageBox.Yes:
            return

        # temp_images 폴더 준비
        temp_dir = os.path.join(self.app_dir, "temp_images")
        os.makedirs(temp_dir, exist_ok=True)

        loaded_count = 0

        for json_file in json_files:
            try:
                json_path = os.path.join(folder_path, json_file)
                with open(json_path, "r", encoding="utf-8") as f:
                    char_backup = json.load(f)

                char_name = char_backup.get("char_name", "캐릭터")

                # 새 char_id 할당
                new_char_id = self.char_id_counter
                self.char_id_counter += 1

                # 이미지 파일 찾기
                image_file = os.path.basename(str(char_backup.get("image_file", "") or ""))
                image_path = ""

                if image_file:
                    possible_path = os.path.join(folder_path, image_file)
                    if os.path.exists(possible_path):
                        image_path = possible_path

                # 이미지 못 찾으면 파일명 기반으로 검색
                if not image_path:
                    base_name = os.path.splitext(json_file)[0]
                    for ext in [
                        ".png",
                        ".jpg",
                        ".jpeg",
                        ".gif",
                        ".bmp",
                        ".PNG",
                        ".JPG",
                    ]:
                        test_path = os.path.join(folder_path, f"{base_name}_image{ext}")
                        if os.path.exists(test_path):
                            image_path = test_path
                            break
                        # JSON과 같은 이름의 이미지도 검색
                        test_path = os.path.join(folder_path, f"{base_name}{ext}")
                        if os.path.exists(test_path):
                            image_path = test_path
                            break

                # 그래도 없으면 폴더 내 첫 번째 이미지 사용
                if not image_path:
                    for f in os.listdir(folder_path):
                        if f.lower().endswith(
                            (".png", ".jpg", ".jpeg", ".gif", ".bmp")
                        ):
                            image_path = os.path.join(folder_path, f)
                            break

                # 그래도 없으면 placeholder 사용
                if not image_path or not os.path.exists(image_path):
                    from PyQt5.QtSvg import QSvgRenderer
                    from PyQt5.QtGui import QImage, QPainter
                    from PyQt5.QtCore import Qt
                    import uuid

                    unique_filename = f"placeholder_{uuid.uuid4().hex[:8]}.png"
                    image_path = os.path.join(temp_dir, unique_filename)

                    renderer = QSvgRenderer(PLACEHOLDER_SVG.encode("utf-8"))
                    img = QImage(100, 100, QImage.Format_ARGB32)
                    img.fill(Qt.transparent)
                    painter = QPainter(img)
                    renderer.render(painter)
                    painter.end()
                    img.save(image_path)

                # 이미지 복사
                import uuid

                ext = os.path.splitext(image_path)[1]
                unique_filename = f"img_{uuid.uuid4().hex[:8]}{ext}"
                copied_path = os.path.join(temp_dir, unique_filename)
                shutil.copy2(image_path, copied_path)

                # 캐릭터 생성
                direction = char_backup.get("facing_direction", "right")
                scale = char_backup.get("scale", 100)
                bubble_color = char_backup.get("bubble_color", "#A8D5BA")
                bubble_size = char_backup.get("bubble_size", 100)
                is_active = char_backup.get("is_active", True)
                catchphrase = char_backup.get("catchphrase", "")

                char_widget = CharacterWidget(
                    copied_path,
                    new_char_id,
                    direction,
                    scale,
                    bubble_color,
                    bubble_size,
                )
                char_widget.char_name = char_name
                char_widget.personality = char_backup.get("personality", "")
                char_widget.background_story = char_backup.get("background_story", "")
                char_widget.ai_auto_generate = char_backup.get("ai_auto_generate", True)
                _nick = char_backup.get("nicknames", {})
                _story = char_backup.get("stories", {})
                char_widget.nicknames = _nick if isinstance(_nick, dict) else {}
                char_widget.stories = _story if isinstance(_story, dict) else {}

                if not is_active:
                    char_widget.hide()
                    char_widget.timer.stop()

                self.characters.append(char_widget)

                # 캐릭터 데이터 저장
                self.character_data[new_char_id] = {
                    "name": char_name,
                    "scale": scale,
                    "bubble_color": bubble_color,
                    "bubble_size": bubble_size,
                    "facing_direction": direction,
                    "image_path": copied_path,
                    "is_active": is_active,
                    "catchphrase": catchphrase,
                    "personality": char_backup.get("personality", ""),
                    "background_story": char_backup.get("background_story", ""),
                    "sample_dialogues": char_backup.get("sample_dialogues", []),
                    "ai_auto_generate": char_backup.get("ai_auto_generate", True),
                    "nicknames": char_widget.nicknames,
                    "stories": char_widget.stories,
                }

                # 대사 데이터 (키 형식 통일)
                dialogues_data = char_backup.get("dialogues", [])
                if isinstance(dialogues_data, dict):
                    # 키 형식 변환: int → 'char_X'
                    converted = {}
                    for key, values in dialogues_data.items():
                        if key == "기본":
                            converted["기본"] = values
                        elif isinstance(key, int):
                            converted[f"char_{key}"] = values
                        elif isinstance(key, str) and key.isdigit():
                            converted[f"char_{key}"] = values
                        else:
                            converted[key] = values
                    self.dialogues[new_char_id] = converted
                else:
                    self.dialogues[new_char_id] = {"기본": dialogues_data}
                char_widget.dialogues = self.dialogues.get(new_char_id, {"기본": []})

                # AI 캐시 복원
                # AI 캐시 복원 (interaction 키를 int로 변환)
                if isinstance(char_backup.get("ai_cache"), dict) and char_backup["ai_cache"]:
                    raw_interaction = char_backup["ai_cache"].get("interaction", {})
                    if not isinstance(raw_interaction, dict):
                        raw_interaction = {}
                    converted_interaction = {}
                    for k, v in raw_interaction.items():
                        try:
                            converted_interaction[int(k)] = _str_list(v)
                        except (ValueError, TypeError):
                            converted_interaction[k] = _str_list(v)

                    ai_cache_mod._ai_dialogues_cache[new_char_id] = {
                        "solo": _str_list(char_backup["ai_cache"].get("solo", [])),
                        "interaction": converted_interaction,
                        "fallback": _str_list(char_backup["ai_cache"].get("fallback", [])),
                        "generated_at": time.time(),
                    }

                # 수동 대사를 AI 캐시에 동기화
                sync_dialogues_to_ai_cache(new_char_id, self.dialogues[new_char_id])

                # 카드 생성
                card = CharacterCard(
                    new_char_id, copied_path, char_name, is_active, catchphrase
                )
                self._wire_card_signals(card)
                card.update_scale_display(scale)

                self.scroll_layout.insertWidget(self.scroll_layout.count() - 1, card)

                loaded_count += 1

            except Exception as e:
                print(f"[폴더 불러오기] 캐릭터 로드 오류: {json_file} - {e}")
                import traceback

                print(traceback.format_exc())

        # 저장
        self.save_characters()

        # 관계/대사 정보 전달
        self.update_character_relationships()
        self.update_character_dialogues()
        self.update_character_personalities()

        QMessageBox.information(
            self, "불러오기 완료", f"{loaded_count}개 캐릭터를 불러왔습니다."
        )

    def _finish_load_character(self, backup_data, image_path):
        """캐릭터 불러오기 완료 처리"""
        import shutil

        char_name = backup_data.get("char_name", "불러온 캐릭터")

        # 이미지를 temp_images에 복사
        temp_dir = os.path.join(self.app_dir, "temp_images")
        os.makedirs(temp_dir, exist_ok=True)

        import uuid

        ext = os.path.splitext(image_path)[1]
        unique_filename = f"img_{uuid.uuid4().hex[:8]}{ext}"
        copied_path = os.path.join(temp_dir, unique_filename)
        shutil.copy2(image_path, copied_path)
        image_path = copied_path

        # 방향
        direction = backup_data.get("facing_direction", "right")

        # 빈 캐릭터 번호 찾기
        new_char_id = self._next_char_id()

        # 캐릭터 설정
        scale = backup_data.get("scale", 100)
        bubble_color = backup_data.get("bubble_color", "#A8D5BA")
        bubble_size = backup_data.get("bubble_size", 100)
        catchphrase = backup_data.get("catchphrase", "")
        is_active = backup_data.get("is_active", True)

        char_widget = CharacterWidget(
            image_path, new_char_id, direction, scale, bubble_color, bubble_size
        )
        if not is_active:
            char_widget.hide()
            char_widget.timer.stop()  # 숨긴 캐릭터가 계속 움직이지 않도록
        self.characters.append(char_widget)

        # 캐릭터 데이터 저장 (nicknames/stories는 아래에서 변환 후 설정)
        self.character_data[new_char_id] = {
            "name": char_name,
            "scale": scale,
            "bubble_color": bubble_color,
            "bubble_size": bubble_size,
            "facing_direction": direction,
            "image_path": image_path,
            "is_active": is_active,
            "catchphrase": catchphrase,
            "personality": backup_data.get("personality", ""),
            "background_story": backup_data.get("background_story", ""),
            "nicknames": {},  # 아래에서 이름->ID 변환 후 설정
            "stories": {},  # 아래에서 이름->ID 변환 후 설정
            "sample_dialogues": backup_data.get("sample_dialogues", []),
        }

        # 대사 데이터 (dialogues가 dict 형태인지 list 형태인지 확인, 키 형식 통일)
        dialogues_data = backup_data.get("dialogues", [])
        if isinstance(dialogues_data, dict):
            # 키 형식 변환: int → 'char_X'
            converted = {}
            for key, values in dialogues_data.items():
                if key == "기본":
                    converted["기본"] = values
                elif isinstance(key, int):
                    converted[f"char_{key}"] = values
                elif isinstance(key, str) and key.isdigit():
                    converted[f"char_{key}"] = values
                else:
                    converted[key] = values
            self.dialogues[new_char_id] = converted
        else:
            # 구 형식: [...]
            self.dialogues[new_char_id] = {"기본": dialogues_data}

        # 캐릭터 위젯에 데이터 전달
        char_widget.dialogues = self.dialogues.get(new_char_id, {"기본": []})
        char_widget.personality = backup_data.get("personality", "")
        char_widget.background_story = backup_data.get("background_story", "")
        char_widget.char_name = char_name
        char_widget.catchphrase = catchphrase
        char_widget.sample_dialogues = backup_data.get("sample_dialogues", [])

        # nicknames와 stories를 이름에서 ID로 변환
        raw_nicknames = backup_data.get("nicknames", {})
        raw_stories = backup_data.get("stories", {})
        if not isinstance(raw_nicknames, dict):
            raw_nicknames = {}
        if not isinstance(raw_stories, dict):
            raw_stories = {}

        # 현재 앱의 캐릭터 이름->ID 매핑
        name_to_id = {}
        for cid, cdata in self.character_data.items():
            cname = cdata.get("name", "")
            if cname:
                name_to_id[cname] = cid

        # 호칭 변환
        new_nicknames = {}
        for key, nickname in raw_nicknames.items():
            # 숫자(ID)인 경우 그대로 사용 (동일 앱 내 백업/복원)
            try:
                key_int = int(key)
                if key_int in self.character_data:
                    new_nicknames[key_int] = nickname
                continue
            except ValueError:
                pass
            # 이름인 경우 ID로 변환
            if key in name_to_id:
                new_nicknames[name_to_id[key]] = nickname

        # 서사 변환
        new_stories = {}
        for key, story in raw_stories.items():
            try:
                key_int = int(key)
                if key_int in self.character_data:
                    new_stories[key_int] = story
                continue
            except ValueError:
                pass
            if key in name_to_id:
                new_stories[name_to_id[key]] = story

        char_widget.nicknames = new_nicknames
        char_widget.stories = new_stories
        self.character_data[new_char_id]["nicknames"] = new_nicknames
        self.character_data[new_char_id]["stories"] = new_stories

        # AI 캐시 복원 (interaction 키를 int로 변환)
        if isinstance(backup_data.get("ai_cache"), dict):
            raw_interaction = backup_data["ai_cache"].get("interaction", {})
            if not isinstance(raw_interaction, dict):
                raw_interaction = {}
            converted_interaction = {}
            for k, v in raw_interaction.items():
                try:
                    converted_interaction[int(k)] = _str_list(v)
                except (ValueError, TypeError):
                    converted_interaction[k] = _str_list(v)

            ai_cache_mod._ai_dialogues_cache[new_char_id] = {
                "solo": _str_list(backup_data["ai_cache"].get("solo", [])),
                "interaction": converted_interaction,
                "fallback": _str_list(backup_data["ai_cache"].get("fallback", [])),
                "generated_at": time.time(),
            }

        # 수동 대사를 AI 캐시에 동기화
        sync_dialogues_to_ai_cache(new_char_id, self.dialogues[new_char_id])

        # 카드 생성
        card = CharacterCard(
            new_char_id,
            image_path,
            char_name,
            is_active=is_active,
            catchphrase=catchphrase,
        )
        self._wire_card_signals(card)
        card.update_scale_display(scale)

        self.scroll_layout.insertWidget(self.scroll_layout.count() - 1, card)

        if new_char_id >= self.char_id_counter:
            self.char_id_counter = new_char_id + 1

        self.save_characters()

        # 상세 완료 메시지
        has_ai = "✅" if backup_data.get("ai_cache") else "❌"
        has_personality = "✅" if backup_data.get("personality") else "❌"

        QMessageBox.information(
            self, "불러오기 완료", f"'{char_name}' 캐릭터를 불러왔습니다."
        )

    def _add_new_character(self):
        """신규 캐릭터 추가"""
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "캐릭터 이미지 선택",
            "",
            "이미지 파일 (*.png *.jpg *.jpeg *.gif *.bmp)",
        )

        if file_path:
            # 방향 선택 다이얼로그
            direction_dialog = DirectionDialog(self)
            if direction_dialog.exec() == QDialog.Accepted:
                direction = direction_dialog.get_direction()

                try:
                    # 이미지를 temp_images에 고유 파일명으로 복사
                    import uuid
                    import shutil

                    temp_dir = os.path.join(self.app_dir, "temp_images")
                    os.makedirs(temp_dir, exist_ok=True)

                    ext = os.path.splitext(file_path)[1]
                    unique_filename = f"img_{uuid.uuid4().hex[:8]}{ext}"
                    copied_path = os.path.join(temp_dir, unique_filename)
                    shutil.copy2(file_path, copied_path)

                    # 빈 캐릭터 번호 찾기
                    new_char_id = self._next_char_id()

                    char_widget = CharacterWidget(
                        copied_path, new_char_id, direction, 100, "#A8D5BA", 100
                    )
                    self.characters.append(char_widget)
                    self._apply_current_monitor_to_char(
                        char_widget, reposition=True
                    )

                    # 캐릭터 데이터 저장 (복사된 경로 사용)
                    self.character_data[new_char_id] = {
                        "name": f"캐릭터 {new_char_id + 1}",
                        "scale": 100,
                        "bubble_color": "#A8D5BA",  # 민트 그린
                        "bubble_size": 100,
                        "facing_direction": direction,
                        "image_path": copied_path,
                        "is_active": True,
                        "personality": "",
                        "nicknames": {},
                        "stories": {},
                        "background_story": "",
                        "sample_dialogues": [],
                        "catchphrase": "",
                        "ai_auto_generate": True,  # AI 자동생성 기본값
                    }

                    # 대사 초기화 (중요!)
                    if new_char_id not in self.dialogues:
                        self.dialogues[new_char_id] = {"기본": []}

                    # 캐릭터 위젯에 대사 전달
                    char_widget.dialogues = self.dialogues.get(
                        new_char_id, {"기본": []}
                    )

                    print(
                        f"[캐릭터 추가] ID: {new_char_id}, 이름: 캐릭터 {new_char_id + 1}, 대사: {char_widget.dialogues}"
                    )

                    card = CharacterCard(new_char_id, copied_path, is_active=True)
                    self._wire_card_signals(card)

                    self.scroll_layout.insertWidget(
                        self.scroll_layout.count() - 1, card
                    )

                    # char_id_counter는 최대값만 추적
                    if new_char_id >= self.char_id_counter:
                        self.char_id_counter = new_char_id + 1

                    # 저장
                    print("[add_character] 저장 호출!")
                    self.save_characters()

                    QMessageBox.information(self, "성공", "캐릭터가 추가되었습니다!")
                except Exception as e:
                    import traceback

                    print(f"[add_character 오류] {e}")
                    print(traceback.format_exc())
                    QMessageBox.warning(
                        self, "오류", f"이미지를 불러올 수 없습니다:\n{str(e)}"
                    )

    def remove_character(self, char_id):
        """캐릭터 제거 - 확인 후 관련 파일 모두 삭제"""
        # 확인 팝업 - 커스텀 다이얼로그
        char_name = self.character_data.get(char_id, {}).get(
            "name", f"캐릭터 {char_id + 1}"
        )

        dialog = DeleteConfirmDialog(char_name, self)
        dialog.exec()
        dialog.deleteLater()  # 부모(self) 소유라 exec 후에도 잔존하는 것 방지

        if not dialog.result:
            return

        # 진행 중인 AI 요청의 지연 응답 무효화 (ID 재사용 대비)
        self._char_epochs[char_id] = self._char_epochs.get(char_id, 0) + 1

        # 원본 이미지 파일은 삭제하지 않음 (사용자 파일 보존)

        # AI 대사 캐시 삭제
        if char_id in ai_cache_mod._ai_dialogues_cache:
            del ai_cache_mod._ai_dialogues_cache[char_id]
            print("[삭제] AI 대사 캐시 삭제")

        # 임시 대사 캐시 삭제
        if char_id in ai_cache_mod._temp_dialogues_cache:
            del ai_cache_mod._temp_dialogues_cache[char_id]
            print("[삭제] 임시 대사 캐시 삭제")

        # 대사 데이터 삭제
        if char_id in self.dialogues:
            del self.dialogues[char_id]
            print(f"[삭제] 캐릭터 {char_id}의 대사 삭제")

        # 다른 캐릭터들의 대사에서 이 캐릭터 관련 대사도 삭제
        for other_id in list(self.dialogues.keys()):
            target_key = f"char_{char_id}"
            if target_key in self.dialogues.get(other_id, {}):
                del self.dialogues[other_id][target_key]
                print(f"[삭제] 캐릭터 {other_id}의 {target_key} 대사 삭제")

        # 다른 캐릭터들의 AI 캐시에서 이 캐릭터 관련 상호작용 대사도 삭제
        for other_id in list(ai_cache_mod._ai_dialogues_cache.keys()):
            if "interaction" in ai_cache_mod._ai_dialogues_cache[other_id]:
                interaction = ai_cache_mod._ai_dialogues_cache[other_id]["interaction"]
                if isinstance(interaction, dict) and char_id in interaction:
                    del interaction[char_id]
                    print(
                        f"[삭제] 캐릭터 {other_id}의 AI 상호작용 대사에서 {char_id} 삭제"
                    )

        # 다른 캐릭터들의 nicknames, stories에서 이 캐릭터 관련 데이터도 삭제
        for other_id, other_data in self.character_data.items():
            if other_id == char_id:
                continue
            # nicknames에서 삭제
            if "nicknames" in other_data and char_id in other_data["nicknames"]:
                del other_data["nicknames"][char_id]
                print(f"[삭제] 캐릭터 {other_id}의 nicknames에서 {char_id} 삭제")
            # stories에서 삭제
            if "stories" in other_data and char_id in other_data["stories"]:
                del other_data["stories"][char_id]
                print(f"[삭제] 캐릭터 {other_id}의 stories에서 {char_id} 삭제")

        # CharacterWidget의 nicknames, stories도 정리
        for char in self.characters:
            if char.char_id != char_id:
                if hasattr(char, "nicknames") and char_id in char.nicknames:
                    del char.nicknames[char_id]
                if hasattr(char, "stories") and char_id in char.stories:
                    del char.stories[char_id]

        # 캐릭터 위젯 닫기
        for char in self.characters:
            if char.char_id == char_id:
                # 긴 이벤트 상대가 닫힌 위젯을 계속 쫓지 않도록 이벤트 종료
                partner = getattr(char, "event_partner", None)
                if partner is not None and partner.event_partner is char:
                    partner.end_long_event()
                char.close()
                self.characters.remove(char)
                break

        # 캐릭터 데이터 삭제
        if char_id in self.character_data:
            del self.character_data[char_id]

        # 관계 데이터 삭제 (남기면 char_id 재사용 시 새 캐릭터가
        # 죽은 캐릭터의 감정을 물려받음)
        for rel_key in [
            k
            for k in self.relationships
            if isinstance(k, tuple) and char_id in k
        ]:
            del self.relationships[rel_key]

        # 이미지 인코딩 캐시 삭제 (char_id가 재사용될 수 있으므로)
        self._image_b64_cache.pop(char_id, None)

        # 카드 위젯 삭제
        for i in range(self.scroll_layout.count()):
            item = self.scroll_layout.itemAt(i)
            if item and item.widget():
                widget = item.widget()
                if isinstance(widget, CharacterCard) and widget.char_id == char_id:
                    widget.deleteLater()
                    break

        # 저장
        self.save_characters()

    def toggle_character_active(self, char_id, is_active):
        """캐릭터 활성화/비활성화 (위치 유지)"""
        if char_id in self.character_data:
            self.character_data[char_id]["is_active"] = is_active

        for char in self.characters:
            if char.char_id == char_id:
                if is_active:
                    # 저장된 위치로 복원
                    saved_x = self.character_data.get(char_id, {}).get("x", None)
                    saved_y = self.character_data.get(char_id, {}).get("y", None)
                    if saved_x is not None and saved_y is not None:
                        char.move(saved_x, saved_y)
                    char.show()
                    char.timer.start(30)
                else:
                    # 현재 위치 저장
                    self.character_data[char_id]["x"] = char.x()
                    self.character_data[char_id]["y"] = char.y()
                    char.hide()
                    char.timer.stop()
                break

        # 저장
        self.save_characters()

    def show_batch_active_dialog(self):
        """다중 캐릭터 활성화/비활성화 관리 다이얼로그"""
        if not self.character_data:
            QMessageBox.information(self, "활성화 관리", "관리할 캐릭터가 없습니다.")
            return

        dialog = QDialog(self)
        dialog.setWindowTitle("캐릭터 활성화 관리")
        dialog.setFixedWidth(320)
        dialog.setStyleSheet("""
            QDialog {
                background-color: #E8F5EE;
            }
        """)

        main_layout = QVBoxLayout(dialog)
        main_layout.setContentsMargins(20, 20, 20, 20)
        main_layout.setSpacing(12)

        # 설명 박스
        desc_box = QWidget()
        desc_box.setStyleSheet("""
            background-color: white;
            border-radius: 12px;
            border: 1px solid #9DD4BA;
        """)
        desc_layout = QVBoxLayout(desc_box)
        desc_layout.setContentsMargins(15, 12, 15, 12)

        desc_text = QLabel(
            "활성화할 캐릭터를 선택하세요.\n체크 해제된 캐릭터는 화면에서 숨겨집니다."
        )
        desc_text.setAlignment(Qt.AlignCenter)
        desc_text.setStyleSheet("""
            font-size: 12px;
            color: #5A9C85;
            background: transparent;
            border: none;
        """)
        desc_layout.addWidget(desc_text)
        main_layout.addWidget(desc_box)

        # 모두 선택 / 모두 해제 버튼
        top_btn_layout = QHBoxLayout()

        select_all_btn = QPushButton("모두 선택")
        select_all_btn.setStyleSheet("""
            QPushButton {
                background-color: white;
                color: #317C75;
                border: 1px solid #9DD4BA;
                padding: 6px 12px;
                border-radius: 8px;
                font-size: 12px;
            }
            QPushButton:hover {
                background-color: #F0FAF5;
            }
        """)
        top_btn_layout.addWidget(select_all_btn)

        deselect_all_btn = QPushButton("모두 해제")
        deselect_all_btn.setStyleSheet("""
            QPushButton {
                background-color: white;
                color: #317C75;
                border: 1px solid #9DD4BA;
                padding: 6px 12px;
                border-radius: 8px;
                font-size: 12px;
            }
            QPushButton:hover {
                background-color: #F0FAF5;
            }
        """)
        top_btn_layout.addWidget(deselect_all_btn)
        top_btn_layout.addStretch()
        main_layout.addLayout(top_btn_layout)

        # 캐릭터 체크박스 목록 (스크롤 영역)
        scroll_frame = QFrame()
        scroll_frame.setMaximumHeight(300)
        scroll_frame.setStyleSheet("""
            QFrame {
                background-color: white;
                border-radius: 12px;
                border: 1px solid #9DD4BA;
            }
        """)
        scroll_frame_layout = QVBoxLayout(scroll_frame)
        scroll_frame_layout.setContentsMargins(2, 2, 2, 2)

        scroll_area = QScrollArea()
        scroll_area.setWidgetResizable(True)
        scroll_area.setFrameShape(QFrame.NoFrame)
        scroll_area.setStyleSheet("""
            QScrollArea {
                background-color: transparent;
                border: none;
            }
            QWidget#checkboxContainer {
                background-color: white;
                border-radius: 10px;
            }
            QScrollBar:vertical {
                background: #F0F0F0;
                width: 8px;
                border-radius: 4px;
                margin: 4px 2px 4px 0px;
            }
            QScrollBar::handle:vertical {
                background: #C5E8D8;
                border-radius: 4px;
                min-height: 20px;
            }
            QScrollBar::handle:vertical:hover {
                background: #9DD4BA;
            }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
                height: 0px;
            }
        """)

        checkbox_container = QWidget()
        checkbox_container.setObjectName("checkboxContainer")
        checkbox_layout = QVBoxLayout(checkbox_container)
        checkbox_layout.setContentsMargins(13, 10, 13, 10)
        checkbox_layout.setSpacing(8)

        checkboxes = {}
        for char_id, data in self.character_data.items():
            char_name = data.get("name", f"캐릭터 {char_id + 1}")
            is_active = data.get("is_active", True)

            cb = QCheckBox(char_name)
            cb.setChecked(is_active)
            cb.setStyleSheet("""
                QCheckBox {
                    font-size: 13px;
                    color: #317C75;
                    spacing: 8px;
                    border: none;
                    background: transparent;
                }
                QCheckBox::indicator {
                    width: 16px;
                    height: 16px;
                    border-radius: 4px;
                    border: 2px solid #C5E8D8;
                }
                QCheckBox::indicator:checked {
                    background-color: #8ECFB5;
                    border: 2px solid #8ECFB5;
                }
            """)
            checkboxes[char_id] = cb
            checkbox_layout.addWidget(cb)

        checkbox_layout.addStretch()
        scroll_area.setWidget(checkbox_container)
        scroll_frame_layout.addWidget(scroll_area)
        main_layout.addWidget(scroll_frame)

        # 모두 선택 / 모두 해제 연결
        def select_all():
            for cb in checkboxes.values():
                cb.setChecked(True)

        def deselect_all():
            for cb in checkboxes.values():
                cb.setChecked(False)

        select_all_btn.clicked.connect(select_all)
        deselect_all_btn.clicked.connect(deselect_all)

        # 적용 버튼
        apply_btn = QPushButton("적용")
        apply_btn.setStyleSheet("""
            QPushButton {
                background-color: #8ECFB5;
                color: white;
                border: none;
                padding: 12px;
                border-radius: 10px;
                font-size: 14px;
                font-weight: bold;
            }
            QPushButton:hover {
                background-color: #7EC9A9;
            }
        """)

        def apply_changes():
            for char_id, cb in checkboxes.items():
                new_active = cb.isChecked()
                old_active = self.character_data.get(char_id, {}).get("is_active", True)

                if new_active != old_active:
                    # 토글 상태 변경
                    self.toggle_character_active(char_id, new_active)

                    # 카드 UI 업데이트
                    for i in range(self.scroll_layout.count()):
                        widget = self.scroll_layout.itemAt(i).widget()
                        if (
                            isinstance(widget, CharacterCard)
                            and widget.char_id == char_id
                        ):
                            widget.set_active(new_active)
                            break

            dialog.accept()

        apply_btn.clicked.connect(apply_changes)
        main_layout.addWidget(apply_btn)

        dialog.exec()
        dialog.deleteLater()  # 부모(self) 소유라 exec 후에도 잔존하는 것 방지

    def update_character_name(self, char_id, name):
        """캐릭터 이름 업데이트"""
        if char_id in self.character_data:
            self.character_data[char_id]["name"] = name
            # 위젯 이름도 동기화 (AI 프롬프트/상호작용 대사 조회가 char.char_name을 씀)
            for char in self.characters:
                if char.char_id == char_id:
                    char.char_name = name
                    break
            # 저장
            self.save_characters()

    def update_character_catchphrase(self, char_id, catchphrase):
        """캐릭터 캐치프레이즈 업데이트"""
        if char_id in self.character_data:
            self.character_data[char_id]["catchphrase"] = catchphrase
            # 저장
            self.save_characters()

    def change_character_scale(self, char_id):
        """캐릭터 크기 변경"""
        current_scale = self.character_data.get(char_id, {}).get("scale", 100)

        # 미리보기를 위해 캐릭터 객체 찾기
        target_char = None
        for char in self.characters:
            if char.char_id == char_id:
                target_char = char
                break

        scale_dialog = ScaleDialog(current_scale, self, character=target_char)
        if scale_dialog.exec() == QDialog.Accepted:
            new_scale = scale_dialog.get_scale()
            print(f"[크기] char_id={char_id}, 새 크기={new_scale}%")

            # 이미 미리보기로 적용되어 있으므로 데이터만 저장
            self.character_data[char_id]["scale"] = new_scale

            # 카드의 버튼 텍스트도 업데이트
            card_found = False
            for i in range(self.scroll_layout.count()):
                item = self.scroll_layout.itemAt(i)
                if item:
                    widget = item.widget()
                    if widget and isinstance(widget, CharacterCard):
                        print(f"[크기] 카드 발견: char_id={widget.char_id}")
                        if widget.char_id == char_id:
                            widget.update_scale_display(new_scale)
                            print(f"[크기] 카드 UI 업데이트 완료: {new_scale}%")
                            card_found = True
                            break

            if not card_found:
                print(f"[크기] 경고: char_id={char_id}에 해당하는 카드를 찾지 못함")

            # 저장
            self.save_characters()

    def change_bubble_color(self, char_id):
        """말풍선 색상 및 크기 변경 (실시간 미리보기)"""
        current_color = self.character_data.get(char_id, {}).get(
            "bubble_color", "#81C784"
        )
        current_size = self.character_data.get(char_id, {}).get("bubble_size", 100)

        # 캐릭터 찾기
        target_char = None
        for char in self.characters:
            if char.char_id == char_id:
                target_char = char
                break

        # 캐릭터를 멈추고 말풍선 표시
        if target_char:
            target_char.cancel_long_event()  # 멈춘 동안 상대만 이벤트를 이어 가지 않게
            target_char.timer.stop()  # 움직임 멈춤
            target_char.is_previewing_bubble = True
            target_char.show_dialogue("미리보기", duration=999999)  # 긴 시간 유지

        color_dialog = BubbleColorDialog(current_color, current_size, self)

        # 실시간 미리보기 콜백
        def on_preview_changed(color, size):
            if target_char:
                target_char.bubble_color = QColor(color)
                target_char.bubble_size = size
                target_char.update()  # 화면 갱신

        color_dialog.preview_changed.connect(on_preview_changed)

        if color_dialog.exec() == QDialog.Accepted:
            new_color = color_dialog.get_color()
            new_size = color_dialog.get_size()

            if target_char:
                target_char.bubble_color = QColor(new_color)
                target_char.bubble_size = new_size
                self.character_data[char_id]["bubble_color"] = new_color
                self.character_data[char_id]["bubble_size"] = new_size

            # 저장
            self.save_characters()
        else:
            # 취소 시 원래 값 복원
            if target_char:
                target_char.bubble_color = QColor(current_color)
                target_char.bubble_size = current_size

        # 말풍선 숨기고 캐릭터 다시 움직이기
        if target_char:
            target_char.is_previewing_bubble = False
            target_char.hide_dialogue()
            # 비활성(숨김) 캐릭터는 타이머를 다시 켜지 않음
            if self.character_data.get(char_id, {}).get("is_active", True):
                target_char.timer.start(30)

    def change_relationships(self, char_id):
        """관계 설정"""
        # 모든 캐릭터 이름 수집
        all_characters = {}
        for cid, data in self.character_data.items():
            all_characters[cid] = data.get("name", f"캐릭터 {cid + 1}")

        if len(all_characters) < 2:
            QMessageBox.information(
                self, "알림", "관계를 설정하려면 캐릭터가 2개 이상 필요합니다!"
            )
            return

        # 현재 캐릭터 이름
        char_name = self.character_data.get(char_id, {}).get(
            "name", f"캐릭터 {char_id + 1}"
        )

        print(f"[관계 설정] 캐릭터 {char_id} ({char_name}) 관계 다이얼로그 열기")
        print(f"[관계 설정] 현재 self.relationships: {self.relationships}")

        try:
            dialog = RelationshipDialog(
                char_id, char_name, all_characters, self.relationships, self
            )
            if dialog.exec() == QDialog.Accepted:
                new_feelings = dialog.get_relationships()  # {other_id: "감정"}

                print(f"[관계 설정] 새 감정: {new_feelings}")

                # 감정 업데이트 (새 형식: {(min_id, max_id): {char1_id: "감정1", char2_id: "감정2"}})
                for other_id, my_feeling in new_feelings.items():
                    # None 체크
                    if my_feeling is None:
                        my_feeling = "무관심"

                    key = tuple(sorted([char_id, other_id]))

                    print(
                        f"[관계 설정] 키: {key}, 캐릭터 {char_id} -> {other_id}: {my_feeling}"
                    )

                    # 기존 데이터가 있으면 유지하면서 업데이트
                    if key in self.relationships and isinstance(
                        self.relationships[key], dict
                    ):
                        self.relationships[key][char_id] = my_feeling
                        print(
                            f"[관계 설정] 기존 데이터 업데이트: {self.relationships[key]}"
                        )
                    else:
                        # 새로 생성 (상대방 감정은 기본값 "무관심")
                        self.relationships[key] = {
                            char_id: my_feeling,
                            other_id: "무관심",
                        }
                        print(f"[관계 설정] 새로 생성: {self.relationships[key]}")

                print(
                    f"[관계 설정] 업데이트 후 self.relationships: {self.relationships}"
                )

                # 캐릭터 위젯에 감정 정보 전달
                self.update_character_relationships()

                # 저장
                self.save_characters()
                print("[관계 설정] 저장 완료")
        except Exception as e:
            import traceback

            print(f"[관계 설정 오류] {e}")
            print(traceback.format_exc())
            QMessageBox.warning(self, "오류", f"감정 설정 중 오류 발생:\n{str(e)}")

    def change_personality(self, char_id):
        """성격 설정 (대사 + AI 성격 통합)"""
        # 모든 캐릭터 이름 수집
        all_characters = {}
        for cid, data in self.character_data.items():
            all_characters[cid] = data.get("name", f"캐릭터 {cid + 1}")

        # 현재 캐릭터 이름
        char_name = self.character_data.get(char_id, {}).get(
            "name", f"캐릭터 {char_id + 1}"
        )

        # 현재 성격, 호칭, 대사 가져오기
        current_personality = ""
        current_nicknames = {}
        for char in self.characters:
            if char.char_id == char_id:
                current_personality = char.personality
                current_nicknames = char.nicknames
                break

        # 현재 대사
        current_dialogues = self.dialogues.get(char_id, {}).get("기본", ["", "", ""])

        # 현재 서사
        current_stories = self.character_data.get(char_id, {}).get("stories", {})

        # 현재 배경 스토리
        current_background_story = self.character_data.get(char_id, {}).get(
            "background_story", ""
        )

        try:
            dialog = PersonalityDialog(
                char_id,
                char_name,
                all_characters,
                current_personality,
                current_nicknames,
                current_dialogues,
                current_stories,
                current_background_story,
                self,
            )
            if dialog.exec() == QDialog.Accepted:
                new_personality = dialog.get_personality()
                new_background_story = dialog.get_background_story()
                new_nicknames = dialog.get_nicknames()
                new_dialogues = dialog.get_dialogues()
                new_stories = dialog.get_stories()

                # 성격이 새로 추가되었는지 확인
                personality_added = new_personality and not current_personality

                # 대사 저장 (기본 대사만 교체, 상호작용 대사 char_X 키는 유지)
                if char_id not in self.dialogues:
                    self.dialogues[char_id] = {}
                self.dialogues[char_id]["기본"] = new_dialogues

                # 캐릭터 위젯에 성격 정보 업데이트
                for char in self.characters:
                    if char.char_id == char_id:
                        char.personality = new_personality
                        char.background_story = new_background_story
                        char.nicknames = new_nicknames
                        char.char_name = char_name
                        char.dialogues = self.dialogues[char_id]
                        char.stories = new_stories
                        break

                # character_data에도 저장
                if char_id not in self.character_data:
                    self.character_data[char_id] = {}
                self.character_data[char_id]["personality"] = new_personality
                self.character_data[char_id]["background_story"] = new_background_story
                self.character_data[char_id]["nicknames"] = new_nicknames
                self.character_data[char_id]["stories"] = new_stories

                # 수동 대사를 AI 캐시에 동기화
                sync_dialogues_to_ai_cache(char_id, self.dialogues[char_id])

                print(
                    f"[성격] 캐릭터 {char_id}: 성격={new_personality}, 호칭={new_nicknames}, 대사={new_dialogues}, 서사={new_stories}"
                )

                # 저장
                self.save_characters()

                # 성격이 새로 추가되면 해당 캐릭터만 바로 대사 생성
                if personality_added and self.ai_enabled and self.gemini_api_key:
                    print(f"[AI] 새 성격 추가됨 - {char_name} 대사 바로 생성")
                    self.generate_single_character_cache(char_id)

        except Exception as e:
            import traceback

            print(f"[성격 설정 오류] {e}")
            print(traceback.format_exc())
            QMessageBox.warning(self, "오류", f"성격 설정 중 오류 발생:\n{str(e)}")

    def update_character_relationships(self):
        """모든 캐릭터에 감정 정보 업데이트 (새 시스템)"""
        print(f"[관계 업데이트] 시작 - self.relationships: {self.relationships}")

        for char in self.characters:
            char.relationships = {}

            # 새 형식: relationships = {(min_id, max_id): {char1_id: "감정1", char2_id: "감정2"}}
            for key, rel_data in self.relationships.items():
                try:
                    # key가 튜플이고 char_id가 포함되어 있는지 확인
                    if not isinstance(key, tuple) or len(key) != 2:
                        print(f"[관계 업데이트] 잘못된 키 형식 무시: {key}")
                        continue

                    if char.char_id not in key:
                        continue

                    other_id = key[0] if key[1] == char.char_id else key[1]

                    # other_id가 정수인지 확인
                    if not isinstance(other_id, int):
                        print(
                            f"[관계 업데이트] other_id가 정수가 아님: {other_id} (type: {type(other_id)})"
                        )
                        continue

                    if isinstance(rel_data, dict):
                        # 새 형식 - 각 캐릭터의 감정 가져오기
                        my_feeling = rel_data.get(char.char_id, "무관심")
                        # my_feeling이 문자열인지 확인
                        if isinstance(my_feeling, str):
                            char.relationships[other_id] = my_feeling
                            print(
                                f"[관계 업데이트] 캐릭터 {char.char_id} -> {other_id}: {my_feeling}"
                            )
                    else:
                        # 구 형식 호환 - 기본값으로 변환
                        char.relationships[other_id] = self._convert_old_to_feeling(
                            rel_data
                        )
                except Exception as e:
                    print(
                        f"[관계 업데이트 오류] key={key}, rel_data={rel_data}, error={e}"
                    )

            print(
                f"[관계 업데이트] 캐릭터 {char.char_id} 최종 relationships: {char.relationships}"
            )

    def _convert_old_to_feeling(self, old_rel):
        """구 형식 관계를 새 감정으로 변환"""
        # 비대칭 관계 처리
        if ":" in str(old_rel):
            base_rel, _ = old_rel.rsplit(":", 1)
            old_rel = base_rel

        # 관계 타입을 감정으로 매핑
        rel_to_feeling = {
            "친구": "우정",
            "파트너": "신뢰",
            "연인": "사랑",
            "라이벌": "질투",
            "적": "증오",
            "낯선 사이": "무관심",
        }

        if "/" in str(old_rel):
            # 비대칭 관계 - 첫 번째 감정 사용
            parts = old_rel.split("/")
            mapping = {
                "애정": "사랑",
                "증오": "증오",
                "무관심": "무관심",
                "장난": "장난",
                "짜증": "짜증",
                "존경": "동경",
                "질투": "질투",
                "집착": "사랑",
                "두려움": "어색",
                "친근": "우정",
                "경계": "어색",
                "신뢰": "신뢰",
                "의심": "어색",
            }
            return mapping.get(parts[0], "무관심")

        return rel_to_feeling.get(old_rel, "무관심")

    def update_character_dialogues(self):
        """모든 캐릭터에 대사 정보 업데이트"""
        for char in self.characters:
            char.dialogues = self.dialogues.get(char.char_id, {"기본": []})

    def update_character_personalities(self):
        """모든 캐릭터에 성격 및 호칭, 서사 정보 업데이트"""
        for char in self.characters:
            char_data = self.character_data.get(char.char_id, {})
            char.personality = char_data.get("personality", "")
            char.background_story = char_data.get("background_story", "")
            char.sample_dialogues = char_data.get("sample_dialogues", [])
            char.nicknames = char_data.get("nicknames", {})
            char.stories = char_data.get("stories", {})
            char.char_name = char_data.get("name", f"캐릭터 {char.char_id + 1}")
            char.ai_auto_generate = char_data.get("ai_auto_generate", True)

    def change_character_image(self, char_id):
        """캐릭터 이미지 변경"""
        file_path, _ = QFileDialog.getOpenFileName(
            self, "새 이미지 선택", "", "이미지 파일 (*.png *.jpg *.jpeg *.gif *.bmp)"
        )

        if file_path:
            # 방향 선택 다이얼로그
            direction_dialog = DirectionDialog(self)
            if direction_dialog.exec() == QDialog.Accepted:
                direction = direction_dialog.get_direction()

                # 이미지를 temp_images에 고유 파일명으로 복사
                import uuid
                import shutil

                temp_dir = os.path.join(self.app_dir, "temp_images")
                os.makedirs(temp_dir, exist_ok=True)

                ext = os.path.splitext(file_path)[1]
                unique_filename = f"img_{uuid.uuid4().hex[:8]}{ext}"
                copied_path = os.path.join(temp_dir, unique_filename)
                shutil.copy2(file_path, copied_path)

                for char in self.characters:
                    if char.char_id == char_id:
                        # 기존 데이터 저장
                        pos = char.pos()
                        velocity_x = char.velocity_x
                        current_scale = self.character_data.get(char_id, {}).get(
                            "scale", 100
                        )
                        current_name = self.character_data.get(char_id, {}).get(
                            "name", f"캐릭터 {char_id + 1}"
                        )
                        current_color = self.character_data.get(char_id, {}).get(
                            "bubble_color", "#81C784"
                        )

                        # 대사 관련 데이터 저장
                        saved_personality = char.personality
                        saved_dialogues = (
                            char.dialogues.copy() if char.dialogues else {}
                        )
                        saved_sample_dialogues = (
                            char.sample_dialogues.copy()
                            if hasattr(char, "sample_dialogues")
                            and char.sample_dialogues
                            else []
                        )
                        saved_background_story = char.background_story
                        saved_char_name = char.char_name
                        saved_nicknames = (
                            char.nicknames.copy()
                            if hasattr(char, "nicknames") and char.nicknames
                            else {}
                        )
                        saved_stories = (
                            char.stories.copy()
                            if hasattr(char, "stories") and char.stories
                            else {}
                        )
                        saved_relationships = (
                            char.relationships.copy()
                            if hasattr(char, "relationships") and char.relationships
                            else {}
                        )
                        saved_bubble_size = (
                            char.bubble_size if hasattr(char, "bubble_size") else 100
                        )

                        char.close()
                        self.characters.remove(char)

                        new_char = CharacterWidget(
                            copied_path,
                            char_id,
                            direction,
                            current_scale,
                            current_color,
                            saved_bubble_size,
                        )
                        new_char.move(pos)
                        new_char.velocity_x = velocity_x

                        # 대사 관련 데이터 복원
                        new_char.personality = saved_personality
                        new_char.dialogues = saved_dialogues
                        new_char.sample_dialogues = saved_sample_dialogues
                        new_char.background_story = saved_background_story
                        new_char.char_name = saved_char_name
                        new_char.nicknames = saved_nicknames
                        new_char.stories = saved_stories
                        new_char.relationships = saved_relationships

                        self.characters.append(new_char)
                        # 모니터 설정 재적용 (위치는 위에서 복원한 pos 유지)
                        self._apply_current_monitor_to_char(new_char)
                        # 비활성 캐릭터는 재생성 후에도 숨김 유지
                        # (CharacterWidget.__init__이 무조건 show()함)
                        if not self.character_data.get(char_id, {}).get(
                            "is_active", True
                        ):
                            new_char.hide()
                            new_char.timer.stop()

                        # 데이터 업데이트 (복사된 경로 사용)
                        self.character_data[char_id]["facing_direction"] = direction
                        self.character_data[char_id]["image_path"] = copied_path
                        # 이미지가 바뀌었으므로 base64 인코딩 캐시 무효화
                        self._image_b64_cache.pop(char_id, None)

                        for i in range(self.scroll_layout.count()):
                            item = self.scroll_layout.itemAt(i)
                            if item and item.widget():
                                widget = item.widget()
                                if (
                                    isinstance(widget, CharacterCard)
                                    and widget.char_id == char_id
                                ):
                                    is_active = self.character_data[char_id].get(
                                        "is_active", True
                                    )
                                    catchphrase = self.character_data[char_id].get(
                                        "catchphrase", ""
                                    )
                                    new_card = CharacterCard(
                                        char_id,
                                        copied_path,
                                        current_name,
                                        is_active,
                                        catchphrase,
                                    )
                                    self._wire_card_signals(new_card)
                                    # 크기 표시 업데이트
                                    scale = self.character_data[char_id].get(
                                        "scale", 100
                                    )
                                    new_card.update_scale_display(scale)
                                    self.scroll_layout.replaceWidget(widget, new_card)
                                    widget.deleteLater()
                                    break
                        break

                # 저장
                self.save_characters()

    def _make_generation_callback(self, char_id, mode=None, has_more_key=None,
                                  has_more=False, coalesce=False, guard=False):
        """워커 완료 콜백 팩토리 (5벌 on_complete 통합).

        mode:     완료 시점 분기용 모드를 item에 실어 보낸다. 완료가 수십 분
                  뒤에 도착할 수 있어 _current_ai_mode 스칼라를 그때 읽으면
                  중첩 실행(예: cache 큐 진행 중 single 생성) 시 엉뚱한 모드로
                  처리되어 큐가 끊긴다.
        coalesce: None/빈값을 []/{}로 치환(generate_now).
        guard:    append를 try/except로 감싼다(generate_now).
        has_more_key/has_more: 다음 처리 여부를 item에 실어 보낸다(cache/add).
        """
        epoch = self._char_epochs.get(char_id, 0)

        def on_complete(solo, interaction, fallback, is_error=False):
            item = {
                "char_id": char_id,
                "epoch": epoch,
                "mode": mode,
                "solo": (solo if solo else []) if coalesce else solo,
                "interaction": (interaction if interaction else {}) if coalesce else interaction,
                "fallback": (fallback if fallback else []) if coalesce else fallback,
                "is_error": is_error,  # 에러 플래그
            }
            if has_more_key:
                item[has_more_key] = has_more  # 다음 처리 여부 전달
            if guard:
                try:
                    self._ai_complete_queue.append(item)
                except Exception as e:
                    print(f"[AI] 콜백 처리 오류: {e}")
            else:
                self._ai_complete_queue.append(item)

        return on_complete

    def _snapshot_existing_cache(self, char_id):
        """워커 스레드에 넘길 기존 대사 캐시 스냅샷 (락 안에서 복사).

        라이브 dict를 그대로 넘기면 메인 스레드의 append와 워커의 읽기가
        락 없이 경합한다 - 얕은 복사본을 만들어 전달.
        """
        with ai_cache_mod._cache_lock:
            existing = ai_cache_mod._ai_dialogues_cache.get(char_id)
            if existing is None:
                return None
            return {
                "solo": list(existing.get("solo", [])),
                "interaction": {
                    k: list(v) for k, v in existing.get("interaction", {}).items()
                },
                "fallback": list(existing.get("fallback", [])),
                "reference": {
                    k: list(v) for k, v in existing.get("reference", {}).items()
                },
            }

    def _collect_other_chars_info(self, char):
        """다른 캐릭터 정보(name/nickname/relationship/story) 수집 - 3벌 통합.

        char.nicknames / char.stories(위젯 속성)를 쓰는 호출부
        (generate_now / uncached / single)를 통합한다. 데이터 출처가 다른
        generate_ai_cache(char_data dict)와 add_dialogues_to_cache
        (other.char_name)은 각자 인라인으로 남겨둔다.
        """
        other_chars_info = []
        for other in self.characters:
            if other.char_id != char.char_id:
                other_name = self.character_data.get(other.char_id, {}).get(
                    "name", f"캐릭터 {other.char_id + 1}"
                )
                nicknames = char.nicknames.get(other.char_id, other_name)
                rel_key = tuple(sorted([char.char_id, other.char_id]))
                # 관계 정보 - 딕셔너리 형태에서 현재 캐릭터의 감정 추출
                rel_data = self.relationships.get(rel_key, {})
                if isinstance(rel_data, dict):
                    relationship = rel_data.get(char.char_id, "친구")
                else:
                    relationship = rel_data if rel_data else "친구"
                story = (
                    char.stories.get(other.char_id, "")
                    if hasattr(char, "stories")
                    else ""
                )
                other_chars_info.append(
                    (other_name, nicknames, relationship, story)
                )
        return other_chars_info

    def _start_generation_queue(self, mode, items, btn=None):
        """순차 대사 생성 큐 시작 (cache/generate_now/uncached/add 공통)."""
        spec = _GEN_QUEUE_SPECS[mode]
        for item in items:
            item.setdefault("epoch", self._char_epochs.get(item.get("char_id"), 0))
        setattr(self, spec["queue_attr"], items)
        setattr(self, spec["index_attr"], 0)
        if spec["uses_btn"]:
            self._generate_now_btn = btn
        self._process_next_in_queue(mode)

    def _process_next_in_queue(self, mode):
        """순차 생성 큐에서 다음 캐릭터 처리 (4벌 프로세서 통합)."""
        spec = _GEN_QUEUE_SPECS[mode]

        def _body():
            queue = getattr(self, spec["queue_attr"])
            index = getattr(self, spec["index_attr"])
            if index >= len(queue):
                self._drain_generation_queue(mode)
                return

            char_info = queue[index]
            char_id = char_info["char_id"]
            print(
                f"[AI] {char_info.get('name', '캐릭터')} {spec['progress_label']} "
                f"({index + 1}/{len(queue)})"
            )

            # 현재 모드 설정
            self._current_ai_mode = mode
            if spec["preincrement"]:
                setattr(self, spec["index_attr"], index + 1)
                has_more = (index + 1) < len(queue)
            else:
                has_more = False

            # 큐 등록 후 삭제된 캐릭터는 API 호출 없이 건너뛰고 다음으로 진행
            if char_id not in self.character_data or char_info.get(
                "epoch", 0
            ) != self._char_epochs.get(char_id, 0):
                print(f"[AI] 캐릭터 {char_id} 삭제됨 - 큐에서 건너뜀")
                skip_item = (
                    {spec["has_more_key"]: has_more}
                    if spec["has_more_key"]
                    else {}
                )
                self._advance_generation_queue(mode, skip_item)
                return

            # 버튼 텍스트 업데이트 (generate_now)
            if spec["uses_btn"] and self._generate_now_btn:
                self._generate_now_btn.setText(
                    f"생성 중... {index + 1}/{len(queue)}"
                )

            # 생성 중 표시
            if spec["mark_generating"]:
                for char in self.characters:
                    if char.char_id == char_id:
                        char.generating_status = "대사 생성 중..."
                        char.update()
                        break

            # 큐를 사용하여 메인 스레드에서 처리
            on_complete = self._make_generation_callback(
                char_id, mode=mode,
                has_more_key=spec["has_more_key"], has_more=has_more,
                coalesce=spec["coalesce"], guard=spec["guard_callback"],
            )

            # 기존 대사 가져오기 (중복 방지용, 락 안에서 스냅샷)
            existing = self._snapshot_existing_cache(char_id)

            generate_dialogues_batch(
                char_info.get("name", ""),
                char_info.get("personality", ""),
                char_info.get("sample_dialogues", []),
                char_info.get("other_chars_info", []),
                on_complete,
                char_info.get("background_story", ""),
                0,
                existing,
            )

        # 전 모드 예외 가드: 재진입이 QTimer 슬롯 경유라 예외가 슬롯 밖으로
        # 나가면 PyQt5가 qFatal로 프로세스를 즉시 종료함
        try:
            _body()
        except Exception as e:
            print(f"[AI] 대사 생성 처리 중 오류: {type(e).__name__}: {e}")
            self._clear_ai_mode(mode)
            if spec["uses_btn"]:
                self._is_generating_now = False
                if getattr(self, "_generate_now_btn", None):
                    try:
                        self._generate_now_btn.setEnabled(True)
                        self._generate_now_btn.setText("즉시 대사 생성")
                    except Exception:
                        pass

    def _clear_ai_mode(self, mode):
        """현재 모드가 이 체인의 모드일 때만 해제 (다른 생성 체인이 동시에 돌 때
        한 체인의 종료가 다른 체인의 모드를 지우지 않게 분리)."""
        if self._current_ai_mode == mode:
            self._current_ai_mode = None

    def _drain_generation_queue(self, mode):
        """큐 소진 시 처리 (프로세서 가드 경로 - 4벌 통합)."""
        if mode == "cache":
            print("[AI] 모든 캐릭터 캐시 생성 요청 완료")
            self._clear_ai_mode(mode)
            # 모든 캐릭터의 생성 상태 지우기
            for char in self.characters:
                char.generating_status = ""
                char.update()
        elif mode == "generate_now":
            print("[AI] 즉시 대사 생성 완료")
            self._is_generating_now = False
            self._clear_ai_mode(mode)
            if self._generate_now_btn:
                self._generate_now_btn.setEnabled(True)
                self._generate_now_btn.setText("즉시 대사 생성")
        elif mode == "uncached":
            print("[AI] 캐시 없는 캐릭터 생성 완료")
            self._clear_ai_mode(mode)
        elif mode == "add":
            print("[AI] 대사 추가 완료")
            self._clear_ai_mode(mode)

    def _advance_generation_queue(self, mode, item):
        """완료 큐 tail: 다음 캐릭터 예약 또는 큐 종료 (모드별 통합)."""
        spec = _GEN_QUEUE_SPECS[mode]
        if spec["preincrement"]:
            # cache/add: 프로세서가 인덱스를 올렸고 has_more를 item으로 전달
            if item.get(spec["has_more_key"], False):
                QTimer.singleShot(
                    60000, lambda m=mode: self._process_next_in_queue(m)
                )
            else:
                self._clear_ai_mode(mode)
            return

        # generate_now/uncached: 여기서 인덱스를 올린다
        index = getattr(self, spec["index_attr"]) + 1
        setattr(self, spec["index_attr"], index)
        queue = getattr(self, spec["queue_attr"])
        if index < len(queue):
            if spec["uses_btn"] and self._generate_now_btn:
                self._generate_now_btn.setText(
                    f"대기 중... {index + 1}/{len(queue)}"
                )
            QTimer.singleShot(
                60000, lambda m=mode: self._process_next_in_queue(m)
            )
        else:
            if spec["uses_btn"]:
                print("[AI] 즉시 대사 생성 완료")
                self._is_generating_now = False
                self._clear_ai_mode(mode)
                if self._generate_now_btn:
                    self._generate_now_btn.setEnabled(True)
                    self._generate_now_btn.setText("즉시 대사 생성")
            else:
                self._clear_ai_mode(mode)

    def _next_char_id(self):
        """비어 있는 char_id를 찾거나 없으면 counter 값을 반환 (3벌 통합)."""
        used_ids = set(self.character_data.keys())
        # 로드 실패로 보존 중인 캐릭터 ID도 사용 중으로 취급 (저장 시 엔트리 충돌 방지)
        used_ids.update(e.get("char_id") for e in self._unloaded_char_entries)
        for i in range(self.char_id_counter):
            if i not in used_ids:
                return i
        return self.char_id_counter

    def _wire_card_signals(self, card):
        """CharacterCard 시그널 연결 (여러 곳의 동일한 11개 connect 통합)."""
        card.remove_clicked.connect(self.remove_character)
        card.change_image_clicked.connect(self.change_character_image)
        card.change_scale_clicked.connect(self.change_character_scale)
        card.change_bubble_color_clicked.connect(self.change_bubble_color)
        card.change_relationships_clicked.connect(self.change_relationships)
        card.change_personality_clicked.connect(self.change_personality)
        card.name_changed.connect(self.update_character_name)
        card.catchphrase_changed.connect(self.update_character_catchphrase)
        card.toggle_active.connect(self.toggle_character_active)
        card.batch_toggle_clicked.connect(self.show_batch_active_dialog)

    def generate_ai_cache(self):
        """모든 캐릭터의 대사 캐시 생성 (순차적으로)"""

        if not self.gemini_api_key or not self.ai_enabled:
            return

        print("[AI] 대사 캐시 생성 시작...")

        # 성격이 설정된 캐릭터 목록 수집
        chars_to_generate = []

        try:
            for char in self.characters:
                char_data = self.character_data.get(char.char_id, {})
                personality = char_data.get("personality", "")

                # ai_auto_generate가 False면 스킵
                ai_auto = char_data.get("ai_auto_generate", True)
                if not ai_auto:
                    print(
                        f"[AI] {char_data.get('name', '?')} - 자동생성 비활성화, 스킵"
                    )
                    continue

                if personality:  # 성격이 설정된 캐릭터만
                    # 이미 캐시가 있으면 스킵
                    existing_cache = ai_cache_mod._ai_dialogues_cache.get(char.char_id, {})
                    if existing_cache.get("solo"):
                        print(f"[AI] {char_data.get('name', '?')} - 기존 캐시 사용")
                        continue

                    # 다른 캐릭터 정보 수집
                    other_chars_info = []
                    for other in self.characters:
                        if other.char_id != char.char_id:
                            other_name = self.character_data.get(other.char_id, {}).get(
                                "name", f"캐릭터 {other.char_id + 1}"
                            )
                            nicknames_str = char_data.get("nicknames", {}).get(
                                other.char_id, other_name
                            )
                            # 서사 정보
                            story = char_data.get("stories", {}).get(other.char_id, "")
                            # 관계 정보 - 딕셔너리 형태에서 현재 캐릭터의 감정 추출
                            rel_key = (
                                min(char.char_id, other.char_id),
                                max(char.char_id, other.char_id),
                            )
                            rel_data = self.relationships.get(rel_key, {})
                            if isinstance(rel_data, dict):
                                relationship = rel_data.get(char.char_id, "친구")
                            else:
                                relationship = rel_data if rel_data else "친구"
                            other_chars_info.append(
                                (other_name, nicknames_str, relationship, story)
                            )

                    print(
                        f"[AI] {char_data.get('name', '?')} - 상호작용 대상: {[info[0] for info in other_chars_info]}"
                    )

                    # 중복 이름 처리
                    other_chars_info = make_unique_names(other_chars_info)

                    print(
                        f"[AI] {char_data.get('name', '?')} - 중복처리 후: {[info[0] for info in other_chars_info]}"
                    )

                    # 샘플 대사
                    sample_dialogues = self.dialogues.get(char.char_id, {}).get(
                        "기본", []
                    )

                    # 배경 스토리
                    background_story = char_data.get("background_story", "")

                    # 현재 대사 수 계산 (정렬용)
                    cache = ai_cache_mod._ai_dialogues_cache.get(char.char_id, {})
                    current_count = len(cache.get("solo", [])) + sum(
                        len(v) for v in cache.get("interaction", {}).values()
                    )

                    chars_to_generate.append(
                        {
                            "char_id": char.char_id,
                            "name": char_data.get("name", f"캐릭터 {char.char_id + 1}"),
                            "personality": personality,
                            "sample_dialogues": sample_dialogues,
                            "other_chars_info": other_chars_info,
                            "background_story": background_story,
                            "current_dialogue_count": current_count,  # 정렬용
                        }
                    )

            # 대사가 적은 캐릭터 우선 정렬
            chars_to_generate.sort(key=lambda x: x["current_dialogue_count"])

            # 순차적으로 캐시 생성 (5초 간격)
            if chars_to_generate:
                print(
                    f"[AI] {len(chars_to_generate)}개 캐릭터 캐시 생성 필요 (대사 적은 순)"
                )
                for i, c in enumerate(chars_to_generate):
                    print(
                        f"  {i+1}. {c['name']} (현재 {c['current_dialogue_count']}개)"
                    )
                self._start_generation_queue("cache", chars_to_generate)
            else:
                print("[AI] 모든 캐릭터 캐시 이미 존재")

        except Exception as e:
            print(f"[AI] 캐시 생성 중 오류: {e}")

    def generate_dialogues_now(self, btn=None):
        """즉시 대사 생성 (버튼 클릭 시) - 캐릭터 선택 팝업"""
        if not self.gemini_api_key:
            QMessageBox.warning(
                None, "API 키 필요", "먼저 Gemini API 키를 입력해주세요."
            )
            return

        # 이미 생성 중인지 확인
        if getattr(self, "_is_generating_now", False):
            QMessageBox.information(
                None, "생성 중", "이미 대사를 생성하고 있습니다.\n잠시만 기다려주세요."
            )
            return

        # 성격이 설정된 캐릭터가 있는지 확인
        chars_with_personality = [c for c in self.characters if c.personality]
        if not chars_with_personality:
            QMessageBox.warning(
                None,
                "캐릭터 없음",
                "성격이 설정된 캐릭터가 없습니다.\n캐릭터 성격을 먼저 설정해주세요.",
            )
            return

        # 캐릭터 선택 다이얼로그 표시
        dialog = QDialog(self)
        dialog.setWindowTitle("즉시 대사 생성")
        dialog.setMinimumSize(350, 450)  # 최소 크기 (내용에 따라 늘어남)
        dialog.setMaximumHeight(600)  # 최대 높이 제한
        dialog.setStyleSheet("""
            QDialog {
                background-color: #E8F5EE;
                font-family: 'Pretendard', 'Apple SD Gothic Neo', '맑은 고딕', sans-serif;
            }
            QLabel {
                color: #5A9C85;
            }
            QCheckBox {
                color: #5A9C85;
                font-size: 15px;
                spacing: 10px;
                padding: 8px;
            }
            QCheckBox::indicator {
                width: 20px;
                height: 20px;
            }
        """)

        layout = QVBoxLayout(dialog)
        layout.setSpacing(15)
        layout.setContentsMargins(25, 25, 25, 25)

        # 타이틀
        title = QLabel("대사를 생성할 캐릭터 선택")
        title.setStyleSheet(
            "font-family: 'Pretendard', sans-serif; font-size: 18px; font-weight: 700; color: #5A9C85;"
        )
        title.setAlignment(Qt.AlignCenter)
        layout.addWidget(title)

        # 스크롤 영역
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setMinimumHeight(280)  # 스크롤 영역 최소 높이 증가
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setStyleSheet("""
            QScrollArea {
                border: 1px solid #C5E8D8;
                border-radius: 12px;
                background-color: white;
            }
            QScrollBar:vertical {
                background: #F0F0F0;
                width: 12px;
                border-radius: 6px;
                margin: 6px 2px;
            }
            QScrollBar::handle:vertical {
                background: #C5E8D8;
                border-radius: 5px;
                min-height: 30px;
            }
            QScrollBar::handle:vertical:hover {
                background: #8ECFB5;
            }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
                height: 0px;
            }
        """)
        scroll.viewport().setStyleSheet("background-color: white; border-radius: 10px;")

        scroll_content = QWidget()
        scroll_content.setStyleSheet("background-color: white; border-radius: 10px;")
        scroll_layout = QVBoxLayout(scroll_content)
        scroll_layout.setSpacing(5)
        scroll_layout.setContentsMargins(15, 15, 15, 15)
        scroll_layout.setAlignment(Qt.AlignTop)  # 위쪽 정렬

        # 캐릭터별 체크박스
        checkboxes = {}
        for char in chars_with_personality:
            char_name = self.character_data.get(char.char_id, {}).get(
                "name", f"캐릭터 {char.char_id + 1}"
            )
            cb = QCheckBox(char_name)
            cb.setChecked(True)  # 기본적으로 선택됨
            cb.setMinimumHeight(35)  # 체크박스 최소 높이
            checkboxes[char.char_id] = cb
            scroll_layout.addWidget(cb)

        scroll.setWidget(scroll_content)
        layout.addWidget(scroll, 1)  # stretch factor 1로 스크롤 영역이 공간 차지

        # 전체 선택/해제 버튼
        select_layout = QHBoxLayout()
        select_all_btn = QPushButton("전체 선택")
        select_all_btn.setStyleSheet("""
            QPushButton {
                background-color: #8ECFB5;
                color: white;
                border-radius: 12px;
                padding: 8px 15px;
                font-weight: 700;
            }
            QPushButton:hover { background-color: #7BC4A8; }
        """)
        select_all_btn.clicked.connect(
            lambda: [cb.setChecked(True) for cb in checkboxes.values()]
        )

        deselect_all_btn = QPushButton("전체 해제")
        deselect_all_btn.setStyleSheet("""
            QPushButton {
                background-color: #B0BEC5;
                color: white;
                border-radius: 12px;
                padding: 8px 15px;
                font-weight: 700;
            }
            QPushButton:hover { background-color: #90A4AE; }
        """)
        deselect_all_btn.clicked.connect(
            lambda: [cb.setChecked(False) for cb in checkboxes.values()]
        )

        select_layout.addWidget(select_all_btn)
        select_layout.addWidget(deselect_all_btn)
        layout.addLayout(select_layout)

        # 생성 버튼
        generate_btn = QPushButton("대사 생성")
        generate_btn.setMinimumHeight(45)
        generate_btn.setStyleSheet("""
            QPushButton {
                background-color: #8ECFB5;
                color: white;
                border-radius: 12px;
                font-size: 17px;
                font-weight: 700;
            }
            QPushButton:hover { background-color: #7BC4A8; }
        """)

        def start_generation():
            # 선택된 캐릭터 ID 수집
            selected_ids = [cid for cid, cb in checkboxes.items() if cb.isChecked()]
            if not selected_ids:
                QMessageBox.warning(
                    dialog, "선택 필요", "최소 한 명의 캐릭터를 선택해주세요."
                )
                return
            dialog.accept()
            self._generate_for_selected_characters(selected_ids, btn)

        generate_btn.clicked.connect(start_generation)
        layout.addWidget(generate_btn)

        dialog.exec()
        dialog.deleteLater()  # 부모(self) 소유라 exec 후에도 잔존하는 것 방지

    def _generate_for_selected_characters(self, selected_ids, btn=None):
        """선택된 캐릭터들에 대해 즉시 대사 생성"""
        # 생성 중 상태 설정
        self._is_generating_now = True

        # 버튼 비활성화
        if btn:
            btn.setEnabled(False)
            btn.setText(f"생성 중... 0/{len(selected_ids)}")

        print(f"[AI] 즉시 대사 생성 시작 - 선택된 {len(selected_ids)}개 캐릭터")

        # 선택된 캐릭터만 대사 추가
        self._generate_now_queue = []

        for char in self.characters:
            if char.char_id not in selected_ids:
                continue
            if not char.personality:
                continue

            char_data = self.character_data.get(char.char_id, {})

            # 다른 캐릭터 정보 수집
            other_chars_info = self._collect_other_chars_info(char)

            # 중복 이름 처리
            other_chars_info = make_unique_names(other_chars_info)

            sample_dialogues = char.dialogues.get("기본", [])
            sample_dialogues = [
                d for d in sample_dialogues if d.strip() and d != "(선택)"
            ]

            background_story = char_data.get("background_story", "") or getattr(
                char, "background_story", ""
            )

            self._generate_now_queue.append(
                {
                    "char_id": char.char_id,
                    "name": char.char_name,
                    "personality": char.personality,
                    "sample_dialogues": sample_dialogues,
                    "other_chars_info": other_chars_info,
                    "background_story": background_story,
                }
            )

        if self._generate_now_queue:
            self._start_generation_queue(
                "generate_now", self._generate_now_queue, btn
            )
        else:
            self._is_generating_now = False
            if btn:
                btn.setEnabled(True)
                btn.setText("즉시 대사 생성")

    def _process_ai_complete_queue(self):
        """AI 완료 큐 처리 (메인 스레드에서 실행)"""
        if not self._ai_complete_queue:
            return

        mode = None
        try:
            # 큐에서 하나 꺼내기
            item = self._ai_complete_queue.pop(0)
            # 요청 시점에 기록된 모드 (여러 생성 체인이 동시에 돌아도 섞이지 않게)
            mode = item.get("mode")
            char_id = item.get("char_id")
            solo = item.get("solo", []) or []
            interaction = item.get("interaction", {}) or {}
            fallback = item.get("fallback", []) or []
            is_error = item.get("is_error", False)  # 에러 플래그 확인

            # 삭제된 캐릭터의 완료 결과는 폐기 (캐시 부활/ID 재사용 시
            # 새 캐릭터로 대사가 전이되는 것 방지) - 큐 진행은 계속
            if char_id is not None and (
                char_id not in self.character_data
                or item.get("epoch", 0) != self._char_epochs.get(char_id, 0)
            ):
                print(f"[AI] char_id={char_id} 삭제됨 - 완료 결과 폐기")
                if mode == "single":
                    self._clear_ai_mode(mode)
                    self.update_ai_timer_interval()
                elif mode in _GEN_QUEUE_SPECS:
                    self._advance_generation_queue(mode, item)
                return

            # 캐릭터 이름 → ID 매핑 생성
            name_to_id = {}
            for cid, cdata in self.character_data.items():
                cname = cdata.get("name", "")
                if cname:
                    name_to_id[cname] = cid

            # (N) 패턴 제거 함수
            import re

            def strip_number_suffix(name):
                """이름에서 (2), (3) 등의 접미사 제거"""
                return re.sub(r"\(\d+\)$", "", name).strip()

            # interaction 키를 이름에서 ID로 변환
            interaction_by_id = {}
            if isinstance(interaction, dict):
                print(f"[AI] 상호작용 대사 키들: {list(interaction.keys())}")
                print(f"[AI] 이름→ID 매핑: {name_to_id}")

                for key, dialogues in interaction.items():
                    if key == "default":
                        # default는 그대로 유지
                        interaction_by_id["default"] = dialogues
                    elif key in name_to_id:
                        # 정확히 일치하는 이름
                        target_id = name_to_id[key]
                        if target_id not in interaction_by_id:
                            interaction_by_id[target_id] = []
                        interaction_by_id[target_id].extend(
                            dialogues if dialogues else []
                        )
                        print(f"[AI] 이름 '{key}' → ID {target_id} 매칭 성공")
                    else:
                        # (N) 패턴 제거 후 다시 시도
                        base_name = strip_number_suffix(key)
                        if base_name in name_to_id:
                            target_id = name_to_id[base_name]
                            if target_id not in interaction_by_id:
                                interaction_by_id[target_id] = []
                            interaction_by_id[target_id].extend(
                                dialogues if dialogues else []
                            )
                            print(
                                f"[AI] 이름 '{key}' → '{base_name}' → ID {target_id} 매칭 성공"
                            )
                        elif isinstance(key, int):
                            # 이미 ID인 경우
                            if key not in interaction_by_id:
                                interaction_by_id[key] = []
                            interaction_by_id[key].extend(
                                dialogues if dialogues else []
                            )
                        else:
                            # 부분 매칭 시도
                            matched = False
                            for name, cid in name_to_id.items():
                                if name in key or key in name:
                                    if cid not in interaction_by_id:
                                        interaction_by_id[cid] = []
                                    interaction_by_id[cid].extend(
                                        dialogues if dialogues else []
                                    )
                                    print(
                                        f"[AI] 이름 '{key}' 부분 매칭 → '{name}' → ID {cid}"
                                    )
                                    matched = True
                                    break
                            if not matched:
                                print(f"[AI] 상호작용 대사 키 매칭 실패: '{key}'")


            # 에러가 발생한 경우 기존 캐시 완전 보존 (아무것도 하지 않음)
            if is_error:
                print(f"[AI] char_id={char_id} 에러 발생 - 기존 캐시 유지 (변경 없음)")
            # 빈 데이터가 반환된 경우도 기존 캐시 보존
            elif not solo and not interaction_by_id and not fallback:
                print(f"[AI] char_id={char_id} 빈 데이터 반환 - 기존 캐시 유지")
            # 기존 캐시가 있으면 추가 (중복 제거)
            elif char_id in ai_cache_mod._ai_dialogues_cache:
                cache = ai_cache_mod._ai_dialogues_cache[char_id]
                if "solo" not in cache:
                    cache["solo"] = []
                if "fallback" not in cache:
                    cache["fallback"] = []

                # solo 대사 중복/유사 제거 후 추가
                added_solo = 0
                skipped_similar = 0
                for d in solo:
                    if not d or not d.strip():
                        continue
                    if is_similar_dialogue(d, cache["solo"]):
                        skipped_similar += 1
                        continue
                    cache["solo"].append(d)
                    added_solo += 1

                # fallback 대사 중복/유사 제거 후 추가
                added_fallback = 0
                for d in fallback:
                    if not d or not d.strip():
                        continue
                    if is_similar_dialogue(d, cache["fallback"]):
                        continue
                    cache["fallback"].append(d)
                    added_fallback += 1

                if "interaction" not in cache:
                    cache["interaction"] = {}

                # interaction 대사 중복/유사 제거 후 추가
                added_interaction = {}
                skipped_interaction = 0
                for key, dialogues in interaction_by_id.items():
                    if key not in cache["interaction"]:
                        cache["interaction"][key] = []
                    added_count = 0
                    for d in dialogues if dialogues else []:
                        if not d or not d.strip():
                            continue
                        if is_similar_dialogue(d, cache["interaction"][key]):
                            skipped_interaction += 1
                            continue
                        cache["interaction"][key].append(d)
                        added_count += 1
                    if added_count > 0:
                        added_interaction[key] = added_count
                cache["generated_at"] = time.time()

                # 상호작용 대사 통계 출력 (실제 추가된 개수)
                interaction_stats = ", ".join(
                    [f"{k}:+{v}" for k, v in added_interaction.items()]
                )
                total_skipped = skipped_similar + skipped_interaction
                print(
                    f"[AI] char_id={char_id} 캐시 추가 (solo +{added_solo}, 유사 스킵 {total_skipped}, interaction: {interaction_stats})"
                )
                # 성공 시 즉시 저장
                self.save_characters()
            else:
                # 새 캐시 생성
                ai_cache_mod._ai_dialogues_cache[char_id] = {
                    "solo": solo,
                    "interaction": interaction_by_id,
                    "fallback": fallback,
                    "reference": {},  # 참고용 수동 대사
                    "generated_at": time.time(),
                }
                # 상호작용 대사 통계 출력
                interaction_stats = ", ".join(
                    [f"{k}:{len(v)}개" for k, v in interaction_by_id.items()]
                )
                print(
                    f"[AI] char_id={char_id} 새 캐시 생성 (solo {len(solo)}개, interaction: {interaction_stats})"
                )
                # 성공 시 즉시 저장
                self.save_characters()

            # 생성 상태 지우기
            for c in self.characters:
                if c.char_id == char_id:
                    c.generating_status = ""
                    c.update()
                    break

            # 모드에 따라 다음 처리 (에러여도 다음 캐릭터로 진행)
            # item에 실려 온 모드로 분기 (완료 시점의 _current_ai_mode는
            # 중첩 실행 시 다른 큐가 덮어썼을 수 있음)
            if mode == "single":
                self._clear_ai_mode(mode)
                self.update_ai_timer_interval()
            elif mode in _GEN_QUEUE_SPECS:
                self._advance_generation_queue(mode, item)

        except Exception as e:
            print(f"[AI] 큐 처리 중 오류: {type(e).__name__}: {e}")
            # 오류가 발생해도 계속 진행 (즉시 생성 체인의 항목일 때만 버튼 상태 복구)
            if mode in (None, "generate_now"):
                self._is_generating_now = False
                if hasattr(self, "_generate_now_btn") and self._generate_now_btn:
                    try:
                        self._generate_now_btn.setEnabled(True)
                        self._generate_now_btn.setText("즉시 대사 생성")
                    except Exception:
                        pass
            self._clear_ai_mode(mode)

    def regenerate_ai_cache(self):
        """AI 대사 캐시 재생성/추가
        - 캐시 없으면: 캐시 없는 모든 캐릭터 순차 생성
        - 캐시 있으면: 기존 대사에 추가 (1시간마다)
        """
        if not self.ai_enabled:
            return


        # 캐시가 없는 캐릭터 찾기 (ai_auto_generate 체크)
        uncached_chars = []
        for char in self.characters:
            char_data = self.character_data.get(char.char_id, {})
            ai_auto = char_data.get("ai_auto_generate", True)

            if not ai_auto:
                continue  # 자동생성 비활성화

            if char.personality and char.char_id not in ai_cache_mod._ai_dialogues_cache:
                # 대사 수 계산 (정렬용)
                cache = ai_cache_mod._ai_dialogues_cache.get(char.char_id, {})
                current_count = len(cache.get("solo", [])) + sum(
                    len(v) for v in cache.get("interaction", {}).values()
                )
                uncached_chars.append((char, current_count))

        if uncached_chars:
            # 대사 적은 순 정렬
            uncached_chars.sort(key=lambda x: x[1])

            # 캐시 없는 캐릭터들 모두 순차 생성
            print(
                f"[AI] 캐시 없는 캐릭터 {len(uncached_chars)}명 발견 - 순차 생성 (대사 적은 순)"
            )
            self._uncached_queue = []

            for char, _ in uncached_chars:
                char_data = self.character_data.get(char.char_id, {})

                # 다른 캐릭터 정보 수집
                other_chars_info = self._collect_other_chars_info(char)

                # 중복 이름 처리
                other_chars_info = make_unique_names(other_chars_info)

                sample_dialogues = char.dialogues.get("기본", [])
                sample_dialogues = [
                    d for d in sample_dialogues if d.strip() and d != "(선택)"
                ]

                background_story = char_data.get("background_story", "") or getattr(
                    char, "background_story", ""
                )

                self._uncached_queue.append(
                    {
                        "char_id": char.char_id,
                        "name": char.char_name,
                        "personality": char.personality,
                        "sample_dialogues": sample_dialogues,
                        "other_chars_info": other_chars_info,
                        "background_story": background_story,
                    }
                )

            self._start_generation_queue("uncached", self._uncached_queue)
        else:
            # 모든 캐릭터에 대사 추가
            print("[AI] 기존 캐시에 대사 추가")
            self.add_dialogues_to_cache()

        # 타이머 간격 재조정
        self.update_ai_timer_interval()

    def generate_single_character_cache(self, char_id):
        """단일 캐릭터의 생성된 대사 생성"""
        if not self.ai_enabled or not self.gemini_api_key:
            return

        # 캐릭터 찾기
        target_char = None
        for char in self.characters:
            if char.char_id == char_id:
                target_char = char
                break

        if not target_char or not target_char.personality:
            return

        char_data = self.character_data.get(char_id, {})
        char_name = char_data.get("name", f"캐릭터 {char_id + 1}")

        # 다른 캐릭터 정보 수집
        other_chars_info = self._collect_other_chars_info(target_char)

        # 중복 이름 처리
        other_chars_info = make_unique_names(other_chars_info)

        sample_dialogues = target_char.dialogues.get("기본", [])
        sample_dialogues = [d for d in sample_dialogues if d.strip() and d != "(선택)"]

        # 배경 스토리
        background_story = char_data.get("background_story", "") or getattr(
            target_char, "background_story", ""
        )

        # 현재 모드 설정
        self._current_ai_mode = "single"

        # 생성 중 표시
        target_char.generating_status = "대사 생성 중..."
        target_char.update()

        print(f"[AI] {char_name} 단일 캐릭터 대사 생성 시작")

        # 큐를 사용하여 메인 스레드에서 처리
        on_complete = self._make_generation_callback(char_id, mode="single")

        # 기존 대사 가져오기 (중복 방지용, 락 안에서 스냅샷)
        existing = self._snapshot_existing_cache(char_id)

        generate_dialogues_batch(
            char_name,
            target_char.personality,
            sample_dialogues,
            other_chars_info,
            on_complete,
            background_story,
            0,
            existing,
        )

    def add_dialogues_to_cache(self):
        """기존 캐시에 대사 추가"""
        # 대사 추가할 캐릭터 큐 생성
        chars_to_add = []

        for char in self.characters:
            if not char.personality:
                continue
            if char.char_id not in ai_cache_mod._ai_dialogues_cache:
                continue  # 캐시 없으면 스킵 (generate_ai_cache에서 처리)

            # ai_auto_generate 체크
            char_data = self.character_data.get(char.char_id, {})
            ai_auto = char_data.get("ai_auto_generate", True)
            if not ai_auto:
                continue  # 자동생성 비활성화

            # 현재 대사 수 계산 (정렬용)
            cache = ai_cache_mod._ai_dialogues_cache.get(char.char_id, {})
            current_count = len(cache.get("solo", [])) + sum(
                len(v) for v in cache.get("interaction", {}).values()
            )

            # 최대 대사 개수 도달 시 자동 생성 제외 (0 = 제한 없음)
            if self.max_ai_dialogues > 0 and current_count >= self.max_ai_dialogues:
                print(
                    f"[AI] {char.char_name} - 대사 {current_count}개 (최대 "
                    f"{self.max_ai_dialogues}개 도달) - 자동 생성 스킵"
                )
                continue

            # 다른 캐릭터 정보 수집
            other_chars_info = []
            for other in self.characters:
                if other.char_id != char.char_id:
                    nicknames = char.nicknames.get(other.char_id, other.char_name)
                    rel_key = tuple(sorted([char.char_id, other.char_id]))
                    # 관계 정보 - 딕셔너리 형태에서 현재 캐릭터의 감정 추출
                    rel_data = self.relationships.get(rel_key, {})
                    if isinstance(rel_data, dict):
                        relationship = rel_data.get(char.char_id, "친구")
                    else:
                        relationship = rel_data if rel_data else "친구"
                    story = char.stories.get(other.char_id, "")
                    other_chars_info.append(
                        (other.char_name, nicknames, relationship, story)
                    )

            # 중복 이름 처리
            other_chars_info = make_unique_names(other_chars_info)

            sample_dialogues = char.dialogues.get("기본", [])
            sample_dialogues = [
                d for d in sample_dialogues if d.strip() and d != "(선택)"
            ]

            # 배경 스토리
            background_story = char_data.get("background_story", "") or getattr(
                char, "background_story", ""
            )

            chars_to_add.append(
                {
                    "char_id": char.char_id,
                    "name": char.char_name,
                    "personality": char.personality,
                    "sample_dialogues": sample_dialogues,
                    "other_chars_info": other_chars_info,
                    "background_story": background_story,
                    "current_dialogue_count": current_count,
                }
            )

        # 대사 적은 캐릭터 우선 정렬
        chars_to_add.sort(key=lambda x: x["current_dialogue_count"])

        self._ai_add_queue = chars_to_add

        if self._ai_add_queue:
            print(f"[AI] {len(self._ai_add_queue)}개 캐릭터에 대사 추가 (대사 적은 순)")
            self._start_generation_queue("add", self._ai_add_queue)

    def check_collisions(self):
        """캐릭터 간 충돌 체크"""
        try:
            # 비활성(숨김) 캐릭터는 충돌/상호작용 대상에서 제외
            visible_chars = [c for c in self.characters if c.isVisible()]
            for i, char1 in enumerate(visible_chars):
                for char2 in visible_chars[i + 1 :]:
                    if char1.check_collision_with(char2):
                        char1.interact_with(char2)
        except Exception as e:
            # 강제 종료 방지
            print(f"[오류] check_collisions 에러: {e}")

    def _get_cached_image_b64(self, char_id, image_path, image_ext):
        """캐릭터 이미지의 base64 인코딩 결과를 캐시해 재사용.

        (image_path, mtime)가 캐시된 값과 일치하면 재인코딩 없이 반환하고,
        그렇지 않으면(최초 저장/이미지 변경/mtime 변경) 다시 읽어 인코딩 후 캐시를 갱신.
        캐시 무효화는 change_character_image/remove_character에서 명시적으로 처리.
        """
        try:
            mtime = os.path.getmtime(image_path)
        except OSError:
            # 이미지 파일이 사라진 경우 - 캐시된 인코딩이 있으면 재사용해
            # 캐릭터가 저장에서 통째로 누락되는 것을 막는다
            cached = self._image_b64_cache.get(char_id)
            if cached is not None and cached[0] == image_path:
                print(
                    f"[저장] 캐릭터 {char_id}: 이미지 파일 없음 - 캐시된 인코딩 재사용"
                )
                return cached[2]
            raise
        cached = self._image_b64_cache.get(char_id)
        if cached is not None:
            cached_path, cached_mtime, cached_b64, cached_ext = cached
            if cached_path == image_path and cached_mtime == mtime:
                return cached_b64

        with open(image_path, "rb") as f:
            b64 = base64.b64encode(f.read()).decode("utf-8")
        self._image_b64_cache[char_id] = (image_path, mtime, b64, image_ext)
        return b64

    def _write_config_atomic(self, config):
        """설정 파일 원자적 저장 (임시 파일에 쓰고 fsync 후 교체)
        설정 파일 손상 감지 상태면 쓰지 않고 False 반환"""
        if getattr(self, "_config_load_failed", False):
            print("[저장 차단] 설정 파일 손상 감지됨 - 이번 실행에서는 저장하지 않음")
            return False

        tmp_path = self.config_file + ".tmp"
        try:
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(config, f, ensure_ascii=False, indent=2)
                f.flush()  # 강제 플러시
                os.fsync(f.fileno())  # 디스크에 강제 쓰기
            os.replace(tmp_path, self.config_file)
        except Exception:
            try:
                if os.path.exists(tmp_path):
                    os.remove(tmp_path)
            except OSError:
                pass
            raise
        return True

    def save_characters(self):
        """캐릭터 설정 저장"""
        # 설정 파일 손상 감지 시 저장 차단 (손상 원본/백업 보호)
        if getattr(self, "_config_load_failed", False):
            print("[저장 차단] 설정 파일 손상 감지됨 - 이번 실행에서는 저장하지 않음")
            return

        # 복원 후에는 저장하지 않음 (복원된 파일 보호)
        if getattr(self, "_skip_save_on_close", False):
            print("[저장 스킵] 복원 모드 - 저장하지 않음")
            return

        import json

        print(f"[저장 시작] 캐릭터 수: {len(self.character_data)}")

        # AI 캐시 저장용 (generated_at은 저장 안 함)
        ai_cache_to_save = {}
        total_dialogues = 0
        for char_id, cache_data in ai_cache_mod._ai_dialogues_cache.items():
            solo_count = len(cache_data.get("solo", []))
            interaction_count = sum(
                len(v) for v in cache_data.get("interaction", {}).values()
            )
            fallback_count = len(cache_data.get("fallback", []))
            total_dialogues += solo_count + interaction_count + fallback_count

            ai_cache_to_save[str(char_id)] = {
                "solo": cache_data.get("solo", []),
                "interaction": cache_data.get("interaction", {}),
                "fallback": cache_data.get("fallback", []),
                "reference": cache_data.get("reference", {}),  # 참고용 수동 대사
            }
            print(
                f"[저장] AI 캐시 캐릭터 {char_id}: solo={solo_count}, interaction={interaction_count}, fallback={fallback_count}"
            )

        print(
            f"[저장] AI 캐시 총 {len(ai_cache_to_save)}개 캐릭터, {total_dialogues}개 대사"
        )

        # 캐릭터는 있는데 캐시만 비어있으면 기존 저장된 캐시 유지 (대사 손실 방지).
        # 캐릭터를 전부 삭제한 경우는 빈 캐시가 정상이므로 되살리지 않고,
        # 되살릴 때도 현재 존재하는 캐릭터의 캐시만 필터링 (삭제 캐릭터 부활 방지)
        if (
            not ai_cache_to_save
            and self.character_data
            and os.path.exists(self.config_file)
        ):
            try:
                with open(self.config_file, "r", encoding="utf-8") as f:
                    existing_config = json.load(f)
                    existing_cache = existing_config.get("ai_dialogues_cache", {})
                    valid_ids = {str(cid) for cid in self.character_data}
                    existing_cache = {
                        k: v for k, v in existing_cache.items() if k in valid_ids
                    }
                    if existing_cache:
                        ai_cache_to_save = existing_cache
                        print(
                            f"[저장] 현재 캐시 비어있음 - 기존 캐시 {len(existing_cache)}개 유지"
                        )
            except Exception as e:
                print(f"[저장] 기존 캐시 로드 실패: {e}")

        # 생성 중 선택 모델이 종료돼 자동 모드로 바뀌었을 수 있으므로 전역 값과 동기화
        self.gemini_model = get_gemini_model()
        auto_resolved, auto_checked = get_auto_model_state()

        config = {
            "char_id_counter": self.char_id_counter,
            "characters": [],
            "relationships": {},
            "dialogues": {},
            "gemini_api_key": self.gemini_api_key,  # API 키 저장
            "gemini_model": self.gemini_model,  # AI 모델 저장
            "gemini_auto_model": auto_resolved,  # 자동 모드 확인 모델
            "gemini_auto_checked": auto_checked,  # 자동 모드 확인 날짜
            "ai_enabled": self.ai_enabled,  # AI 활성화 상태 저장
            "ai_dialogues_cache": ai_cache_to_save,  # AI 대사 캐시 저장
            "selected_monitor": getattr(
                self, "_selected_monitor", 0
            ),  # 모니터 설정 저장
            "auto_backup_enabled": getattr(
                self, "auto_backup_enabled", True
            ),  # 자동 백업 설정
            "max_backups": getattr(self, "max_backups", 12),  # 백업 보관 개수
            "max_ai_dialogues": getattr(
                self, "max_ai_dialogues", 0
            ),  # 캐릭터당 최대 대사 개수 (0 = 제한 없음)
            # 캐릭터 백업 경로 기억 (이전엔 매 저장마다 소실되던 키)
            "last_backup_folder": getattr(self, "_last_backup_folder", ""),
        }

        # 관계 정보 저장 (정규화된 형식: {"min_id,max_id": {id1: "감정", id2: "감정"}})
        print(f"[저장] self.relationships 저장 전: {self.relationships}")
        for key, value in self.relationships.items():
            # key가 튜플인지 확인
            if not isinstance(key, tuple) or len(key) != 2:
                print(f"[저장] 잘못된 관계 키 무시: {key}")
                continue
            # 키를 항상 정렬하여 저장 (일관성 유지)
            sorted_key = tuple(sorted(key))
            key_str = f"{sorted_key[0]},{sorted_key[1]}"

            # value 정규화: {char_id: "감정", other_id: "감정"} 형식으로 통일
            if isinstance(value, dict):
                filtered_value = {}
                for k, v in value.items():
                    # 키를 int로 변환 시도
                    try:
                        k_int = int(k)
                    except (ValueError, TypeError):
                        continue
                    # 값이 문자열이면 그대로, 아니면 기본값
                    if isinstance(v, str):
                        filtered_value[k_int] = v
                    elif isinstance(v, dict) and "my_feeling" in v:
                        # 레거시 중첩 dict 형식 처리
                        filtered_value[k_int] = v.get("my_feeling", "무관심")
                    else:
                        filtered_value[k_int] = "무관심"
                config["relationships"][key_str] = filtered_value
            elif isinstance(value, str):
                # 레거시 단순 문자열 형식 -> 현재 형식으로 변환
                config["relationships"][key_str] = {
                    sorted_key[0]: value,
                    sorted_key[1]: "무관심",
                }
            else:
                continue
            print(f"[저장] 관계 저장: {key_str} -> {config['relationships'][key_str]}")

        print(f"[저장] 관계 수: {len(config['relationships'])}")

        # 대사 정보 저장
        for char_id, dialogues in self.dialogues.items():
            config["dialogues"][str(char_id)] = dialogues

        print(f"[저장] 대사 수: {len(config['dialogues'])}")

        prev_chars = None  # 캐릭터 저장 실패 시 이전 저장본 재사용용 (lazy load)
        for char_id, data in self.character_data.items():
            # 이미지를 base64로 인코딩하여 저장 (경로+mtime 불변이면 캐시 재사용)
            image_failed = False
            try:
                print(f"[저장] 캐릭터 {char_id}: {data.get('name', '이름없음')}")
                image_path = data["image_path"]
                image_ext = os.path.splitext(image_path)[1]
                try:
                    image_data = self._get_cached_image_b64(
                        char_id, image_path, image_ext
                    )
                except Exception as img_err:
                    # 이미지 읽기 실패 -> 마지막 정상 이미지(로드/이전 저장 때 인코딩한 값) 사용
                    cached = self._image_b64_cache.get(char_id)
                    if cached is None:
                        image_failed = True
                        raise
                    image_data, image_ext = cached[2], cached[3]
                    print(
                        f"[저장] 캐릭터 {char_id} 이미지 읽기 실패 - 마지막 정상 이미지 사용: {img_err}"
                    )

                config["characters"].append(
                    {
                        "char_id": char_id,
                        "name": data["name"],
                        "scale": data["scale"],
                        "bubble_color": data["bubble_color"],
                        "bubble_size": data.get("bubble_size", 100),
                        "facing_direction": data["facing_direction"],
                        "image_data": image_data,
                        "image_ext": image_ext,
                        "is_active": data.get("is_active", True),
                        "personality": data.get("personality", ""),
                        "nicknames": data.get("nicknames", {}),
                        "stories": data.get("stories", {}),
                        "background_story": data.get("background_story", ""),
                        "sample_dialogues": data.get("sample_dialogues", []),
                        "catchphrase": data.get("catchphrase", ""),
                        "ai_auto_generate": data.get(
                            "ai_auto_generate", True
                        ),  # AI 자동생성 여부
                    }
                )
            except Exception as e:
                print(f"[오류] 캐릭터 {char_id} 저장 실패: {e}")
                # 이전 저장본의 엔트리를 재사용해 캐릭터가 조용히 사라지는 것 방지
                if prev_chars is None:
                    prev_chars = {}
                    try:
                        if os.path.exists(self.config_file):
                            with open(self.config_file, "r", encoding="utf-8") as f:
                                for c in json.load(f).get("characters", []):
                                    prev_chars[c.get("char_id")] = c
                    except Exception as pe:
                        print(f"[오류] 이전 저장본 로드 실패: {pe}")
                prev_entry = prev_chars.get(char_id)
                if prev_entry is not None:
                    config["characters"].append(prev_entry)
                    print(f"[저장] 캐릭터 {char_id}: 이전 저장본 엔트리 재사용")
                elif image_failed:
                    # 대체 이미지도 이전 저장본도 없으면 캐릭터가 저장에서 빠지므로
                    # 이번 저장 자체를 취소 (기존 설정 파일 보존)
                    print(
                        f"[저장 중단] 캐릭터 {char_id} 이미지 읽기 실패, 대체 이미지 없음 - 캐릭터 누락 방지를 위해 이번 저장 취소"
                    )
                    return
                else:
                    print(f"[경고] 캐릭터 {char_id} 저장 누락 - 이전 저장본에도 없음")

        # 로드에 실패했던 캐릭터 원본 엔트리는 그대로 다시 기록 (조용한 삭제 방지)
        # (_next_char_id/char_id_counter가 이 ID들을 피하므로 새 캐릭터와 충돌하지 않음)
        config["characters"].extend(self._unloaded_char_entries)

        try:
            # 원자적 저장: 임시 파일에 완전히 쓴 뒤 교체 (쓰기 중단 시 원본 보존)
            if not self._write_config_atomic(config):
                return

            file_size = os.path.getsize(self.config_file)
            file_size_mb = file_size / (1024 * 1024)
            print(f"[저장 완료] 파일: {self.config_file}")
            print(f"[저장 완료] 파일 크기: {file_size_mb:.2f} MB ({file_size} bytes)")

            if file_size_mb > 30:
                print(
                    f"[경고] 설정 파일이 큽니다 ({file_size_mb:.2f} MB). 캐릭터 이미지 크기를 줄이는 것을 권장합니다."
                )
        except Exception as e:
            print(f"[오류] 저장 실패: {e}")
            import traceback

            print(traceback.format_exc())

    def create_auto_backup(self):
        """자동 백업 생성 (1시간마다 호출됨)"""
        # 자동 백업이 꺼져 있으면 스킵
        if not getattr(self, "auto_backup_enabled", True):
            return

        if not os.path.exists(self.config_file):
            return

        try:
            from datetime import datetime

            # 백업 디렉토리 생성
            backup_dir = os.path.join(os.path.dirname(self.config_file), "backups")
            os.makedirs(backup_dir, exist_ok=True)

            # 백업 파일명 생성 (타임스탬프 포함)
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            backup_filename = f"kiwipet_backup_{timestamp}.json"
            backup_path = os.path.join(backup_dir, backup_filename)

            # 현재 설정을 API 키만 제거하고 백업 (백업 폴더 공유 시 키 유출 방지)
            import json

            with open(self.config_file, "r", encoding="utf-8") as f:
                backup_config = json.load(f)
            backup_config.pop("gemini_api_key", None)
            with open(backup_path, "w", encoding="utf-8") as f:
                json.dump(backup_config, f, ensure_ascii=False, indent=2)

            print(f"[백업] 자동 백업 생성: {backup_filename} (API 키 제외)")

            # 오래된 백업 정리
            self.cleanup_old_backups(backup_dir)

        except Exception as e:
            print(f"[백업] 자동 백업 실패: {e}")

    def cleanup_old_backups(self, backup_dir):
        """오래된 백업 파일 삭제"""
        max_backups = getattr(self, "max_backups", 12)
        try:
            backup_files = []
            for f in os.listdir(backup_dir):
                if f.startswith("kiwipet_backup_") and f.endswith(".json"):
                    full_path = os.path.join(backup_dir, f)
                    backup_files.append((full_path, os.path.getmtime(full_path)))

            # 수정 시간 기준 정렬 (최신순)
            backup_files.sort(key=lambda x: x[1], reverse=True)

            # 오래된 백업 삭제
            for backup_path, _ in backup_files[max_backups:]:
                os.remove(backup_path)
                print(f"[백업] 오래된 백업 삭제: {os.path.basename(backup_path)}")

        except Exception as e:
            print(f"[백업] 백업 정리 실패: {e}")

    def get_backup_list(self):
        """백업 파일 목록 조회"""
        backup_dir = os.path.join(os.path.dirname(self.config_file), "backups")
        if not os.path.exists(backup_dir):
            return []

        backup_files = []
        try:
            from datetime import datetime

            for f in os.listdir(backup_dir):
                if f.startswith("kiwipet_backup_") and f.endswith(".json"):
                    full_path = os.path.join(backup_dir, f)
                    # 파일이 실제로 존재하는지 확인
                    if not os.path.exists(full_path):
                        continue
                    try:
                        mtime = os.path.getmtime(full_path)
                        size = os.path.getsize(full_path)
                    except (OSError, FileNotFoundError):
                        continue

                    # 파일명에서 날짜 추출
                    timestamp_str = ""
                    try:
                        timestamp_str = f.replace("kiwipet_backup_", "").replace(
                            ".json", ""
                        )
                        dt = datetime.strptime(timestamp_str, "%Y%m%d_%H%M%S")
                        display_time = dt.strftime("%Y-%m-%d %H:%M:%S")
                    except Exception:
                        display_time = datetime.fromtimestamp(mtime).strftime(
                            "%Y-%m-%d %H:%M:%S"
                        )

                    backup_files.append(
                        {
                            "path": full_path,
                            "filename": f,
                            "display_time": display_time,
                            "timestamp_str": timestamp_str,
                            "mtime": mtime,
                            "size": size,
                            "size_mb": size / (1024 * 1024),
                        }
                    )

            # 최신순 정렬 (파일명 타임스탬프 기준)
            backup_files.sort(key=lambda x: x["filename"], reverse=True)

        except Exception as e:
            print(f"[백업] 백업 목록 조회 실패: {e}")

        return backup_files

    def show_backup_restore_dialog(self):
        """백업 복원 다이얼로그 표시"""
        from PyQt5.QtWidgets import (
            QDialog,
            QVBoxLayout,
            QHBoxLayout,
            QListWidget,
            QListWidgetItem,
            QPushButton,
            QLabel,
            QMessageBox,
        )

        backup_list = self.get_backup_list()

        if not backup_list:
            QMessageBox.information(None, "백업 없음", "저장된 백업 파일이 없습니다.")
            return

        dialog = QDialog()
        dialog.setWindowTitle("백업에서 복원")
        dialog.setMinimumSize(500, 400)
        dialog.setStyleSheet("""
            QDialog {
                background-color: #2b2b2b;
            }
            QLabel {
                color: white;
            }
            QListWidget {
                background-color: #3b3b3b;
                color: white;
                border: 1px solid #555;
                border-radius: 5px;
            }
            QListWidget::item {
                padding: 8px;
                border-bottom: 1px solid #444;
            }
            QListWidget::item:selected {
                background-color: #4a9eff;
            }
            QPushButton {
                background-color: #4a4a4a;
                color: white;
                border: none;
                padding: 8px 16px;
                border-radius: 5px;
            }
            QPushButton:hover {
                background-color: #5a5a5a;
            }
            QPushButton#restoreBtn {
                background-color: #4a9eff;
            }
            QPushButton#restoreBtn:hover {
                background-color: #5ab0ff;
            }
        """)

        layout = QVBoxLayout(dialog)

        # 설명 라벨
        desc_label = QLabel(
            "예기치 못하게 대사가 사라진 경우, 아래 백업에서 복원할 수 있습니다."
        )
        desc_label.setWordWrap(True)
        layout.addWidget(desc_label)

        # 백업 목록
        list_widget = QListWidget()
        for backup in backup_list:
            item_text = f"{backup['display_time']} ({backup['size_mb']:.2f} MB)"
            item = QListWidgetItem(item_text)
            item.setData(256, backup["path"])  # Qt.UserRole = 256
            list_widget.addItem(item)
        layout.addWidget(list_widget)

        # 버튼
        btn_layout = QHBoxLayout()

        cancel_btn = QPushButton("취소")
        cancel_btn.clicked.connect(dialog.reject)
        btn_layout.addWidget(cancel_btn)

        btn_layout.addStretch()

        restore_btn = QPushButton("선택한 백업으로 복원")
        restore_btn.setObjectName("restoreBtn")

        def do_restore():
            current_item = list_widget.currentItem()
            if not current_item:
                QMessageBox.warning(dialog, "선택 필요", "복원할 백업을 선택해주세요.")
                return

            backup_path = current_item.data(256)

            reply = QMessageBox.question(
                dialog,
                "복원 확인",
                "선택한 백업으로 복원하시겠습니까?\n\n현재 데이터는 덮어씌워집니다.\n(현재 상태는 자동으로 백업됩니다)",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )

            if reply == QMessageBox.Yes:
                try:
                    import json as json_mod

                    # 선택한 백업을 먼저 읽어 둔다: 아래 '현재 상태 백업'이 보관 개수
                    # 정리로 선택한 (가장 오래된) 백업을 지우거나, 같은 초에 만들어져
                    # 같은 파일명으로 덮어쓸 수 있음
                    with open(backup_path, "r", encoding="utf-8") as f:
                        restored = json_mod.load(f)

                    # 현재 상태 백업
                    self.create_auto_backup()

                    # 백업 파일로 복원 (자동 백업엔 API 키가 없으므로 현재 키 재주입,
                    # 임시 파일 + 교체로 원자적 복원)
                    if not restored.get("gemini_api_key") and self.gemini_api_key:
                        restored["gemini_api_key"] = self.gemini_api_key
                    tmp_file = self.config_file + ".tmp"
                    with open(tmp_file, "w", encoding="utf-8") as f:
                        json_mod.dump(restored, f, ensure_ascii=False, indent=2)
                        f.flush()
                        os.fsync(f.fileno())
                    os.replace(tmp_file, self.config_file)

                    # 종료 시 저장 방지 플래그 설정
                    self._skip_save_on_close = True

                    QMessageBox.information(
                        dialog,
                        "복원 완료",
                        "백업에서 복원되었습니다.\n\n적용을 위해 프로그램을 종료합니다."
                        "\n다시 실행해 주세요.",
                    )
                    dialog.accept()
                    # 복원 모드로 계속 띄워두면 이후 편집이 조용히 버려지므로
                    # (저장이 전부 스킵됨) 즉시 종료해 재실행을 유도
                    QTimer.singleShot(0, self.close)

                except Exception as e:
                    QMessageBox.critical(
                        dialog, "복원 실패", f"복원 중 오류가 발생했습니다:\n{e}"
                    )

        restore_btn.clicked.connect(do_restore)
        btn_layout.addWidget(restore_btn)

        layout.addLayout(btn_layout)

        dialog.exec()
        dialog.deleteLater()  # 부모(self) 소유라 exec 후에도 잔존하는 것 방지

    def set_window_icon(self):
        """윈도우 아이콘 설정"""
        # 앱 아이콘은 QApplication에서 설정됨
        # 추가로 윈도우별 아이콘이 필요한 경우 여기서 설정
        # 함수 내부 import: kiwipet.app이 kiwipet.ui.main_window를 임포트하므로
        # 모듈 최상단에서 임포트하면 순환 임포트가 됨
        from kiwipet.app import load_app_icon

        app_icon = load_app_icon()
        if app_icon:
            self.setWindowIcon(app_icon)

    def _handle_corrupt_config(self):
        """설정 파일 손상 시: 원본 보존 + 이번 실행 저장 차단 + 사용자 안내"""
        import shutil
        from datetime import datetime

        self._config_load_failed = True
        corrupt_path = (
            f"{self.config_file}.corrupt-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
        )
        try:
            shutil.copy2(self.config_file, corrupt_path)
            print(f"[로드 오류] 손상된 설정 파일 원본 보존: {corrupt_path}")
            preserved_msg = (
                f"원본은 아래 이름으로 보존했습니다:\n{os.path.basename(corrupt_path)}"
            )
        except Exception as e:
            print(f"[로드 오류] 손상 파일 복사 실패: {e}")
            preserved_msg = "원본 파일은 덮어쓰지 않고 그대로 두었습니다."

        backup_dir = os.path.join(os.path.dirname(self.config_file), "backups")
        msg = (
            "설정 파일(kiwipet_config.json)이 손상되어 불러오지 못했습니다.\n\n"
            f"{preserved_msg}\n\n"
            f"백업 폴더({backup_dir})의 자동 백업으로 복원할 수 있습니다.\n"
            "(설정 > 백업 복원 > '데이터 복원하기' 후 프로그램을 다시 켜주세요)\n\n"
            "원본을 덮어쓰지 않도록 이번 실행에서는 설정이 저장되지 않습니다."
        )
        QTimer.singleShot(
            0, lambda: QMessageBox.warning(self, "설정 파일 손상", msg)
        )

    def load_characters(self):
        """캐릭터 설정 로드"""
        print(f"[로드 시작] 설정 파일: {self.config_file}")

        if not os.path.exists(self.config_file):
            print("[로드] 설정 파일 없음 - 새로 시작")
            return

        try:
            import json
            import base64

            # 파일 크기 체크
            file_size = os.path.getsize(self.config_file)
            file_size_mb = file_size / (1024 * 1024)
            print(f"[로드] 설정 파일 크기: {file_size_mb:.2f} MB")

            if file_size_mb > 50:
                print(
                    f"[경고] 설정 파일이 매우 큽니다 ({file_size_mb:.2f} MB). 로드에 시간이 걸릴 수 있습니다."
                )

            # JSON 로드
            try:
                with open(self.config_file, "r", encoding="utf-8") as f:
                    config = json.load(f)
                if not isinstance(config, dict):
                    raise ValueError("설정 파일 최상위가 객체가 아님")
                print("[로드] 설정 파일 읽기 성공")
            except Exception as e:
                print(f"[로드 오류] 설정 파일 읽기/파싱 실패: {e}")
                self._handle_corrupt_config()
                return

            self.char_id_counter = config.get("char_id_counter", 0)
            if not isinstance(self.char_id_counter, int) or self.char_id_counter < 0:
                self.char_id_counter = 0  # 아래 캐릭터 로드 후 실제 최대 ID로 보정
            print(f"[로드] char_id_counter: {self.char_id_counter}")

            # API 키 로드 (제어 문자 제거)
            loaded_api_key = config.get("gemini_api_key", "")
            self.gemini_api_key = clean_api_key(loaded_api_key)
            if self.gemini_api_key:
                set_gemini_api_key(self.gemini_api_key)  # 글로벌 변수에도 설정
                print("[로드] API 키 로드됨")

            # AI 모델 로드
            loaded_model = config.get("gemini_model", DEFAULT_GEMINI_MODEL)
            # 1단계: 자동 모드가 아니면서 gemini- 접두가 아니거나, 확인된 종료 모델
            # (KNOWN_DEAD_MODELS: 1.5/2.0/preview 등)이면 자동 모드로 전환한다.
            # 동적 조회(models.list)로 새로 선택된 모델은 내장 GEMINI_MODELS 목록에
            # 없어도 gemini- 접두만 만족하면 그대로 유지된다.
            if loaded_model != GEMINI_AUTO_MODEL and (
                not isinstance(loaded_model, str)
                or not loaded_model.startswith("gemini-")
                or loaded_model in KNOWN_DEAD_MODELS
            ):
                print(
                    f"[로드] 종료/미지원 모델 감지 '{loaded_model}' -> 자동 모드로 전환"
                )
                loaded_model = GEMINI_AUTO_MODEL
            # 자동 모드가 없던 이전 버전(1.3.1 이하)에서 만든 설정은 한 번 자동 모드로 올림
            # -> 옛 기본값에 머물지 않고 최신 모델을 쓰게 됨.
            #    자동 모드가 있는 버전에서 저장한 뒤에는 이 키가 생기므로 사용자가 고른 모델을 그대로 둠
            elif "gemini_auto_model" not in config and loaded_model != GEMINI_AUTO_MODEL:
                print(f"[로드] 이전 버전 설정 '{loaded_model}' -> 자동 모드로 전환")
                loaded_model = GEMINI_AUTO_MODEL
            # 2단계: 현재 선택된 모델이 종료일 지났으면 자동 모드로 전환
            # (종료일별로 각각 판정: A 종료일엔 A 선택시만 전환, B 선택시엔 무시)
            migrated = migrate_deprecated_model(loaded_model)
            if migrated != loaded_model:
                print(
                    f"[로드] 종료일 경과 모델 '{loaded_model}' -> '{migrated}' 자동 전환"
                )
                loaded_model = migrated
            self.gemini_model = loaded_model
            set_gemini_model(self.gemini_model)
            # 자동 모드에서 마지막으로 확인된 모델 복원 (재확인 주기 판단용)
            set_auto_model_state(
                config.get("gemini_auto_model"), config.get("gemini_auto_checked")
            )
            print(f"[로드] AI 모델: {self.gemini_model}")

            # AI 활성화 상태 로드
            self.ai_enabled = config.get("ai_enabled", False)
            print(f"[로드] AI 활성화: {self.ai_enabled}")

            # 캐릭터당 최대 대사 개수 로드 (값이 없거나 비정상이면 기본 500.
            # 이미 저장된 값은 0(제한 없음) 포함 그대로 둠)
            loaded_max = config.get("max_ai_dialogues", 500)
            if not isinstance(loaded_max, int) or loaded_max < 0:
                loaded_max = 500
            self.max_ai_dialogues = loaded_max
            print(f"[로드] 최대 대사 개수: {self.max_ai_dialogues or '제한 없음'}")

            # 자동 백업 설정 로드
            self.auto_backup_enabled = config.get("auto_backup_enabled", True)
            self.max_backups = config.get("max_backups", 12)
            self._last_backup_folder = config.get("last_backup_folder", "") or ""
            print(
                f"[로드] 자동 백업: {self.auto_backup_enabled}, 보관 개수: {self.max_backups}"
            )

            # 타이머 상태 업데이트
            if hasattr(self, "auto_backup_timer"):
                if self.auto_backup_enabled:
                    if not self.auto_backup_timer.isActive():
                        self.auto_backup_timer.start(60 * 60 * 1000)  # 1시간
                else:
                    self.auto_backup_timer.stop()

            # AI 대사 캐시 로드 (개별 try-except)
            try:
                saved_cache = config.get("ai_dialogues_cache", {})
                loaded_count = 0
                for char_id_str, cache_data in saved_cache.items():
                    try:
                        char_id = int(char_id_str)

                        # interaction 키를 int로 변환 (JSON에서 문자열로 저장됨)
                        raw_interaction = cache_data.get("interaction", {})
                        converted_interaction = {}
                        for k, v in raw_interaction.items():
                            try:
                                converted_interaction[int(k)] = _str_list(v)
                            except (ValueError, TypeError):
                                # 'default' 같은 문자열 키는 그대로 유지
                                converted_interaction[k] = _str_list(v)

                        solo_list = _str_list(cache_data.get("solo", []))
                        fallback_list = _str_list(cache_data.get("fallback", []))
                        solo_count = len(solo_list)
                        interaction_count = sum(
                            len(v) for v in converted_interaction.values()
                        )
                        fallback_count = len(fallback_list)

                        ai_cache_mod._ai_dialogues_cache[char_id] = {
                            "solo": solo_list,
                            "interaction": converted_interaction,
                            "fallback": fallback_list,
                            "reference": _str_list_dict(
                                cache_data.get("reference", {})
                            ),  # 참고용 수동 대사
                            "generated_at": time.time(),  # 로드 시간으로 설정
                        }
                        loaded_count += 1
                        print(
                            f"[로드] AI 캐시 캐릭터 {char_id}: solo={solo_count}, interaction={interaction_count}, fallback={fallback_count}"
                        )
                    except Exception as e:
                        print(f"[로드] AI 캐시 캐릭터 {char_id_str} 로드 오류: {e}")
                print(f"[로드] AI 캐시: {loaded_count}개 캐릭터 로드 완료")
            except Exception as e:
                print(f"[로드] AI 캐시 로드 오류 (계속 진행): {e}")

            # 관계 정보 로드 (레거시 형식 마이그레이션 포함)
            relationships_list = config.get("relationships", {})
            if not isinstance(relationships_list, dict):
                # 섹션 타입이 깨졌다고 로드 전체를 중단하면(캐릭터 미로드) 다음 저장이
                # 빈 캐릭터 목록으로 원본을 덮어씀 - 이 섹션만 무시
                print("[로드] 관계 데이터 형식 오류 - 무시")
                relationships_list = {}
            print(f"[로드] 관계 데이터 (JSON): {relationships_list}")
            for key_str, value in relationships_list.items():
                try:
                    # "0,1" -> (0, 1)
                    if "," not in str(key_str):
                        print(f"[로드] 잘못된 관계 키 형식 무시: {key_str}")
                        continue
                    raw_ids = list(map(int, str(key_str).split(",")))
                    # 키를 항상 정렬 (일관성 유지)
                    ids = tuple(sorted(raw_ids))

                    # value 정규화: {char_id: "감정", other_id: "감정"} 형식으로 통일
                    if isinstance(value, dict):
                        converted_value = {}
                        for k, v in value.items():
                            try:
                                k_int = int(k)
                            except (ValueError, TypeError):
                                print(f"[로드] 관계 내부 키 변환 실패: {k}")
                                continue
                            # 값이 문자열이면 그대로, 중첩 dict면 my_feeling 추출
                            if isinstance(v, str):
                                converted_value[k_int] = v
                            elif isinstance(v, dict) and "my_feeling" in v:
                                converted_value[k_int] = v.get("my_feeling", "무관심")
                            else:
                                converted_value[k_int] = "무관심"
                        value = converted_value
                    elif isinstance(value, str):
                        # 레거시 단순 문자열 형식 -> 현재 형식으로 변환
                        value = {ids[0]: value, ids[1]: "무관심"}
                    else:
                        continue

                    # 기존 데이터와 병합 (같은 키가 있으면 업데이트)
                    if ids in self.relationships:
                        self.relationships[ids].update(value)
                    else:
                        self.relationships[ids] = value
                    print(f"[로드] 관계 로드: {ids} -> {self.relationships[ids]}")
                except Exception as e:
                    print(
                        f"[로드] 관계 로드 오류: key_str={key_str}, value={value}, error={e}"
                    )

            print(f"[로드] 관계 수: {len(self.relationships)}")
            print(f"[로드] self.relationships 로드 후: {self.relationships}")

            # 대사 정보 로드 (개별 try-except)
            try:
                dialogues_data = config.get("dialogues", {})
                for char_id_str, dialogues in dialogues_data.items():
                    try:
                        char_id_int = int(char_id_str)

                        # 대사 키 형식 통일: int 키 → 'char_X' 형식으로 변환
                        if isinstance(dialogues, dict):
                            converted_dialogues = {}
                            for key, values in dialogues.items():
                                if key == "기본":
                                    converted_dialogues["기본"] = values
                                elif isinstance(key, int):
                                    # int → 'char_X'
                                    converted_dialogues[f"char_{key}"] = values
                                elif isinstance(key, str) and key.isdigit():
                                    # '0', '1' → 'char_0', 'char_1'
                                    converted_dialogues[f"char_{key}"] = values
                                else:
                                    # 이미 'char_X' 형식이거나 다른 형식
                                    converted_dialogues[key] = values
                            dialogues = converted_dialogues

                        self.dialogues[char_id_int] = dialogues
                        # 수동 대사를 AI 캐시에 동기화
                        sync_dialogues_to_ai_cache(char_id_int, dialogues)
                    except Exception as e:
                        print(f"[로드] 대사 캐릭터 {char_id_str} 로드 오류: {e}")
                print(f"[로드] 대사 수: {len(self.dialogues)}")
            except Exception as e:
                print(f"[로드] 대사 로드 오류 (계속 진행): {e}")

            characters_list = config.get("characters", [])
            if not isinstance(characters_list, list):
                # 캐릭터 목록 자체가 깨짐 -> 손상 처리 (원본 보존 + 저장 차단)
                print("[로드 오류] characters 형식 오류")
                self._handle_corrupt_config()
                return
            characters_count = len(characters_list)
            print(f"[로드] 캐릭터 수: {characters_count}")

            for char_config in characters_list:
                char_widget = None
                card = None
                registered = False
                try:
                    char_id = char_config["char_id"]
                    if not isinstance(char_id, int) or isinstance(char_id, bool):
                        raise ValueError(f"잘못된 char_id: {char_id!r}")
                    if char_id in self.character_data:
                        # 같은 ID가 두 번 -> 두 번째를 띄우면 이미지 파일/데이터가 덮여
                        # 첫 위젯이 관리 불가 유령이 됨. 원본 엔트리는 아래 except에서 보존
                        raise ValueError(f"중복 char_id: {char_id}")
                    is_active = char_config.get("is_active", True)
                    # 구버전 설정에서 빠져 있을 수 있는 키는 기본값 사용
                    # (예전엔 KeyError로 캐릭터를 건너뛰고 다음 저장에서 지워 버림)
                    name = char_config.get("name") or f"캐릭터 {char_id + 1}"
                    facing_direction = char_config.get("facing_direction", "front")
                    scale = char_config.get("scale", 100)
                    bubble_color = char_config.get("bubble_color", "#81C784")
                    print(f"[로드] 캐릭터 {char_id}: {name}, active: {is_active}")

                    # 임시 이미지 파일 생성 - app_dir 내에 저장
                    temp_dir = os.path.join(self.app_dir, "temp_images")
                    os.makedirs(temp_dir, exist_ok=True)

                    image_ext = safe_image_ext(char_config.get("image_ext", ".png"))
                    image_path = os.path.join(
                        temp_dir, f"char_{safe_name_part(char_id)}{image_ext}"
                    )

                    # base64 디코딩하여 이미지 저장
                    image_data = base64.b64decode(char_config["image_data"])

                    # 캐릭터 데이터 준비 (nicknames, stories 키를 int로 변환)
                    raw_nicknames = char_config.get("nicknames", {})
                    raw_stories = char_config.get("stories", {})
                    if not isinstance(raw_nicknames, dict):
                        raw_nicknames = {}
                    if not isinstance(raw_stories, dict):
                        raw_stories = {}

                    # 키를 int로 변환 (실패하면 무시)
                    nicknames = {}
                    for k, v in raw_nicknames.items():
                        try:
                            nicknames[int(k)] = v
                        except (ValueError, TypeError):
                            pass

                    stories = {}
                    for k, v in raw_stories.items():
                        try:
                            stories[int(k)] = v
                        except (ValueError, TypeError):
                            pass

                    catchphrase = char_config.get("catchphrase", "")
                    bubble_size = char_config.get("bubble_size", 100)

                    with open(image_path, "wb") as f:
                        f.write(image_data)

                    # 캐릭터 위젯 생성
                    char_widget = CharacterWidget(
                        image_path,
                        char_id,
                        facing_direction,
                        scale,
                        bubble_color,
                        bubble_size,
                    )

                    # 비활성화 상태면 숨기기
                    if not is_active:
                        char_widget.hide()
                        char_widget.timer.stop()

                    # 카드 생성 (is_active, catchphrase 전달)
                    card = CharacterCard(char_id, image_path, name, is_active, catchphrase)
                    self._wire_card_signals(card)

                    # 크기 표시 업데이트
                    card.update_scale_display(scale)

                    # 모든 준비가 끝난 뒤에 등록 (중간 실패 시 유령 위젯/데이터 방지)
                    self.characters.append(char_widget)
                    self.character_data[char_id] = {
                        "name": name,
                        "scale": scale,
                        "bubble_color": bubble_color,
                        "bubble_size": bubble_size,
                        "facing_direction": facing_direction,
                        "image_path": image_path,
                        "is_active": is_active,
                        "personality": char_config.get("personality", ""),
                        "nicknames": nicknames,
                        "stories": stories,
                        "background_story": char_config.get("background_story", ""),
                        "sample_dialogues": char_config.get("sample_dialogues", []),
                        "catchphrase": catchphrase,
                        "ai_auto_generate": char_config.get(
                            "ai_auto_generate", True
                        ),  # AI 자동생성 여부
                    }
                    registered = True

                    # 방금 디코딩에 쓴 base64 문자열을 그대로 캐시에 채워둠
                    # (재인코딩 없이도 save_characters()가 바로 재사용 가능 -
                    # b64encode(b64decode(s)) == s 이므로 값 동일성 보장)
                    self._image_b64_cache[char_id] = (
                        image_path,
                        os.path.getmtime(image_path),
                        char_config["image_data"],
                        image_ext,
                    )

                    self.scroll_layout.insertWidget(
                        self.scroll_layout.count() - 1, card
                    )
                except Exception as e:
                    print(f"[로드] 캐릭터 로드 오류 (건너뜀): {e}")
                    import traceback

                    print(traceback.format_exc())
                    if not registered:
                        if char_widget is not None:
                            char_widget.timer.stop()
                            char_widget.close()
                        if card is not None:
                            card.deleteLater()
                        # 원본 엔트리는 다음 저장에서 그대로 다시 기록 (조용한 삭제 방지)
                        if isinstance(char_config, dict):
                            self._unloaded_char_entries.append(char_config)

            # char_id_counter 보정: 구버전 설정(키 없음)/손상 값이면 기존 ID와 충돌
            all_ids = list(self.character_data.keys()) + [
                e.get("char_id")
                for e in self._unloaded_char_entries
                if isinstance(e.get("char_id"), int)
                and not isinstance(e.get("char_id"), bool)
            ]
            if all_ids and self.char_id_counter <= max(all_ids):
                self.char_id_counter = max(all_ids) + 1

            # 관계 정보를 캐릭터에 전달
            self.update_character_relationships()

            # 대사 정보를 캐릭터에 전달
            self.update_character_dialogues()

            # 성격 정보를 캐릭터에 전달
            self.update_character_personalities()

            # 모니터 설정 로드 및 적용
            saved_monitor = config.get("selected_monitor", 0)
            if not isinstance(saved_monitor, int) or saved_monitor < -1:
                saved_monitor = 0
            self._selected_monitor = saved_monitor
            self._apply_monitor_to_characters(saved_monitor)

            # API 버튼 스타일 업데이트
            self.update_api_button_style()

            print(f"[로드 완료] 캐릭터 {characters_count}개 로드됨")

        except Exception as e:
            import traceback

            print(f"[로드 오류] {e}")
            print(traceback.format_exc())
            # 예상 못 한 예외로 로드가 중간에 끊기면 캐릭터 일부만 메모리에 있음 ->
            # 이 상태로 저장하면 원본이 덮어써지므로 손상과 같이 처리(원본 보존 + 저장 차단)
            if not self._config_load_failed:
                self._handle_corrupt_config()

    def update_api_button_style(self):
        """API 버튼 스타일 업데이트 (활성화 상태 반영)"""
        if self.ai_enabled and self.gemini_api_key:
            # 활성화 상태: 초록색
            self.api_btn.setText(" API ✓")
            self.api_btn.setStyleSheet(f"""
                QPushButton {{
                    background-color: #81C784;
                    color: white;
                    font-weight: 700;
                    border-radius: 12px;
                    font-family: {KOREAN_FONT};
                }}
                QPushButton:hover {{
                    background-color: #66BB6A;
                }}
            """)
            self._set_button_icon(
                self.api_btn, SVG_KEY.replace("#317C75", "#FFFFFF"), 16
            )
        else:
            # 비활성화 상태: 민트색
            self.api_btn.setText(" API KEY")
            self.api_btn.setStyleSheet(f"""
                QPushButton {{
                    background-color: #C5E8D8;
                    color: #317C75;
                    font-weight: 700;
                    border-radius: 12px;
                    font-family: {KOREAN_FONT};
                }}
                QPushButton:hover {{
                    background-color: #B0DBC8;
                }}
            """)
            self._set_button_icon(self.api_btn, SVG_KEY, 16)

    def show_settings(self):
        """환경설정 다이얼로그"""
        dialog = QDialog(self)
        dialog.setWindowTitle("환경설정")
        dialog.setMinimumSize(400, 300)
        dialog.setStyleSheet("""
            QDialog {
                background-color: #E8F5EE;
                font-family: 'Pretendard', 'Apple SD Gothic Neo', '맑은 고딕', sans-serif;
            }
            QLabel {
                color: #5A9C85;
                font-family: 'Pretendard', 'Apple SD Gothic Neo', '맑은 고딕', sans-serif;
            }
        """)

        layout = QVBoxLayout(dialog)
        layout.setSpacing(15)
        layout.setContentsMargins(25, 25, 25, 25)

        # 타이틀
        title = QLabel("환경설정")
        title.setStyleSheet(
            "font-family: 'Pretendard', sans-serif; font-size: 22px; font-weight: 700; font-family: 'Pretendard', 'Apple SD Gothic Neo', '맑은 고딕', sans-serif; padding: 10px;"
        )
        title.setAlignment(Qt.AlignCenter)
        layout.addWidget(title)

        # 구분선
        line = QFrame()
        line.setFrameShape(QFrame.HLine)
        line.setStyleSheet("background-color: #C5E8D8;")
        layout.addWidget(line)

        # 모니터 선택 섹션
        monitor_section = QWidget()
        monitor_layout = QVBoxLayout(monitor_section)
        monitor_layout.setSpacing(10)

        monitor_label = QLabel("모니터 선택")
        monitor_label.setStyleSheet(
            "font-family: 'Pretendard', sans-serif; font-size: 15px; font-weight: 700;"
        )
        monitor_layout.addWidget(monitor_label)

        # 사용 가능한 모니터 목록
        from PyQt5.QtWidgets import QApplication

        screens = QApplication.screens()

        self.monitor_combo = QComboBox()
        self.monitor_combo.setMinimumHeight(40)
        self.monitor_combo.setStyleSheet("""
            QComboBox {
                background-color: white;
                border: 1px solid #C5E8D8;
                border-radius: 12px;
                padding: 8px 12px;
                font-size: 14px;
                font-weight: 700;
            }
            QComboBox:hover {
                border-color: #8ECFB5;
            }
            QComboBox::drop-down {
                border: none;
                padding-right: 10px;
            }
            QComboBox QAbstractItemView {
                background-color: white;
                border: 1px solid #C5E8D8;
                selection-background-color: #D4F4DD;
            }
        """)

        # 현재 선택된 모니터 확인
        current_screen_idx = getattr(self, "_selected_monitor", 0)

        # "모든 모니터" 옵션 추가
        self.monitor_combo.addItem("🖥️ 모든 모니터 (자유 이동)", -1)

        for i, screen in enumerate(screens):
            geo = screen.availableGeometry()
            name = screen.name() if screen.name() else f"모니터 {i+1}"
            self.monitor_combo.addItem(f"{name} ({geo.width()}x{geo.height()})", i)

        # 현재 설정된 값 선택
        if current_screen_idx == -1:
            self.monitor_combo.setCurrentIndex(0)  # "모든 모니터" 선택
        elif current_screen_idx < len(screens):
            self.monitor_combo.setCurrentIndex(
                current_screen_idx + 1
            )  # +1 because "모든 모니터" is at index 0

        monitor_layout.addWidget(self.monitor_combo)

        # 모니터 설명
        monitor_info = QLabel(
            "캐릭터가 활동할 모니터를 선택합니다.\n'모든 모니터'를 선택하면 캐릭터가 모든 화면을 자유롭게 이동합니다."
        )
        monitor_info.setStyleSheet(
            "font-family: 'Pretendard', sans-serif; font-size: 12px; font-weight: 700; color: #888;"
        )
        monitor_layout.addWidget(monitor_info)

        layout.addWidget(monitor_section)

        # 구분선
        line2 = QFrame()
        line2.setFrameShape(QFrame.HLine)
        line2.setStyleSheet("background-color: #C5E8D8;")
        layout.addWidget(line2)

        # 시작 프로그램 섹션
        startup_section = QWidget()
        startup_layout = QVBoxLayout(startup_section)
        startup_layout.setSpacing(8)

        startup_label = QLabel("시작 프로그램")
        startup_label.setStyleSheet(
            "font-family: 'Pretendard', sans-serif; font-size: 15px; font-weight: 700;"
        )
        startup_layout.addWidget(startup_label)

        # 토글 행
        toggle_row = QHBoxLayout()
        toggle_row.setSpacing(10)

        startup_toggle = ToggleSwitch(checked=self.is_startup_enabled())
        toggle_row.addWidget(startup_toggle)

        toggle_text = QLabel("컴퓨터 재부팅 시 바로 프로그램 켜기")
        toggle_text.setStyleSheet(
            "font-family: 'Pretendard', sans-serif; font-size: 14px; font-weight: 700; color: #5A9C85;"
        )
        toggle_row.addWidget(toggle_text)
        toggle_row.addStretch()

        startup_layout.addLayout(toggle_row)

        # 설명
        startup_info = QLabel(
            "이 버튼을 활성화하면 컴퓨터를 껐다 켜도 프로그램이 바로 켜집니다."
        )
        startup_info.setStyleSheet(
            "font-family: 'Pretendard', sans-serif; font-size: 12px; font-weight: 700; color: #888;"
        )
        startup_layout.addWidget(startup_info)

        layout.addWidget(startup_section)

        # 토글 참조 저장 (apply에서 사용)
        dialog.startup_toggle = startup_toggle

        # 구분선
        line3 = QFrame()
        line3.setFrameShape(QFrame.HLine)
        line3.setStyleSheet("background-color: #C5E8D8;")
        layout.addWidget(line3)

        # 자동 백업 설정 섹션
        auto_backup_section = QWidget()
        auto_backup_layout = QVBoxLayout(auto_backup_section)
        auto_backup_layout.setSpacing(8)

        auto_backup_label = QLabel("자동 백업")
        auto_backup_label.setStyleSheet(
            "font-family: 'Pretendard', sans-serif; font-size: 15px; font-weight: 700;"
        )
        auto_backup_layout.addWidget(auto_backup_label)

        # 자동 백업 토글 행
        backup_toggle_row = QHBoxLayout()
        backup_toggle_row.setSpacing(10)

        auto_backup_toggle = ToggleSwitch(
            checked=getattr(self, "auto_backup_enabled", True)
        )
        backup_toggle_row.addWidget(auto_backup_toggle)

        backup_toggle_text = QLabel("1시간마다 자동 백업")
        backup_toggle_text.setStyleSheet(
            "font-family: 'Pretendard', sans-serif; font-size: 14px; font-weight: 700; color: #5A9C85;"
        )
        backup_toggle_row.addWidget(backup_toggle_text)
        backup_toggle_row.addStretch()

        auto_backup_layout.addLayout(backup_toggle_row)

        # 백업 보관 개수 설정
        backup_count_row = QHBoxLayout()
        backup_count_row.setSpacing(10)

        backup_count_label = QLabel("백업 보관 개수:")
        backup_count_label.setStyleSheet(
            "font-family: 'Pretendard', sans-serif; font-size: 14px; font-weight: 700; color: #5A9C85;"
        )
        backup_count_row.addWidget(backup_count_label)

        backup_count_combo = QComboBox()
        backup_count_combo.setMinimumHeight(32)
        backup_count_combo.setStyleSheet("""
            QComboBox {
                background-color: white;
                border: 1px solid #C5E8D8;
                border-radius: 8px;
                padding: 4px 10px;
                font-size: 13px;
                font-weight: 700;
                min-width: 80px;
            }
            QComboBox:hover {
                border-color: #8ECFB5;
            }
            QComboBox::drop-down {
                border: none;
            }
            QComboBox QAbstractItemView {
                background-color: white;
                border: 1px solid #C5E8D8;
                selection-background-color: #D4F4DD;
            }
        """)
        backup_counts = [6, 12, 24, 48]
        current_max = getattr(self, "max_backups", 12)
        for count in backup_counts:
            backup_count_combo.addItem(f"{count}개", count)
        # 현재 값 선택
        try:
            idx = backup_counts.index(current_max)
            backup_count_combo.setCurrentIndex(idx)
        except ValueError:
            backup_count_combo.setCurrentIndex(1)  # 기본 12개

        backup_count_row.addWidget(backup_count_combo)
        backup_count_row.addStretch()

        auto_backup_layout.addLayout(backup_count_row)

        # 설명
        auto_backup_info = QLabel(
            "자동 백업은 1시간마다 현재 데이터를 저장합니다.\n백업 보관 개수를 초과하면 오래된 백업이 삭제됩니다."
        )
        auto_backup_info.setStyleSheet(
            "font-family: 'Pretendard', sans-serif; font-size: 12px; font-weight: 700; color: #888;"
        )
        auto_backup_layout.addWidget(auto_backup_info)

        layout.addWidget(auto_backup_section)

        # 토글/콤보 참조 저장 (apply에서 사용)
        dialog.auto_backup_toggle = auto_backup_toggle
        dialog.backup_count_combo = backup_count_combo

        # 구분선
        line4 = QFrame()
        line4.setFrameShape(QFrame.HLine)
        line4.setStyleSheet("background-color: #C5E8D8;")
        layout.addWidget(line4)

        # 백업 복원 섹션
        backup_section = QWidget()
        backup_layout = QVBoxLayout(backup_section)
        backup_layout.setSpacing(8)

        backup_label = QLabel("백업 복원")
        backup_label.setStyleSheet(
            "font-family: 'Pretendard', sans-serif; font-size: 15px; font-weight: 700;"
        )
        backup_layout.addWidget(backup_label)

        backup_info = QLabel(
            "예기치 못하게 대사가 사라진 경우, 이 부분에서 백업된 데이터를 확인할 수 있습니다."
        )
        backup_info.setStyleSheet(
            "font-family: 'Pretendard', sans-serif; font-size: 12px; font-weight: 700; color: #888;"
        )
        backup_info.setWordWrap(True)
        backup_layout.addWidget(backup_info)

        backup_btn = QPushButton("데이터 복원하기")
        backup_btn.setMinimumHeight(36)
        backup_btn.clicked.connect(self.show_backup_restore_dialog)
        backup_btn.setStyleSheet("""
            QPushButton {
                background-color: #C5E8D8;
                color: #5A9C85;
                font-weight: 700;
                border-radius: 10px;
                padding: 8px 20px;
            }
            QPushButton:hover {
                background-color: #8ECFB5;
            }
        """)
        backup_layout.addWidget(backup_btn)

        layout.addWidget(backup_section)

        layout.addStretch()

        # 버튼
        btn_layout = QHBoxLayout()

        cancel_btn = QPushButton("취소")
        cancel_btn.setMinimumHeight(40)
        cancel_btn.clicked.connect(dialog.reject)
        cancel_btn.setStyleSheet("""
            QPushButton {
                background-color: #E0E0E0;
                color: #666;
                font-weight: 700;
                border-radius: 12px;
                padding: 10px 25px;
            }
            QPushButton:hover {
                background-color: #D0D0D0;
            }
        """)

        apply_btn = QPushButton("적용")
        apply_btn.setMinimumHeight(40)
        apply_btn.clicked.connect(lambda: self.apply_monitor_setting(dialog))
        apply_btn.setStyleSheet("""
            QPushButton {
                background-color: #5A9C85;
                color: white;
                font-weight: 700;
                border-radius: 12px;
                padding: 10px 25px;
            }
            QPushButton:hover {
                background-color: #4A8C75;
            }
        """)

        btn_layout.addWidget(cancel_btn)
        btn_layout.addWidget(apply_btn)
        layout.addLayout(btn_layout)

        make_dialog_scrollable(dialog)
        dialog.exec()
        dialog.deleteLater()  # 부모(self) 소유라 exec 후에도 잔존하는 것 방지

    @staticmethod
    def _virtual_desktop_bounds(screens):
        """전체 모니터(가상 데스크톱) 좌표 범위 계산: (min_x, min_y, total_width, total_height).

        apply_monitor_setting/_apply_monitor_to_characters의 "모든 모니터" 분기가
        각자 계산하던 동일 로직을 추출한 것 (동작 변경 없음).
        """
        min_x = min(s.geometry().x() for s in screens)
        min_y = min(s.geometry().y() for s in screens)
        max_x = max(s.geometry().x() + s.geometry().width() for s in screens)
        max_y = max(s.geometry().y() + s.geometry().height() for s in screens)
        return min_x, min_y, max_x - min_x, max_y - min_y

    @staticmethod
    def _assign_single_monitor_attrs(char, geo):
        """단일 모니터 모드 캐릭터 화면 속성 일괄 설정.

        apply_monitor_setting/_apply_monitor_to_characters의 단일 모니터 분기에서
        바이트 동일했던 대입 블록을 추출한 것 (동작 변경 없음).
        """
        char.screen_geometry = geo
        char.screen_width = geo.width()
        char.screen_height = geo.height()
        char.screen_x = geo.x()
        char.screen_y = geo.y()
        char.use_all_monitors = False

    @staticmethod
    def _clamp_char_foot_offset(char):
        """foot_offset을 캐릭터 높이의 절반 이하로 클램프.

        원본 4곳(apply_monitor_setting 2분기 + _apply_monitor_to_characters 2분기)
        모두 계산 결과를 어디에도 대입하지 않는 죽은 계산이었음 - 그 동작을 그대로
        보존(부작용 없음, 반환값도 호출부에서 사용하지 않음).
        """
        foot_offset = getattr(char, "foot_offset", 0)
        max_foot_offset = char.pixmap.height() // 2
        return min(foot_offset, max_foot_offset)

    def _apply_current_monitor_to_char(self, char, reposition=False):
        """현재 모니터 설정을 위젯 1개에 적용 (신규 생성 위젯용).

        CharacterWidget.__init__은 주 모니터 기준으로 screen_* 속성을 채우므로,
        보조 모니터/전체 모니터 설정 중에 추가·드롭·이미지 교체로 만들어진
        위젯은 이 함수로 현재 설정을 다시 입혀야 한다. reposition=True면
        해당 모니터 안 랜덤 위치로 이동(신규 캐릭터), False면 위치 유지
        (이미지 교체 - 기존 좌표 보존).
        """
        from PyQt5.QtWidgets import QApplication

        screens = QApplication.screens()
        monitor_idx = getattr(self, "_selected_monitor", 0)

        if monitor_idx == -1:
            # 전체 모니터 모드
            min_x, min_y, total_width, total_height = self._virtual_desktop_bounds(
                screens
            )
            char.screen_x = min_x
            char.screen_y = min_y
            char.screen_width = total_width
            char.screen_height = total_height
            char.use_all_monitors = True

            # 현재 위치가 속한 모니터 기준 ground_level
            char_center_x = char.x() + char.width() // 2
            geo = screens[0].availableGeometry()
            for screen in screens:
                g = screen.availableGeometry()
                if g.x() <= char_center_x <= g.x() + g.width():
                    geo = g
                    break
            char.ground_level = geo.y() + geo.height() - char.height()
        else:
            if monitor_idx >= len(screens):
                monitor_idx = 0
            geo = screens[monitor_idx].availableGeometry()
            self._assign_single_monitor_attrs(char, geo)
            char.ground_level = geo.y() + geo.height() - char.height()

        if reposition:
            import random

            new_x = geo.x() + random.randint(50, max(100, geo.width() - 150))
            char.move(new_x, char.ground_level)
            char.on_ground = True
            char.velocity_y = 0
            char.on_window = False

    def apply_monitor_setting(self, dialog):
        """환경설정 적용"""
        # 모니터 설정 적용
        selected_idx = self.monitor_combo.currentData()
        if selected_idx is None:
            selected_idx = 0  # 기본값: 첫 번째 모니터
        self._selected_monitor = selected_idx

        # 시작 프로그램 설정 적용
        if hasattr(dialog, "startup_toggle"):
            startup_enabled = dialog.startup_toggle.isChecked()
            self.set_startup_enabled(startup_enabled)

        # 자동 백업 설정 적용
        if hasattr(dialog, "auto_backup_toggle"):
            self.auto_backup_enabled = dialog.auto_backup_toggle.isChecked()
            # 타이머 제어
            if self.auto_backup_enabled:
                if not self.auto_backup_timer.isActive():
                    self.auto_backup_timer.start(60 * 60 * 1000)  # 1시간
            else:
                self.auto_backup_timer.stop()

        if hasattr(dialog, "backup_count_combo"):
            self.max_backups = dialog.backup_count_combo.currentData()

        from PyQt5.QtWidgets import QApplication

        screens = QApplication.screens()

        if selected_idx == -1:
            # 모든 모니터 선택 - 전체 가상 화면 사용
            print("[모니터 설정] 모든 모니터 선택 (자유 이동)")

            # 전체 화면 영역 계산
            min_x, min_y, total_width, total_height = self._virtual_desktop_bounds(
                screens
            )

            for char in self.characters:
                char.screen_x = min_x
                char.screen_y = min_y
                char.screen_width = total_width
                char.screen_height = total_height
                char.use_all_monitors = True  # 전체 모니터 모드 플래그

                # 각 캐릭터가 있는 모니터의 ground_level 사용
                char_center_x = char.x() + char.width() // 2
                for screen in screens:
                    geo = screen.availableGeometry()
                    if geo.x() <= char_center_x <= geo.x() + geo.width():
                        self._clamp_char_foot_offset(char)
                        char.ground_level = geo.y() + geo.height() - char.height()
                        break

                char.on_ground = True
                char.velocity_y = 0

                # 활성화된 캐릭터만 표시
                is_active = self.character_data.get(char.char_id, {}).get(
                    "is_active", True
                )
                if is_active:
                    char.raise_()
                    char.activateWindow()
                    char.setWindowFlags(
                        Qt.WindowStaysOnTopHint | Qt.FramelessWindowHint | Qt.Tool
                    )
                    char.show()

        elif selected_idx < len(screens):
            screen = screens[selected_idx]
            geo = screen.availableGeometry()

            print(
                f"[모니터 설정] 모니터 {selected_idx} 선택: {geo.x()}, {geo.y()}, {geo.width()}x{geo.height()}"
            )

            for char in self.characters:
                # 캐릭터의 화면 정보 전체 업데이트
                self._assign_single_monitor_attrs(char, geo)

                # foot_offset 제한 및 ground_level 재계산
                self._clamp_char_foot_offset(char)
                char.ground_level = geo.y() + geo.height() - char.height()

                # ground_level이 화면 안에 있도록 보장
                max_y = geo.y() + geo.height() - char.height()
                char.ground_level = min(char.ground_level, max_y)

                # 현재 위치가 선택한 모니터 밖이면 이동
                char_pos = char.pos()
                char_in_monitor = (
                    geo.x() <= char_pos.x() <= geo.x() + geo.width() - char.width()
                    and geo.y()
                    <= char_pos.y()
                    <= geo.y() + geo.height() - char.height()
                )

                if not char_in_monitor:
                    # 모니터 중앙 근처 랜덤 위치로 이동
                    import random

                    new_x = geo.x() + random.randint(100, max(150, geo.width() - 200))
                    new_y = char.ground_level
                    char.move(new_x, new_y)
                    print(
                        f"[모니터 설정] 캐릭터 {char.char_id} 이동: ({new_x}, {new_y})"
                    )

                # 바닥에 착지
                char.on_ground = True
                char.velocity_y = 0

                # 활성화된 캐릭터만 표시
                is_active = self.character_data.get(char.char_id, {}).get(
                    "is_active", True
                )
                if is_active:
                    # 캐릭터를 최상위로 다시 올리기
                    char.raise_()
                    char.activateWindow()
                    char.setWindowFlags(
                        Qt.WindowStaysOnTopHint | Qt.FramelessWindowHint | Qt.Tool
                    )
                    char.show()

        dialog.accept()

    def restart_app(self):
        """앱 재시작"""
        import subprocess

        try:
            if getattr(sys, "frozen", False):
                exe_path = sys.executable
                # onefile 자식이 부모의 임시 압축 해제 폴더(_MEI) 환경을 물려받지 않고
                # 새 인스턴스로 처음부터 시작하도록 PyInstaller 환경 초기화 요청.
                # (종료 중인 부모가 단일 인스턴스 락을 놓을 때까지는 app.py가 재시도)
                env = os.environ.copy()
                env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
                subprocess.Popen(
                    [exe_path], env=env, cwd=os.path.dirname(exe_path) or None
                )
            else:
                script_path = entry_script()
                subprocess.Popen([sys.executable, script_path])
            QApplication.quit()
        except Exception as e:
            print(f"[재시작 오류] {e}")

    def is_startup_enabled(self):
        """시작 프로그램 등록 여부 확인"""
        try:
            import winreg

            key = winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Run",
                0,
                winreg.KEY_READ,
            )
            try:
                winreg.QueryValueEx(key, "Kiwipet")
                winreg.CloseKey(key)
                return True
            except FileNotFoundError:
                winreg.CloseKey(key)
                return False
            except Exception:
                winreg.CloseKey(key)
                return False
        except ImportError:
            # Windows가 아닌 환경
            print("[시작 프로그램] Windows가 아닌 환경입니다.")
            return False
        except Exception as e:
            print(f"[시작 프로그램] 확인 오류: {e}")
            return False

    def set_startup_enabled(self, enabled):
        """시작 프로그램 등록/해제"""
        try:
            import winreg
            import sys

            key = winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Run",
                0,
                winreg.KEY_SET_VALUE | winreg.KEY_READ,
            )

            if enabled:
                # 현재 실행 중인 exe 경로
                if getattr(sys, "frozen", False):
                    # PyInstaller로 빌드된 exe (공백 포함 경로 대비 인용 필수)
                    exe_path = f'"{sys.executable}"'
                else:
                    # 개발 모드 (python 스크립트)
                    exe_path = f'"{sys.executable}" "{entry_script()}"'

                winreg.SetValueEx(key, "Kiwipet", 0, winreg.REG_SZ, exe_path)
                print(f"[시작 프로그램] 등록 완료: {exe_path}")
            else:
                try:
                    winreg.DeleteValue(key, "Kiwipet")
                    print("[시작 프로그램] 해제 완료")
                except FileNotFoundError:
                    pass  # 이미 없음

            winreg.CloseKey(key)
        except Exception as e:
            print(f"[시작 프로그램] 설정 오류: {e}")
            QMessageBox.warning(
                self, "오류", f"시작 프로그램 설정 중 오류가 발생했습니다.\n{str(e)}"
            )

    def _export_all_characters(self):
        """모든 캐릭터 전체 백업 (폴더 + 이미지 + JSON 방식)"""
        import shutil
        import re
        import datetime

        if not self.character_data:
            QMessageBox.information(self, "백업", "백업할 캐릭터가 없습니다.")
            return

        # 저장 위치 선택
        folder = QFileDialog.getExistingDirectory(self, "백업 저장 위치 선택")
        if not folder:
            return

        try:
            # 날짜_백업 폴더 생성
            timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
            backup_folder = os.path.join(folder, f"{timestamp}_백업")
            os.makedirs(backup_folder, exist_ok=True)

            # 각 캐릭터 데이터 저장
            for char_id, char_data in self.character_data.items():
                char_name = char_data.get("name", f"캐릭터_{char_id}")

                # 파일명용 안전한 이름 (char_id 포함으로 중복 방지)
                safe_name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", str(char_name)).strip()[:50].strip()
                if not safe_name:
                    safe_name = f"캐릭터_{char_id}"
                unique_name = f"{char_id}_{safe_name}"

                # 이미지 복사
                image_file = f"{unique_name}_image.png"
                image_path = char_data.get("image_path", "")
                if image_path and os.path.exists(image_path):
                    ext = os.path.splitext(image_path)[1] or ".png"
                    image_file = f"{unique_name}_image{ext}"
                    shutil.copy2(image_path, os.path.join(backup_folder, image_file))

                # AI 캐시 가져오기
                ai_cache = {}
                if char_id in ai_cache_mod._ai_dialogues_cache:
                    cache = ai_cache_mod._ai_dialogues_cache[char_id]
                    ai_cache = {
                        "solo": cache.get("solo", []),
                        "interaction": cache.get("interaction", {}),
                        "fallback": cache.get("fallback", []),
                        "reference": cache.get("reference", {}),  # 참고용 수동 대사
                    }

                char_backup = {
                    "char_id": char_id,
                    "char_name": char_name,
                    "image_file": image_file,
                    "scale": char_data.get("scale", 100),
                    "bubble_color": char_data.get("bubble_color", "#A8D5BA"),
                    "bubble_size": char_data.get("bubble_size", 100),
                    "facing_direction": char_data.get("facing_direction", "right"),
                    "is_active": char_data.get("is_active", True),
                    "personality": char_data.get("personality", ""),
                    "background_story": char_data.get("background_story", ""),
                    "nicknames": char_data.get("nicknames", {}),
                    "stories": char_data.get("stories", {}),
                    "sample_dialogues": char_data.get("sample_dialogues", []),
                    "catchphrase": char_data.get("catchphrase", ""),
                    "ai_cache": ai_cache,
                    "dialogues": self.dialogues.get(char_id, {"기본": []}),
                }

                # 캐릭터별 JSON 저장 (char_id 포함 파일명)
                json_path = os.path.join(backup_folder, f"{unique_name}.json")
                with open(json_path, "w", encoding="utf-8") as f:
                    json.dump(char_backup, f, ensure_ascii=False, indent=2)

            # 관계 정보 및 설정 저장 (_backup_info.json)
            # 캐릭터 순서 저장 (char_id 순서대로)
            character_order = []
            for char_id, char_data in self.character_data.items():
                char_name = char_data.get("name", f"캐릭터_{char_id}")
                safe_name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", str(char_name)).strip()[:50].strip()
                if not safe_name:
                    safe_name = f"캐릭터_{char_id}"
                unique_name = f"{char_id}_{safe_name}"
                character_order.append(
                    {
                        "char_id": char_id,
                        "char_name": char_name,
                        "json_file": f"{unique_name}.json",
                    }
                )

            backup_info = {
                "version": "3.0",
                "backup_type": "all_characters",
                "character_order": character_order,  # 순서 정보 추가
                "relationships": {},
                "ai_enabled": self.ai_enabled,
            }

            for key, value in self.relationships.items():
                if isinstance(key, tuple) and len(key) == 2:
                    # 현재 존재하는 캐릭터들의 관계만 백업
                    if key[0] in self.character_data and key[1] in self.character_data:
                        key_str = f"{key[0]},{key[1]}"
                        backup_info["relationships"][key_str] = value

            info_path = os.path.join(backup_folder, "_backup_info.json")
            with open(info_path, "w", encoding="utf-8") as f:
                json.dump(backup_info, f, ensure_ascii=False, indent=2)

            # 관계 수 계산
            rel_count = len(backup_info["relationships"])

            QMessageBox.information(
                self,
                "백업 완료",
                f"백업이 완료되었습니다!\n\n" f"📁 저장 위치:\n{backup_folder}",
            )

        except Exception as e:
            import traceback

            print(f"[전체 백업 오류] {e}")
            print(traceback.format_exc())
            QMessageBox.critical(
                self, "백업 실패", f"백업 중 오류가 발생했습니다.\n\n{str(e)}"
            )

    def _import_all_characters(self):
        """모든 캐릭터 전체 불러오기 (폴더 선택 → 자동 찾기)"""
        import shutil

        # 안내 팝업
        QMessageBox.information(
            self, "전체 캐릭터 불러오기", "백업 폴더를 선택해주세요."
        )

        # 폴더 선택
        folder_path = QFileDialog.getExistingDirectory(self, "전체 백업 폴더 선택")

        if not folder_path:
            return

        try:
            # _backup_info.json 확인 (전체 백업 폴더인지 확인)
            info_path = os.path.join(folder_path, "_backup_info.json")
            backup_info = {}

            if os.path.exists(info_path):
                with open(info_path, "r", encoding="utf-8") as f:
                    backup_info = json.load(f)

            # 폴더 내 모든 캐릭터 JSON 파일 찾기 (_backup_info.json 제외)
            json_files = [
                f
                for f in os.listdir(folder_path)
                if f.endswith(".json") and not f.startswith("_")
            ]

            if not json_files:
                QMessageBox.warning(
                    self, "불러오기 실패", "선택한 폴더에 캐릭터 데이터가 없습니다."
                )
                return

            # 순서 정보가 있으면 해당 순서대로 정렬
            character_order = backup_info.get("character_order", [])
            if character_order:
                # character_order에 있는 순서대로 정렬
                order_map = {
                    item["json_file"]: idx for idx, item in enumerate(character_order)
                }
                json_files.sort(key=lambda f: order_map.get(f, 999))
                print(
                    f"[불러오기] 순서 정보 사용: {[item['char_name'] for item in character_order]}"
                )

            # 확인 팝업
            current_count = len(self.character_data)
            reply = QMessageBox.question(
                self,
                "전체 캐릭터 불러오기",
                f"{len(json_files)}개 캐릭터를 추가합니다.\n\n현재 {current_count}개 캐릭터는 유지됩니다.\n\n계속하시겠습니까?",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )

            if reply != QMessageBox.Yes:
                return

            # temp_images 폴더 준비
            temp_dir = os.path.join(self.app_dir, "temp_images")
            os.makedirs(temp_dir, exist_ok=True)

            # 백업 파일의 old_id -> new_id 매핑
            id_mapping = {}
            imported_new_ids = set()  # 이번에 새로 만든 캐릭터 ID (중복 old_id 포함)

            # 각 캐릭터 추가
            loaded_count = 0

            for json_file in json_files:
                try:
                    json_path = os.path.join(folder_path, json_file)
                    with open(json_path, "r", encoding="utf-8") as f:
                        char_backup = json.load(f)

                    old_char_id = char_backup.get("char_id", loaded_count)
                    char_name = char_backup.get("char_name", "캐릭터")

                    # 새 char_id 할당
                    new_char_id = self.char_id_counter
                    self.char_id_counter += 1

                    # ID 매핑 저장
                    id_mapping[old_char_id] = new_char_id
                    imported_new_ids.add(new_char_id)

                    # 이미지 파일 찾기
                    image_file = os.path.basename(str(char_backup.get("image_file", "") or ""))
                    image_path = ""

                    if image_file:
                        possible_path = os.path.join(folder_path, image_file)
                        if os.path.exists(possible_path):
                            image_path = possible_path

                    # 이미지 못 찾으면 파일명 기반으로 검색
                    if not image_path:
                        base_name = os.path.splitext(json_file)[0]
                        for ext in [
                            ".png",
                            ".jpg",
                            ".jpeg",
                            ".gif",
                            ".bmp",
                            ".PNG",
                            ".JPG",
                        ]:
                            test_path = os.path.join(
                                folder_path, f"{base_name}_image{ext}"
                            )
                            if os.path.exists(test_path):
                                image_path = test_path
                                break

                    # 그래도 없으면 placeholder 사용
                    if not image_path or not os.path.exists(image_path):
                        from PyQt5.QtSvg import QSvgRenderer
                        from PyQt5.QtGui import QImage, QPainter
                        from PyQt5.QtCore import Qt
                        import uuid

                        unique_filename = f"placeholder_{uuid.uuid4().hex[:8]}.png"
                        image_path = os.path.join(temp_dir, unique_filename)

                        renderer = QSvgRenderer(PLACEHOLDER_SVG.encode("utf-8"))
                        if renderer.isValid():
                            img = QImage(200, 200, QImage.Format_ARGB32)
                            img.fill(Qt.transparent)
                            painter = QPainter(img)
                            renderer.render(painter)
                            painter.end()
                            img.save(image_path, "PNG")
                    else:
                        # 이미지를 temp_images에 복사
                        import uuid

                        ext = os.path.splitext(image_path)[1]
                        unique_filename = f"img_{uuid.uuid4().hex[:8]}{ext}"
                        copied_path = os.path.join(temp_dir, unique_filename)
                        shutil.copy2(image_path, copied_path)
                        image_path = copied_path

                    # 캐릭터 설정
                    direction = char_backup.get("facing_direction", "right")
                    scale = char_backup.get("scale", 100)
                    bubble_color = char_backup.get("bubble_color", "#A8D5BA")
                    bubble_size = char_backup.get("bubble_size", 100)
                    is_active = char_backup.get("is_active", True)
                    catchphrase = char_backup.get("catchphrase", "")

                    # 캐릭터 위젯 생성
                    char_widget = CharacterWidget(
                        image_path,
                        new_char_id,
                        direction,
                        scale,
                        bubble_color,
                        bubble_size,
                    )
                    if not is_active:
                        char_widget.hide()
                        char_widget.timer.stop()  # 숨긴 캐릭터 이동 정지
                    self.characters.append(char_widget)

                    # 캐릭터 데이터 저장 (nicknames/stories는 나중에 매핑)
                    self.character_data[new_char_id] = {
                        "name": char_name,
                        "scale": scale,
                        "bubble_color": bubble_color,
                        "bubble_size": bubble_size,
                        "facing_direction": direction,
                        "image_path": image_path,
                        "is_active": is_active,
                        "catchphrase": catchphrase,
                        "personality": char_backup.get("personality", ""),
                        "background_story": char_backup.get("background_story", ""),
                        "nicknames": {},  # 나중에 이름->ID 매핑 후 설정
                        "stories": {},  # 나중에 이름->ID 매핑 후 설정
                        "sample_dialogues": char_backup.get("sample_dialogues", []),
                    }

                    # 대사 데이터 (키 형식 통일) - 나중에 id_mapping으로 변환
                    dialogues_data = char_backup.get("dialogues", {"기본": []})
                    if isinstance(dialogues_data, dict):
                        # 일단 키 형식만 통일 (old_id 그대로 유지, 나중에 변환)
                        converted = {}
                        for key, values in dialogues_data.items():
                            if key == "기본":
                                converted["기본"] = values
                            elif isinstance(key, int):
                                # 일단 old_id 그대로 저장 (나중에 변환)
                                converted[f"char_{key}"] = values
                            elif isinstance(key, str) and key.isdigit():
                                converted[f"char_{key}"] = values
                            else:
                                converted[key] = values
                        self.dialogues[new_char_id] = converted
                        # pending으로 old_id 기반 키 저장 (나중에 변환용)
                        char_widget._pending_dialogues_keys = True
                    else:
                        self.dialogues[new_char_id] = {"기본": dialogues_data}

                    # 캐릭터 위젯에 데이터 전달
                    char_widget.dialogues = self.dialogues.get(
                        new_char_id, {"기본": []}
                    )
                    char_widget.personality = char_backup.get("personality", "")
                    char_widget.background_story = char_backup.get(
                        "background_story", ""
                    )
                    char_widget.char_name = char_name
                    char_widget.catchphrase = catchphrase

                    # nicknames와 stories는 나중에 모든 캐릭터 로드 후 매핑
                    # 일단 이름 기반으로 저장해둠
                    _nick = char_backup.get("nicknames", {})
                    _story = char_backup.get("stories", {})
                    char_widget._pending_nicknames = _nick if isinstance(_nick, dict) else {}
                    char_widget._pending_stories = _story if isinstance(_story, dict) else {}
                    char_widget.nicknames = {}
                    char_widget.stories = {}
                    char_widget.sample_dialogues = char_backup.get(
                        "sample_dialogues", []
                    )

                    # AI 캐시 복원 (새 ID로, interaction 키를 int로 변환)
                    # (외부 백업 값 - dict가 아니면 위젯/데이터만 만들어진 채 예외가 나
                    #  카드 없는 유령 캐릭터가 생기므로 타입 확인)
                    if isinstance(char_backup.get("ai_cache"), dict) and char_backup["ai_cache"]:
                        raw_interaction = char_backup["ai_cache"].get("interaction", {})
                        if not isinstance(raw_interaction, dict):
                            raw_interaction = {}
                        converted_interaction = {}
                        for k, v in raw_interaction.items():
                            try:
                                converted_interaction[int(k)] = _str_list(v)
                            except (ValueError, TypeError):
                                converted_interaction[k] = _str_list(v)

                        ai_cache_mod._ai_dialogues_cache[new_char_id] = {
                            "solo": _str_list(char_backup["ai_cache"].get("solo", [])),
                            "interaction": converted_interaction,
                            "fallback": _str_list(char_backup["ai_cache"].get("fallback", [])),
                            "reference": _str_list_dict(
                                char_backup["ai_cache"].get("reference", {})
                            ),  # 참고용 수동 대사
                            "generated_at": time.time(),
                        }

                    # 수동 대사를 AI 캐시에 동기화
                    sync_dialogues_to_ai_cache(new_char_id, self.dialogues[new_char_id])

                    # 카드 생성
                    card = CharacterCard(
                        new_char_id,
                        image_path,
                        char_name,
                        is_active=is_active,
                        catchphrase=catchphrase,
                    )
                    self._wire_card_signals(card)
                    card.update_scale_display(scale)

                    self.scroll_layout.insertWidget(
                        self.scroll_layout.count() - 1, card
                    )

                    loaded_count += 1

                except Exception as e:
                    print(f"[불러오기] 캐릭터 복원 실패: {e}")
                    continue

            # 관계 정보 복원 (새 ID로 매핑, 레거시 형식 마이그레이션 포함)
            relationships_data = backup_info.get("relationships", {})
            for key_str, value in relationships_data.items():
                try:
                    if "," not in str(key_str):
                        continue
                    old_ids = list(map(int, str(key_str).split(",")))
                    # 새 ID로 매핑
                    if old_ids[0] not in id_mapping or old_ids[1] not in id_mapping:
                        continue
                    new_ids = tuple(
                        sorted([id_mapping[old_ids[0]], id_mapping[old_ids[1]]])
                    )

                    # value 정규화: {char_id: "감정", other_id: "감정"} 형식으로 통일
                    if isinstance(value, dict):
                        new_value = {}
                        for k, v in value.items():
                            try:
                                old_k = int(k)
                            except (ValueError, TypeError):
                                continue
                            if old_k not in id_mapping:
                                continue
                            new_k = id_mapping[old_k]
                            # 값이 문자열이면 그대로, 중첩 dict면 my_feeling 추출
                            if isinstance(v, str):
                                new_value[new_k] = v
                            elif isinstance(v, dict) and "my_feeling" in v:
                                new_value[new_k] = v.get("my_feeling", "무관심")
                            else:
                                new_value[new_k] = "무관심"
                        if new_value:
                            self.relationships[new_ids] = new_value
                    elif isinstance(value, str):
                        # 레거시 단순 문자열 형식 -> 현재 형식으로 변환
                        self.relationships[new_ids] = {
                            new_ids[0]: value,
                            new_ids[1]: "무관심",
                        }
                    print(
                        f"[불러오기] 관계 복원: {new_ids} -> {self.relationships.get(new_ids, {})}"
                    )
                except Exception as e:
                    print(f"[불러오기] 관계 복원 실패: {e}")
                    continue

            # 호칭/서사 매핑 (이름 -> ID)
            # 현재 앱의 모든 캐릭터 이름->ID 매핑 생성
            name_to_id = {}
            for cid, cdata in self.character_data.items():
                cname = cdata.get("name", "")
                if cname:
                    name_to_id[cname] = cid

            # 각 캐릭터의 pending nicknames/stories를 ID로 변환
            for char in self.characters:
                if hasattr(char, "_pending_nicknames") and char._pending_nicknames:
                    new_nicknames = {}
                    for other_name, nickname in char._pending_nicknames.items():
                        # 이름이 숫자(ID)인 경우 (구버전 백업)
                        try:
                            old_id = int(other_name)
                            if old_id in id_mapping:
                                new_nicknames[id_mapping[old_id]] = nickname
                            continue
                        except ValueError:
                            pass
                        # 이름으로 ID 찾기
                        if other_name in name_to_id:
                            new_nicknames[name_to_id[other_name]] = nickname
                    char.nicknames = new_nicknames
                    self.character_data[char.char_id]["nicknames"] = new_nicknames
                    delattr(char, "_pending_nicknames")

                if hasattr(char, "_pending_stories") and char._pending_stories:
                    new_stories = {}
                    for other_name, story in char._pending_stories.items():
                        # 이름이 숫자(ID)인 경우 (구버전 백업)
                        try:
                            old_id = int(other_name)
                            if old_id in id_mapping:
                                new_stories[id_mapping[old_id]] = story
                            continue
                        except ValueError:
                            pass
                        # 이름으로 ID 찾기
                        if other_name in name_to_id:
                            new_stories[name_to_id[other_name]] = story
                    char.stories = new_stories
                    self.character_data[char.char_id]["stories"] = new_stories
                    delattr(char, "_pending_stories")

            # AI 캐시의 interaction 키를 old_id → new_id로 변환
            # (이번에 가져온 캐릭터만 - 기존 캐릭터 캐시의 키는 이미 현재 ID라
            #  여기서 매핑하면 백업의 old_id와 겹치는 키가 엉뚱한 캐릭터로 바뀜)
            for char_id in list(ai_cache_mod._ai_dialogues_cache.keys()):
                if char_id in imported_new_ids:
                    cache = ai_cache_mod._ai_dialogues_cache[char_id]
                    if "interaction" in cache and isinstance(
                        cache["interaction"], dict
                    ):
                        new_interaction = {}
                        for old_key, dialogues in cache["interaction"].items():
                            if old_key == "default":
                                new_interaction["default"] = dialogues
                            elif isinstance(old_key, int) and old_key in id_mapping:
                                new_interaction[id_mapping[old_key]] = dialogues
                            elif isinstance(old_key, str):
                                try:
                                    old_key_int = int(old_key)
                                    if old_key_int in id_mapping:
                                        new_interaction[id_mapping[old_key_int]] = (
                                            dialogues
                                        )
                                    else:
                                        new_interaction[old_key_int] = dialogues
                                except ValueError:
                                    new_interaction[old_key] = dialogues
                            else:
                                new_interaction[old_key] = dialogues
                        cache["interaction"] = new_interaction
                        print(
                            f"[불러오기] AI 캐시 interaction 키 변환: char_id={char_id}, keys={list(new_interaction.keys())}"
                        )

            # 대사(dialogues)의 'char_X' 키를 old_id → new_id로 변환
            for char in self.characters:
                if (
                    hasattr(char, "_pending_dialogues_keys")
                    and char._pending_dialogues_keys
                ):
                    char_id = char.char_id
                    if char_id in self.dialogues:
                        old_dialogues = self.dialogues[char_id]
                        new_dialogues = {}
                        for key, values in old_dialogues.items():
                            if key == "기본":
                                new_dialogues["기본"] = values
                            elif key.startswith("char_"):
                                try:
                                    old_id = int(key.replace("char_", ""))
                                    if old_id in id_mapping:
                                        new_dialogues[f"char_{id_mapping[old_id]}"] = (
                                            values
                                        )
                                    else:
                                        new_dialogues[key] = values
                                except ValueError:
                                    new_dialogues[key] = values
                            else:
                                new_dialogues[key] = values
                        self.dialogues[char_id] = new_dialogues
                        char.dialogues = new_dialogues
                        print(
                            f"[불러오기] 대사 키 변환: char_id={char_id}, keys={list(new_dialogues.keys())}"
                        )
                    delattr(char, "_pending_dialogues_keys")

            # AI 활성화 상태만 복원. API 키는 복원하지 않는다 -
            # 외부에서 받은 백업 폴더의 키가 사용자 키를 덮어쓰는 것 방지
            # (자체 백업(_export_all_characters)은 애초에 키를 기록하지 않음)
            if "ai_enabled" in backup_info:
                self.ai_enabled = bool(backup_info["ai_enabled"])
                set_ai_enabled(self.ai_enabled)

            # 캐릭터 위젯에 감정 정보 전달
            self.update_character_relationships()

            self.save_characters()

            # 관계 수 계산
            rel_count = len(relationships_data)

            QMessageBox.information(
                self, "불러오기 완료", f"{loaded_count}개 캐릭터를 불러왔습니다."
            )

        except Exception as e:
            import traceback

            print(f"[전체 불러오기 오류] {e}")
            print(traceback.format_exc())
            QMessageBox.critical(
                self, "불러오기 실패", f"불러오기 중 오류가 발생했습니다.\n\n{str(e)}"
            )

    def _apply_monitor_to_characters(self, monitor_idx):
        """저장된 모니터 설정을 모든 캐릭터에 적용 (로드 시 사용)"""
        from PyQt5.QtWidgets import QApplication

        screens = QApplication.screens()

        if monitor_idx == -1:
            # 모든 모니터 선택 - 전체 가상 화면 사용
            print("[모니터 로드] 모든 모니터 (자유 이동)")

            min_x, min_y, total_width, total_height = self._virtual_desktop_bounds(
                screens
            )

            for char in self.characters:
                char.screen_x = min_x
                char.screen_y = min_y
                char.screen_width = total_width
                char.screen_height = total_height
                char.use_all_monitors = True  # 전체 모니터 모드 플래그

                # 현재 캐릭터 위치 기준으로 해당 모니터의 ground_level 사용
                char_center_x = char.x() + char.width() // 2
                target_geo = screens[0].availableGeometry()  # 기본값
                for screen in screens:
                    geo = screen.availableGeometry()
                    if geo.x() <= char_center_x <= geo.x() + geo.width():
                        target_geo = geo
                        break

                self._clamp_char_foot_offset(char)
                char.ground_level = target_geo.y() + target_geo.height() - char.height()

                # 활성화된 캐릭터만 이동
                is_active = self.character_data.get(char.char_id, {}).get(
                    "is_active", True
                )
                if is_active:
                    import random

                    new_x = target_geo.x() + random.randint(
                        50, max(100, target_geo.width() - 150)
                    )
                    new_y = char.ground_level
                    char.move(new_x, new_y)
                    char.on_ground = True
                    char.velocity_y = 0
                    char.on_window = False
            return

        # 저장된 모니터가 더 이상 없으면 기본 모니터(0) 사용
        if monitor_idx >= len(screens):
            monitor_idx = 0
            self._selected_monitor = 0
            print("[모니터 로드] 저장된 모니터 없음, 기본 모니터 사용")

        screen = screens[monitor_idx]
        geo = screen.availableGeometry()

        print(
            f"[모니터 로드] 모니터 {monitor_idx} 적용: {geo.x()}, {geo.y()}, {geo.width()}x{geo.height()}"
        )

        for char in self.characters:
            # 캐릭터의 화면 정보 전체 업데이트
            self._assign_single_monitor_attrs(char, geo)

            # foot_offset 제한 (캐릭터 높이의 절반 이하로)
            self._clamp_char_foot_offset(char)

            # ground_level 재계산
            char.ground_level = geo.y() + geo.height() - char.height()

            # ground_level이 화면 안에 있도록 보장
            min_y = geo.y()
            max_y = geo.y() + geo.height() - char.height()
            char.ground_level = max(min_y, min(char.ground_level, max_y))

            # 활성화된 캐릭터만 이동 (비활성화된 캐릭터는 숨겨져 있음)
            is_active = self.character_data.get(char.char_id, {}).get("is_active", True)
            if is_active:
                # 캐릭터를 모니터 안의 랜덤 위치로 이동
                import random

                new_x = geo.x() + random.randint(50, max(100, geo.width() - 150))
                new_y = char.ground_level
                char.move(new_x, new_y)

                # 바닥에 착지
                char.on_ground = True
                char.velocity_y = 0
                char.on_window = False

                print(
                    f"[모니터 로드] 캐릭터 {char.char_id} 배치: ({new_x}, {new_y}), ground_level={char.ground_level}"
                )

    def show_api_settings(self):
        """API 키 설정 다이얼로그"""
        dialog = QDialog(self)
        dialog.setWindowTitle("AI API 설정")
        dialog.setMinimumSize(480, 700)
        dialog.setMaximumWidth(600)
        dialog.setStyleSheet("""
            QDialog {
                background-color: #E8F5EE;
                font-family: 'Pretendard', 'Apple SD Gothic Neo', '맑은 고딕', sans-serif;
            }
            QLabel {
                color: #5A9C85;
                font-family: 'Pretendard', 'Apple SD Gothic Neo', '맑은 고딕', sans-serif;
            }
            QLineEdit {
                background-color: white;
                border: 1px solid #C5E8D8;
                border-radius: 12px;
                padding: 14px;
                font-family: 'Pretendard', 'Apple SD Gothic Neo', '맑은 고딕', sans-serif;
                font-size: 14px;
            }
            QLineEdit:focus {
                border: 2px solid #8ECFB5;
            }
            QPushButton {
                background-color: #8ECFB5;
                color: white;
                border: none;
                padding: 10px 20px;
                border-radius: 12px;
                font-weight: 700;
                font-family: 'Pretendard', 'Apple SD Gothic Neo', '맑은 고딕', sans-serif;
                font-size: 13px;
                min-height: 36px;
                min-width: 80px;
            }
            QPushButton:hover {
                background-color: #7BC4A8;
            }
        """)

        layout = QVBoxLayout()
        layout.setSpacing(15)
        layout.setContentsMargins(35, 35, 35, 35)

        # 타이틀
        title = QLabel("🔑 Gemini API 키 설정")
        title.setStyleSheet(
            "font-family: 'Pretendard', sans-serif; font-size: 24px; font-weight: 700; font-family: 'Pretendard', 'Apple SD Gothic Neo', '맑은 고딕', sans-serif;"
        )
        title.setAlignment(Qt.AlignCenter)
        layout.addWidget(title)

        layout.addSpacing(10)

        # 설명
        info = QLabel(
            "캐릭터의 성격을 설정하면 AI가 자동으로 대사를 생성합니다.\n"
            "Google AI Studio에서 무료 API 키를 발급받을 수 있습니다."
        )
        info.setStyleSheet(
            "font-family: 'Pretendard', sans-serif; font-size: 14px; font-weight: 700; color: #666; padding: 5px 0;"
        )
        info.setWordWrap(True)
        info.setMinimumHeight(50)
        layout.addWidget(info)

        # 링크
        link_label = QLabel(
            '<a href="https://aistudio.google.com/apikey">Google AI Studio에서 API 키 발급받기</a>'
        )
        link_label.setOpenExternalLinks(True)
        link_label.setStyleSheet(
            "font-family: 'Pretendard', sans-serif; font-size: 14px; font-weight: 700;"
        )
        layout.addWidget(link_label)

        # 대기/한도 초과 안내 (주황색, 붙여서)
        wait_info = QLabel(
            "API 키를 새로 발급받았다면 10분 정도 기다려 주세요.\n"
            "새로운 키가 아닌데 요청 한도가 초과되었다면 1~2시간(최대 하루) 기다려 주세요."
        )
        wait_info.setStyleSheet(
            "font-family: 'Pretendard', sans-serif; font-size: 12px; font-weight: 700; color: #e67e22; line-height: 1.4;"
        )
        layout.addWidget(wait_info)

        layout.addSpacing(15)

        # API 키 입력
        key_label = QLabel("API 키:")
        key_label.setStyleSheet(
            "font-family: 'Pretendard', sans-serif; font-size: 15px; font-weight: 700;"
        )
        layout.addWidget(key_label)

        key_input = QLineEdit()
        key_input.setPlaceholderText(
            "Google AI Studio에서 발급 (AIza 또는 AQ(신규 형식))"
        )
        key_input.setText(self.gemini_api_key)
        key_input.setEchoMode(QLineEdit.Password)
        key_input.setMinimumHeight(45)
        layout.addWidget(key_input)

        # 키 보기 체크박스
        show_key = QCheckBox("키 보기")
        show_key.toggled.connect(
            lambda checked: key_input.setEchoMode(
                QLineEdit.Normal if checked else QLineEdit.Password
            )
        )
        show_key.setStyleSheet("color: #666; font-size: 13px; font-weight: 700;")
        layout.addWidget(show_key)

        layout.addSpacing(10)

        # 구분선
        separator_key = QFrame()
        separator_key.setFrameShape(QFrame.HLine)
        separator_key.setStyleSheet("background-color: #C5E8D8;")
        separator_key.setFixedHeight(1)
        layout.addWidget(separator_key)

        layout.addSpacing(10)

        # AI 활성화 토글
        ai_toggle_layout = QHBoxLayout()
        ai_toggle_label = QLabel("대사 생성:")
        ai_toggle_label.setStyleSheet(
            "font-family: 'Pretendard', sans-serif; font-size: 15px; font-weight: 700;"
        )
        ai_toggle_layout.addWidget(ai_toggle_label)

        ai_toggle = ToggleSwitch(self.ai_enabled)
        ai_toggle_layout.addWidget(ai_toggle)
        ai_toggle_layout.addStretch()
        layout.addLayout(ai_toggle_layout)

        # AI 설명
        ai_info = QLabel(
            "활성화하면 1시간마다 캐릭터별 대사를 생성합니다.\n"
            "(성격이 작성된 캐릭터만 적용)"
        )
        ai_info.setStyleSheet(
            "font-family: 'Pretendard', sans-serif; font-size: 12px; font-weight: 700; color: #888;"
        )
        ai_info.setWordWrap(True)
        layout.addWidget(ai_info)

        # 캐릭터 선택 버튼
        char_select_btn = QPushButton("캐릭터 선택")
        char_select_btn.setStyleSheet("""
            QPushButton {
                background-color: #D4E8DC;
                color: #5A9C85;
                border: 1px solid #9DD4BA;
                padding: 8px 16px;
                border-radius: 10px;
                font-size: 13px;
                font-weight: 700;
            }
            QPushButton:hover {
                background-color: #C5E0CE;
            }
        """)
        char_select_btn.clicked.connect(lambda: self.show_ai_character_select_dialog())
        layout.addWidget(char_select_btn)

        # 캐릭터 선택 설명
        char_select_info = QLabel(
            "AI 대사를 자동 생성할 캐릭터를 선택합니다.\n대사가 적은 캐릭터가 우선 생성됩니다."
        )
        char_select_info.setStyleSheet(
            "font-family: 'Pretendard', sans-serif; font-size: 12px; font-weight: 700; color: #888;"
        )
        char_select_info.setWordWrap(True)
        layout.addWidget(char_select_info)

        layout.addSpacing(5)

        # 즉시 대사 생성 버튼
        generate_now_btn = QPushButton("즉시 대사 생성")
        generate_now_btn.setStyleSheet("""
            QPushButton {
                background-color: #5A9C85;
                color: white;
                border: none;
                padding: 10px 20px;
                border-radius: 12px;
                font-size: 14px;
                font-weight: 700;
            }
            QPushButton:hover {
                background-color: #4A8C75;
            }
            QPushButton:disabled {
                background-color: #ccc;
                color: #888;
            }
        """)
        generate_now_btn.clicked.connect(
            lambda: self.generate_dialogues_now(generate_now_btn)
        )
        layout.addWidget(generate_now_btn)

        # 이미 생성 중이면 버튼 상태 동기화
        if getattr(self, "_is_generating_now", False):
            generate_now_btn.setEnabled(False)
            idx = getattr(self, "_generate_now_index", 0) + 1
            total = len(getattr(self, "_generate_now_queue", []))
            generate_now_btn.setText(f"생성 중... {idx}/{total}")
            # 버튼 참조 업데이트
            self._generate_now_btn = generate_now_btn

        # 즉시 대사 생성 설명
        generate_now_info = QLabel(
            "버튼을 누르면 즉시 대사를 생성합니다.\n(캐릭터가 여러 명이면 1분 간격으로 순차 생성)"
        )
        generate_now_info.setStyleSheet(
            "font-family: 'Pretendard', sans-serif; font-size: 12px; font-weight: 700; color: #888;"
        )
        layout.addWidget(generate_now_info)

        layout.addSpacing(10)

        # 캐릭터당 최대 대사 개수 제한
        from PyQt5.QtWidgets import QComboBox

        max_dialogue_layout = QHBoxLayout()
        max_dialogue_label = QLabel("캐릭터당 최대 대사 개수:")
        max_dialogue_label.setStyleSheet(
            "font-family: 'Pretendard', sans-serif; font-size: 15px; font-weight: 700;"
        )
        max_dialogue_layout.addWidget(max_dialogue_label)

        max_dialogue_combo = QComboBox()
        max_dialogue_combo.setStyleSheet("""
            QComboBox {
                background-color: white;
                border: 1px solid #C5E8D8;
                border-radius: 10px;
                padding: 8px 12px;
                font-family: 'Pretendard', sans-serif;
                font-size: 13px;
                font-weight: 700;
                min-height: 20px;
            }
            QComboBox:hover {
                border: 1px solid #8ECFB5;
            }
            QComboBox::drop-down {
                border: none;
                width: 30px;
            }
            QComboBox::down-arrow {
                image: none;
                border-left: 5px solid transparent;
                border-right: 5px solid transparent;
                border-top: 6px solid #5A9C85;
                margin-right: 10px;
            }
            QComboBox QAbstractItemView {
                background-color: white;
                border: 1px solid #C5E8D8;
                selection-background-color: #E8F5EE;
                selection-color: #5A9C85;
                font-weight: 700;
            }
        """)
        max_dialogue_options = [
            ("제한 없음", 0),
            ("100개", 100),
            ("200개", 200),
            ("300개", 300),
            ("500개", 500),
            ("1000개", 1000),
        ]
        max_dialogue_index = 0
        for i, (opt_label, opt_value) in enumerate(max_dialogue_options):
            max_dialogue_combo.addItem(opt_label, opt_value)
            if opt_value == self.max_ai_dialogues:
                max_dialogue_index = i
        max_dialogue_combo.setCurrentIndex(max_dialogue_index)
        max_dialogue_layout.addWidget(max_dialogue_combo, 1)
        layout.addLayout(max_dialogue_layout)

        max_dialogue_info = QLabel(
            "캐릭터의 대사(혼잣말+상호작용 합계)가 설정 개수에 도달하면 1시간마다의 자동 생성에서 제외됩니다.\n"
            "즉시 대사 생성 버튼은 제한 없이 동작합니다."
        )
        max_dialogue_info.setStyleSheet(
            "font-family: 'Pretendard', sans-serif; font-size: 12px; font-weight: 700; color: #888;"
        )
        max_dialogue_info.setWordWrap(True)
        layout.addWidget(max_dialogue_info)

        layout.addSpacing(10)

        # 구분선
        separator = QFrame()
        separator.setFrameShape(QFrame.HLine)
        separator.setStyleSheet("background-color: #C5E8D8;")
        separator.setFixedHeight(1)
        layout.addWidget(separator)

        layout.addSpacing(10)

        # 모델 선택
        model_label = QLabel("AI 모델:")
        model_label.setStyleSheet(
            "font-family: 'Pretendard', sans-serif; font-size: 15px; font-weight: 700;"
        )
        layout.addWidget(model_label)

        from PyQt5.QtWidgets import QComboBox

        model_combo = QComboBox()
        model_combo.setStyleSheet("""
            QComboBox {
                background-color: white;
                border: 1px solid #C5E8D8;
                border-radius: 10px;
                padding: 8px 12px;
                font-family: 'Pretendard', sans-serif;
                font-size: 13px;
                font-weight: 700;
                min-height: 20px;
            }
            QComboBox:hover {
                border: 1px solid #8ECFB5;
            }
            QComboBox::drop-down {
                border: none;
                width: 30px;
            }
            QComboBox::down-arrow {
                image: none;
                border-left: 5px solid transparent;
                border-right: 5px solid transparent;
                border-top: 6px solid #5A9C85;
                margin-right: 10px;
            }
            QComboBox QAbstractItemView {
                background-color: white;
                border: 1px solid #C5E8D8;
                selection-background-color: #E8F5EE;
                selection-color: #5A9C85;
                font-weight: 700;
            }
        """)

        # 모델 목록 추가 (내장 목록으로 즉시 채움 - API 조회 전에도 바로 표시됨)
        current_model_index = 0
        self.gemini_model = get_gemini_model()  # 생성 중 자동 전환됐을 수 있음
        auto_resolved = get_auto_model_state()[0]

        def _auto_label():
            label = dict(GEMINI_MODELS)[GEMINI_AUTO_MODEL]
            if auto_resolved:
                label = f"{label} - 현재: {auto_resolved}"
            return label

        for i, (model_id, model_name) in enumerate(GEMINI_MODELS):
            if model_id == GEMINI_AUTO_MODEL:
                model_name = _auto_label()
            model_combo.addItem(model_name, model_id)
            if model_id == self.gemini_model:
                current_model_index = i
        # 저장된 모델이 내장 목록에 없으면(동적으로 골랐던 모델, 목록에서 빠진
        # 2.5 계열 등) 항목을 추가해 선택을 유지 - 없으면 조회 실패 시 저장을
        # 눌렀을 때 index 0 모델로 소리 없이 바뀐다
        builtin_model_ids = {mid for mid, _ in GEMINI_MODELS}
        if self.gemini_model and self.gemini_model not in builtin_model_ids:
            model_combo.addItem(label_for_model(self.gemini_model), self.gemini_model)
            current_model_index = model_combo.count() - 1
        model_combo.setCurrentIndex(current_model_index)

        # 모델 목록 새로고침 버튼 (동적 조회 - 실패해도 내장 목록 그대로 유지)
        refresh_model_btn = QPushButton("목록 새로고침")
        refresh_model_btn.setStyleSheet("""
            QPushButton {
                background-color: #D4E8DC;
                color: #5A9C85;
                border: 1px solid #9DD4BA;
                padding: 8px 14px;
                border-radius: 10px;
                font-size: 12px;
                font-weight: 700;
                min-height: 20px;
            }
            QPushButton:hover {
                background-color: #C5E0CE;
            }
            QPushButton:disabled {
                background-color: #EEE;
                color: #AAA;
                border: 1px solid #DDD;
            }
        """)
        # 버튼 스타일에 있던 min-width: 0px 을 없애 글자가 잘리지 않게 하고(버튼이
        # 제 너비를 지킴), 대신 콤보가 줄어들 수 있게 한다
        # (콤보의 긴 항목이 버튼을 밀어내던 문제)
        model_combo.setSizeAdjustPolicy(
            QComboBox.AdjustToMinimumContentsLengthWithIcon
        )
        model_combo.setMinimumContentsLength(10)
        # 닫힌 콤보에서 자동 항목의 기본 문구는 잘리지 않게 최소 너비 확보
        # ("- 현재: 모델명"이 붙은 부분은 펼친 목록에서 확인)
        model_combo.ensurePolished()
        model_combo.setMinimumWidth(
            model_combo.fontMetrics().horizontalAdvance(
                dict(GEMINI_MODELS)[GEMINI_AUTO_MODEL]
            )
            + 62  # 좌우 padding 24 + 화살표 30 + 테두리 2 + 여유
        )

        model_row = QHBoxLayout()
        model_row.addWidget(model_combo, 1)
        model_row.addWidget(refresh_model_btn)
        layout.addLayout(model_row)

        # 모델 안내 (사용자용 설명 박스)
        model_help_box = QLabel(
            "어떤 모델을 고르면 되나요?\n"
            "- Flash Lite: 가장 빠르고 무료 사용량이 가장 많아요. 대사를 자주 만들어도 부담이 없어요.\n"
            "- Flash: Lite보다 조금 더 똑똑해서 대사 표현이 자연스러워요. 대신 무료 사용량이 적어요.\n"
            "- Pro: 가장 똑똑하지만 무료 사용량이 매우 적어요."
        )
        model_help_box.setWordWrap(True)
        model_help_box.setStyleSheet(
            "font-family: 'Pretendard', sans-serif; font-size: 12px; font-weight: 700;"
            " color: #5A9C85; background-color: #F0F9F4; border: 1px solid #C5E8D8;"
            " border-radius: 12px; padding: 12px;"
        )
        layout.addWidget(model_help_box)

        # 모델 목록 동적 조회(models.list) - 실패하면 내장 목록으로 계속 동작
        dialog._model_list_bridge = _ModelListBridge()

        # 실제로 유지해야 할 선택값. self.gemini_model이 내장 목록에 없는 값(동적으로
        # 골랐던 모델)이면 초기 콤보(내장 목록만으로 채움)에는 표시되지 못하지만,
        # 조회 결과가 도착하면 이 값을 기준으로 선택을 복원한다. 사용자가 조회 완료
        # 전에 직접 콤보를 바꾸면 그 값으로 갱신된다.
        dialog._target_model_id = self.gemini_model

        def _on_model_combo_changed(index):
            dialog._target_model_id = model_combo.itemData(index)

        model_combo.currentIndexChanged.connect(_on_model_combo_changed)

        def _set_model_fetch_in_flight(in_flight):
            refresh_model_btn.setEnabled(not in_flight)
            refresh_model_btn.setText(
                "불러오는 중..." if in_flight else "목록 새로고침"
            )

        def _apply_fetched_models(fetched):
            current_id = dialog._target_model_id or self.gemini_model
            fetched_ids = {m["id"] for m in fetched}
            builtin_ids = {mid for mid, _ in GEMINI_MODELS}
            # 자동 모드는 조회 목록과 무관하게 항상 맨 위에 유지
            combo_data = [(GEMINI_AUTO_MODEL, _auto_label())]
            combo_data += [(m["id"], label_for_model(m["id"])) for m in fetched]
            if (
                current_id
                and current_id != GEMINI_AUTO_MODEL
                and current_id not in fetched_ids
            ):
                suffix = " (종료됨)" if current_id in builtin_ids else " (목록 외)"
                combo_data.append((current_id, label_for_model(current_id) + suffix))

            model_combo.blockSignals(True)
            model_combo.clear()
            sel_index = 0
            for i, (mid, label) in enumerate(combo_data):
                model_combo.addItem(label, mid)
                if mid == current_id:
                    sel_index = i
            model_combo.setCurrentIndex(sel_index)
            model_combo.blockSignals(False)
            dialog._target_model_id = current_id

        def _on_models_fetched(ok, models):
            # 다이얼로그가 닫혀 파괴된 뒤 도착한 지연 응답 방어
            # (exec 후 deleteLater 도입으로 실제 발생 가능한 경로)
            if sip.isdeleted(dialog):
                return
            _set_model_fetch_in_flight(False)
            if ok and models:
                _apply_fetched_models(models)

        dialog._model_list_bridge.finished.connect(_on_models_fetched)

        def _fetch_models():
            fetch_key = clean_api_key(key_input.text().strip()) or self.gemini_api_key
            if not fetch_key:
                return
            _set_model_fetch_in_flight(True)
            bridge = dialog._model_list_bridge

            def worker():
                models = list_generation_models(fetch_key)
                bridge.finished.emit(bool(models), models or [])

            threading.Thread(target=worker, daemon=True).start()

        refresh_model_btn.clicked.connect(_fetch_models)
        # 다이얼로그를 열 때 키가 이미 있으면 바로 한 번 조회 시도
        _fetch_models()

        # 모델 선택 안내
        model_info = QLabel(
            "한도 초과가 반복되는 경우, 다른 모델로 바꿔서 대사 생성을 시도해주세요.\n"
            "단, 전체 사용량을 모두 소비한 경우 모델을 바꿔도 생성되지 않을 수 있습니다.\n"
            "저장 버튼을 누른 이후에 선택한 모델이 적용됩니다."
        )
        model_info.setStyleSheet(
            "font-family: 'Pretendard', sans-serif; font-size: 12px; font-weight: 700; color: #888;"
        )
        model_info.setWordWrap(True)
        layout.addWidget(model_info)

        # 모델 종료 안내
        model_warning = QLabel(
            "⚠️ AI 모델은 Google AI Studio의 업데이트에 따라 서비스가 종료될 수 있습니다.\n"
            "작동하지 않는 경우 다른 모델을 선택하거나, 목록 새로고침을 통해 최신 모델을 불러와 주세요."
        )
        model_warning.setStyleSheet(
            "font-family: 'Pretendard', sans-serif; font-size: 12px; font-weight: 700; color: #E57373;"
        )
        model_warning.setWordWrap(True)
        layout.addWidget(model_warning)

        # 포스타입 링크
        postype_link = QLabel(
            '<a href="https://www.postype.com/@kiwiwikiwi/post/21060901">포스타입 링크</a>'
        )
        postype_link.setOpenExternalLinks(True)
        postype_link.setStyleSheet(
            "font-family: 'Pretendard', sans-serif; font-size: 12px; font-weight: 700;"
        )
        layout.addWidget(postype_link)

        layout.addSpacing(10)

        # 테스트 결과 라벨
        test_result = QLabel("")
        test_result.setStyleSheet(
            "font-family: 'Pretendard', sans-serif; font-size: 14px; font-weight: 700; color: #666;"
        )
        test_result.setWordWrap(True)
        test_result.setMinimumHeight(25)
        layout.addWidget(test_result)

        layout.addStretch()

        # 버튼
        btn_layout = QHBoxLayout()
        btn_layout.setSpacing(12)

        # 테스트 버튼
        test_btn = QPushButton("테스트")
        test_btn.setStyleSheet("""
            QPushButton { background-color: #B5DEFF; color: white; }
            QPushButton:hover { background-color: #9ED0FF; }
        """)

        # 테스트 결과를 워커 스레드 -> 메인 스레드로 안전하게 마샬링하는 브리지
        # (dialog에 매달아 두어 test_api() 반환 후에도 GC되지 않게 함)
        dialog._api_test_bridge = _ApiTestBridge()

        def _on_api_test_finished(success, message, color):
            # 다이얼로그가 닫혀 파괴된 뒤 도착한 지연 응답 방어
            if sip.isdeleted(dialog):
                return
            test_btn.setEnabled(True)
            test_result.setText(message)
            test_result.setStyleSheet(
                f"font-family: 'Pretendard', sans-serif; font-size: 14px; font-weight: 700; color: {color};"
            )
            # API 키 테스트 성공 시 그 키로 모델 목록도 다시 조회
            if success:
                _fetch_models()

        dialog._api_test_bridge.finished.connect(_on_api_test_finished)

        def test_api():
            test_key = key_input.text().strip()
            original_len = len(test_key)
            # clean_api_key 함수로 모든 비정상 문자 제거
            test_key = clean_api_key(test_key)
            cleaned_len = len(test_key)
            print(
                f"[API 테스트] 원본 길이: {original_len}, 정리 후 길이: {cleaned_len}"
            )

            # 길이가 줄어들었으면 특수문자가 있었던 것
            if original_len != cleaned_len:
                print(f"[API 테스트] 특수문자 제거됨: {original_len - cleaned_len}자")

            if not test_key:
                test_result.setText("❌ API 키를 입력하세요.")
                test_result.setStyleSheet(
                    "font-family: 'Pretendard', sans-serif; font-size: 14px; font-weight: 700; color: #E57373;"
                )
                return

            if len(test_key) < 20:
                test_result.setText(
                    f"❌ API 키 길이 오류 ({len(test_key)}자, 너무 짧음)"
                )
                test_result.setStyleSheet(
                    "font-family: 'Pretendard', sans-serif; font-size: 14px; font-weight: 700; color: #E57373;"
                )
                return

            test_result.setText("⏳ 테스트 중...")
            test_result.setStyleSheet(
                "font-family: 'Pretendard', sans-serif; font-size: 14px; font-weight: 700; color: #666;"
            )
            test_btn.setEnabled(False)

            # 선택된 모델은 UI 스레드에서 미리 읽어둠 (워커 스레드에서 위젯 접근 금지)
            selected_model = model_combo.currentData()
            bridge = dialog._api_test_bridge

            def worker():
                # 실제 대사 생성 요청으로 확인 (자동이면 최신 모델부터 순서대로 시험)
                kind, model, results = "error", None, {}
                try:
                    if selected_model == GEMINI_AUTO_MODEL:
                        model, results = resolve_auto_model(test_key, commit=False)
                        kind = "auto"
                    else:
                        status, _detail = probe_gemini_model(test_key, selected_model)
                        kind = "manual"
                        model = selected_model if status == "ok" else None
                        results = {selected_model: status}
                except Exception as e:
                    print(f"[API 테스트] {type(e).__name__}: {e}")
                    kind, model, results = "error", None, {}

                red, orange, green = "#E57373", "#FF9800", "#5A9C85"
                statuses = set(results.values())
                print(f"[API 테스트] 결과: {kind} {results}")
                if model:
                    if kind == "auto":
                        tested_auto_model["model"] = model
                        msg = f"✅ 정상 작동 (자동 선택: {model}, 대사 생성 확인)"
                    else:
                        msg = f"✅ 정상 작동 ({model}, 대사 생성 확인)"
                    bridge.finished.emit(True, msg, green)
                    return
                if "auth" in statuses:
                    bridge.finished.emit(False, "❌ API 키가 유효하지 않습니다.", red)
                elif "network" in statuses:
                    bridge.finished.emit(
                        False, "❌ 네트워크 오류 - 인터넷 연결을 확인하세요", red
                    )
                elif kind == "manual" and "gone" in statuses:
                    bridge.finished.emit(
                        False,
                        "❌ 선택한 모델은 서비스가 종료됐습니다. '자동'을 선택하세요.",
                        red,
                    )
                elif "quota" in statuses:
                    bridge.finished.emit(
                        False, "⚠️ 요청 한도 초과 (잠시 후 다시 시도)", orange
                    )
                elif "denied" in statuses:
                    bridge.finished.emit(False, "❌ API 키 권한이 없습니다.", red)
                elif "empty" in statuses:
                    bridge.finished.emit(
                        False,
                        "❌ 모델이 빈 응답을 보냈습니다. 다른 모델을 선택하세요.",
                        red,
                    )
                else:
                    bridge.finished.emit(
                        False, "❌ 사용할 수 있는 모델을 찾지 못했습니다.", red
                    )

            threading.Thread(target=worker, daemon=True).start()

        # 자동 모드 테스트에서 확인된 모델 (저장 시 반영)
        tested_auto_model = {"model": None}

        test_btn.clicked.connect(test_api)

        cancel_btn = QPushButton("취소")
        cancel_btn.setStyleSheet("""
            QPushButton { background-color: #E0E0E0; color: #666; }
            QPushButton:hover { background-color: #D0D0D0; }
        """)
        cancel_btn.clicked.connect(dialog.reject)

        save_btn = QPushButton("저장")
        save_btn.clicked.connect(dialog.accept)

        btn_layout.addWidget(test_btn)
        btn_layout.addWidget(cancel_btn)
        btn_layout.addWidget(save_btn)
        layout.addLayout(btn_layout)

        dialog.setLayout(layout)
        make_dialog_scrollable(dialog)

        if dialog.exec() == QDialog.Accepted:
            try:
                new_key = key_input.text().strip()
                # clean_api_key 함수로 모든 비정상 문자 제거
                new_key = clean_api_key(new_key)
                new_ai_enabled = ai_toggle.checked
                new_model = model_combo.currentData()

                # 상태 변경 확인
                key_changed = new_key != self.gemini_api_key
                enabled_changed = new_ai_enabled != self.ai_enabled
                model_changed = new_model != self.gemini_model

                self.gemini_api_key = new_key
                self.ai_enabled = new_ai_enabled
                self.gemini_model = new_model
                self.max_ai_dialogues = max_dialogue_combo.currentData()

                set_gemini_api_key(new_key)
                set_ai_enabled(new_ai_enabled)
                set_gemini_model(new_model)
                if new_model == GEMINI_AUTO_MODEL and tested_auto_model["model"]:
                    # 방금 테스트에서 실제 생성이 확인된 모델을 바로 사용
                    commit_auto_model(tested_auto_model["model"])
                self.save_characters()

                # 버튼 스타일 업데이트
                self.update_api_button_style()

                # AI 활성화되고 키가 있으면 캐시 생성
                if new_ai_enabled and new_key:
                    if key_changed or enabled_changed:
                        # 캐시가 없으면 생성
                        if not ai_cache_mod._ai_dialogues_cache:
                            self.generate_ai_cache()
                            QMessageBox.information(
                                self,
                                "저장 완료",
                                "API 설정이 저장되었습니다.\n대사 생성이 시작됩니다.",
                            )
                        else:
                            QMessageBox.information(
                                self, "저장 완료", "API 설정이 저장되었습니다."
                            )
                    else:
                        QMessageBox.information(
                            self, "저장 완료", "API 설정이 저장되었습니다."
                        )
                elif new_key and not new_ai_enabled:
                    QMessageBox.information(
                        self,
                        "저장 완료",
                        "API 키가 저장되었습니다.\n대사 생성 기능이 비활성화되었습니다.",
                    )
                else:
                    QMessageBox.information(
                        self, "저장 완료", "API 키가 제거되었습니다."
                    )
            except Exception as e:
                import traceback

                print(f"[API 저장 오류] {e}")
                print(traceback.format_exc())
                QMessageBox.warning(self, "오류", f"저장 중 오류 발생:\n{str(e)}")

    def show_ai_character_select_dialog(self):
        """AI 대사 자동생성 캐릭터 선택 다이얼로그"""
        from PyQt5.QtWidgets import QCheckBox, QScrollArea

        if not self.character_data:
            QMessageBox.information(self, "캐릭터 없음", "등록된 캐릭터가 없습니다.")
            return

        dialog = QDialog(self)
        dialog.setWindowTitle("AI 대사 생성 캐릭터 선택")
        dialog.setMinimumSize(350, 400)
        dialog.setMaximumWidth(450)
        dialog.setStyleSheet("""
            QDialog {
                background-color: #E8F5EE;
                font-family: 'Pretendard', 'Apple SD Gothic Neo', '맑은 고딕', sans-serif;
            }
            QLabel {
                color: #5A9C85;
                font-family: 'Pretendard', 'Apple SD Gothic Neo', '맑은 고딕', sans-serif;
            }
            QCheckBox {
                font-size: 13px;
                color: #333;
                spacing: 8px;
                padding: 8px 4px;
            }
            QCheckBox::indicator {
                width: 18px;
                height: 18px;
            }
        """)

        layout = QVBoxLayout()
        layout.setSpacing(12)
        layout.setContentsMargins(25, 25, 25, 25)

        # 타이틀
        title = QLabel("AI 대사 자동생성 캐릭터")
        title.setStyleSheet("font-size: 18px; font-weight: 700; color: #317C75;")
        title.setAlignment(Qt.AlignCenter)
        layout.addWidget(title)

        # 설명
        info = QLabel(
            "선택한 캐릭터만 AI 대사가 자동 생성됩니다.\n대사가 적은 캐릭터가 우선 생성됩니다."
        )
        info.setStyleSheet("font-size: 12px; color: #666; font-weight: 500;")
        info.setWordWrap(True)
        info.setAlignment(Qt.AlignCenter)
        layout.addWidget(info)

        layout.addSpacing(5)

        # 모두 선택/해제 버튼
        select_all_layout = QHBoxLayout()

        select_all_btn = QPushButton("모두 선택")
        select_all_btn.setStyleSheet("""
            QPushButton {
                background-color: #8ECFB5;
                color: white;
                border: none;
                padding: 6px 12px;
                border-radius: 8px;
                font-size: 12px;
                font-weight: 600;
            }
            QPushButton:hover { background-color: #7BC4A8; }
        """)

        deselect_all_btn = QPushButton("모두 해제")
        deselect_all_btn.setStyleSheet("""
            QPushButton {
                background-color: #E0E0E0;
                color: #666;
                border: none;
                padding: 6px 12px;
                border-radius: 8px;
                font-size: 12px;
                font-weight: 600;
            }
            QPushButton:hover { background-color: #D0D0D0; }
        """)

        select_all_layout.addWidget(select_all_btn)
        select_all_layout.addWidget(deselect_all_btn)
        select_all_layout.addStretch()
        layout.addLayout(select_all_layout)

        # 스크롤 영역
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet("""
            QScrollArea {
                border: 1px solid #C5E8D8;
                border-radius: 10px;
                background-color: white;
            }
        """)

        scroll_widget = QWidget()
        scroll_widget.setStyleSheet("background-color: white;")
        scroll_layout = QVBoxLayout(scroll_widget)
        scroll_layout.setSpacing(2)
        scroll_layout.setContentsMargins(10, 10, 10, 10)

        checkboxes = {}

        # 캐릭터별 대사 수 계산 및 정렬
        char_dialogue_counts = []
        for char_id, char_data in self.character_data.items():
            char_name = char_data.get("name", f"캐릭터 {char_id + 1}")
            personality = char_data.get("personality", "")

            # 대사 수 계산
            cache = ai_cache_mod._ai_dialogues_cache.get(char_id, {})
            solo_count = len(cache.get("solo", []))
            interaction_count = sum(
                len(v) for v in cache.get("interaction", {}).values()
            )
            total_count = solo_count + interaction_count

            # 현재 AI 자동생성 활성화 여부
            ai_auto = char_data.get("ai_auto_generate", True)  # 기본값 True

            char_dialogue_counts.append(
                {
                    "char_id": char_id,
                    "name": char_name,
                    "personality": personality,
                    "total_count": total_count,
                    "ai_auto": ai_auto,
                }
            )

        # 대사 수가 적은 순서로 정렬
        char_dialogue_counts.sort(key=lambda x: x["total_count"])

        for item in char_dialogue_counts:
            char_id = item["char_id"]
            char_name = item["name"]
            personality = item["personality"]
            total_count = item["total_count"]
            ai_auto = item["ai_auto"]

            # 체크박스 생성
            cb = QCheckBox()
            cb.setChecked(ai_auto)

            # 성격 유무에 따른 표시
            if personality:
                label_text = f"{char_name} (대사 {total_count}개)"
                cb.setStyleSheet("QCheckBox { color: #333; }")
            else:
                label_text = f"{char_name} (성격 미설정)"
                cb.setStyleSheet("QCheckBox { color: #999; }")

            cb.setText(label_text)
            checkboxes[char_id] = cb
            scroll_layout.addWidget(cb)

        scroll_layout.addStretch()
        scroll.setWidget(scroll_widget)
        layout.addWidget(scroll)

        # 모두 선택/해제 기능
        def select_all():
            for cb in checkboxes.values():
                cb.setChecked(True)

        def deselect_all():
            for cb in checkboxes.values():
                cb.setChecked(False)

        select_all_btn.clicked.connect(select_all)
        deselect_all_btn.clicked.connect(deselect_all)

        # 버튼
        btn_layout = QHBoxLayout()

        cancel_btn = QPushButton("취소")
        cancel_btn.setStyleSheet("""
            QPushButton {
                background-color: #E0E0E0;
                color: #666;
                border: none;
                padding: 10px 20px;
                border-radius: 10px;
                font-weight: 600;
                font-size: 13px;
            }
            QPushButton:hover { background-color: #D0D0D0; }
        """)
        cancel_btn.clicked.connect(dialog.reject)

        save_btn = QPushButton("저장")
        save_btn.setStyleSheet("""
            QPushButton {
                background-color: #8ECFB5;
                color: white;
                border: none;
                padding: 10px 20px;
                border-radius: 10px;
                font-weight: 700;
                font-size: 13px;
            }
            QPushButton:hover { background-color: #7BC4A8; }
        """)
        save_btn.clicked.connect(dialog.accept)

        btn_layout.addWidget(cancel_btn)
        btn_layout.addWidget(save_btn)
        layout.addLayout(btn_layout)

        dialog.setLayout(layout)

        if dialog.exec() == QDialog.Accepted:
            # 설정 저장
            for char_id, cb in checkboxes.items():
                if char_id in self.character_data:
                    self.character_data[char_id]["ai_auto_generate"] = cb.isChecked()

                # CharacterWidget에도 반영
                for char in self.characters:
                    if char.char_id == char_id:
                        char.ai_auto_generate = cb.isChecked()
                        break

            self.save_characters()

            # 활성화된 캐릭터 수 계산
            enabled_count = sum(1 for cb in checkboxes.values() if cb.isChecked())
            total_count = len(checkboxes)

            QMessageBox.information(
                self,
                "저장 완료",
                f"설정이 저장되었습니다.\n\n{enabled_count}/{total_count}개 캐릭터가 AI 대사 자동생성 대상입니다.",
            )

    def close_all(self):
        """모든 캐릭터와 프로그램 종료"""
        self.save_characters()
        for char in self.characters:
            char.close()
        self.close()

    def _set_svg_icon(self, button, svg_data, size):
        """SVG 데이터로 버튼 아이콘 설정 (비율 유지)"""
        from PyQt5.QtSvg import QSvgRenderer

        renderer = QSvgRenderer(svg_data.encode("utf-8"))
        if renderer.isValid():
            # SVG 원본 크기 가져오기
            default_size = renderer.defaultSize()
            orig_w = default_size.width()
            orig_h = default_size.height()

            # 비율 유지하면서 size에 맞게 스케일
            if orig_w >= orig_h:
                scale = size / orig_w
                new_w = size
                new_h = int(orig_h * scale)
            else:
                scale = size / orig_h
                new_h = size
                new_w = int(orig_w * scale)

            pixmap = render_svg_pixmap(svg_data, new_w, new_h)
            if pixmap is not None:
                button.setIcon(QIcon(pixmap))
                button.setIconSize(QSize(new_w, new_h))

    def _set_button_icon(self, button, svg_data, size):
        """버튼에 SVG 아이콘 설정 (비율 유지, 텍스트 유지)"""
        from PyQt5.QtSvg import QSvgRenderer

        renderer = QSvgRenderer(svg_data.encode("utf-8"))
        if renderer.isValid():
            # SVG 원본 크기 가져오기
            default_size = renderer.defaultSize()
            orig_w = default_size.width()
            orig_h = default_size.height()

            # 비율 유지하면서 size에 맞게 스케일
            if orig_w >= orig_h:
                scale = size / orig_w
                new_w = size
                new_h = int(orig_h * scale)
            else:
                scale = size / orig_h
                new_h = size
                new_w = int(orig_w * scale)

            pixmap = render_svg_pixmap(svg_data, new_w, new_h)
            if pixmap is not None:
                button.setIcon(QIcon(pixmap))
                button.setIconSize(QSize(new_w, new_h))

    def show_tutorial(self):
        """튜토리얼 다이얼로그 표시"""
        from PyQt5.QtWidgets import QMessageBox

        msg = QMessageBox(self)
        msg.setWindowTitle("Kiwipet 사용법")
        msg.setText(
            "<b>Kiwipet 사용 가이드</b><br><br>"
            "<b>1. 캐릭터 추가</b><br>"
            "• '캐릭터 추가하기' 버튼으로 이미지를 넣어주세요.<br>"
            "• 캐릭터가 바라보는 방향을 선택하세요.<br><br>"
            "<b>2. 성격 설정</b><br>"
            "• 이름을 설정합니다.<br>"
            "• '캐릭터 대사&amp;성격 설정'에 들어갑니다.<br>"
            "• 기본 대사와 성격을 입력합니다.<br><br>"
            "<b>3. 관계 설정</b><br>"
            "• '캐릭터 간 감정 설정'에서 다른 캐릭터에게 느끼는 감정을 지정합니다.<br>"
            "• 감정에 따라 상호작용이 달라집니다.<br><br>"
            "<b>4. API 활성화</b><br>"
            "• 가이드를 따라 API 키를 발급받아 주세요.<br>"
            "• 키를 입력한 후 활성화하고 잠시간 기다립니다.<br><br>"
            "<b>5. 백업</b><br>"
            "• '캐릭터 백업'으로 모든 캐릭터 데이터를 저장할 수 있습니다."
        )
        msg.setStyleSheet("""
            QMessageBox {
                background-color: #E8F5EE;
            }
            QLabel {
                color: #3D7A5F;
                font-size: 13px;
            }
        """)
        msg.exec()

    def backup_all_characters(self):
        """캐릭터 일괄 백업 다이얼로그"""
        # 캐릭터가 없으면 불러오기 옵션 제공
        if not self.character_data:
            from PyQt5.QtWidgets import QMessageBox

            reply = QMessageBox.question(
                self,
                "캐릭터 백업",
                "백업할 캐릭터가 없습니다.\n\n전체 백업 파일에서 캐릭터를 불러오시겠습니까?",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.Yes,
            )
            if reply == QMessageBox.Yes:
                self._import_all_characters()
            return

        from PyQt5.QtWidgets import QCheckBox
        from PyQt5.QtSvg import QSvgRenderer
        import subprocess

        # 백업 다이얼로그 생성
        dialog = QDialog(self)
        dialog.setWindowFlags(Qt.FramelessWindowHint | Qt.Dialog)
        dialog.setAttribute(Qt.WA_TranslucentBackground)
        dialog.setFixedWidth(340)

        # 메인 컨테이너
        container = QWidget()
        container.setStyleSheet("""
            QWidget#backupContainer {
                background-color: #E8F5EE;
                border-radius: 20px;
                border: 1px solid #9DD4BA;
            }
        """)
        container.setObjectName("backupContainer")

        main_layout = QVBoxLayout(container)
        main_layout.setContentsMargins(20, 16, 20, 20)
        main_layout.setSpacing(12)

        # X 버튼 (오른쪽 상단)
        close_layout = QHBoxLayout()
        close_layout.addStretch()

        close_btn = QPushButton()
        close_btn.setFixedSize(24, 24)
        close_btn.setCursor(Qt.PointingHandCursor)
        close_btn.clicked.connect(dialog.reject)

        close_svg = """<svg width="20" height="20" viewBox="0 0 20 20" fill="none" xmlns="http://www.w3.org/2000/svg">
<path d="M1.25 18.75L18.75 1.25M18.75 18.75L1.25 1.25" stroke="#8ECFB5" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/>
</svg>"""

        renderer = QSvgRenderer(close_svg.encode("utf-8"))
        if renderer.isValid():
            pixmap = QPixmap(20, 20)
            pixmap.fill(Qt.transparent)
            painter = QPainter(pixmap)
            renderer.render(painter)
            painter.end()
            close_btn.setIcon(QIcon(pixmap))
            close_btn.setIconSize(QSize(20, 20))

        close_btn.setStyleSheet(
            "QPushButton { background: transparent; border: none; }"
        )
        close_layout.addWidget(close_btn)
        main_layout.addLayout(close_layout)

        # 타이틀
        title = QLabel("캐릭터 일괄 백업")
        title.setAlignment(Qt.AlignCenter)
        title.setStyleSheet("""
            font-size: 18px;
            font-weight: 700;
            color: #317C75;
            background: transparent;
        """)
        main_layout.addWidget(title)

        # 설명 박스
        desc_box = QWidget()
        desc_box.setStyleSheet("""
            background-color: white;
            border-radius: 12px;
            border: 1px solid #9DD4BA;
        """)
        desc_layout = QVBoxLayout(desc_box)
        desc_layout.setContentsMargins(15, 12, 15, 12)

        desc_text = QLabel(
            "백업할 캐릭터를 선택한 후,\n'캐릭터 백업하기' 버튼으로 내보내주세요.\n\n각 캐릭터가 (이름)_백업 폴더로\n저장됩니다. (이미지+JSON)"
        )
        desc_text.setAlignment(Qt.AlignCenter)
        desc_text.setStyleSheet("""
            font-size: 12px;
            color: #5A9C85;
            background: transparent;
            border: none;
        """)
        desc_layout.addWidget(desc_text)
        main_layout.addWidget(desc_box)

        # 모두 선택 + 내보내기 경로 버튼
        top_btn_layout = QHBoxLayout()

        select_all_cb = QCheckBox("모두 선택")
        select_all_cb.setChecked(True)
        select_all_cb.setStyleSheet("""
            QCheckBox {
                font-size: 13px;
                color: #317C75;
                spacing: 6px;
                background: transparent;
            }
            QCheckBox::indicator {
                width: 16px;
                height: 16px;
                border-radius: 4px;
                border: 2px solid #8ECFB5;
            }
            QCheckBox::indicator:checked {
                background-color: #8ECFB5;
                border: 2px solid #8ECFB5;
            }
        """)
        top_btn_layout.addWidget(select_all_cb)
        top_btn_layout.addStretch()

        export_path_btn = QPushButton("📁 내보내기 경로")
        export_path_btn.setStyleSheet("""
            QPushButton {
                background-color: white;
                color: #317C75;
                border: 1px solid #9DD4BA;
                padding: 6px 12px;
                border-radius: 8px;
                font-size: 12px;
            }
            QPushButton:hover {
                background-color: #F0FAF5;
            }
        """)

        # 내보내기 경로 저장 변수 (설정 파일에서 읽기)
        last_backup = getattr(self, "_last_backup_folder", "")
        self._backup_export_path = last_backup

        def select_export_path():
            from PyQt5.QtWidgets import QFileDialog

            folder = QFileDialog.getExistingDirectory(
                dialog, "내보내기 경로 선택", self._backup_export_path or ""
            )
            if folder:
                self._backup_export_path = folder

        export_path_btn.clicked.connect(select_export_path)
        top_btn_layout.addWidget(export_path_btn)
        main_layout.addLayout(top_btn_layout)

        # 캐릭터 체크박스 목록
        checkbox_container = QWidget()
        checkbox_container.setStyleSheet("""
            background-color: white;
            border-radius: 12px;
            border: 1px solid #9DD4BA;
        """)
        checkbox_layout = QVBoxLayout(checkbox_container)
        checkbox_layout.setContentsMargins(15, 12, 15, 12)
        checkbox_layout.setSpacing(8)

        checkboxes = {}
        for char_id, data in self.character_data.items():
            char_name = data.get("name", f"캐릭터 {char_id + 1}")
            cb = QCheckBox(char_name)
            cb.setChecked(True)
            cb.setStyleSheet("""
                QCheckBox {
                    font-size: 13px;
                    color: #317C75;
                    spacing: 8px;
                    border: none;
                    background: transparent;
                }
                QCheckBox::indicator {
                    width: 16px;
                    height: 16px;
                    border-radius: 4px;
                    border: 2px solid #C5E8D8;
                }
                QCheckBox::indicator:checked {
                    background-color: #8ECFB5;
                    border: 2px solid #8ECFB5;
                }
            """)
            checkboxes[char_id] = cb
            checkbox_layout.addWidget(cb)

        # 모두 선택 체크박스 연동
        def toggle_all(checked):
            for cb in checkboxes.values():
                cb.setChecked(checked)

        select_all_cb.toggled.connect(toggle_all)

        # 개별 체크박스 변경 시 모두 선택 상태 업데이트
        def update_select_all():
            all_checked = all(cb.isChecked() for cb in checkboxes.values())
            select_all_cb.blockSignals(True)
            select_all_cb.setChecked(all_checked)
            select_all_cb.blockSignals(False)

        for cb in checkboxes.values():
            cb.toggled.connect(update_select_all)

        main_layout.addWidget(checkbox_container)

        # 캐릭터 백업하기 버튼
        backup_btn = QPushButton("캐릭터 백업하기")
        backup_btn.setMinimumHeight(42)
        backup_btn.setStyleSheet("""
            QPushButton {
                background-color: #8ECFB5;
                color: white;
                border: none;
                border-radius: 12px;
                font-weight: 700;
                font-size: 14px;
            }
            QPushButton:hover {
                background-color: #7BC4A8;
            }
        """)

        def do_backup():
            selected = [cid for cid, cb in checkboxes.items() if cb.isChecked()]
            if not selected:
                from PyQt5.QtWidgets import QMessageBox

                QMessageBox.warning(dialog, "백업", "백업할 캐릭터를 선택해주세요.")
                return

            dialog.accept()
            self._backup_selected_characters(selected, self._backup_export_path)

        backup_btn.clicked.connect(do_backup)
        main_layout.addWidget(backup_btn)

        # 앱 전체 백업/불러오기 버튼
        app_backup_btn = QPushButton("앱 전체 백업/불러오기")
        app_backup_btn.setMinimumHeight(42)
        app_backup_btn.setCursor(Qt.PointingHandCursor)
        app_backup_btn.setStyleSheet("""
            QPushButton {
                background-color: #E8F5EE;
                color: #5A9C85;
                border: 1px solid #C5E8D8;
                border-radius: 12px;
                font-weight: 700;
                font-size: 14px;
            }
            QPushButton:hover {
                background-color: #D8EBE0;
            }
        """)
        app_backup_btn.clicked.connect(
            lambda: self._show_app_backup_dialog_from_batch(dialog)
        )
        main_layout.addWidget(app_backup_btn)

        # 백업된 경로 열기 버튼
        open_folder_btn = QPushButton("백업된 경로 열기")
        open_folder_btn.setMinimumHeight(42)
        open_folder_btn.setStyleSheet("""
            QPushButton {
                background-color: white;
                color: #5A9C85;
                border: 1px solid #9DD4BA;
                border-radius: 12px;
                font-weight: 700;
                font-size: 14px;
            }
            QPushButton:hover {
                background-color: #F0FAF5;
            }
        """)

        def open_backup_folder():
            # 설정 파일에서 경로 읽기
            backup_path = getattr(self, "_last_backup_folder", "")

            if backup_path and os.path.exists(backup_path):
                try:
                    if sys.platform == "win32":
                        os.startfile(backup_path)
                    elif sys.platform == "darwin":
                        subprocess.run(["open", backup_path])
                    else:
                        subprocess.run(["xdg-open", backup_path])
                except Exception as e:
                    print(f"폴더 열기 실패: {e}")
            else:
                from PyQt5.QtWidgets import QMessageBox

                QMessageBox.information(
                    dialog,
                    "알림",
                    "아직 백업된 폴더가 없습니다.\n먼저 백업을 진행해주세요.",
                )

        open_folder_btn.clicked.connect(open_backup_folder)
        main_layout.addWidget(open_folder_btn)

        # 다이얼로그 레이아웃
        dialog_layout = QVBoxLayout(dialog)
        dialog_layout.setContentsMargins(0, 0, 0, 0)
        dialog_layout.addWidget(container)

        dialog.exec()
        dialog.deleteLater()  # 부모(self) 소유라 exec 후에도 잔존하는 것 방지

    def _backup_selected_characters(self, char_ids, export_path=""):
        """선택된 캐릭터들 백업 (폴더 + 이미지 + JSON 방식)"""
        from PyQt5.QtWidgets import QFileDialog, QMessageBox
        import json
        import shutil
        import re

        # 폴더 선택 (export_path가 없으면 다이얼로그로 선택)
        folder = (
            export_path
            if export_path and os.path.exists(export_path)
            else QFileDialog.getExistingDirectory(self, "백업 저장 위치 선택")
        )
        if not folder:
            return

        try:
            backup_count = 0
            created_folders = []

            # 선택된 캐릭터 각각 폴더로 백업
            for char_id in char_ids:
                if char_id not in self.character_data:
                    continue

                data = self.character_data[char_id]
                char_name = data.get("name", f"캐릭터_{char_id}")

                # 폴더명 생성 (특수문자 제거)
                safe_name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", str(char_name)).strip()[:50].strip()
                if not safe_name:
                    safe_name = f"캐릭터_{char_id}"

                backup_folder = os.path.join(folder, f"{safe_name}_백업")

                # 같은 이름 폴더가 있으면 숫자 붙이기
                counter = 1
                original_folder = backup_folder
                while os.path.exists(backup_folder):
                    backup_folder = f"{original_folder}_{counter}"
                    counter += 1

                os.makedirs(backup_folder, exist_ok=True)
                created_folders.append(backup_folder)

                # 이미지 복사
                image_file = "image.png"
                image_path = data.get("image_path", "")
                if image_path and os.path.exists(image_path):
                    ext = os.path.splitext(image_path)[1] or ".png"
                    image_file = f"image{ext}"
                    shutil.copy2(image_path, os.path.join(backup_folder, image_file))

                # AI 캐시 가져오기
                ai_cache = {}
                if char_id in ai_cache_mod._ai_dialogues_cache:
                    cache = ai_cache_mod._ai_dialogues_cache[char_id]
                    ai_cache = {
                        "solo": cache.get("solo", []),
                        "interaction": cache.get("interaction", {}),
                        "fallback": cache.get("fallback", []),
                        "reference": cache.get("reference", {}),  # 참고용 수동 대사
                    }

                # 백업 데이터 생성 (이미지 파일명만 저장, base64 없음)
                # nicknames와 stories의 키를 char_id에서 char_name으로 변환
                nicknames_by_name = {}
                stories_by_name = {}

                raw_nicknames = data.get("nicknames", {})
                raw_stories = data.get("stories", {})

                for other_id, nickname in raw_nicknames.items():
                    try:
                        other_id_int = (
                            int(other_id) if isinstance(other_id, str) else other_id
                        )
                        if other_id_int in self.character_data:
                            other_name = self.character_data[other_id_int].get(
                                "name", f"캐릭터_{other_id_int}"
                            )
                            nicknames_by_name[other_name] = nickname
                    except Exception:
                        pass

                for other_id, story in raw_stories.items():
                    try:
                        other_id_int = (
                            int(other_id) if isinstance(other_id, str) else other_id
                        )
                        if other_id_int in self.character_data:
                            other_name = self.character_data[other_id_int].get(
                                "name", f"캐릭터_{other_id_int}"
                            )
                            stories_by_name[other_name] = story
                    except Exception:
                        pass

                backup_data = {
                    "version": "3.1",  # 버전 업 (이름 기반 호칭/서사)
                    "backup_type": "single_character",
                    "char_name": char_name,
                    "image_file": image_file,
                    "catchphrase": data.get("catchphrase", ""),
                    "personality": data.get("personality", ""),
                    "background_story": data.get("background_story", ""),
                    "nicknames": nicknames_by_name,  # 이름 기반
                    "stories": stories_by_name,  # 이름 기반
                    "nicknames_by_id": data.get("nicknames", {}),  # 구버전 호환용
                    "stories_by_id": data.get("stories", {}),  # 구버전 호환용
                    "sample_dialogues": data.get("sample_dialogues", []),
                    "dialogues": self.dialogues.get(char_id, {"기본": []}),
                    "ai_cache": ai_cache,
                    "scale": data.get("scale", 100),
                    "bubble_color": data.get("bubble_color", "#A8D5BA"),
                    "bubble_size": data.get("bubble_size", 100),
                    "facing_direction": data.get("facing_direction", "right"),
                    "is_active": data.get("is_active", True),
                }

                # JSON 파일로 저장
                json_path = os.path.join(backup_folder, "data.json")
                with open(json_path, "w", encoding="utf-8") as f:
                    json.dump(backup_data, f, ensure_ascii=False, indent=2)

                backup_count += 1

            # 마지막 백업 폴더 경로 저장 (save_characters가 매 저장마다
            # config를 재구성하므로 인스턴스 속성에도 기억해둬야 유지됨)
            self._last_backup_folder = folder
            try:
                config_data = {}
                if os.path.exists(self.config_file):
                    with open(self.config_file, "r", encoding="utf-8") as f:
                        config_data = json.load(f)
                config_data["last_backup_folder"] = folder
                self._write_config_atomic(config_data)
            except Exception as e:
                print(f"백업 경로 저장 실패: {e}")

            QMessageBox.information(
                self,
                "백업 완료",
                f"백업이 완료되었습니다!\n\n" f"📁 저장 위치: {folder}",
            )

        except Exception as e:
            QMessageBox.warning(
                self, "백업 실패", f"백업 중 오류가 발생했습니다:\n{str(e)}"
            )

    def show_credit_dialog(self):
        """크레딧 다이얼로그 표시"""
        from PyQt5.QtSvg import QSvgRenderer

        dialog = QDialog(self)
        dialog.setWindowFlags(Qt.FramelessWindowHint | Qt.Dialog)
        dialog.setAttribute(Qt.WA_TranslucentBackground)
        dialog.setFixedWidth(371)  # 331 + padding

        # 메인 컨테이너
        container = QWidget()
        container.setStyleSheet("""
            QWidget#creditContainer {
                background-color: white;
                border-radius: 20px;
                border: 1px solid #C5E8D8;
            }
        """)
        container.setObjectName("creditContainer")

        layout = QVBoxLayout(container)
        layout.setContentsMargins(20, 16, 20, 20)
        layout.setSpacing(0)

        # 닫기 버튼 (왼쪽 상단)
        close_btn = QPushButton()
        close_btn.setFixedSize(20, 20)
        close_btn.setCursor(Qt.PointingHandCursor)
        close_btn.clicked.connect(dialog.close)

        # X 아이콘 SVG
        close_svg = """<svg width="20" height="20" viewBox="0 0 20 20" fill="none" xmlns="http://www.w3.org/2000/svg">
<path d="M1.25 18.75L18.75 1.25M18.75 18.75L1.25 1.25" stroke="#8ECFB5" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/>
</svg>"""

        renderer = QSvgRenderer(close_svg.encode("utf-8"))
        if renderer.isValid():
            pixmap = QPixmap(20, 20)
            pixmap.fill(Qt.transparent)
            painter = QPainter(pixmap)
            renderer.render(painter)
            painter.end()
            close_btn.setIcon(QIcon(pixmap))
            close_btn.setIconSize(QSize(20, 20))

        close_btn.setStyleSheet("""
            QPushButton {
                background-color: transparent;
                border: none;
            }
            QPushButton:hover {
                background-color: rgba(142, 207, 181, 0.2);
                border-radius: 4px;
            }
        """)

        # 닫기 버튼 오른쪽 정렬
        close_layout = QHBoxLayout()
        close_layout.setContentsMargins(0, 0, 0, 10)
        close_layout.addStretch()
        close_layout.addWidget(close_btn)
        layout.addLayout(close_layout)

        # Kiwipet 타이틀 로고 (SVG 사용)
        kiwipet_title_svg = """<svg width="150" height="76" viewBox="0 0 150 76" fill="none" xmlns="http://www.w3.org/2000/svg">
<path d="M46.6403 43.9567C47.0397 43.9567 47.347 44.1411 47.5621 44.5098C47.8079 44.8785 47.9308 45.3854 47.9308 46.0306C47.9308 47.2289 47.6389 48.1814 47.0551 48.8881C45.5803 50.6701 44.0901 52.0527 42.5846 53.0359C41.0791 53.9884 39.2971 54.4646 37.2385 54.4646C34.9649 54.4646 33.106 53.804 31.6619 52.4829C30.2179 51.131 28.866 49.0417 27.6063 46.215C26.6845 44.1872 25.9164 42.6816 25.3019 41.6984C24.7181 40.6845 24.1344 39.9779 23.5506 39.5784C22.9668 39.1483 22.2294 38.8871 21.3384 38.7949L20.8314 42.2054C20.1862 46.5991 18.9265 49.7637 17.0523 51.6994C15.2088 53.635 12.6586 54.6029 9.4018 54.6029C7.28179 54.6029 5.39221 54.0959 3.73307 53.082C2.10465 52.0374 0.967833 50.7162 0.322611 49.1185C0.107537 48.5654 0 47.9663 0 47.3211C0 46.3993 0.215074 45.6005 0.645222 44.9246C1.07537 44.2486 1.62842 43.9106 2.30436 43.9106C2.70379 43.9106 3.04176 44.0182 3.31828 44.2332C3.59481 44.4176 3.85597 44.7556 4.10177 45.2472C5.05424 47.0292 5.88381 48.2736 6.59048 48.9802C7.32787 49.6869 8.23426 50.0402 9.30963 50.0402C10.5386 50.0402 11.5833 49.4872 12.4436 48.3811C13.3346 47.2443 13.9644 45.5083 14.3331 43.1732L14.9784 38.7949H14.241C13.5343 38.7949 12.9812 38.5952 12.5818 38.1958C12.1824 37.7964 11.9827 37.2433 11.9827 36.5367C11.9827 35.7378 12.1824 35.108 12.5818 34.6471C13.012 34.1555 13.5343 33.9097 14.1488 33.9097H15.6697C15.8847 32.4042 16.0384 31.3595 16.1305 30.7758L17.5592 20.4061C16.7604 20.314 16.0076 20.2679 15.301 20.2679C12.6894 20.2679 10.7076 20.7287 9.35571 21.6505C8.00382 22.5415 7.32787 23.8319 7.32787 25.5218C7.32787 26.2899 7.40469 26.9198 7.55831 27.4114C7.74266 27.8723 7.9731 28.3946 8.24962 28.9784C8.37252 29.2242 8.43397 29.5007 8.43397 29.8079C8.43397 30.4839 8.11136 31.083 7.46614 31.6053C6.85164 32.0969 6.16033 32.3427 5.39221 32.3427C4.40902 32.3427 3.68698 31.9126 3.22611 31.0523C2.30436 29.4239 1.84349 27.6726 1.84349 25.7983C1.84349 23.8627 2.36581 22.096 3.41046 20.4983C4.48583 18.9006 6.09888 17.6255 8.24962 16.6731C10.4004 15.6899 13.0581 15.1983 16.2227 15.1983C17.6053 15.1983 18.8651 15.2751 20.0019 15.4287C21.1694 15.5823 22.4445 15.8742 23.8271 16.3044C25.3326 16.7652 26.0854 17.6255 26.0854 18.8853C26.0854 20.5751 25.3634 21.42 23.9193 21.42L22.1219 33.8175C25.7167 33.4488 28.6356 31.9126 30.8785 29.2088C33.1521 26.4743 35.0417 22.7719 36.5472 18.1018C36.8237 17.2415 37.2846 16.5809 37.9298 16.12C38.6058 15.6591 39.4507 15.4287 40.4646 15.4287C41.3249 15.4287 41.9855 15.6284 42.4464 16.0278C42.938 16.3965 43.1838 16.9342 43.1838 17.6409C43.1838 17.856 43.1223 18.2093 42.9994 18.7009C41.4632 23.7705 39.2663 27.7955 36.4089 30.7758C33.5515 33.7561 30.433 35.7378 27.0532 36.721C28.2208 36.9975 29.1732 37.4123 29.9106 37.9654C30.6788 38.5184 31.324 39.2097 31.8463 40.0393C32.3686 40.8381 32.9678 41.9596 33.6437 43.4037C34.5962 45.4315 35.4872 46.8756 36.3168 47.7359C37.1463 48.5654 38.1142 48.9802 39.2203 48.9802C40.2035 48.9802 41.1406 48.6576 42.0316 48.0124C42.9226 47.3365 44.0441 46.1996 45.396 44.6019C45.7646 44.1718 46.1794 43.9567 46.6403 43.9567Z" fill="#4FB98F"/>
<path d="M48.8305 29.7158C47.5401 29.7158 46.5723 29.4239 45.927 28.8401C45.2818 28.2256 44.9592 27.3807 44.9592 26.3053C44.9592 25.2299 45.374 24.3389 46.2036 23.6322C47.0639 22.8948 48.1239 22.5261 49.3836 22.5261C50.5204 22.5261 51.4421 22.8027 52.1488 23.3557C52.8555 23.9088 53.2088 24.6922 53.2088 25.7062C53.2088 26.9352 52.8094 27.9184 52.0106 28.6558C51.2117 29.3624 50.1517 29.7158 48.8305 29.7158ZM48.4618 54.4646C46.4647 54.4646 45.0053 53.7579 44.0835 52.3446C43.1925 50.9313 42.747 49.057 42.747 46.722C42.747 45.3393 42.916 43.5727 43.254 41.4219C43.6227 39.2405 44.0835 37.2126 44.6366 35.3384C44.9131 34.3552 45.2818 33.6793 45.7427 33.3106C46.2036 32.9419 46.941 32.7575 47.9549 32.7575C49.5218 32.7575 50.3053 33.2798 50.3053 34.3245C50.3053 35.0926 50.0134 36.8746 49.4297 39.6706C48.6923 43.0503 48.3236 45.3393 48.3236 46.5376C48.3236 47.4594 48.4465 48.166 48.6923 48.6576C48.9381 49.1492 49.3529 49.395 49.9366 49.395C50.4897 49.395 51.181 49.011 52.0106 48.2428C52.8401 47.4747 53.9462 46.2611 55.3288 44.6019C55.6975 44.1718 56.1123 43.9567 56.5732 43.9567C56.9726 43.9567 57.2799 44.1411 57.4949 44.5098C57.7407 44.8785 57.8636 45.3854 57.8636 46.0306C57.8636 47.2596 57.5718 48.2121 56.988 48.8881C53.9462 52.6058 51.1042 54.4646 48.4618 54.4646Z" fill="#4FB98F"/>
<path d="M87.5834 40.2237C87.6756 40.1929 87.8292 40.1776 88.0443 40.1776C88.5052 40.1776 88.8585 40.3312 89.1043 40.6384C89.3501 40.9457 89.473 41.3605 89.473 41.8828C89.473 42.8353 89.2887 43.588 88.92 44.1411C88.5513 44.6634 87.9982 45.0475 87.2608 45.2932C85.8475 45.7541 84.342 45.9846 82.7443 45.9846C81.3924 45.9846 80.1173 45.8002 78.919 45.4315C78.028 46.8756 77.0448 48.3657 75.9694 49.902C74.7404 51.6533 73.6805 52.8516 72.7894 53.4968C71.9291 54.142 70.9459 54.4646 69.8398 54.4646C68.6108 54.4646 67.6737 53.9884 67.0285 53.0359C66.414 52.0834 66.03 50.5165 65.8763 48.335L65.6459 44.9706C64.6934 47.5515 63.8331 49.5179 63.065 50.8698C62.3276 52.2217 61.5749 53.1588 60.8067 53.6811C60.0693 54.2035 59.1937 54.4646 58.1798 54.4646C56.92 54.4646 55.9215 53.973 55.1841 52.9898C54.4774 52.0066 54.0319 50.455 53.8476 48.335C53.4789 44.0335 53.2945 40.2697 53.2945 37.0436V35.4306C53.3252 34.4167 53.6018 33.71 54.1241 33.3106C54.6464 32.9111 55.4299 32.7114 56.4745 32.7114C57.2734 32.7114 57.8572 32.8958 58.2259 33.2645C58.6253 33.6024 58.825 34.1862 58.825 35.0158C58.825 38.5491 59.0401 43.1425 59.4702 48.7959C61.5595 44.4022 63.4798 39.8242 65.2311 35.0619C65.5691 34.1401 65.9685 33.5256 66.4294 33.2184C66.921 32.8804 67.5048 32.7114 68.1807 32.7114C69.0103 32.7114 69.5787 32.8804 69.8859 33.2184C70.2239 33.5564 70.3929 34.1555 70.3929 35.0158C70.3929 38.5491 70.608 43.1425 71.0381 48.7959C72.8816 46.0614 74.2642 43.8799 75.186 42.2515C74.7251 41.3605 74.4947 40.3005 74.4947 39.0715C74.4947 38.0268 74.7251 37.0129 75.186 36.0297C75.6468 35.0465 76.2767 34.2477 77.0755 33.6332C77.8744 33.0187 78.7808 32.7114 79.7947 32.7114C80.6857 32.7114 81.4077 33.034 81.9608 33.6793C82.5138 34.2938 82.7904 35.2001 82.7904 36.3984C82.7904 37.781 82.4217 39.3634 81.6843 41.1454C82.8518 41.0839 84.4034 40.8535 86.3391 40.4541L87.5834 40.2237Z" fill="#4FB98F"/>
<path d="M90.1272 29.7158C88.8368 29.7158 87.869 29.4239 87.2237 28.8401C86.5785 28.2256 86.2559 27.3807 86.2559 26.3053C86.2559 25.2299 86.6707 24.3389 87.5003 23.6322C88.3606 22.8948 89.4206 22.5261 90.6803 22.5261C91.8171 22.5261 92.7389 22.8027 93.4455 23.3557C94.1522 23.9088 94.5055 24.6922 94.5055 25.7062C94.5055 26.9352 94.1061 27.9184 93.3073 28.6558C92.5084 29.3624 91.4484 29.7158 90.1272 29.7158ZM89.7585 54.4646C87.7614 54.4646 86.302 53.7579 85.3802 52.3446C84.4892 50.9313 84.0437 49.057 84.0437 46.722C84.0437 45.3393 84.2127 43.5727 84.5507 41.4219C84.9194 39.2405 85.3803 37.2126 85.9333 35.3384C86.2098 34.3552 86.5785 33.6793 87.0394 33.3106C87.5003 32.9419 88.2377 32.7575 89.2516 32.7575C90.8186 32.7575 91.602 33.2798 91.602 34.3245C91.602 35.0926 91.3101 36.8746 90.7264 39.6706C89.989 43.0503 89.6203 45.3393 89.6203 46.5376C89.6203 47.4594 89.7432 48.166 89.989 48.6576C90.2348 49.1492 90.6496 49.395 91.2333 49.395C91.7864 49.395 92.4777 49.011 93.3073 48.2428C94.1368 47.4747 95.2429 46.2611 96.6255 44.6019C96.9942 44.1718 97.409 43.9567 97.8699 43.9567C98.2693 43.9567 98.5766 44.1411 98.7916 44.5098C99.0374 44.8785 99.1603 45.3854 99.1603 46.0306C99.1603 47.2596 98.8685 48.2121 98.2847 48.8881C95.2429 52.6058 92.4009 54.4646 89.7585 54.4646Z" fill="#4FB98F"/>
<path d="M118.66 43.9567C119.059 43.9567 119.366 44.1411 119.581 44.5098C119.827 44.8785 119.95 45.3854 119.95 46.0306C119.95 47.2596 119.658 48.2121 119.074 48.8881C117.753 50.5165 116.324 51.853 114.788 52.8977C113.283 53.9423 111.562 54.4646 109.626 54.4646C107.998 54.4646 106.677 53.8808 105.663 52.7133C103.912 53.8501 102.084 54.4339 100.179 54.4646C99.7792 60.3945 98.8728 65.3412 97.4594 69.3047C96.0461 73.2989 93.9722 75.2961 91.2377 75.2961C89.5785 75.2961 88.3495 74.6969 87.5507 73.4987C86.7518 72.3004 86.3524 70.6412 86.3524 68.5212C86.3524 65.5102 87.0437 61.9922 88.4263 57.9672C89.8089 53.973 91.9443 49.564 94.8325 44.7402C94.8325 40.2544 94.8017 37.1358 94.7403 35.3845C94.7096 34.4935 95.0629 33.7868 95.8003 33.2645C96.5377 32.7422 97.4594 32.481 98.5655 32.481C99.2107 32.481 99.6716 32.6193 99.9481 32.8958C100.255 33.1416 100.424 33.6485 100.455 34.4167C100.455 35.1848 100.47 35.7532 100.501 36.1219C101.484 34.8929 102.452 34.0172 103.405 33.4949C104.357 32.9419 105.371 32.6653 106.446 32.6653C108.167 32.6653 109.565 33.3566 110.64 34.7393C111.746 36.1219 112.3 37.9347 112.3 40.1776C112.3 41.806 112.038 43.3883 111.516 44.9246C110.994 46.4608 110.272 47.8588 109.35 49.1185C109.995 49.3028 110.533 49.395 110.963 49.395C111.977 49.395 112.945 49.0263 113.866 48.2889C114.788 47.5515 115.971 46.3225 117.415 44.6019C117.784 44.1718 118.199 43.9567 118.66 43.9567ZM100.409 50.0402C101.515 49.7944 102.529 49.1953 103.451 48.2428C104.403 47.2596 105.156 46.0614 105.709 44.648C106.262 43.204 106.539 41.6984 106.539 40.1315C106.539 39.2097 106.354 38.5184 105.986 38.0576C105.617 37.566 105.125 37.3202 104.511 37.3202C103.405 37.3202 102.068 38.4877 100.501 40.8228C100.47 42.1747 100.455 44.1564 100.455 46.768C100.455 48.1814 100.44 49.2721 100.409 50.0402ZM91.6063 70.7795C92.4359 70.7795 93.1272 68.9667 93.6803 65.3412C94.2333 61.7464 94.5867 57.2606 94.7403 51.8837C93.4191 54.9562 92.3745 57.8904 91.6063 60.6864C90.8382 63.4824 90.4542 65.8328 90.4542 67.7378C90.4542 68.7209 90.5771 69.4737 90.8229 69.996C91.0379 70.5183 91.2991 70.7795 91.6063 70.7795Z" fill="#4FB98F"/>
<path d="M135.41 43.9567C135.809 43.9567 136.116 44.1411 136.332 44.5098C136.577 44.8785 136.7 45.3854 136.7 46.0306C136.7 47.2596 136.408 48.2121 135.825 48.8881C134.688 50.2707 133.075 51.5458 130.985 52.7133C128.927 53.8808 126.715 54.4646 124.349 54.4646C121.123 54.4646 118.619 53.589 116.837 51.8376C115.055 50.0863 114.164 47.6898 114.164 44.648C114.164 42.528 114.609 40.5616 115.5 38.7489C116.391 36.9054 117.62 35.4459 119.187 34.3706C120.785 33.2952 122.582 32.7575 124.579 32.7575C126.361 32.7575 127.79 33.2952 128.865 34.3706C129.941 35.4152 130.478 36.8439 130.478 38.6567C130.478 40.7767 129.71 42.6048 128.174 44.1411C126.669 45.6466 124.103 46.8449 120.478 47.7359C121.246 49.1492 122.705 49.8559 124.856 49.8559C126.238 49.8559 127.805 49.3797 129.557 48.4272C131.339 47.444 132.875 46.1689 134.165 44.6019C134.534 44.1718 134.949 43.9567 135.41 43.9567ZM123.796 37.2741C122.659 37.2741 121.691 37.9347 120.892 39.2558C120.124 40.577 119.74 42.1747 119.74 44.0489V44.1411C121.553 43.7109 122.982 43.0657 124.026 42.2054C125.071 41.3451 125.593 40.3466 125.593 39.2097C125.593 38.626 125.424 38.1651 125.086 37.8271C124.779 37.4584 124.349 37.2741 123.796 37.2741Z" fill="#4FB98F"/>
<path d="M139.169 37.1358C139.108 38.672 139.077 39.8703 139.077 40.7306C139.077 42.9428 139.185 44.6788 139.4 45.9385C139.646 47.1675 140.03 48.0585 140.552 48.6115C141.105 49.1339 141.858 49.395 142.81 49.395C143.302 49.395 143.886 49.2414 144.562 48.9341C145.238 48.6269 145.852 48.2275 146.405 47.7359C146.743 47.4286 147.081 47.275 147.419 47.275C147.788 47.275 148.08 47.4901 148.295 47.9202C148.541 48.3196 148.663 48.8112 148.663 49.395C148.663 49.9788 148.541 50.5472 148.295 51.1002C148.08 51.6533 147.742 52.1142 147.281 52.4829C145.683 53.804 143.87 54.4646 141.843 54.4646C138.924 54.4646 136.788 53.251 135.436 50.8237C134.085 48.3657 133.409 45.1704 133.409 41.2376C133.409 39.8857 133.455 38.5184 133.547 37.1358H131.749C130.828 37.1358 130.198 36.9668 129.86 36.6288C129.553 36.2909 129.399 35.7532 129.399 35.0158C129.399 33.2952 130.09 32.4349 131.473 32.4349H134.1C134.622 29.0552 135.421 25.9673 136.496 23.1714C137.572 20.3754 138.862 18.1479 140.368 16.4887C141.904 14.8296 143.548 14 145.299 14C146.59 14 147.603 14.5684 148.341 15.7052C149.078 16.842 149.447 18.2708 149.447 19.9913C149.447 24.7537 147.45 28.9015 143.456 32.4349H148.617C149.109 32.4349 149.462 32.5424 149.677 32.7575C149.892 32.9726 150 33.372 150 33.9558C150 36.0758 148.264 37.1358 144.792 37.1358H139.169ZM144.055 18.4244C143.594 18.4244 143.072 19.0081 142.488 20.1757C141.935 21.3125 141.397 22.9102 140.875 24.9688C140.383 26.9966 139.968 29.2549 139.63 31.7436C141.443 30.1766 142.795 28.4253 143.686 26.4896C144.608 24.5233 145.069 22.7412 145.069 21.1435C145.069 19.3308 144.731 18.4244 144.055 18.4244Z" fill="#4FB98F"/>
</svg>"""

        renderer = QSvgRenderer(kiwipet_title_svg.encode("utf-8"))
        if renderer.isValid():
            # 150x76 비율 유지하며 높이 38로 렌더링 (크레딧에 맞게 축소)
            title_pixmap = QPixmap(150, 76)
            title_pixmap.fill(Qt.transparent)
            painter = QPainter(title_pixmap)
            renderer.render(painter)
            painter.end()

            # 적당한 크기로 스케일
            title_pixmap = title_pixmap.scaledToHeight(38, Qt.SmoothTransformation)

            title_label = QLabel()
            title_label.setPixmap(title_pixmap)
            title_label.setAlignment(Qt.AlignCenter)
            title_label.setContentsMargins(0, 0, 0, 15)
            layout.addWidget(title_label)

        # 크레딧 내용 (각 줄을 개별 라벨로)
        credit_style = """
            QLabel {
                color: #349971;
                font-family: 'Pretendard', 'Apple SD Gothic Neo', '맑은 고딕', sans-serif;
                font-size: 14px;
                font-weight: 700;
                line-height: 19px;
                background: transparent;
                border: none;
            }
        """

        divider_style = """
            QLabel {
                color: #C5E8D8;
                font-size: 14px;
                background: transparent;
                border: none;
            }
        """

        small_gray_style = """
            QLabel {
                color: #cad6d1;
                font-family: 'Pretendard', 'Apple SD Gothic Neo', '맑은 고딕', sans-serif;
                font-size: 11px;
                background: transparent;
                border: none;
            }
        """

        def add_text(text, style=credit_style, margin_top=0, margin_bottom=0):
            label = QLabel(text)
            label.setAlignment(Qt.AlignCenter)
            label.setStyleSheet(style)
            label.setContentsMargins(0, margin_top, 0, margin_bottom)
            layout.addWidget(label)

        def add_divider():
            add_text("—", divider_style, 8, 8)

        # Version & Release
        add_text(f"Version {__version__}")
        add_text("Release 2026.12.13", margin_bottom=0)

        add_divider()

        # Made by
        add_text("made by 키위캣(@kiwwwicat)")

        add_divider()

        # Used Tools
        add_text("Used Tools")
        add_text("Claude")
        add_text("Gemini API")

        add_divider()

        # UI 도움
        add_text("UI 도움")
        add_text("냐하(@nyahyanyahya)")

        add_divider()

        # Special Thanks
        add_text("Special Thanks to")
        add_text("관엽식물(@GWAN5ICK)")

        add_divider()

        # Contact
        add_text("Contact")
        add_text("Twitter(X): @kiwwwicat")
        add_text("Email: kiwwwicat@naver.com")

        add_divider()

        # License & Copyright
        add_text("© 2026 Kiwicat.")
        add_text("This program comes with no warranty.", small_gray_style)
        add_text("You may redistribute it under GNU GPL v3.", small_gray_style)
        add_text(
            "https://www.gnu.org/licenses/gpl-3.0.html",
            small_gray_style,
            margin_bottom=15,
        )

        # 하단 이미지 (kiwicat_kiwipet.svg) - 36x36
        kiwicat1_svg = """<svg width="36" height="36" viewBox="0 0 36 36" fill="none" xmlns="http://www.w3.org/2000/svg">
<path d="M13 5H12V6H13V5Z" fill="#349971"/>
<path d="M24 5H23V6H24V5Z" fill="#349971"/>
<path d="M12 6H11V7H12V6Z" fill="#349971"/>
<path d="M13 6H12V7H13V6Z" fill="#9DD4BA"/>
<path d="M14 6H13V7H14V6Z" fill="#349971"/>
<path d="M23 6H22V7H23V6Z" fill="#349971"/>
<path d="M24 6H23V7H24V6Z" fill="#9DD4BA"/>
<path d="M25 6H24V7H25V6Z" fill="#349971"/>
<path d="M11 7H10V9H11V7Z" fill="#349971"/>
<path d="M12 7H11V8H12V7Z" fill="#9DD4BA"/>
<path d="M13 7H12V8H13V7Z" fill="#E3EBE2"/>
<path d="M14 7H13V8H14V7Z" fill="#9DD4BA"/>
<path d="M15 7H14V8H15V7Z" fill="#349971"/>
<path d="M22 7H21V8H22V7Z" fill="#349971"/>
<path d="M23 7H22V8H23V7Z" fill="#9DD4BA"/>
<path d="M24 7H23V8H24V7Z" fill="#E3EBE2"/>
<path d="M25 7H24V8H25V7Z" fill="#9DD4BA"/>
<path d="M26 7H25V9H26V7Z" fill="#349971"/>
<path d="M15 8H11V9H15V8Z" fill="#1C8C7F"/>
<path d="M21 8H15V9H21V8Z" fill="#349971"/>
<path d="M25 8H21V9H25V8Z" fill="#1C8C7F"/>
<path d="M10 9H9V10H10V9Z" fill="#349971"/>
<path d="M26 9H10V15H26V9Z" fill="#9DD4BA"/>
<path d="M27 9H26V10H27V9Z" fill="#349971"/>
<path d="M9 10H8V11H9V10Z" fill="#349971"/>
<path d="M10 10H9V16H10V10Z" fill="#9DD4BA"/>
<path d="M27 10H26V16H27V10Z" fill="#9DD4BA"/>
<path d="M28 10H27V11H28V10Z" fill="#349971"/>
<path d="M8 11H7V12H8V11Z" fill="#349971"/>
<path d="M9 11H8V26H9V11Z" fill="#9DD4BA"/>
<path d="M28 11H27V26H28V11Z" fill="#9DD4BA"/>
<path d="M29 11H28V12H29V11Z" fill="#349971"/>
<path d="M7 12H6V14H7V12Z" fill="#349971"/>
<path d="M8 12H7V25H8V12Z" fill="#9DD4BA"/>
<path d="M29 12H28V25H29V12Z" fill="#9DD4BA"/>
<path d="M30 12H29V14H30V12Z" fill="#349971"/>
<path d="M6 14H5V24H6V14Z" fill="#349971"/>
<path d="M7 14H6V24H7V14Z" fill="#9DD4BA"/>
<path d="M30 14H29V24H30V14Z" fill="#9DD4BA"/>
<path d="M31 14H30V24H31V14Z" fill="#349971"/>
<path d="M13 15H10V16H13V15Z" fill="#9DD4BA"/>
<path d="M14 15H13V16H14V15Z" fill="#14655B"/>
<path d="M22 15H14V17H22V15Z" fill="#9DD4BA"/>
<path d="M23 15H22V16H23V15Z" fill="#14655B"/>
<path d="M26 15H23V16H26V15Z" fill="#9DD4BA"/>
<path d="M11 16H9V17H11V16Z" fill="#1C8C7F"/>
<path d="M14 16H11V25H14V16Z" fill="#9DD4BA"/>
<path d="M25 16H22V25H25V16Z" fill="#9DD4BA"/>
<path d="M27 16H25V17H27V17Z" fill="#1C8C7F"/>
<path d="M11 17H9V27H11V17Z" fill="#9DD4BA"/>
<path d="M17 17H14V18H17V17Z" fill="#9DD4BA"/>
<path d="M19 17H17V18H19V17Z" fill="#14655B"/>
<path d="M22 17H19V18H22V17Z" fill="#9DD4BA"/>
<path d="M27 17H25V27H27V17Z" fill="#9DD4BA"/>
<path d="M15 18H14V24H15V18Z" fill="#9DD4BA"/>
<path d="M17 18H15V19H17V18Z" fill="#14655B"/>
<path d="M19 18H17V24H19V18Z" fill="#9DD4BA"/>
<path d="M21 18H19V19H21V18Z" fill="#14655B"/>
<path d="M22 18H21V24H22V18Z" fill="#9DD4BA"/>
<path d="M17 19H15V24H17V19Z" fill="#9DD4BA"/>
<path d="M21 19H19V24H21V19Z" fill="#9DD4BA"/>
<path d="M7 24H6V25H7V24Z" fill="#349971"/>
<path d="M22 24H14V29H22V24Z" fill="#E3EBE2"/>
<path d="M30 24H29V25H30V24Z" fill="#349971"/>
<path d="M8 25H7V26H8V25Z" fill="#349971"/>
<path d="M12 25H11V26H12V25Z" fill="#9DD4BA"/>
<path d="M14 25H12V28H14V25Z" fill="#E3EBE2"/>
<path d="M24 25H22V28H24V25Z" fill="#E3EBE2"/>
<path d="M25 25H24V26H25V25Z" fill="#9DD4BA"/>
<path d="M29 25H28V26H29V25Z" fill="#349971"/>
<path d="M9 26H8V27H9V26Z" fill="#349971"/>
<path d="M12 26H11V28H12V26Z" fill="#E3EBE2"/>
<path d="M25 26H24V28H25V26Z" fill="#E3EBE2"/>
<path d="M28 26H27V27H28V26Z" fill="#349971"/>
<path d="M11 27H9V28H11V27Z" fill="#349971"/>
<path d="M27 27H25V28H27V27Z" fill="#349971"/>
<path d="M13 28H11V29H13V28Z" fill="#349971"/>
<path d="M14 28H13V29H14V28Z" fill="#E3EBE2"/>
<path d="M23 28H22V29H23V28Z" fill="#E3EBE2"/>
<path d="M25 28H23V29H25V28Z" fill="#349971"/>
<path d="M23 29H13V30H23V29Z" fill="#349971"/>
</svg>"""

        footer_renderer = QSvgRenderer(kiwicat1_svg.encode("utf-8"))
        if footer_renderer.isValid():
            footer_pixmap = QPixmap(36, 36)
            footer_pixmap.fill(Qt.transparent)
            painter = QPainter(footer_pixmap)
            footer_renderer.render(painter)
            painter.end()

            footer_label = QLabel()
            footer_label.setPixmap(footer_pixmap)
            footer_label.setAlignment(Qt.AlignCenter)
            footer_label.setStyleSheet("background: transparent; border: none;")
            layout.addWidget(footer_label)

        # 다이얼로그 레이아웃
        dialog_layout = QVBoxLayout(dialog)
        dialog_layout.setContentsMargins(0, 0, 0, 0)
        dialog_layout.addWidget(container)

        dialog.exec()
        dialog.deleteLater()  # 부모(self) 소유라 exec 후에도 잔존하는 것 방지

    def dragEnterEvent(self, event):
        """드래그 진입 이벤트 - 이미지 파일만 허용"""
        if event.mimeData().hasUrls():
            for url in event.mimeData().urls():
                file_path = url.toLocalFile()
                if file_path.lower().endswith(
                    (".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp")
                ):
                    event.acceptProposedAction()
                    return
        event.ignore()

    def dropEvent(self, event):
        """드롭 이벤트 - 이미지 파일로 캐릭터 추가"""
        for url in event.mimeData().urls():
            file_path = url.toLocalFile()
            if file_path.lower().endswith(
                (".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp")
            ):
                # 캐릭터 추가
                self.add_character_from_path(file_path)
                event.acceptProposedAction()
                return
        event.ignore()

    def add_character_from_path(self, file_path):
        """파일 경로로 캐릭터 추가 (드래그 앤 드롭용)"""
        try:
            # 방향 선택 다이얼로그
            direction_dialog = DirectionDialog(self)
            if direction_dialog.exec() != QDialog.Accepted:
                return
            direction = direction_dialog.get_direction()

            # 이미지를 temp_images에 고유 파일명으로 복사
            # (원본 경로를 그대로 참조하면 원본 삭제/이동 시 저장에서
            # 캐릭터가 소리 없이 누락됨 - _add_new_character와 동일 처리)
            import uuid
            import shutil

            temp_dir = os.path.join(self.app_dir, "temp_images")
            os.makedirs(temp_dir, exist_ok=True)

            ext = os.path.splitext(file_path)[1]
            unique_filename = f"img_{uuid.uuid4().hex[:8]}{ext}"
            copied_path = os.path.join(temp_dir, unique_filename)
            shutil.copy2(file_path, copied_path)

            # 빈 캐릭터 번호 찾기
            new_char_id = self._next_char_id()

            # 캐릭터 위젯 생성
            char_widget = CharacterWidget(
                copied_path, new_char_id, direction, 100, "#A8D5BA", 100
            )
            self.characters.append(char_widget)
            self._apply_current_monitor_to_char(char_widget, reposition=True)

            # 캐릭터 데이터 저장
            self.character_data[new_char_id] = {
                "name": f"캐릭터 {new_char_id + 1}",
                "scale": 100,
                "bubble_color": "#A8D5BA",
                "bubble_size": 100,
                "facing_direction": direction,
                "image_path": copied_path,
                "is_active": True,
                "personality": "",
                "nicknames": {},
                "stories": {},
                "background_story": "",
                "sample_dialogues": [],
                "catchphrase": "",
                "ai_auto_generate": True,  # AI 자동생성 기본값
            }

            # 대사 초기화
            if new_char_id not in self.dialogues:
                self.dialogues[new_char_id] = {"기본": []}
            char_widget.dialogues = self.dialogues.get(new_char_id, {"기본": []})

            # 카드 생성
            card = CharacterCard(new_char_id, copied_path, is_active=True)
            self._wire_card_signals(card)

            self.scroll_layout.insertWidget(self.scroll_layout.count() - 1, card)

            # char_id_counter 업데이트
            if new_char_id >= self.char_id_counter:
                self.char_id_counter = new_char_id + 1

            # 저장
            self.save_characters()

            print(f"[드래그앤드롭] 캐릭터 {new_char_id} 추가됨: {file_path}")
            QMessageBox.information(self, "성공", "캐릭터가 추가되었습니다!")

        except Exception as e:
            print(f"[오류] 캐릭터 추가 실패: {e}")
            import traceback

            traceback.print_exc()

    def closeEvent(self, event):
        # 복원 후에는 저장하지 않음 (복원된 파일 보호)
        if not getattr(self, "_skip_save_on_close", False):
            self.save_characters()
        self.collision_timer.stop()
        for char in self.characters:
            char.close()
        event.accept()
