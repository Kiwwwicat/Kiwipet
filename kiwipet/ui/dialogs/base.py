"""프레임리스 다이얼로그 공용 베이스 (Kiwipet.py 시절 6곳에 복붙되어 있던 스캐폴딩 통합).

원본 각 다이얼로그의 시각 동작(윈도우 플래그, 배경 컨테이너, 닫기 버튼 스타일·크기)은
값 변경 없이 그대로 재현한다. 새로 추가된 동작은 배경 드래그 이동 뿐이다
(RENEWAL_PLAN.md 4단계에서 승인된 신규 기능).
"""

from PyQt5.QtWidgets import QDialog, QWidget, QVBoxLayout, QPushButton, QLabel
from PyQt5.QtCore import Qt, QSize
from PyQt5.QtGui import QIcon

from kiwipet.icons import SVG_CLOSE, render_svg_pixmap

# 닫기 버튼 스타일 (원본 6곳 중 존재하던 2가지 변형 그대로)
_CLOSE_STYLE_PLAIN = "QPushButton { background: transparent; border: none; }"
_CLOSE_STYLE_HOVER = """
    QPushButton {
        background-color: transparent;
        border: none;
    }
    QPushButton:hover {
        background-color: rgba(142, 207, 181, 0.2);
        border-radius: 4px;
    }
"""


class BaseFramelessDialog(QDialog):
    """프레임리스 + 반투명 배경 다이얼로그 공통 베이스.

    제공하는 것:
    - 윈도우 플래그/속성 설정 (모든 하위 클래스 공통)
    - `_build_container`: 라운드 배경 컨테이너 생성 (원본별 크기·스타일 그대로 파라미터화)
    - `_create_close_button`: X 닫기 버튼 생성 (SVG_CLOSE 아이콘 + reject 연결)
    - 배경 드래그 이동 (신규)
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowFlags(Qt.Dialog | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self._drag_offset = None

    def _build_container(
        self,
        *,
        style,
        fixed_size=None,
        min_size=None,
        object_name=None,
        wrap_layout=False,
    ):
        """라운드 배경 컨테이너 생성.

        정확히 fixed_size 또는 min_size 중 하나만 넘긴다.

        - fixed_size=(w, h): setFixedSize + 컨테이너에 동일 geometry를 직접 부여
          (원본 ScaleDialog/NameEditDialog/DeleteConfirmDialog/DirectionDialog 패턴).
          wrap_layout=True면 추가로 dialog 레벨 QVBoxLayout으로도 감싼다
          (원본 ScaleDialog가 이렇게 되어 있었음 - 최종 geometry는 동일하므로
          시각적으로는 차이 없지만 원본 구조를 그대로 재현하기 위해 옵션으로 남김).
        - min_size=(w, h): setMinimumSize + dialog 레벨 QVBoxLayout으로 컨테이너를
          감싼다 (원본 PersonalityDialog/RelationshipDialog 패턴).

        style은 각 다이얼로그가 갖고 있던 QSS 문자열을 그대로 전달한다 - 배경색,
        테두리, border-radius 등은 여기서 하드코딩하지 않고 호출부 값을 그대로 쓴다.
        """
        container = QWidget(self)
        if object_name:
            container.setObjectName(object_name)
        container.setStyleSheet(style)

        if fixed_size is not None:
            w, h = fixed_size
            self.setFixedSize(w, h)
            container.setGeometry(0, 0, w, h)
            if wrap_layout:
                dialog_layout = QVBoxLayout(self)
                dialog_layout.setContentsMargins(0, 0, 0, 0)
                dialog_layout.addWidget(container)
        else:
            w, h = min_size
            self.setMinimumSize(w, h)
            dialog_layout = QVBoxLayout(self)
            dialog_layout.setContentsMargins(0, 0, 0, 0)
            dialog_layout.addWidget(container)

        return container

    def _create_close_button(self, size=24, hover=False, icon_size=20):
        """X 닫기 버튼 생성 (SVG_CLOSE 아이콘 렌더 + reject 연결).

        size: 버튼 자체 크기(px). 원본은 대부분 24, ScaleDialog만 28.
        hover: True면 hover 시 옅은 초록 배경(원본 Personality/ScaleDialog),
               False면 순수 투명(원본 나머지 4곳).
        icon_size: 렌더링할 아이콘 픽스맵 크기. 원본 전부 20으로 동일.
        """
        btn = QPushButton()
        btn.setFixedSize(size, size)
        btn.setCursor(Qt.PointingHandCursor)
        btn.clicked.connect(self.reject)

        pixmap = render_svg_pixmap(SVG_CLOSE, icon_size, icon_size)
        if pixmap is not None:
            btn.setIcon(QIcon(pixmap))
            btn.setIconSize(QSize(icon_size, icon_size))

        btn.setStyleSheet(_CLOSE_STYLE_HOVER if hover else _CLOSE_STYLE_PLAIN)
        return btn

    # ------------------------------------------------------------------
    # 배경 드래그 이동 (신규 동작 - RENEWAL_PLAN.md 4단계에서 승인)
    # ------------------------------------------------------------------
    @staticmethod
    def _is_draggable_child(child):
        """배경(빈 QWidget 컨테이너) 또는 QLabel 위 클릭만 드래그 시작을 허용한다.

        버튼/입력창 등 상호작용 위젯은 자체적으로 마우스 이벤트를 소비(accept)하므로
        Qt 이벤트 전파상 보통 이 핸들러까지 도달하지 않지만, 방어적으로 한 번 더
        걸러낸다 - 만에 하나 이벤트가 전파돼 와도 버튼/입력창 위에서는 드래그하지 않음.
        """
        if child is None:
            return True
        if isinstance(child, QLabel):
            return True
        if type(child) is QWidget:
            return True
        return False

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and self._is_draggable_child(
            self.childAt(event.pos())
        ):
            self._drag_offset = event.globalPos() - self.frameGeometry().topLeft()
            event.accept()
            return
        self._drag_offset = None
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._drag_offset is not None and (event.buttons() & Qt.LeftButton):
            self.move(event.globalPos() - self._drag_offset)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self._drag_offset is not None:
            self._drag_offset = None
            event.accept()
            return
        super().mouseReleaseEvent(event)
