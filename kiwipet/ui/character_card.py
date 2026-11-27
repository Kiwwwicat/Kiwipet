from PyQt5.QtWidgets import (
    QFrame,
    QVBoxLayout,
    QHBoxLayout,
    QPushButton,
    QLabel,
    QDialog,
    QGraphicsDropShadowEffect,
)
from PyQt5.QtCore import Qt, QSize
from PyQt5.QtCore import pyqtSignal as Signal
from PyQt5.QtGui import QPixmap, QPainter, QColor, QIcon

from kiwipet.theme import KOREAN_FONT
from kiwipet.icons import (
    SVG_TRASH,
    SVG_PEN,
    SVG_SCALE,
    SVG_IMAGE_CHANGE,
    SVG_BUBBLE_SETTING,
    render_svg_pixmap,
)
from kiwipet.ui.widgets import ToggleSwitch
from kiwipet.ui.dialogs.simple import NameEditDialog


class CharacterCard(QFrame):
    """캐릭터 카드 위젯 - CSS 스펙 기반"""

    remove_clicked = Signal(int)
    change_image_clicked = Signal(int)
    change_scale_clicked = Signal(int)
    change_bubble_color_clicked = Signal(int)
    change_relationships_clicked = Signal(int)
    change_personality_clicked = Signal(int)
    name_changed = Signal(int, str)
    catchphrase_changed = Signal(int, str)
    toggle_active = Signal(int, bool)
    batch_toggle_clicked = Signal()  # 토글 우클릭 시 다중 활성화 관리

    def __init__(self, char_id, image_path, name="", is_active=True, catchphrase=""):
        super().__init__()
        self.char_id = char_id
        self.image_path = image_path
        self.char_name = name if name else f"캐릭터 {char_id + 1}"
        self.is_active = is_active
        self.catchphrase = catchphrase if catchphrase else "캐치프레이즈를 입력하세요"

        self.setFrameStyle(QFrame.NoFrame)
        self.setStyleSheet("""
            CharacterCard {
                background-color: white;
                border: 1px solid #C5E8D8;
                border-radius: 16px;
                margin: 5px;
            }
        """)

        main_layout = QVBoxLayout()
        main_layout.setContentsMargins(14, 14, 14, 14)
        main_layout.setSpacing(12)

        # ===== 상단: 이미지 영역 + 정보 영역 =====
        top_section = QHBoxLayout()
        top_section.setSpacing(14)
        top_section.setAlignment(Qt.AlignBottom)  # 하단 정렬

        # --- 왼쪽: 이미지 컨테이너 (165x156) ---
        self.image_container = QFrame()
        self.image_container.setFixedSize(165, 156)
        self.image_container.setStyleSheet("""
            QFrame {
                background-color: #E8F5EE;
                border: none;
                border-radius: 10px;
            }
        """)

        # 이미지 컨테이너 내부 레이아웃
        img_layout = QVBoxLayout(self.image_container)
        img_layout.setContentsMargins(10, 10, 10, 10)
        img_layout.setSpacing(6)

        # 토글 + 이미지 변경 버튼 행 (라벨 없음)
        toggle_row = QHBoxLayout()
        toggle_row.setSpacing(8)

        # 토글 스위치
        self.active_toggle = ToggleSwitch(checked=self.is_active)
        self.active_toggle.toggled.connect(self.on_toggle)
        self.active_toggle.rightClicked.connect(
            self.batch_toggle_clicked.emit
        )  # 우클릭 연결

        # OFF 라벨 (토글 옆에 배경 없이)
        self.toggle_label = QLabel("ON" if self.is_active else "OFF")
        self.toggle_label.setStyleSheet(f"""
            background: transparent;
            color: {'#5A9C85' if self.is_active else '#536E6C'};
            font-size: 12px;
            font-weight: 700;
            font-family: {KOREAN_FONT};
        """)

        toggle_row.addWidget(self.active_toggle)
        toggle_row.addWidget(self.toggle_label)
        toggle_row.addStretch()

        # 이미지 변경 버튼 (25x25, 원형, 흰색 배경, 그림자)
        change_img_btn = QPushButton()
        change_img_btn.setFixedSize(25, 25)
        change_img_btn.setCursor(Qt.PointingHandCursor)
        change_img_btn.clicked.connect(
            lambda: self.change_image_clicked.emit(self.char_id)
        )
        change_img_btn.setStyleSheet("""
            QPushButton {
                background-color: #FFFFFF;
                border: none;
                border-radius: 12px;
            }
            QPushButton:hover {
                background-color: #F5F5F5;
            }
        """)
        # 그림자 효과
        shadow = QGraphicsDropShadowEffect()
        shadow.setBlurRadius(4)
        shadow.setOffset(0, 1)
        shadow.setColor(QColor("#BFC8C4"))
        change_img_btn.setGraphicsEffect(shadow)
        self._set_svg_icon(change_img_btn, SVG_IMAGE_CHANGE, 14)
        toggle_row.addWidget(change_img_btn)

        img_layout.addLayout(toggle_row)

        # 캐릭터 이미지 (배경 투명)
        self.image_label = QLabel()
        self.image_label.setAlignment(Qt.AlignCenter)
        self.image_label.setStyleSheet("background: transparent;")

        pixmap = self._load_card_pixmap(image_path)
        if not pixmap.isNull():
            self.image_label.setPixmap(pixmap)

        img_layout.addWidget(self.image_label, 1)

        # 비활성화 오버레이 (전체 덮음)
        self.inactive_overlay = QFrame(self.image_container)
        self.inactive_overlay.setGeometry(0, 0, 165, 156)
        self.inactive_overlay.setStyleSheet("""
            background-color: rgba(165, 181, 175, 0.88);
            border-radius: 9px;
        """)
        self.inactive_overlay.setVisible(not self.is_active)
        self.inactive_overlay.raise_()
        # 토글은 오버레이 위에
        self.active_toggle.raise_()

        top_section.addWidget(self.image_container)

        # --- 오른쪽: 정보 + 버튼 영역 ---
        info_layout = QVBoxLayout()
        info_layout.setSpacing(6)

        # 캐치프레이즈 (클릭 가능)
        self.catchphrase_label = QLabel(self.catchphrase)
        self.catchphrase_label.setStyleSheet(f"""
            background: transparent;
            color: #7BAF9A;
            font-size: 13px;
            font-weight: 700;
            font-family: {KOREAN_FONT};
        """)
        self.catchphrase_label.setCursor(Qt.PointingHandCursor)
        self.catchphrase_label.mousePressEvent = self.edit_catchphrase
        info_layout.addWidget(self.catchphrase_label)

        # 이름 + 펜 아이콘
        name_row = QHBoxLayout()
        name_row.setSpacing(6)

        self.name_label = QLabel(self.char_name)
        self.name_label.setStyleSheet(f"""
            background: transparent;
            color: #3D7A5F;
            font-size: 20px;
            font-weight: 700;
            font-family: {KOREAN_FONT};
        """)

        # 펜 아이콘 버튼
        edit_btn = QPushButton()
        edit_btn.setFixedSize(22, 22)
        edit_btn.setCursor(Qt.PointingHandCursor)
        edit_btn.clicked.connect(self.edit_name)
        edit_btn.setStyleSheet("""
            QPushButton {
                background-color: transparent;
                border: none;
            }
            QPushButton:hover {
                background-color: rgba(101, 202, 162, 0.2);
                border-radius: 4px;
            }
        """)
        self._set_svg_icon(edit_btn, SVG_PEN, 18)

        name_row.addWidget(self.name_label)
        name_row.addWidget(edit_btn)
        name_row.addStretch()
        info_layout.addLayout(name_row)

        info_layout.addStretch()

        # 대사&성격 설정 버튼 (관계 설정 5px 위)
        personality_btn = QPushButton("캐릭터 대사&&성격 설정")
        personality_btn.setFixedHeight(40)
        personality_btn.setCursor(Qt.PointingHandCursor)
        personality_btn.clicked.connect(
            lambda: self.change_personality_clicked.emit(self.char_id)
        )
        personality_btn.setStyleSheet(f"""
            QPushButton {{
                background-color: #C5E8D8;
                color: #349971;
                border: none;
                border-radius: 12px;
                padding: 6px 10px;
                font-size: 13px;
                font-weight: 700;
                font-family: {KOREAN_FONT};
            }}
            QPushButton:hover {{
                background-color: #B0DBC8;
            }}
        """)
        info_layout.addWidget(personality_btn)

        info_layout.addSpacing(5)  # 관계 설정 버튼과 5px 간격

        # 관계 설정 버튼 (이미지 박스와 아래 정렬)
        relation_btn = QPushButton("캐릭터 간 감정 설정")
        relation_btn.setFixedHeight(40)
        relation_btn.setCursor(Qt.PointingHandCursor)
        relation_btn.clicked.connect(
            lambda: self.change_relationships_clicked.emit(self.char_id)
        )
        relation_btn.setStyleSheet(f"""
            QPushButton {{
                background-color: #8ECFB5;
                color: #FFFFFF;
                border: none;
                border-radius: 12px;
                padding: 6px 10px;
                font-size: 13px;
                font-weight: 700;
                font-family: {KOREAN_FONT};
            }}
            QPushButton:hover {{
                background-color: #7BC4A8;
            }}
        """)
        info_layout.addWidget(relation_btn)

        top_section.addLayout(info_layout, 1)
        main_layout.addLayout(top_section)

        # ===== 하단: 버튼 행 (말풍선, 크기, 삭제) =====
        bottom_row = QHBoxLayout()
        bottom_row.setSpacing(5)

        # 말풍선 버튼
        bubble_btn = QPushButton(" 말풍선")
        bubble_btn.setFixedHeight(28)
        bubble_btn.setFixedWidth(80)
        bubble_btn.setCursor(Qt.PointingHandCursor)
        bubble_btn.clicked.connect(
            lambda: self.change_bubble_color_clicked.emit(self.char_id)
        )
        bubble_btn.setStyleSheet(f"""
            QPushButton {{
                background-color: transparent;
                color: #349971;
                border: 1px solid #C5E8D8;
                border-radius: 14px;
                padding: 4px 8px;
                font-size: 14px;
                font-weight: 700;
                font-family: {KOREAN_FONT};
            }}
            QPushButton:hover {{
                background-color: #E8F5EE;
            }}
        """)
        self._set_button_icon_with_text(bubble_btn, SVG_BUBBLE_SETTING, " 말풍선")
        bottom_row.addWidget(bubble_btn)

        # 크기 조절 버튼
        self.scale_btn = QPushButton(" 100%")
        self.scale_btn.setFixedHeight(28)
        self.scale_btn.setFixedWidth(80)
        self.scale_btn.setCursor(Qt.PointingHandCursor)
        self.scale_btn.clicked.connect(
            lambda: self.change_scale_clicked.emit(self.char_id)
        )
        self.scale_btn.setStyleSheet(f"""
            QPushButton {{
                background-color: transparent;
                color: #349971;
                border: 1px solid #C5E8D8;
                border-radius: 14px;
                padding: 4px 8px;
                font-size: 14px;
                font-weight: 700;
                font-family: {KOREAN_FONT};
            }}
            QPushButton:hover {{
                background-color: #E8F5EE;
            }}
        """)
        self._set_button_icon_with_text(self.scale_btn, SVG_SCALE, " 100%")
        bottom_row.addWidget(self.scale_btn)

        bottom_row.addStretch()

        # 캐릭터 삭제 버튼 (초록색, 호버시 빨간색)
        delete_btn = QPushButton(" 캐릭터 삭제")
        delete_btn.setFixedHeight(28)
        delete_btn.setCursor(Qt.PointingHandCursor)
        delete_btn.clicked.connect(lambda: self.remove_clicked.emit(self.char_id))
        delete_btn.setStyleSheet(f"""
            QPushButton {{
                background-color: white;
                color: #349971;
                border: 1px solid #349971;
                border-radius: 14px;
                padding: 4px 14px;
                font-size: 14px;
                font-weight: 700;
                font-family: {KOREAN_FONT};
            }}
            QPushButton:hover {{
                background-color: #FFF0F0;
                border-color: #E57373;
                color: #E57373;
            }}
        """)
        self._set_svg_icon(delete_btn, SVG_TRASH, 11)
        bottom_row.addWidget(delete_btn)

        main_layout.addLayout(bottom_row)
        self.setLayout(main_layout)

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

    def _set_button_icon_with_text(self, button, svg_data, text):
        """SVG 아이콘 + 텍스트 버튼 설정 (비율 유지)"""
        from PyQt5.QtSvg import QSvgRenderer

        renderer = QSvgRenderer(svg_data.encode("utf-8"))
        if renderer.isValid():
            # SVG 원본 크기 가져오기
            default_size = renderer.defaultSize()
            orig_w = default_size.width()
            orig_h = default_size.height()

            # 높이 12px 기준으로 스케일
            target_size = 12
            if orig_w >= orig_h:
                scale = target_size / orig_w
                new_w = target_size
                new_h = max(1, int(orig_h * scale))
            else:
                scale = target_size / orig_h
                new_h = target_size
                new_w = max(1, int(orig_w * scale))

            pixmap = render_svg_pixmap(svg_data, new_w, new_h)
            if pixmap is not None:
                button.setIcon(QIcon(pixmap))
                button.setIconSize(QSize(new_w, new_h))
        button.setText(text)

    def _load_card_pixmap(self, image_path):
        """카드 이미지용 QPixmap 로드 (GIF는 PIL로 첫 프레임 추출 후 100x100 스케일).

        __init__과 update_image에서 동일하게 쓰던 GIF-첫프레임 추출 로직을 통합.
        """
        if image_path.lower().endswith(".gif"):
            # GIF인 경우 PIL로 첫 프레임 추출
            try:
                from PIL import Image as PILImage
                from io import BytesIO

                gif = PILImage.open(image_path)
                gif.seek(0)
                frame = gif.convert("RGBA")
                data = BytesIO()
                frame.save(data, format="PNG")
                data.seek(0)
                pixmap = QPixmap()
                pixmap.loadFromData(data.read())
            except Exception as e:
                print(f"[GIF 로드 실패] {e}")
                pixmap = QPixmap(image_path)
        else:
            pixmap = QPixmap(image_path)

        if not pixmap.isNull():
            pixmap = pixmap.scaled(
                100, 100, Qt.KeepAspectRatio, Qt.SmoothTransformation
            )
        return pixmap

    def update_scale_display(self, scale_percent):
        """크기 표시 업데이트"""
        text = f" {scale_percent}%"
        self.scale_btn.setText(text)
        self._set_button_icon_with_text(self.scale_btn, SVG_SCALE, text)
        self.scale_btn.update()  # 화면 갱신 강제
        print(f"[CharacterCard] 크기 버튼 텍스트 변경: {text}")

    def on_toggle(self, checked):
        """토글 상태 변경"""
        self.is_active = checked
        self.toggle_label.setText("ON" if checked else "OFF")
        self.toggle_label.setStyleSheet(f"""
            background: transparent;
            color: {'#5A9C85' if checked else '#536E6C'};
            font-size: 12px;
            font-weight: 700;
            font-family: {KOREAN_FONT};
        """)
        # 오버레이 표시/숨기기
        self.inactive_overlay.setVisible(not checked)
        self.toggle_active.emit(self.char_id, checked)

    def set_active(self, active):
        """외부에서 활성화 상태 설정"""
        self.is_active = active
        self.active_toggle.setChecked(active)
        self.toggle_label.setText("ON" if active else "OFF")
        self.toggle_label.setStyleSheet(f"""
            background: transparent;
            color: {'#5A9C85' if active else '#536E6C'};
            font-size: 12px;
            font-weight: 700;
            font-family: {KOREAN_FONT};
        """)
        # 오버레이 표시/숨기기
        self.inactive_overlay.setVisible(not active)

    def edit_name(self):
        """이름 수정 다이얼로그"""
        dialog = NameEditDialog(self.char_name, self)
        if dialog.exec() == QDialog.Accepted:
            text = dialog.get_name()
            if text:
                self.char_name = text
                self.name_label.setText(text)
                self.name_changed.emit(self.char_id, text)

    def edit_catchphrase(self, event):
        """캐치프레이즈 수정 다이얼로그"""
        from PyQt5.QtWidgets import QInputDialog

        text, ok = QInputDialog.getText(
            self,
            "캐치프레이즈 수정",
            "캐치프레이즈를 입력하세요:",
            text=self.catchphrase
            if self.catchphrase != "캐치프레이즈를 입력하세요"
            else "",
        )
        if ok:
            self.catchphrase = text if text else "캐치프레이즈를 입력하세요"
            self.catchphrase_label.setText(self.catchphrase)
            self.catchphrase_changed.emit(self.char_id, self.catchphrase)

    def update_image(self, image_path):
        """이미지 업데이트 (GIF인 경우 첫 프레임 표시)"""
        self.image_path = image_path

        pixmap = self._load_card_pixmap(image_path)
        if not pixmap.isNull():
            self.image_label.setPixmap(pixmap)
