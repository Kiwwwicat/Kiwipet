"""ToggleSwitch / IconButton 위젯 (Kiwipet.py에서 분리)."""

from PyQt5.QtWidgets import QWidget, QPushButton
from PyQt5.QtCore import Qt
from PyQt5.QtCore import pyqtSignal as Signal
from PyQt5.QtGui import QPainter, QColor, QPen, QPainterPath


class ToggleSwitch(QWidget):
    """iOS 스타일 토글 스위치 - 33x17 크기"""

    toggled = Signal(bool)
    rightClicked = Signal()  # 우클릭 시그널

    def __init__(self, checked=True, parent=None):
        super().__init__(parent)
        self._checked = checked
        self.setFixedSize(33, 17)
        self.setCursor(Qt.PointingHandCursor)

    @property
    def checked(self):
        return self._checked

    @checked.setter
    def checked(self, value):
        self._checked = value
        self.update()

    def isChecked(self):
        return self._checked

    def setChecked(self, checked):
        self._checked = checked
        self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.RightButton:
            self.rightClicked.emit()
        else:
            self._checked = not self._checked
            self.toggled.emit(self._checked)
            self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        # 배경
        if self._checked:
            # ON: 파스텔 민트 배경
            painter.setBrush(QColor("#8ECFB5"))
            painter.setPen(Qt.NoPen)
        else:
            # OFF: 어두운 민트 배경
            painter.setBrush(QColor("#536E6C"))
            painter.setPen(Qt.NoPen)

        painter.drawRoundedRect(0, 0, self.width(), self.height(), 8, 8)

        # 흰색 원 (지름 약 14)
        circle_diameter = 14
        circle_y = (self.height() - circle_diameter) // 2
        if self._checked:
            # ON: 흰색 원 오른쪽
            circle_x = self.width() - circle_diameter - 2
        else:
            # OFF: 흰색 원 왼쪽
            circle_x = 2

        painter.setBrush(QColor("#FFFFFF"))
        painter.setPen(Qt.NoPen)
        painter.drawEllipse(circle_x, circle_y, circle_diameter, circle_diameter)



class IconButton(QPushButton):
    """미니멀한 아이콘 버튼 - 귀여운 파스텔 민트"""

    def __init__(self, icon_type, parent=None):
        super().__init__(parent)
        self.icon_type = icon_type  # 'pen', 'palette', 'scale'
        self.setFixedSize(28, 28)
        self.setCursor(Qt.PointingHandCursor)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        # 호버 효과 - 연한 민트
        if self.underMouse():
            painter.fillRect(self.rect(), QColor("#E8F5EE"))

        # 아이콘 색상 - 파스텔 민트
        icon_color = QColor("#8ECFB5")
        pen = QPen(icon_color)
        pen.setWidth(2)
        pen.setCapStyle(Qt.RoundCap)
        pen.setJoinStyle(Qt.RoundJoin)
        painter.setPen(pen)

        cx, cy = self.width() // 2, self.height() // 2

        if self.icon_type == "pen":
            # 단정한 연필 아이콘 (대각선 연필)
            painter.setPen(QPen(icon_color, 2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            # 연필 몸체 (기울어진 사각형)
            path = QPainterPath()
            path.moveTo(18, 6)
            path.lineTo(22, 10)
            path.lineTo(10, 22)
            path.lineTo(6, 18)
            path.closeSubpath()
            painter.drawPath(path)
            # 연필 끝 (삼각형)
            painter.drawLine(6, 18, 4, 24)
            painter.drawLine(10, 22, 4, 24)
            # 연필 끝 선
            painter.drawLine(6, 18, 10, 22)

        elif self.icon_type == "palette":
            # 물방울/색상 아이콘 (3개의 겹친 원)
            painter.setPen(Qt.NoPen)
            # 연한 핑크 원
            painter.setBrush(QColor("#FFB5BA"))
            painter.drawEllipse(4, 8, 10, 10)
            # 연한 노랑 원
            painter.setBrush(QColor("#FFE5A0"))
            painter.drawEllipse(11, 5, 10, 10)
            # 연한 민트 원
            painter.setBrush(QColor("#8ECFB5"))
            painter.drawEllipse(9, 13, 10, 10)

        elif self.icon_type == "scale":
            # 확대경 아이콘
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(icon_color, 2))
            painter.drawEllipse(5, 5, 14, 14)
            painter.setPen(QPen(icon_color, 3, Qt.SolidLine, Qt.RoundCap))
            painter.drawLine(17, 17, 23, 23)
