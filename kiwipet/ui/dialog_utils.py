"""다이얼로그 공용 유틸 (Kiwipet.py에서 분리)."""

from PyQt5.QtWidgets import QApplication, QWidget, QVBoxLayout, QScrollArea, QFrame


def make_dialog_scrollable(dialog, min_w=360, min_h=240, frac=0.92):
    """레이아웃이 이미 설치된 다이얼로그의 전체 내용을 스크롤 영역으로 감싼다.

    창을 화면보다 작게 줄여도 내용을 스크롤로 위/아래 이동할 수 있고, 강제 최소
    크기를 완화해 가장자리 드래그로 줄일 수 있으며, 초기 크기를 현재 모니터
    작업영역의 frac 비율 이내로 제한해 저장/취소 버튼이 화면 밖으로 밀리지 않게 한다.
    """
    from PyQt5.QtWidgets import QLayout

    old_layout = dialog.layout()
    if old_layout is None:
        return

    # 기존 레이아웃(과 그 안의 모든 위젯)을 content 위젯으로 이동
    content = QWidget()
    content.setLayout(old_layout)

    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QFrame.NoFrame)
    # 스크롤 영역/내용 위젯 배경을 투명 처리해 다이얼로그 배경색이 그대로 보이게
    scroll.setStyleSheet(
        "QScrollArea { border: none; background: transparent; }"
        " QScrollArea > QWidget > QWidget { background: transparent; }"
    )
    scroll.setWidget(content)

    wrapper = QVBoxLayout(dialog)
    wrapper.setContentsMargins(0, 0, 0, 0)
    wrapper.setSpacing(0)
    wrapper.setSizeConstraint(QLayout.SetNoConstraint)
    wrapper.addWidget(scroll)

    dialog.setMinimumSize(min_w, min_h)
    dialog.setMaximumSize(16777215, 16777215)
    try:
        screen = QApplication.primaryScreen()
        s = dialog.screen() if hasattr(dialog, "screen") else None
        if s is not None:
            screen = s
        avail = screen.availableGeometry()
        max_w = int(avail.width() * frac)
        max_h = int(avail.height() * frac)
        # 표시 전에는 자식 위젯의 스타일시트(글꼴 크기, padding)가 아직 적용되지 않아
        # sizeHint가 실제보다 작게 나온다 -> 먼저 적용시킨 뒤 크기를 잰다
        for child in content.findChildren(QWidget):
            child.ensurePolished()
        for child_layout in content.findChildren(QLayout):
            child_layout.invalidate()  # 안쪽 레이아웃의 캐시된 크기도 다시 계산
        old_layout.invalidate()
        hint = content.sizeHint()
        w = max(min_w, min(hint.width() + 4, max_w))
        h = max(min_h, min(hint.height() + 4, max_h))
        # 내용이 화면보다 길어 세로 스크롤바가 생기면 그 폭만큼 내용 영역이 좁아져
        # 버튼 글자가 잘리거나 가로 스크롤바가 생긴다 -> 스크롤바 폭만큼 창을 넓힘
        if hint.height() + 4 > max_h:
            w = min(w + scroll.verticalScrollBar().sizeHint().width(), max_w)
        dialog.resize(w, h)
    except Exception:
        pass
