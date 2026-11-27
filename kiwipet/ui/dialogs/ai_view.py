import time

from PyQt5.QtWidgets import (
    QDialog,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QWidget,
    QPushButton,
    QLineEdit,
    QComboBox,
    QTextEdit,
    QMessageBox,
)
from PyQt5.QtCore import Qt

from kiwipet.ai import cache as ai_cache_mod


class AIDialogueViewDialog(QDialog):
    """생성된 대사 열람/삭제 다이얼로그"""

    def __init__(self, char_id, char_name, char_names=None, parent=None):
        super().__init__(parent)
        self.char_id = char_id
        self.char_name = char_name
        self.char_names = char_names or {}  # {char_id: name}

        # MainWindow 참조 찾기
        self.main_window = None
        p = self.parent()
        while p:
            if hasattr(p, "dialogues") and hasattr(p, "character_data"):
                self.main_window = p
                break
            p = p.parent()

        self.init_ui()

    def init_ui(self):
        self.setWindowTitle(f"{self.char_name}의 생성된 대사")
        self.setMinimumSize(500, 500)

        self.setStyleSheet("""
            QDialog {
                background-color: #E8F5EE;
                font-family: 'Pretendard', 'Apple SD Gothic Neo', '맑은 고딕', sans-serif;
            }
            QLabel {
                color: #5A9C85;
                font-family: 'Pretendard', 'Apple SD Gothic Neo', '맑은 고딕', sans-serif;
            }
            QPushButton {
                background-color: #8ECFB5;
                color: white;
                border: none;
                padding: 8px 16px;
                border-radius: 10px;
                font-weight: 700;
                font-family: 'Pretendard', 'Apple SD Gothic Neo', '맑은 고딕', sans-serif;
            }
            QPushButton:hover {
                background-color: #7BC4A8;
            }
        """)

        layout = QVBoxLayout()
        layout.setSpacing(10)
        layout.setContentsMargins(20, 20, 20, 20)

        # 타이틀
        title = QLabel(f"{self.char_name}의 생성된 대사 목록")
        title.setStyleSheet(
            "font-family: 'Pretendard', sans-serif; font-size: 18px; font-weight: 700; font-family: 'Pretendard', 'Apple SD Gothic Neo', '맑은 고딕', sans-serif;"
        )
        title.setAlignment(Qt.AlignCenter)
        layout.addWidget(title)

        # 스크롤 영역
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet("""
            QScrollArea {
                border: 1px solid #C5E8D8;
                border-radius: 12px;
                background-color: white;
            }
        """)

        self.scroll_content = QWidget()
        self.scroll_content.setStyleSheet("background-color: white;")
        self.scroll_layout = QVBoxLayout()
        self.scroll_layout.setSpacing(5)
        self.scroll_layout.setContentsMargins(10, 10, 10, 10)

        self.load_dialogues()

        self.scroll_content.setLayout(self.scroll_layout)
        scroll.setWidget(self.scroll_content)
        layout.addWidget(scroll, 1)

        # 버튼 영역
        btn_layout = QHBoxLayout()
        btn_layout.setSpacing(10)

        # 대사 추가 버튼
        add_btn = QPushButton("대사 추가")
        add_btn.clicked.connect(self.add_dialogue)
        add_btn.setStyleSheet("""
            QPushButton {
                background-color: #5A9C85;
                color: white;
                border: none;
                padding: 8px 16px;
                border-radius: 10px;
                font-weight: 700;
            }
            QPushButton:hover {
                background-color: #4A8C75;
            }
        """)
        btn_layout.addWidget(add_btn)

        # 닫기 버튼
        close_btn = QPushButton("닫기")
        close_btn.clicked.connect(self.accept)
        btn_layout.addWidget(close_btn)

        layout.addLayout(btn_layout)

        self.setLayout(layout)

    def load_dialogues(self):
        """대사 목록 로드"""
        # 기존 위젯 제거
        while self.scroll_layout.count():
            item = self.scroll_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
            elif item.layout():
                self.clear_layout(item.layout())

        cache = ai_cache_mod._ai_dialogues_cache.get(self.char_id, {})

        if not cache:
            empty_label = QLabel("생성된 대사가 없습니다.")
            empty_label.setStyleSheet(
                "color: #888; font-style: italic; font-weight: 700; padding: 20px;"
            )
            empty_label.setAlignment(Qt.AlignCenter)
            self.scroll_layout.addWidget(empty_label)
            self.scroll_layout.addStretch()
            return

        # 기본 대사 (solo + fallback 합침)
        solo = cache.get("solo", [])
        fallback = cache.get("fallback", [])
        basic_dialogues = solo + fallback
        if basic_dialogues:
            self.add_section("기본 대사", basic_dialogues, "solo")

        # 상호작용 대사 (캐릭터별로 분리)
        interaction = cache.get("interaction", {})
        if interaction and isinstance(interaction, dict):
            for other_key, dialogues in interaction.items():
                if isinstance(dialogues, list) and dialogues:
                    # 키에 따라 섹션 타이틀 결정
                    if other_key == "default":
                        section_title = "상호작용 대사 (일반)"
                    else:
                        # 캐릭터 이름이 키인 경우 (새 형식)
                        # 또는 캐릭터 ID가 키인 경우 (구 형식)
                        try:
                            other_char_id = int(other_key)
                            other_name = self.char_names.get(
                                other_char_id, f"캐릭터 {other_char_id + 1}"
                            )
                        except (ValueError, TypeError):
                            # 숫자가 아니면 캐릭터 이름으로 간주
                            other_name = str(other_key)
                        section_title = f"↔ {other_name}"

                    self.add_section(
                        section_title, dialogues, f"interaction_{other_key}"
                    )

        self.scroll_layout.addStretch()

    def add_section(self, title, dialogues, section_key):
        """섹션 추가"""
        # 섹션 헤더
        header = QLabel(f"▸ {title} ({len(dialogues)}개)")
        header.setStyleSheet(
            "font-family: 'Pretendard', sans-serif; font-size: 14px; font-weight: 700; font-family: 'Pretendard', 'Apple SD Gothic Neo', '맑은 고딕', sans-serif; color: #5A9C85; margin-top: 10px;"
        )
        self.scroll_layout.addWidget(header)

        # 대사 목록
        for i, dialogue in enumerate(dialogues):
            row = QHBoxLayout()
            row.setSpacing(5)

            # 대사 텍스트 (인라인 편집 가능)
            text_edit = QLineEdit(dialogue)
            text_edit.setStyleSheet("""
                QLineEdit {
                    background-color: #F5F5F5;
                    padding: 8px 12px;
                    border-radius: 10px;
                    color: #333;
                    font-size: 13px;
                    font-weight: 700;
                    border: 1px solid transparent;
                }
                QLineEdit:focus {
                    background-color: white;
                    border: 1px solid #8ECFB5;
                }
            """)
            # 포커스 잃으면 자동 저장
            text_edit.editingFinished.connect(
                lambda s=section_key, idx=i, edit=text_edit: self.save_dialogue_inline(
                    s, idx, edit
                )
            )
            row.addWidget(text_edit, 1)

            # 삭제 버튼
            del_btn = QPushButton("✕")
            del_btn.setFixedSize(28, 28)
            del_btn.setStyleSheet("""
                QPushButton {
                    background-color: #FFB5BA;
                    color: white;
                    font-size: 13px;
                    font-weight: 700;
                    padding: 0px;
                    border-radius: 10px;
                }
                QPushButton:hover {
                    background-color: #FFA5AB;
                }
            """)
            del_btn.clicked.connect(
                lambda checked, s=section_key, idx=i: self.delete_dialogue(s, idx)
            )
            row.addWidget(del_btn)

            self.scroll_layout.addLayout(row)

    def add_dialogue(self):
        """대사 수동 추가 - 종류 선택 다이얼로그"""
        # 대사 추가 다이얼로그
        add_dialog = QDialog(self)
        add_dialog.setWindowTitle("대사 추가")
        add_dialog.setFixedWidth(400)
        add_dialog.setStyleSheet("""
            QDialog {
                background-color: #E8F5EE;
            }
            QLabel {
                color: #5A9C85;
                font-weight: 700;
            }
            QComboBox {
                background-color: white;
                border: 1px solid #C5E8D8;
                border-radius: 8px;
                padding: 8px 12px;
                font-size: 13px;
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
            QTextEdit {
                background-color: white;
                border: 1px solid #C5E8D8;
                border-radius: 8px;
                padding: 8px;
                font-size: 13px;
            }
            QTextEdit:focus {
                border-color: #8ECFB5;
            }
        """)

        layout = QVBoxLayout(add_dialog)
        layout.setSpacing(12)
        layout.setContentsMargins(20, 20, 20, 20)

        # 대사 종류 선택
        type_label = QLabel("대사 종류")
        layout.addWidget(type_label)

        type_combo = QComboBox()
        type_combo.addItem("기본 대사", "solo")

        # 다른 캐릭터 목록 추가
        if self.char_names:
            for other_id, other_name in self.char_names.items():
                if other_id != self.char_id:
                    type_combo.addItem(f"↔ {other_name}", f"interaction_{other_id}")

        layout.addWidget(type_combo)

        # 대사 입력
        text_label = QLabel("대사 내용")
        layout.addWidget(text_label)

        text_edit = QTextEdit()
        text_edit.setPlaceholderText("대사를 입력하세요...")
        text_edit.setMinimumHeight(100)
        text_edit.setMaximumHeight(150)
        layout.addWidget(text_edit)

        # 버튼
        btn_layout = QHBoxLayout()
        btn_layout.setSpacing(10)

        cancel_btn = QPushButton("취소")
        cancel_btn.setStyleSheet("""
            QPushButton {
                background-color: #E0E0E0;
                color: #666;
                border: none;
                padding: 10px 20px;
                border-radius: 8px;
                font-weight: 700;
            }
            QPushButton:hover {
                background-color: #D0D0D0;
            }
        """)
        cancel_btn.clicked.connect(add_dialog.reject)
        btn_layout.addWidget(cancel_btn)

        save_btn = QPushButton("추가")
        save_btn.setStyleSheet("""
            QPushButton {
                background-color: #5A9C85;
                color: white;
                border: none;
                padding: 10px 20px;
                border-radius: 8px;
                font-weight: 700;
            }
            QPushButton:hover {
                background-color: #4A8C75;
            }
        """)
        btn_layout.addWidget(save_btn)

        layout.addLayout(btn_layout)

        def do_save():
            text = text_edit.toPlainText().strip()
            if not text:
                QMessageBox.warning(
                    add_dialog, "입력 필요", "대사 내용을 입력해주세요."
                )
                return

            dialogue_type = type_combo.currentData()

            # MainWindow의 dialogues에 추가 (수동 대사 목록, 'char_X' 형식)
            if self.main_window:
                if self.char_id not in self.main_window.dialogues:
                    self.main_window.dialogues[self.char_id] = {"기본": []}

                char_dialogues = self.main_window.dialogues[self.char_id]

                if dialogue_type == "solo":
                    # 기본 대사에 추가
                    if "기본" not in char_dialogues:
                        char_dialogues["기본"] = []
                    char_dialogues["기본"].append(text)
                elif dialogue_type.startswith("interaction_"):
                    # 상호작용 대사에 추가 - 'char_X' 형식으로 저장
                    other_id = dialogue_type.replace("interaction_", "")
                    try:
                        other_id_int = int(other_id)
                        other_key = f"char_{other_id_int}"
                    except ValueError:
                        other_key = other_id

                    if other_key not in char_dialogues:
                        char_dialogues[other_key] = []
                    char_dialogues[other_key].append(text)

                # CharacterWidget의 dialogues도 동기화
                for char in self.main_window.characters:
                    if char.char_id == self.char_id:
                        char.dialogues = char_dialogues.copy()
                        break

            # AI 캐시에도 추가 (호환성 유지 + 대사 표시용)
            # AI 캐시는 int 키 사용

            with ai_cache_mod._cache_lock:  # 워커 생성 스레드와의 경합 방지
                if self.char_id not in ai_cache_mod._ai_dialogues_cache:
                    ai_cache_mod._ai_dialogues_cache[self.char_id] = {
                        "solo": [],
                        "interaction": {},
                        "fallback": [],
                        "generated_at": time.time(),
                    }

                cache = ai_cache_mod._ai_dialogues_cache[self.char_id]

                if dialogue_type == "solo":
                    if "solo" not in cache:
                        cache["solo"] = []
                    cache["solo"].append(text)
                elif dialogue_type.startswith("interaction_"):
                    other_key = dialogue_type.replace("interaction_", "")
                    try:
                        other_key = int(other_key)
                    except ValueError:
                        pass

                    if "interaction" not in cache:
                        cache["interaction"] = {}
                    if other_key not in cache["interaction"]:
                        cache["interaction"][other_key] = []
                    cache["interaction"][other_key].append(text)

                cache["generated_at"] = time.time()

            # 목록 새로고침
            self.load_dialogues()

            # 메인 윈도우에서 저장 호출
            # (parent()는 PersonalityDialog라 save_characters가 없음)
            if self.main_window:
                self.main_window.save_characters()

            add_dialog.accept()

        save_btn.clicked.connect(do_save)

        add_dialog.exec()

    def delete_dialogue(self, section_key, index):
        """대사 삭제"""
        with ai_cache_mod._cache_lock:  # 워커 생성 스레드와의 경합 방지
            cache = ai_cache_mod._ai_dialogues_cache.get(self.char_id, {})

            if section_key.startswith("interaction_"):
                # 상호작용 대사 (interaction_default, interaction_0 등)
                other_id_str = section_key.replace("interaction_", "")
                interaction = cache.get("interaction", {})

                # 키 매칭 시도 (문자열 → int 변환)
                actual_key = None
                if other_id_str == "default":
                    actual_key = "default"
                else:
                    try:
                        int_key = int(other_id_str)
                        if int_key in interaction:
                            actual_key = int_key
                        elif other_id_str in interaction:
                            actual_key = other_id_str
                    except ValueError:
                        if other_id_str in interaction:
                            actual_key = other_id_str

                if actual_key is not None and actual_key in interaction:
                    dialogues = interaction[actual_key]
                    if isinstance(dialogues, list) and 0 <= index < len(dialogues):
                        dialogues.pop(index)
                        print(
                            f"[대사 삭제] char_id={self.char_id}, key={actual_key}, index={index}"
                        )
            elif section_key == "solo":
                # 기본 대사 (solo + fallback)
                solo = cache.get("solo", [])
                fallback = cache.get("fallback", [])

                if index < len(solo):
                    solo.pop(index)
                else:
                    fallback_idx = index - len(solo)
                    if 0 <= fallback_idx < len(fallback):
                        fallback.pop(fallback_idx)
            else:
                # 그 외
                dialogues = cache.get(section_key, [])
                if isinstance(dialogues, list) and 0 <= index < len(dialogues):
                    dialogues.pop(index)

        # UI 새로고침
        self.load_dialogues()

    def save_dialogue_inline(self, section_key, index, line_edit):
        """인라인 편집 저장 (포커스 잃으면 자동 저장)"""
        new_text = line_edit.text().strip()
        if not new_text:
            return

        with ai_cache_mod._cache_lock:  # 워커 생성 스레드와의 경합 방지
            cache = ai_cache_mod._ai_dialogues_cache.get(self.char_id, {})

            if section_key.startswith("interaction_"):
                # 상호작용 대사 (interaction_default, interaction_0 등)
                other_id_str = section_key.replace("interaction_", "")
                interaction = cache.get("interaction", {})

                # 키 매칭 시도 (문자열 → int 변환)
                actual_key = None
                if other_id_str == "default":
                    actual_key = "default"
                else:
                    try:
                        int_key = int(other_id_str)
                        if int_key in interaction:
                            actual_key = int_key
                        elif other_id_str in interaction:
                            actual_key = other_id_str
                    except ValueError:
                        if other_id_str in interaction:
                            actual_key = other_id_str

                if actual_key is not None and actual_key in interaction:
                    dialogues = interaction[actual_key]
                    if isinstance(dialogues, list) and 0 <= index < len(dialogues):
                        dialogues[index] = new_text
                        print(
                            f"[대사 수정] char_id={self.char_id}, key={actual_key}, index={index}, text={new_text}"
                        )
            elif section_key == "solo":
                # 기본 대사 (solo + fallback)
                solo = cache.get("solo", [])
                fallback = cache.get("fallback", [])

                if index < len(solo):
                    solo[index] = new_text
                else:
                    fallback_idx = index - len(solo)
                    if 0 <= fallback_idx < len(fallback):
                        fallback[fallback_idx] = new_text
            else:
                # 그 외
                dialogues = cache.get(section_key, [])
                if isinstance(dialogues, list) and 0 <= index < len(dialogues):
                    dialogues[index] = new_text

    def clear_layout(self, layout):
        """레이아웃 내부 위젯 모두 제거"""
        while layout.count():
            item = layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
            elif item.layout():
                self.clear_layout(item.layout())
