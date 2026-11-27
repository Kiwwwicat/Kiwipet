from PyQt5.QtWidgets import (
    QDialog,
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSlider,
    QColorDialog,
    QRadioButton,
    QButtonGroup,
)
from PyQt5.QtCore import Qt
from PyQt5.QtCore import pyqtSignal as Signal
from PyQt5.QtGui import QColor

from kiwipet.ui.dialogs.base import BaseFramelessDialog


class BubbleColorDialog(QDialog):
    """말풍선 색상 및 크기 선택 다이얼로그"""

    # 실시간 변경 시그널
    preview_changed = Signal(str, int)  # color, size

    def __init__(self, current_color="#81C784", current_size=100, parent=None):
        super().__init__(parent)
        self.selected_color = current_color
        self.selected_size = current_size
        self.color_buttons = []
        self.custom_btn = None
        self.init_ui()

    def init_ui(self):
        self.setWindowTitle("말풍선 설정")
        self.setFixedSize(420, 450)

        self.setStyleSheet("""
            QDialog {
                background-color: #E8F5EE;
                font-family: 'Pretendard', 'Apple SD Gothic Neo', '맑은 고딕', sans-serif;
            }
            QPushButton {
                border: none;
                font-family: 'Pretendard', 'Apple SD Gothic Neo', '맑은 고딕', sans-serif;
            }
            QLabel {
                font-family: 'Pretendard', 'Apple SD Gothic Neo', '맑은 고딕', sans-serif;
            }
        """)

        layout = QVBoxLayout()
        layout.setSpacing(15)
        layout.setContentsMargins(30, 25, 30, 25)

        # ===== 색상 섹션 =====
        color_label = QLabel("말풍선 색상")
        color_label.setStyleSheet(
            "font-family: 'Pretendard', sans-serif; font-size: 15px; font-weight: 700; color: #3D7A5F;"
        )
        layout.addWidget(color_label)

        # 색상 팔레트 (흰색 배경)
        color_container = QWidget()
        color_container.setStyleSheet("""
            background-color: white;
            border-radius: 15px;
            border: 1px solid #C5E8D8;
        """)

        color_layout = QVBoxLayout()
        color_layout.setSpacing(8)
        color_layout.setContentsMargins(15, 15, 15, 15)

        colors = [
            "#FFB5BA",
            "#FFCDD2",
            "#F8BBD9",
            "#E1BEE7",
            "#D1C4E9",
            "#BBDEFB",
            "#B2EBF2",
            "#B2DFDB",
            "#C8E6C9",
            "#8ECFB5",
            "#FFF9C4",
            "#FFE0B2",
            "#FFCCBC",
            "#CFD8DC",
        ]

        for row in range(3):
            row_layout = QHBoxLayout()
            row_layout.setSpacing(6)
            row_layout.addStretch()

            for col in range(5):
                idx = row * 5 + col

                if row == 2 and col == 4:
                    self.custom_btn = QPushButton("+")
                    self.custom_btn.setFixedSize(42, 42)
                    self.custom_btn.setStyleSheet("""
                        QPushButton {
                            background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
                                stop:0 #FFB5BA, stop:0.2 #FFE0B2,
                                stop:0.4 #FFF9C4, stop:0.6 #C8E6C9,
                                stop:0.8 #BBDEFB, stop:1 #E1BEE7);
                            border-radius: 21px;
                            border: 3px solid transparent;
                            font-size: 20px;
                            font-weight: 700; font-family: 'Pretendard', 'Apple SD Gothic Neo', '맑은 고딕', sans-serif;
                            color: #666;
                        }
                        QPushButton:hover {
                            border: 3px solid #5A9C85;
                        }
                    """)
                    self.custom_btn.clicked.connect(self.open_color_picker)
                    row_layout.addWidget(self.custom_btn)
                elif idx < len(colors):
                    color_hex = colors[idx]

                    btn = QPushButton()
                    btn.setFixedSize(42, 42)
                    btn.color_value = color_hex

                    if color_hex.upper() == self.selected_color.upper():
                        btn.setStyleSheet(f"""
                            QPushButton {{
                                background-color: {color_hex};
                                border-radius: 21px;
                                border: 4px solid #5A9C85;
                            }}
                        """)
                    else:
                        btn.setStyleSheet(f"""
                            QPushButton {{
                                background-color: {color_hex};
                                border-radius: 21px;
                                border: 3px solid transparent;
                            }}
                            QPushButton:hover {{
                                border: 3px solid #5A9C85;
                            }}
                        """)

                    btn.clicked.connect(
                        lambda checked, c=color_hex, b=btn: self.select_color(c, b)
                    )
                    self.color_buttons.append(btn)
                    row_layout.addWidget(btn)

            row_layout.addStretch()
            color_layout.addLayout(row_layout)

        color_container.setLayout(color_layout)
        layout.addWidget(color_container)

        # ===== 크기 섹션 =====
        size_label = QLabel("말풍선 크기")
        size_label.setStyleSheet(
            "font-family: 'Pretendard', sans-serif; font-size: 15px; font-weight: 700; color: #3D7A5F;"
        )
        layout.addWidget(size_label)

        # 크기 컨테이너
        size_container = QWidget()
        size_container.setStyleSheet("""
            background-color: white;
            border-radius: 15px;
            border: 1px solid #C5E8D8;
        """)

        size_layout = QVBoxLayout()
        size_layout.setSpacing(10)
        size_layout.setContentsMargins(20, 15, 20, 15)

        # 슬라이더 + 값 표시
        slider_row = QHBoxLayout()
        slider_row.setSpacing(15)

        self.size_slider = QSlider(Qt.Horizontal)
        self.size_slider.setMinimum(50)
        self.size_slider.setMaximum(200)
        self.size_slider.setValue(self.selected_size)
        self.size_slider.setStyleSheet("""
            QSlider {
                background: transparent;
                border: none;
            }
            QSlider::groove:horizontal {
                background: #E0E0E0;
                height: 8px;
                border-radius: 4px;
                border: none;
            }
            QSlider::handle:horizontal {
                background: #8ECFB5;
                border: 2px solid #5A9C85;
                width: 20px;
                height: 20px;
                margin: -6px 0;
                border-radius: 10px;
            }
            QSlider::handle:horizontal:hover {
                background: #7BC4A8;
            }
            QSlider::sub-page:horizontal {
                background: #8ECFB5;
                border-radius: 4px;
                border: none;
            }
        """)
        self.size_slider.valueChanged.connect(self.on_size_changed)

        self.size_value_label = QLabel(f"{self.selected_size}%")
        self.size_value_label.setFixedWidth(65)
        self.size_value_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.size_value_label.setStyleSheet("""
            font-size: 15px;
            font-weight: 700;
            color: #5A9C85;
            background: transparent;
            border: none;
            padding-right: 5px;
        """)

        slider_row.addWidget(self.size_slider)
        slider_row.addWidget(self.size_value_label)

        size_layout.addLayout(slider_row)

        # 프리셋 버튼들
        preset_row = QHBoxLayout()
        preset_row.setSpacing(8)
        preset_row.addStretch()

        for size in [75, 100, 125, 150]:
            preset_btn = QPushButton(f"{size}%")
            preset_btn.setFixedSize(58, 36)
            preset_btn.setCursor(Qt.PointingHandCursor)
            preset_btn.setStyleSheet("""
                QPushButton {
                    background-color: #F0FAF5;
                    color: #5A9C85;
                    border: 1px solid #C5E8D8;
                    border-radius: 12px;
                    font-size: 12px;
                    font-weight: 700;
                    font-family: 'Pretendard', 'Apple SD Gothic Neo', '맑은 고딕', sans-serif;
                    padding: 0px;
                }
                QPushButton:hover {
                    background-color: #D4EDE1;
                }
            """)
            preset_btn.clicked.connect(lambda checked, s=size: self.set_size_preset(s))
            preset_row.addWidget(preset_btn)

        preset_row.addStretch()
        size_layout.addLayout(preset_row)

        size_container.setLayout(size_layout)
        layout.addWidget(size_container)

        # 확인 버튼
        ok_button = QPushButton("적용")
        ok_button.clicked.connect(self.accept)
        ok_button.setMinimumHeight(45)
        ok_button.setStyleSheet("""
            QPushButton {
                background-color: #8ECFB5;
                color: white;
                padding: 12px;
                border-radius: 12px;
                font-size: 15px;
                font-weight: 700;
            }
            QPushButton:hover {
                background-color: #7BC4A8;
            }
        """)

        layout.addWidget(ok_button)
        self.setLayout(layout)

    def on_size_changed(self, value):
        self.selected_size = value
        self.size_value_label.setText(f"{value}%")
        self.preview_changed.emit(self.selected_color, self.selected_size)

    def set_size_preset(self, size):
        self.size_slider.setValue(size)

    def select_color(self, color, clicked_btn):
        self.selected_color = color

        for btn in self.color_buttons:
            btn.setStyleSheet(f"""
                QPushButton {{
                    background-color: {btn.color_value};
                    border-radius: 21px;
                    border: 3px solid transparent;
                }}
                QPushButton:hover {{
                    border: 3px solid #5A9C85;
                }}
            """)

        if self.custom_btn:
            self.custom_btn.setStyleSheet("""
                QPushButton {
                    background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
                        stop:0 #FFB5BA, stop:0.2 #FFE0B2,
                        stop:0.4 #FFF9C4, stop:0.6 #C8E6C9,
                        stop:0.8 #BBDEFB, stop:1 #E1BEE7);
                    border-radius: 21px;
                    border: 3px solid transparent;
                    font-size: 18px;
                }
                QPushButton:hover {
                    border: 3px solid #5A9C85;
                }
            """)

        clicked_btn.setStyleSheet(f"""
            QPushButton {{
                background-color: {color};
                border-radius: 21px;
                border: 4px solid #5A9C85;
            }}
        """)
        self.preview_changed.emit(self.selected_color, self.selected_size)

    def open_color_picker(self):
        color = QColorDialog.getColor(QColor(self.selected_color), self, "색상 선택")
        if color.isValid():
            self.selected_color = color.name()

            for btn in self.color_buttons:
                btn.setStyleSheet(f"""
                    QPushButton {{
                        background-color: {btn.color_value};
                        border-radius: 21px;
                        border: 3px solid transparent;
                    }}
                    QPushButton:hover {{
                        border: 3px solid #5A9C85;
                    }}
                """)

            self.custom_btn.setStyleSheet(f"""
                QPushButton {{
                    background-color: {self.selected_color};
                    border-radius: 21px;
                    border: 4px solid #5A9C85;
                    font-size: 18px;
                }}
            """)
            self.preview_changed.emit(self.selected_color, self.selected_size)

    def get_color(self):
        return self.selected_color

    def get_size(self):
        return self.selected_size


