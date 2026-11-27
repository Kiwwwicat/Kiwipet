from PyQt5.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QComboBox,
)
from PyQt5.QtCore import Qt

from kiwipet.ui.dialogs.base import BaseFramelessDialog


class RelationshipDialog(BaseFramelessDialog):
    """감정 기반 관계 설정 다이얼로그"""

    # 감정 목록 (10개)
    FEELINGS = [
        "사랑",
        "우정",
        "동경",
        "신뢰",
        "장난",
        "짜증",
        "질투",
        "증오",
        "어색",
        "무관심",
    ]

    # 감정별 이모티콘
    FEELING_EMOJIS = {
        "사랑": "💕",
        "우정": "🤝",
        "동경": "✨",
        "신뢰": "🤗",
        "장난": "😜",
        "짜증": "😤",
        "질투": "🔥",
        "증오": "💢",
        "어색": "😶",
        "무관심": "😐",
    }

    def __init__(
        self, char_id, char_name, all_characters, current_relationships, parent=None
    ):
        super().__init__(parent)
        self.char_id = char_id
        self.char_name = char_name
        self.all_characters = all_characters  # {char_id: name}


        # 현재 감정 설정 복사 (새 형식: {other_id: {"my_feeling": "감정", "their_feeling": "감정"}})
        self.feelings = {}
        for key, value in current_relationships.items():
            if char_id in key:
                other_id = key[0] if key[1] == char_id else key[1]
                if isinstance(value, dict):
                    # 새 형식
                    my_feeling = value.get(char_id, "무관심")
                    their_feeling = value.get(other_id, "무관심")
                    self.feelings[other_id] = {
                        "my_feeling": my_feeling,
                        "their_feeling": their_feeling,
                    }
                else:
                    # 구 형식 호환 - 변환
                    my_f, their_f = self._convert_old_relationship(value, key, char_id)
                    self.feelings[other_id] = {
                        "my_feeling": my_f,
                        "their_feeling": their_f,
                    }


        self.combo_boxes = {}  # {other_id: combo}
        self.init_ui()

    def _convert_old_relationship(self, old_rel, key, char_id):
        """구 형식 관계를 새 감정 형식으로 변환"""
        other_id = key[0] if key[1] == char_id else key[1]

        # 비대칭 관계 처리 (예: "애정/증오:me")
        if ":" in str(old_rel):
            base_rel, who = old_rel.rsplit(":", 1)
            parts = base_rel.split("/")
            if len(parts) == 2:
                if who == "me":
                    return self._map_old_feeling(parts[0]), self._map_old_feeling(
                        parts[1]
                    )
                else:
                    return self._map_old_feeling(parts[1]), self._map_old_feeling(
                        parts[0]
                    )

        # 일반 관계 매핑
        rel_to_feelings = {
            "친구": ("우정", "우정"),
            "파트너": ("신뢰", "신뢰"),
            "연인": ("사랑", "사랑"),
            "라이벌": ("질투", "질투"),
            "적": ("증오", "증오"),
            "낯선 사이": ("무관심", "무관심"),
        }
        return rel_to_feelings.get(old_rel, ("무관심", "무관심"))

    def _map_old_feeling(self, old_feeling):
        """구 감정명을 새 감정명으로 매핑"""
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
        return mapping.get(old_feeling, "무관심")

    def init_ui(self):
        self.setWindowTitle(f"{self.char_name}의 관계")

        # 메인 컨테이너 (흰색 배경, 테두리)
        container = self._build_container(
            min_size=(500, 500),
            object_name="relationContainer",
            style="""
            #relationContainer {
                background-color: white;
                border-radius: 20px;
                border: 1px solid #9DD4BA;
            }
            QLabel {
                color: #5A9C85;
                font-family: 'Pretendard', 'Apple SD Gothic Neo', '맑은 고딕', sans-serif;
                border: none;
                background: transparent;
            }
            QComboBox {
                background-color: white;
                border: 1px solid #9DD4BA;
                border-radius: 10px;
                padding: 8px 12px;
                font-family: 'Pretendard', 'Apple SD Gothic Neo', '맑은 고딕', sans-serif;
                color: #5A9C85;
                min-height: 20px;
            }
            QComboBox:hover {
                border: 2px solid #8ECFB5;
            }
            QComboBox::drop-down {
                border: none;
                width: 20px;
            }
            QComboBox::down-arrow {
                image: none;
                border-left: 5px solid transparent;
                border-right: 5px solid transparent;
                border-top: 6px solid #9DD4BA;
                margin-right: 8px;
            }
            QComboBox QAbstractItemView {
                background-color: white;
                border: 1px solid #9DD4BA;
                selection-background-color: #E8F5EE;
                selection-color: #5A9C85;
                color: #5A9C85;
            }
            QPushButton {
                background-color: #8ECFB5;
                color: white;
                border: none;
                border-radius: 12px;
                padding: 14px;
                font-size: 15px;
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
            }
            QScrollBar::handle:vertical {
                background: #C5E8D8;
                border-radius: 4px;
            }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
                height: 0;
            }
        """,
        )

        main_layout = QVBoxLayout(container)
        main_layout.setContentsMargins(20, 16, 20, 20)
        main_layout.setSpacing(20)

        # 헤더 (X버튼)
        header = QHBoxLayout()
        header.addStretch()

        close_btn = self._create_close_button(size=24, hover=False)
        header.addWidget(close_btn)
        main_layout.addLayout(header)

        # 타이틀
        title = QLabel(f"{self.char_name}의 관계")
        title.setAlignment(Qt.AlignCenter)
        title.setStyleSheet("""
            font-size: 20px;
            font-weight: 700;
            color: #317C75;
        """)
        main_layout.addWidget(title)

        # 스크롤 영역
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)

        scroll_content = QWidget()
        scroll_content.setStyleSheet("background: transparent;")
        scroll_layout = QVBoxLayout(scroll_content)
        scroll_layout.setSpacing(32)
        scroll_layout.setContentsMargins(0, 0, 10, 0)

        # 다른 캐릭터들에 대한 감정 설정
        for other_id, other_name in self.all_characters.items():
            if other_id == self.char_id:
                continue

            char_section = QWidget()
            char_section.setStyleSheet("background: transparent;")
            section_layout = QVBoxLayout(char_section)
            section_layout.setSpacing(8)
            section_layout.setContentsMargins(0, 0, 0, 0)

            # "to" 태그 + 캐릭터 이름
            name_row = QHBoxLayout()
            name_row.setSpacing(8)

            to_label = QLabel("to")
            to_label.setFixedSize(24, 20)
            to_label.setAlignment(Qt.AlignCenter)
            to_label.setStyleSheet("""
                background-color: #8ECFB5;
                color: white;
                border-radius: 4px;
                font-size: 11px;
                font-weight: 700;
            """)
            name_row.addWidget(to_label)

            char_name_label = QLabel(other_name)
            char_name_label.setStyleSheet("""
                font-size: 15px;
                font-weight: 700;
                color: #317C75;
            """)
            name_row.addWidget(char_name_label)
            name_row.addStretch()
            section_layout.addLayout(name_row)

            # 관계 콤보박스
            combo = QComboBox()
            combo.view().setStyleSheet("""
                QAbstractItemView {
                    background-color: white;
                    border: 1px solid #9DD4BA;
                    selection-background-color: #E8F5EE;
                    selection-color: #5A9C85;
                    color: #5A9C85;
                    outline: none;
                }
                QAbstractItemView::item {
                    padding: 8px;
                    background-color: white;
                    color: #5A9C85;
                }
                QAbstractItemView::item:hover {
                    background-color: #E8F5EE;
                }
            """)
            for feeling in self.FEELINGS:
                emoji = self.FEELING_EMOJIS.get(feeling, "")
                combo.addItem(f"{feeling}", feeling)

            # 현재 감정 설정
            current_feeling = self.feelings.get(other_id, {}).get(
                "my_feeling", "무관심"
            )
            index = (
                self.FEELINGS.index(current_feeling)
                if current_feeling in self.FEELINGS
                else 9
            )
            combo.setCurrentIndex(index)
            self.combo_boxes[other_id] = combo
            section_layout.addWidget(combo)

            scroll_layout.addWidget(char_section)

        scroll_layout.addStretch()
        scroll.setWidget(scroll_content)
        main_layout.addWidget(scroll, 1)

        # 저장 버튼
        save_btn = QPushButton("저장")
        save_btn.setMinimumHeight(45)
        save_btn.clicked.connect(self.accept)
        main_layout.addWidget(save_btn)

    def get_relationships(self):
        """설정된 감정 반환 (새 형식: my_feeling만)"""
        result = {}
        for other_id, combo in self.combo_boxes.items():
            my_feeling = combo.currentData()
            # currentData가 None이면 currentText 사용
            if my_feeling is None:
                my_feeling = combo.currentText().strip()
            # 여전히 빈 값이면 기본값
            if not my_feeling:
                my_feeling = "무관심"
            result[other_id] = my_feeling
        return result
