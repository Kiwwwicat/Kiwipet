from PyQt5.QtWidgets import (
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QLineEdit,
)
from PyQt5.QtCore import Qt

from kiwipet.ui.dialogs.base import BaseFramelessDialog


class NameEditDialog(BaseFramelessDialog):
    """이름 수정 커스텀 다이얼로그"""

    def __init__(self, current_name="", parent=None):
        super().__init__(parent)
        self.current_name = current_name
        self.new_name = current_name
        self.init_ui()

    def init_ui(self):
        # 메인 컨테이너 (라운드 모서리)
        container = self._build_container(
            fixed_size=(320, 170),
            style="""
            QWidget {
                background-color: #E8F5EE;
                border-radius: 16px;
            }
        """,
        )

        layout = QVBoxLayout(container)
        layout.setContentsMargins(20, 15, 20, 20)
        layout.setSpacing(15)

        # 헤더 (타이틀 + X버튼)
        header = QHBoxLayout()
        title = QLabel("이름 수정")
        title.setStyleSheet("""
            font-size: 16px;
            font-weight: 700;
            color: #317C75;
            font-family: 'Pretendard', 'Apple SD Gothic Neo', '맑은 고딕', sans-serif;
        """)
        header.addWidget(title)
        header.addStretch()

        close_btn = self._create_close_button(size=24, hover=False)
        header.addWidget(close_btn)
        layout.addLayout(header)

        # 입력 필드
        self.name_edit = QLineEdit()
        self.name_edit.setText(self.current_name)
        self.name_edit.setMaxLength(30)  # 초장문 이름으로 카드 레이아웃 깨짐 방지
        self.name_edit.setMinimumHeight(40)
        self.name_edit.returnPressed.connect(self.accept)  # 엔터 키로 입력 완료
        self.name_edit.setStyleSheet("""
            QLineEdit {
                background-color: white;
                border: 1px solid #C5E8D8;
                border-radius: 12px;
                padding: 10px 15px;
                font-size: 14px;
                font-weight: 700;
                color: #317C75;
                font-family: 'Pretendard', 'Apple SD Gothic Neo', '맑은 고딕', sans-serif;
            }
            QLineEdit:focus {
                border: 2px solid #8ECFB5;
            }
        """)
        layout.addWidget(self.name_edit)

        # 입력하기 버튼
        ok_btn = QPushButton("입력하기")
        ok_btn.setMinimumHeight(42)
        ok_btn.setCursor(Qt.PointingHandCursor)
        ok_btn.clicked.connect(self.accept)
        ok_btn.setStyleSheet("""
            QPushButton {
                background-color: #8ECFB5;
                color: white;
                border: none;
                border-radius: 12px;
                font-size: 14px;
                font-weight: 700;
                font-family: 'Pretendard', 'Apple SD Gothic Neo', '맑은 고딕', sans-serif;
            }
            QPushButton:hover {
                background-color: #7BC4A8;
            }
        """)
        layout.addWidget(ok_btn)

    def get_name(self):
        # 공백만 입력하면 빈 문자열 반환 -> 호출부가 기존 이름 유지
        return self.name_edit.text().strip()


class DeleteConfirmDialog(BaseFramelessDialog):
    """캐릭터 삭제 확인 커스텀 다이얼로그"""

    def __init__(self, char_name, parent=None):
        super().__init__(parent)
        self.char_name = char_name
        self.result = False
        self.init_ui()

    def init_ui(self):
        # 메인 컨테이너 (흰색 배경, 테두리)
        container = self._build_container(
            fixed_size=(320, 180),
            object_name="deleteContainer",
            style="""
            QWidget#deleteContainer {
                background-color: #FFF;
                border-radius: 20px;
                border: 1px solid #9DD4BA;
            }
        """,
        )

        layout = QVBoxLayout(container)
        layout.setContentsMargins(20, 15, 20, 20)
        layout.setSpacing(15)

        # 헤더 (타이틀 + X버튼)
        header = QHBoxLayout()
        title = QLabel("캐릭터 삭제")
        title.setStyleSheet("""
            font-size: 16px;
            font-weight: 700;
            color: #317C75;
            font-family: 'Pretendard', 'Apple SD Gothic Neo', '맑은 고딕', sans-serif;
            border: none;
            background: transparent;
        """)
        header.addWidget(title)
        header.addStretch()

        close_btn = self._create_close_button(size=24, hover=False)
        header.addWidget(close_btn)
        layout.addLayout(header)

        # 메시지
        msg = QLabel(
            f'"{self.char_name}"을(를) 정말 삭제하시겠습니까?\n관련된 모든 데이터가 삭제됩니다.'
        )
        msg.setAlignment(Qt.AlignCenter)
        msg.setWordWrap(True)
        msg.setStyleSheet("""
            font-size: 14px;
            font-weight: 700;
            color: #317C75;
            font-family: 'Pretendard', 'Apple SD Gothic Neo', '맑은 고딕', sans-serif;
            line-height: 1.5;
            border: none;
            background: transparent;
        """)
        layout.addWidget(msg)

        # 버튼들
        btn_layout = QHBoxLayout()
        btn_layout.setSpacing(10)

        yes_btn = QPushButton("Yes")
        yes_btn.setMinimumHeight(38)
        yes_btn.setCursor(Qt.PointingHandCursor)
        yes_btn.clicked.connect(self.on_yes)
        yes_btn.setStyleSheet("""
            QPushButton {
                background-color: #8ECFB5;
                color: white;
                border: none;
                border-radius: 10px;
                font-size: 14px;
                font-weight: 700;
                padding: 8px 30px;
                font-family: 'Pretendard', 'Apple SD Gothic Neo', '맑은 고딕', sans-serif;
            }
            QPushButton:hover {
                background-color: #7BC4A8;
            }
        """)

        no_btn = QPushButton("No")
        no_btn.setMinimumHeight(38)
        no_btn.setCursor(Qt.PointingHandCursor)
        no_btn.clicked.connect(self.reject)
        no_btn.setStyleSheet("""
            QPushButton {
                background-color: transparent;
                color: #8ECFB5;
                border: 1px solid #8ECFB5;
                border-radius: 10px;
                font-size: 14px;
                font-weight: 700;
                padding: 8px 30px;
                font-family: 'Pretendard', 'Apple SD Gothic Neo', '맑은 고딕', sans-serif;
            }
            QPushButton:hover {
                background-color: #FFE5E8;
                border-color: #E57373;
                color: #E57373;
            }
        """)

        btn_layout.addWidget(yes_btn)
        btn_layout.addWidget(no_btn)
        layout.addLayout(btn_layout)

    def on_yes(self):
        self.result = True
        self.accept()