class ScaleDialog(BaseFramelessDialog):
    """캐릭터 크기 조정 다이얼로그 (미리보기 지원)"""

    def __init__(self, current_scale=100, parent=None, character=None):
        super().__init__(parent)
        self.selected_scale = current_scale
        self.original_scale = current_scale  # 취소 시 복원용
        self.character = character  # 미리보기용 캐릭터
        self.init_ui()

    def init_ui(self):
        self.setWindowTitle("크기 조정")

        # 메인 컨테이너
        container = self._build_container(
            fixed_size=(360, 260),
            wrap_layout=True,
            object_name="scaleContainer",
            style="""
            #scaleContainer {
                background: #FFF;
                border-radius: 20px;
                border: 1px solid #9DD4BA;
            }
        """,
        )

        # X 버튼 (크레딧 다이얼로그와 동일 - 이 다이얼로그만 28x28)
        self.close_btn = self._create_close_button(size=28, hover=True)
        self.close_btn.setParent(container)
        self.close_btn.setGeometry(320, 10, 28, 28)

        layout = QVBoxLayout(container)
        layout.setContentsMargins(20, 15, 20, 20)
        layout.setSpacing(12)

        # 타이틀
        title = QLabel("캐릭터 크기")
        title.setStyleSheet("""
            font-size: 15px;
            font-weight: 700;
            color: #3D7A5F;
            font-family: 'Pretendard', sans-serif;
            border: none;
            background: transparent;
        """)
        layout.addWidget(title)

        # 크기 컨테이너
        size_container = QWidget()
        size_container.setStyleSheet("""
            background-color: #E8F5EE;
            border-radius: 15px;
            border: none;
        """)

        size_layout = QVBoxLayout()
        size_layout.setSpacing(10)
        size_layout.setContentsMargins(15, 12, 15, 12)

        # 슬라이더 + 값 표시
        slider_row = QHBoxLayout()
        slider_row.setSpacing(12)

        self.scale_slider = QSlider(Qt.Horizontal)
        self.scale_slider.setMinimum(50)
        self.scale_slider.setMaximum(1000)
        self.scale_slider.setValue(self.selected_scale)
        self.scale_slider.setStyleSheet("""
            QSlider {
                background: transparent;
                border: none;
            }
            QSlider::groove:horizontal {
                background: #D0D0D0;
                height: 8px;
                border-radius: 4px;
                border: none;
            }
            QSlider::handle:horizontal {
                background: #8ECFB5;
                border: 2px solid #5A9C85;
                width: 20px;
                height: 20px;
                margin: -6px 0;
                border-radius: 10px;
            }
            QSlider::handle:horizontal:hover {
                background: #7BC4A8;
            }
            QSlider::sub-page:horizontal {
                background: #8ECFB5;
                border-radius: 4px;
                border: none;
            }
        """)
        self.scale_slider.valueChanged.connect(self.on_scale_changed)

        self.scale_value_label = QLabel(f"{self.selected_scale}%")
        self.scale_value_label.setFixedWidth(60)
        self.scale_value_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.scale_value_label.setStyleSheet("""
            font-size: 15px;
            font-weight: 700;
            color: #5A9C85;
            background: transparent;
            border: none;
        """)

        slider_row.addWidget(self.scale_slider)
        slider_row.addWidget(self.scale_value_label)

        size_layout.addLayout(slider_row)

        # 버튼 줄 사이 간격
        size_layout.addSpacing(5)

        # 프리셋 버튼들 - 첫 번째 줄
        preset_row1 = QHBoxLayout()
        preset_row1.setSpacing(10)
        preset_row1.addStretch()

        for scale in [100, 150, 200]:
            preset_btn = QPushButton(f"{scale}%")
            preset_btn.setFixedSize(90, 38)
            preset_btn.setCursor(Qt.PointingHandCursor)
            preset_btn.setStyleSheet("""
                QPushButton {
                    background-color: #F0FAF5;
                    color: #5A9C85;
                    border: 1px solid #C5E8D8;
                    border-radius: 10px;
                    font-size: 12px;
                    font-weight: 700;
                    font-family: 'Pretendard', sans-serif;
                }
                QPushButton:hover {
                    background-color: #D4F4DD;
                    border-color: #8ECFB5;
                }
            """)
            preset_btn.clicked.connect(
                lambda checked, s=scale: self.set_scale_preset(s)
            )
            preset_row1.addWidget(preset_btn)

        preset_row1.addStretch()
        size_layout.addLayout(preset_row1)

        # 프리셋 버튼들 - 두 번째 줄
        preset_row2 = QHBoxLayout()
        preset_row2.setSpacing(10)
        preset_row2.addStretch()

        for scale in [300, 500, 1000]:
            preset_btn = QPushButton(f"{scale}%")
            preset_btn.setFixedSize(90, 38)
            preset_btn.setCursor(Qt.PointingHandCursor)
            preset_btn.setStyleSheet("""
                QPushButton {
                    background-color: #F0FAF5;
                    color: #5A9C85;
                    border: 1px solid #C5E8D8;
                    border-radius: 10px;
                    font-size: 12px;
                    font-weight: 700;
                    font-family: 'Pretendard', sans-serif;
                }
                QPushButton:hover {
                    background-color: #D4F4DD;
                    border-color: #8ECFB5;
                }
            """)
            preset_btn.clicked.connect(
                lambda checked, s=scale: self.set_scale_preset(s)
            )
            preset_row2.addWidget(preset_btn)

        preset_row2.addStretch()
        size_layout.addLayout(preset_row2)

        size_container.setLayout(size_layout)
        layout.addWidget(size_container)

        # 적용 버튼
        apply_btn = QPushButton("적용")
        apply_btn.setMinimumHeight(42)
        apply_btn.setCursor(Qt.PointingHandCursor)
        apply_btn.setStyleSheet("""
            QPushButton {
                background: #8ECFB5;
                border-radius: 12px;
                color: white;
                font-family: 'Pretendard', sans-serif;
                font-size: 15px;
                font-weight: 700;
                border: none;
            }
            QPushButton:hover {
                background: #7BC4A8;
            }
        """)
        apply_btn.clicked.connect(self.accept)
        layout.addWidget(apply_btn)

        # X 버튼을 맨 위로 올림
        self.close_btn.raise_()

    def on_scale_changed(self, value):
        """슬라이더 값 변경 시 - 미리보기"""
        self.selected_scale = value
        self.scale_value_label.setText(f"{value}%")

        # 미리보기: 실시간으로 캐릭터 크기 변경
        if self.character:
            self.character.update_scale(value)

    def set_scale_preset(self, scale):
        """프리셋 버튼 클릭 시"""
        self.selected_scale = scale
        self.scale_slider.setValue(scale)
        self.scale_value_label.setText(f"{scale}%")

        # 미리보기
        if self.character:
            self.character.update_scale(scale)

    def on_cancel(self):
        """취소 시 원래 크기로 복원 (reject()에 위임 - ESC와 동일 경로)"""
        self.reject()

    def reject(self):
        """ESC 키/X 버튼 등 어떤 경로로 닫혀도 원래 크기로 복원 후 닫기.
        (적용 버튼은 accept()를 호출하므로 이 경로를 타지 않음)"""
        if self.character:
            self.character.update_scale(self.original_scale)
        super().reject()

    def get_scale(self):
        """선택된 크기 반환"""
        return self.selected_scale


