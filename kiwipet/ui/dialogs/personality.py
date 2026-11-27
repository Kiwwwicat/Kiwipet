from PyQt5.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QTextEdit,
    QPushButton,
    QScrollArea,
)
from PyQt5.QtCore import Qt

from kiwipet.ai import cache as ai_cache_mod
from kiwipet.ui.dialogs.ai_view import AIDialogueViewDialog
from kiwipet.ui.dialogs.base import BaseFramelessDialog


class PersonalityDialog(BaseFramelessDialog):
    """캐릭터 성격 설정 다이얼로그 (대사 + AI 성격 + 서사 통합)"""

    def __init__(
        self,
        char_id,
        char_name,
        all_characters,
        current_personality,
        current_nicknames,
        current_dialogues,
        current_stories=None,
        current_background_story="",
        parent=None,
    ):
        super().__init__(parent)
        self.char_id = char_id
        self.char_name = char_name
        self.all_characters = all_characters  # {char_id: name}
        self.personality = current_personality
        self.background_story = current_background_story  # 캐릭터 배경 스토리
        self.nicknames = current_nicknames.copy() if current_nicknames else {}
        self.dialogues = current_dialogues.copy() if current_dialogues else ["", "", ""]
        self.stories = current_stories.copy() if current_stories else {}
        self.nickname_edits = {}
        self.story_edits = {}
        self.dialogue_edits = []
        self.init_ui()

    def init_ui(self):
        self.setWindowTitle(f"{self.char_name}의 대사&성격")

        # 메인 컨테이너 (흰색 배경, 테두리)
        self.container = self._build_container(
            min_size=(500, 700),
            object_name="mainContainer",
            style="""
            #mainContainer {
                background-color: white;
                border-radius: 20px;
                border: 1px solid #9DD4BA;
            }
            QLabel {
                color: #5A9C85;
                font-family: 'Pretendard', 'Apple SD Gothic Neo', '맑은 고딕', sans-serif;
                background: transparent;
            }
            QLineEdit, QTextEdit {
                background-color: white;
                border: 1px solid #9DD4BA;
                border-radius: 12px;
                padding: 10px 12px;
                font-family: 'Pretendard', 'Apple SD Gothic Neo', '맑은 고딕', sans-serif;
                color: #317C75;
            }
            QLineEdit::placeholder, QTextEdit::placeholder {
                color: #9DD4BA;
            }
            QLineEdit:focus, QTextEdit:focus {
                border: 2px solid #8ECFB5;
            }
            QPushButton {
                background-color: #8ECFB5;
                color: white;
                border: none;
                padding: 12px 24px;
                border-radius: 12px;
                font-weight: 700;
                font-family: 'Pretendard', 'Apple SD Gothic Neo', '맑은 고딕', sans-serif;
            }
            QPushButton:hover {
                background-color: #7BC4A8;
            }
            QScrollArea {
                border: none;
                background-color: transparent;
            }
            QScrollBar:vertical {
                background: transparent;
                width: 8px;
                margin: 0;
            }
            QScrollBar::handle:vertical {
                background: #C5E8D8;
                border-radius: 4px;
                min-height: 30px;
            }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
                height: 0;
            }
        """,
        )

        # 메인 레이아웃 (컨테이너용)
        main_layout = QVBoxLayout(self.container)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        # === 헤더 (타이틀 + X버튼) ===
        header_widget = QWidget()
        header_widget.setStyleSheet("background-color: transparent;")
        header_layout = QHBoxLayout(header_widget)
        header_layout.setContentsMargins(25, 20, 20, 10)

        header_layout.addStretch()

        # 타이틀
        title = QLabel(f"{self.char_name}의 대사&성격")
        title.setStyleSheet("""
            font-size: 20px;
            font-weight: 700;
            color: #317C75;
            background: transparent;
        """)
        title.setAlignment(Qt.AlignCenter)
        header_layout.addWidget(title)

        header_layout.addStretch()

        # X 버튼 (크레딧과 동일한 SVG)
        close_btn = self._create_close_button(size=24, hover=True)
        header_layout.addWidget(close_btn)

        main_layout.addWidget(header_widget)

        # 스크롤 영역
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet(
            "QScrollArea { border: none; background-color: transparent; }"
        )

        content = QWidget()
        content.setStyleSheet("background-color: transparent;")
        layout = QVBoxLayout(content)
        layout.setSpacing(8)
        layout.setContentsMargins(25, 10, 25, 25)

        # === 기본 대사 섹션 ===
        dialogue_label = QLabel("기본 대사")
        dialogue_label.setStyleSheet("""
            font-size: 15px;
            font-weight: 700;
            color: #317C75;
            margin-top: 5px;
        """)
        layout.addWidget(dialogue_label)

        dialogue_info = QLabel(
            "입력해주신 대사를 기반으로 캐릭터의 말투를 파악합니다.(수동 입력 필요)"
        )
        dialogue_info.setStyleSheet(
            "font-size: 12px; font-weight: 700; color: #5A9C85;"
        )
        layout.addWidget(dialogue_info)

        # 대사 입력 (3개)
        for i in range(3):
            edit = QLineEdit()
            edit.setPlaceholderText(f"대사 {i+1}")
            edit.setMinimumHeight(40)
            if i < len(self.dialogues):
                text = self.dialogues[i]
                if text and text != "(선택)":
                    edit.setText(text)
            self.dialogue_edits.append(edit)
            layout.addWidget(edit)

        # === 성격 섹션 ===
        ai_label = QLabel("성격")
        ai_label.setStyleSheet("""
            font-size: 15px;
            font-weight: 700;
            color: #317C75;
            margin-top: 12px;
        """)
        layout.addWidget(ai_label)

        ai_info = QLabel(
            "성격에 대해서 설명을 입력하면 캐릭터에 맞는 대사가 자동 생성됩니다."
        )
        ai_info.setStyleSheet("font-size: 12px; font-weight: 700; color: #5A9C85;")
        layout.addWidget(ai_info)

        self.personality_edit = QTextEdit()
        self.personality_edit.setPlaceholderText("대사 1")
        self.personality_edit.setText(self.personality)
        self.personality_edit.setFixedHeight(100)
        layout.addWidget(self.personality_edit)

        # === 배경 스토리 섹션 ===
        story_label = QLabel("배경 스토리(선택)")
        story_label.setStyleSheet("""
            font-size: 15px;
            font-weight: 700;
            color: #317C75;
            margin-top: 12px;
        """)
        layout.addWidget(story_label)

        story_info = QLabel("캐릭터의 배경이나 이야기를 입력하면 대사에 반영됩니다.")
        story_info.setStyleSheet("font-size: 12px; font-weight: 700; color: #5A9C85;")
        layout.addWidget(story_info)

        self.background_story_edit = QTextEdit()
        self.background_story_edit.setPlaceholderText(
            "예: 요리사를 꿈꾸는 학생, 비 오는 날을 좋아함"
        )
        self.background_story_edit.setText(self.background_story)
        self.background_story_edit.setFixedHeight(70)
        layout.addWidget(self.background_story_edit)

        # === 호칭 & 서사 섹션 ===
        other_chars = [
            (cid, name)
            for cid, name in self.all_characters.items()
            if cid != self.char_id
        ]

        if other_chars:
            nickname_section_label = QLabel("다른 캐릭터와의 호칭과 서사")
            nickname_section_label.setStyleSheet("""
                font-size: 15px;
                font-weight: 700;
                color: #317C75;
                margin-top: 12px;
            """)
            layout.addWidget(nickname_section_label)

            nickname_info = QLabel("호칭은 쉼표(,)로 구분하여 여러 개 입력 가능합니다.")
            nickname_info.setStyleSheet(
                "font-size: 12px; font-weight: 700; color: #5A9C85;"
            )
            layout.addWidget(nickname_info)

            for other_id, other_name in other_chars:
                # 캐릭터 이름 라벨
                char_header = QLabel(
                    f"캐릭터이름{other_id + 1}"
                    if other_name == f"캐릭터 {other_id + 1}"
                    else other_name
                )
                char_header.setStyleSheet("""
                    font-size: 13px;
                    font-weight: 700;
                    color: #317C75;
                    margin-top: 10px;
                """)
                layout.addWidget(char_header)

                # 호칭 입력
                nickname_row = QHBoxLayout()
                nickname_row.setSpacing(10)
                nickname_label_small = QLabel("호칭:")
                nickname_label_small.setFixedWidth(35)
                nickname_label_small.setStyleSheet(
                    "font-size: 13px; font-weight: 700; color: #5A9C85;"
                )
                nickname_row.addWidget(nickname_label_small)

                nickname_edit = QLineEdit()
                nickname_edit.setMinimumHeight(38)
                nickname_edit.setText(self.nicknames.get(other_id, ""))
                self.nickname_edits[other_id] = nickname_edit
                nickname_row.addWidget(nickname_edit)
                layout.addLayout(nickname_row)

                # 서사 입력 (선택)
                story_row = QHBoxLayout()
                story_row.setSpacing(10)
                story_label_small = QLabel("서사:")
                story_label_small.setFixedWidth(35)
                story_label_small.setStyleSheet(
                    "font-size: 13px; font-weight: 700; color: #5A9C85;"
                )
                story_row.addWidget(story_label_small)

                story_edit = QLineEdit()
                story_edit.setMinimumHeight(38)
                story_edit.setText(self.stories.get(other_id, ""))
                self.story_edits[other_id] = story_edit
                story_row.addWidget(story_edit)
                layout.addLayout(story_row)

        # === 대사 열람/초기화 버튼 (스크롤 내부 하단) ===
        layout.addSpacing(20)

        manage_btn_layout = QHBoxLayout()
        manage_btn_layout.setSpacing(10)

        view_btn = QPushButton("생성된 대사 열람")
        view_btn.setStyleSheet("""
            QPushButton {
                background-color: #C5E8D8;
                color: #317C75;
                font-weight: 700;
                padding: 10px 16px;
                border-radius: 12px;
                font-size: 13px;
            }
            QPushButton:hover { background-color: #B5DBC8; }
        """)
        view_btn.clicked.connect(self.view_ai_dialogues)
        manage_btn_layout.addWidget(view_btn)

        reset_btn = QPushButton("대사 초기화")
        reset_btn.setStyleSheet("""
            QPushButton {
                background-color: #FFD4D4;
                color: #D35F5F;
                font-weight: 700;
                padding: 10px 16px;
                border-radius: 12px;
                font-size: 13px;
            }
            QPushButton:hover { background-color: #FFC4C4; }
        """)
        reset_btn.clicked.connect(self.reset_ai_dialogues)
        manage_btn_layout.addWidget(reset_btn)

        layout.addLayout(manage_btn_layout)

        layout.addStretch()

        scroll.setWidget(content)
        scroll.viewport().setStyleSheet("background-color: transparent;")
        main_layout.addWidget(scroll)

        # === 하단 버튼 영역 (창 닫기 / 저장하기만) ===
        btn_container = QWidget()
        btn_container.setStyleSheet("background-color: transparent;")
        btn_main_layout = QVBoxLayout(btn_container)
        btn_main_layout.setContentsMargins(25, 10, 25, 20)
        btn_main_layout.setSpacing(10)

        # 창 닫기 / 저장하기 버튼
        action_btn_layout = QHBoxLayout()
        action_btn_layout.setSpacing(10)

        cancel_btn = QPushButton("창 닫기")
        cancel_btn.setStyleSheet("""
            QPushButton {
                background-color: #E8F5F0;
                color: #5A9C85;
                border: 1px solid #C5E8D8;
                font-weight: 700;
                padding: 14px 24px;
            }
            QPushButton:hover { background-color: #D8EBE4; }
        """)
        cancel_btn.clicked.connect(self.reject)

        save_btn = QPushButton("저장하기")
        save_btn.setStyleSheet("""
            QPushButton {
                background-color: #5A9C85;
                color: white;
                font-weight: 700;
                padding: 14px 24px;
            }
            QPushButton:hover { background-color: #4A8C75; }
        """)
        save_btn.clicked.connect(self.accept)

        action_btn_layout.addWidget(cancel_btn)
        action_btn_layout.addWidget(save_btn)
        btn_main_layout.addLayout(action_btn_layout)

        main_layout.addWidget(btn_container)

    def reset_ai_dialogues(self):
        """AI 대사 캐시 초기화"""
        from PyQt5.QtWidgets import QMessageBox

        # 확인 다이얼로그
        reply = QMessageBox.question(
            self,
            "생성된 대사 초기화",
            f"정말 {self.char_name}의 생성된 대사를 초기화하시겠습니까?\n이 작업은 되돌릴 수 없습니다.",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )

        if reply == QMessageBox.Yes:
            # 백그라운드 생성 스레드와의 경합 방지 (워커도 같은 락 사용)
            with ai_cache_mod._cache_lock:
                if self.char_id in ai_cache_mod._ai_dialogues_cache:
                    del ai_cache_mod._ai_dialogues_cache[self.char_id]

            QMessageBox.information(
                self,
                "초기화 완료",
                f"{self.char_name}의 생성된 대사가 초기화되었습니다.",
            )

    def view_ai_dialogues(self):
        """생성된 대사 열람 다이얼로그 열기"""
        dialog = AIDialogueViewDialog(
            self.char_id, self.char_name, self.all_characters, self
        )
        dialog.exec()
        dialog.deleteLater()  # 부모 소유라 exec 후에도 잔존하는 것 방지

    def get_personality(self):
        return self.personality_edit.toPlainText().strip()

    def get_background_story(self):
        return self.background_story_edit.toPlainText().strip()

    def get_nicknames(self):
        result = {}
        for char_id, edit in self.nickname_edits.items():
            nickname = edit.text().strip()
            if nickname:
                result[char_id] = nickname
        return result

    def get_stories(self):
        result = {}
        for char_id, edit in self.story_edits.items():
            story = edit.text().strip()
            if story:
                result[char_id] = story
        return result

    def get_dialogues(self):
        result = []
        for edit in self.dialogue_edits:
            text = edit.text().strip()
            result.append(text if text else "")
        # 편집칸은 3개뿐이므로, 열람창 등에서 추가된 4번째 이후의
        # 기본 대사는 그대로 보존 (저장 시 잘려나가던 문제 방지)
        result.extend(self.dialogues[3:])
        return result