class DirectionDialog(BaseFramelessDialog):
    """캐릭터 방향 선택 다이얼로그"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.selected_direction = "front"
        self.init_ui()

    def init_ui(self):
        # 메인 컨테이너 (라운드 모서리, 청록색 테두리)
        container = self._build_container(
            fixed_size=(340, 400),
            style="""
            QWidget {
                background-color: #E8F5EE;
                border-radius: 20px;
                border: 1px solid #9DD4BA;
            }
        """,
        )

        layout = QVBoxLayout(container)
        layout.setSpacing(10)
        layout.setContentsMargins(25, 15, 25, 20)

        # X 버튼 (오른쪽 상단)
        close_layout = QHBoxLayout()
        close_layout.addStretch()

        close_btn = self._create_close_button(size=24, hover=False)
        close_layout.addWidget(close_btn)
        layout.addLayout(close_layout)

        # 타이틀
        title = QLabel("캐릭터가 어느 쪽을\n바라보고 있나요?")
        title.setAlignment(Qt.AlignCenter)
        title.setMinimumHeight(60)
        title.setStyleSheet("""
            font-size: 20px;
            font-weight: 700;
            color: #317C75;
            font-family: 'Pretendard', 'Apple SD Gothic Neo', '맑은 고딕', sans-serif;
            line-height: 1.5;
            border: none;
            background: transparent;
            padding: 8px 0px;
        """)
        layout.addWidget(title)

        # 설명
        desc = QLabel("(보는 사람 기준)")
        desc.setAlignment(Qt.AlignCenter)
        desc.setStyleSheet("""
            font-size: 13px;
            font-weight: 700;
            color: #8ECFB5;
            font-family: 'Pretendard', 'Apple SD Gothic Neo', '맑은 고딕', sans-serif;
            border: none;
            background: transparent;
        """)
        layout.addWidget(desc)

        layout.addSpacing(5)

        # 라디오 버튼 그룹 (흰색 배경, 테두리 없음)
        self.button_group = QButtonGroup()

        radio_container = QWidget()
        radio_container.setStyleSheet("""
            QWidget {
                background-color: white;
                border-radius: 12px;
                border: none;
            }
        """)
        radio_layout = QVBoxLayout(radio_container)
        radio_layout.setSpacing(8)
        radio_layout.setContentsMargins(15, 15, 15, 15)

        radio_style = """
            QRadioButton {
                font-size: 14px;
                font-weight: 700;
                color: #317C75;
                font-family: 'Pretendard', 'Apple SD Gothic Neo', '맑은 고딕', sans-serif;
                padding: 10px 8px;
                border: none;
                background: transparent;
                min-height: 28px;
            }
            QRadioButton::indicator {
                width: 18px;
                height: 18px;
            }
            QRadioButton::indicator:unchecked {
                border: 1px solid #C5E8D8;
                border-radius: 9px;
                background: white;
            }
            QRadioButton::indicator:checked {
                border: 2px solid #8ECFB5;
                border-radius: 9px;
                background-color: #8ECFB5;
            }
        """

        self.left_radio = QRadioButton("왼쪽을 바라보고 있어요")
        self.right_radio = QRadioButton("오른쪽을 바라보고 있어요")
        self.front_radio = QRadioButton("정면을 바라보고 있어요")

        self.left_radio.setStyleSheet(radio_style)
        self.right_radio.setStyleSheet(radio_style)
        self.front_radio.setStyleSheet(radio_style)

        self.left_radio.setMinimumHeight(44)
        self.right_radio.setMinimumHeight(44)
        self.front_radio.setMinimumHeight(44)

        self.front_radio.setChecked(True)

        self.button_group.addButton(self.left_radio, 0)
        self.button_group.addButton(self.right_radio, 1)
        self.button_group.addButton(self.front_radio, 2)

        radio_layout.addWidget(self.left_radio)
        radio_layout.addWidget(self.right_radio)
        radio_layout.addWidget(self.front_radio)

        layout.addWidget(radio_container)

        layout.addSpacing(5)

        # 확인 버튼
        ok_button = QPushButton("확인")
        ok_button.setMinimumHeight(45)
        ok_button.setCursor(Qt.PointingHandCursor)
        ok_button.clicked.connect(self.accept)
        ok_button.setStyleSheet("""
            QPushButton {
                background-color: #8ECFB5;
                color: white;
                border: none;
                border-radius: 12px;
                font-size: 15px;
                font-weight: 700;
                font-family: 'Pretendard', 'Apple SD Gothic Neo', '맑은 고딕', sans-serif;
            }
            QPushButton:hover {
                background-color: #7BC4A8;
            }
        """)
        layout.addWidget(ok_button)

    def get_direction(self):
        """선택된 방향 반환"""
        if self.left_radio.isChecked():
            return "left"
        elif self.right_radio.isChecked():
            return "right"
        else:
            return "front"
