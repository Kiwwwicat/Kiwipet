"""CharacterWidget - 데스크톱 위에 떠다니는 캐릭터 위젯 (Kiwipet.py에서 분리)."""

import random
import math

from PyQt5.QtWidgets import QWidget, QApplication
from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtCore import pyqtSignal as Signal
from PyQt5.QtGui import (
    QPixmap,
    QPainter,
    QFont,
    QColor,
    QPen,
    QPainterPath,
    QTransform,
    QMovie,
)

from kiwipet.theme import KOREAN_FONT
from kiwipet import winplat
from kiwipet.ai import (
    get_cached_dialogue,
    get_temp_dialogue,
    is_ai_enabled,
    generate_time_weather_dialogue,
    get_time_period,
)
from kiwipet.ui.interaction_data import (
    FEELING_EMOJIS,
    JUMP_PROBS,
    PUSH_STRENGTHS,
    FEELING_SEQUENCES,
    SAME_FEELING_EVENTS,
    ASYMMETRIC_EVENTS,
    EVENT_MOTIONS,
    MOTION_MAX_DURATION,
)


class CharacterWidget(QWidget):
    time_dialogue_ready = Signal(str)

    def __init__(
        self,
        image_path,
        char_id,
        facing_direction="front",
        scale=100,
        bubble_color="#81C784",
        bubble_size=100,
    ):
        super().__init__()
        # 설정/백업 파일에서 온 scale 방어: 비숫자/0/음수/초대형 값이면 위젯이 깨지거나
        # 화면 전체를 덮는 투명 창이 되어 바탕화면 클릭을 가로챔 (UI 슬라이더 상한 1000)
        if not isinstance(scale, (int, float)) or isinstance(scale, bool) or scale != scale:
            scale = 100
        elif not (10 <= scale <= 1000):
            scale = int(min(1000, max(10, scale)))
        self.char_id = char_id
        self.image_path = image_path
        self.initial_facing = facing_direction
        self.scale = scale
        self.bubble_color = QColor(bubble_color)
        self.bubble_size = bubble_size  # 말풍선 크기 (%)
        self.relationships = {}  # {other_char_id: relationship_type}
        self.dialogues = {"기본": []}  # {'기본': [...], 'char_0': [...]}
        self.personality = ""  # 캐릭터 성격 설명
        self.background_story = ""  # 캐릭터 배경 스토리 (선택)
        self.nicknames = {}  # {other_char_id: "호칭"} - 다른 캐릭터를 부르는 호칭
        self.stories = {}  # {other_char_id: "서사"} - 다른 캐릭터와의 서사
        self.ai_auto_generate = True  # AI 대사 자동생성 활성화 여부
        self.char_name = f"캐릭터 {char_id + 1}"  # 캐릭터 이름
        self.catchphrase = ""  # 캐릭터 캐치프레이즈
        self.sample_dialogues = []  # 샘플 대사 목록
        self.generating_status = ""  # 대사 생성 중 표시
        self.is_previewing_bubble = False  # 말풍선 미리보기 중인지
        self.setWindowFlags(Qt.WindowStaysOnTopHint | Qt.FramelessWindowHint | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground)
        # 투명 영역에서도 마우스 이벤트 받기
        self.setAttribute(Qt.WA_TransparentForMouseEvents, False)

        # 드래그 관련
        self.dragging = False
        self.drag_start_pos = None
        self.drag_start_widget_pos = None
        self.was_clicked = False

        # 시간 기반 상태
        self.time_dialogue_timer = 0

        # 크기: GIF 로드 전에 설정 (QMovie.start()가 __init__ 중 first frameChanged를
        # 동기 발화하면 on_gif_frame_changed가 self.size를 쓰기 때문)
        self.size = int(100 * (scale / 100))

        # GIF 지원
        self.is_gif = image_path.lower().endswith(".gif")
        self.gif_movie = None

        # 이미지 로드
        try:
            if self.is_gif:
                # GIF 파일인 경우 QMovie 사용
                self.gif_movie = QMovie(image_path)
                if self.gif_movie.isValid():
                    self.gif_movie.setCacheMode(QMovie.CacheAll)
                    # 시그널 먼저 연결
                    self.gif_movie.frameChanged.connect(self.on_gif_frame_changed)
                    # 애니메이션 시작
                    self.gif_movie.start()
                    # 첫 프레임 가져오기 (start 후에)
                    self.original_pixmap = self.gif_movie.currentPixmap()
                    # pixmap이 유효하지 않으면 일반 이미지로 로드 시도
                    if self.original_pixmap.isNull():
                        print(
                            f"[GIF] 첫 프레임 로드 실패, 일반 이미지로 시도: {image_path}"
                        )
                        self.original_pixmap = QPixmap(image_path)
                        self.is_gif = False
                        self.gif_movie.stop()
                        self.gif_movie = None
                    else:
                        print(
                            f"[GIF] 로드 성공: {image_path}, 프레임 수: {self.gif_movie.frameCount()}, 상태: {self.gif_movie.state()}"
                        )
                else:
                    print(f"[GIF] 유효하지 않은 GIF, 일반 이미지로 시도: {image_path}")
                    self.original_pixmap = QPixmap(image_path)
                    self.is_gif = False
                    self.gif_movie = None
            else:
                self.original_pixmap = QPixmap(image_path)

            # pixmap이 여전히 유효하지 않으면 기본 이미지 생성
            if self.original_pixmap.isNull():
                print(f"[이미지] 로드 실패, 기본 이미지 생성: {image_path}")
                self.original_pixmap = QPixmap(100, 100)
                self.original_pixmap.fill(QColor(200, 200, 200))
        except Exception as e:
            print(f"[이미지] 로드 오류: {e}")
            self.original_pixmap = QPixmap(100, 100)
            self.original_pixmap.fill(QColor(200, 200, 200))
            self.is_gif = False
            self.gif_movie = None

        self.pixmap = self.original_pixmap.scaled(
            self.size, self.size, Qt.KeepAspectRatio, Qt.SmoothTransformation
        )

        # 투명 영역 분석하여 발 위치 계산
        self.foot_offset = self.calculate_foot_offset(self.pixmap)
        # 투명 영역 분석하여 머리 위치 계산
        self.head_offset = self.calculate_head_offset(self.pixmap)
        # 스케일 변경 시 전픽셀 재스캔 대신 비율 환산에 쓸 기준값
        # (크기 슬라이더 드래그 중 매 틱 재스캔하면 UI가 멈춤)
        _base_h = max(1, self.pixmap.height())
        self._foot_ratio = self.foot_offset / _base_h
        self._head_ratio = self.head_offset / _base_h

        # 초기 방향에 따라 이미지 설정
        self._make_directional_pixmaps(self.pixmap)

        self.setFixedSize(
            self.size + 120, self.size + 150
        )  # 높이 추가로 말풍선 + 점프 스케일 공간 확보

        # 이동 관련 변수
        self.velocity_x = random.choice([-2, -1.5, 1.5, 2])
        self.velocity_y = 0
        self.gravity = 0.8
        self.max_fall_speed = 15  # 최대 낙하 속도
        self.is_jumping = False
        self.on_ground = True
        self.facing_right = self.velocity_x > 0

        # 점프 관련
        self.jump_power = random.uniform(-8, -10)
        self.jump_cooldown = 0

        # 점프 스케일 애니메이션
        self.jump_scale = 1.0  # 현재 스케일 (1.0 = 100%)
        self.jump_scale_target = 1.0  # 목표 스케일

        # 멈춤/걷기 상태
        self.is_moving = True
        self.state_timer = random.randint(60, 180)

        # 상호작용 관련
        self.speech_bubble = None
        self.bubble_timer = 0
        self.interaction_cooldown = 0

        # 긴 이벤트 관련
        self.in_event = False
        self.event_type = None
        self.event_partner = None
        self.event_frame = 0
        self.event_duration = 0
        self.event_data = {}  # 이벤트별 추가 데이터

        # 화면 정보 (작업 표시줄 제외한 사용 가능 영역)
        screen = QApplication.primaryScreen().availableGeometry()
        self.screen_geometry = screen  # 모니터 선택용
        self.screen_width = screen.width()
        self.screen_height = screen.height()
        self.screen_x = screen.x()  # 모니터 시작 X 좌표 (멀티모니터용)
        self.screen_y = screen.y()  # 모니터 시작 Y 좌표 (멀티모니터용)

        # foot_offset 제한 (캐릭터 높이의 1/2 이하로)
        self._clamp_foot_offset()

        # ground_level 계산 - 위젯 하단이 화면 하단(작업표시줄 위)에 딱 붙도록
        # 캐릭터 이미지는 위젯 하단에 그려지므로, 위젯 y = screen_bottom - widget_height
        self.ground_level = self.screen_y + self.screen_height - self.height()

        # 창 위에 있는지 체크
        self.on_window = False
        self.window_top = 0

        # 시작 위치 (바닥)
        start_x = self.screen_x + random.randint(
            0, max(0, self.screen_width - self.width())
        )
        self.move(start_x, self.ground_level)

        # 이동 타이머
        self.timer = QTimer()
        self.timer.timeout.connect(self.update_position)
        self.timer.start(30)

        # 워커 스레드에서 안전하게 말풍선을 갱신하기 위한 시그널 연결
        self.time_dialogue_ready.connect(self._on_time_dialogue_ready)

        self.show()

    def _make_directional_pixmaps(self, pixmap):
        """initial_facing에 맞춰 pixmap_left/pixmap_right를 설정
        (__init__ / update_scale / on_gif_frame_changed 공통 로직)"""
        if self.initial_facing == "right":
            self.pixmap_left = pixmap.transformed(QTransform().scale(-1, 1))
            self.pixmap_right = pixmap
        elif self.initial_facing == "left":
            self.pixmap_left = pixmap
            self.pixmap_right = pixmap.transformed(QTransform().scale(-1, 1))
        else:  # 'front'
            self.pixmap_left = pixmap
            self.pixmap_right = pixmap

    def _clamp_foot_offset(self):
        """foot_offset을 현재 pixmap 높이의 1/2 이하로 제한
        (__init__ / update_scale 공통 로직)"""
        max_foot_offset = self.pixmap.height() // 2
        self.foot_offset = min(self.foot_offset, max_foot_offset)

    def _on_time_dialogue_ready(self, dialogue):
        """시간/계절 대사 생성 결과를 메인 스레드에서 반영 (Signal 슬롯)"""
        if dialogue and self.bubble_timer == 0:
            self.speech_bubble = dialogue
            self.bubble_timer = 120

    def get_current_x_bounds(self):
        """현재 캐릭터에 적용할 좌우 경계(left, right)를 반환.
        전체 모니터 모드면 모든 모니터를 아우르는 범위, 아니면 단일 모니터 범위."""
        if getattr(self, "use_all_monitors", False):
            screens = QApplication.screens()
            if screens:
                left = min(s.geometry().x() for s in screens)
                right = max(s.geometry().x() + s.geometry().width() for s in screens)
                return left, right - self.width()
        screen_left = getattr(self, "screen_x", 0)
        return screen_left, screen_left + self.screen_width - self.width()

    def calculate_foot_offset(self, pixmap):
        """이미지의 투명 영역을 분석하여 발 위치(하단 여백) 계산"""
        if pixmap.isNull():
            return 0

        # QPixmap을 QImage로 변환
        image = pixmap.toImage()
        width = image.width()
        height = image.height()

        # 아래에서 위로 스캔하여 불투명 픽셀이 있는 마지막 행 찾기
        last_opaque_row = height - 1

        for y in range(height - 1, -1, -1):
            has_opaque = False
            for x in range(width):
                # 알파값 확인 (0=투명, 255=불투명)
                pixel = image.pixel(x, y)
                alpha = (pixel >> 24) & 0xFF
                if alpha > 10:  # 거의 투명하지 않은 픽셀
                    has_opaque = True
                    break
            if has_opaque:
                last_opaque_row = y
                break

        # 발 위치 = 이미지 높이 - 마지막 불투명 행 - 1
        foot_offset = height - last_opaque_row - 1

        print(
            f"[투명도 분석] 이미지 높이: {height}, 마지막 불투명 행: {last_opaque_row}, foot_offset: {foot_offset}"
        )

        return foot_offset

    def calculate_head_offset(self, pixmap):
        """이미지의 상단 투명 영역을 분석하여 머리 위치(상단 여백) 계산"""
        if pixmap.isNull():
            return 0

        # QPixmap을 QImage로 변환
        image = pixmap.toImage()
        width = image.width()
        height = image.height()

        # 위에서 아래로 스캔하여 불투명 픽셀이 있는 첫 행 찾기
        first_opaque_row = 0

        for y in range(height):
            has_opaque = False
            for x in range(width):
                pixel = image.pixel(x, y)
                alpha = (pixel >> 24) & 0xFF
                if alpha > 10:
                    has_opaque = True
                    break
            if has_opaque:
                first_opaque_row = y
                break

        print(
            f"[투명도 분석] 첫 불투명 행: {first_opaque_row}, head_offset: {first_opaque_row}"
        )

        return first_opaque_row

    def get_current_ground_level(self, x=None):
        """현재 캐릭터 위치에 해당하는 모니터의 ground_level을 동적으로 계산"""
        if x is None:
            x = self.x()

        # 전체 모니터 모드가 아니면 기존 ground_level 사용
        if not getattr(self, "use_all_monitors", False):
            return self.ground_level

        # 현재 위치가 어느 모니터에 있는지 찾기
        screens = QApplication.screens()
        char_center_x = x + self.width() // 2

        for i in range(len(screens)):
            screen_geo = screens[i].geometry()
            if screen_geo.x() <= char_center_x < screen_geo.x() + screen_geo.width():
                # 이 모니터의 availableGeometry (작업표시줄 제외)
                available_geo = screens[i].availableGeometry()
                # 이 모니터의 ground_level 계산
                monitor_ground = (
                    available_geo.y() + available_geo.height() - self.height()
                )
                return monitor_ground

        # 못 찾으면 기본 ground_level 반환
        return self.ground_level

    def show_dialogue(self, text, duration=180):
        """말풍선 표시"""
        self.speech_bubble = text
        self.bubble_timer = duration
        self.update()

    def hide_dialogue(self):
        """말풍선 숨기기"""
        self.speech_bubble = None
        self.bubble_timer = 0
        self.update()

    def update_scale(self, new_scale):
        """크기 업데이트"""
        self.scale = new_scale
        old_size = self.size
        self.size = int(100 * (new_scale / 100))

        # GIF인 경우 현재 프레임 기준으로, 아닌 경우 original_pixmap 기준
        if self.is_gif and self.gif_movie:
            current_pixmap = self.gif_movie.currentPixmap()
            if not current_pixmap.isNull():
                self.pixmap = current_pixmap.scaled(
                    self.size, self.size, Qt.KeepAspectRatio, Qt.SmoothTransformation
                )
            else:
                self.pixmap = self.original_pixmap.scaled(
                    self.size, self.size, Qt.KeepAspectRatio, Qt.SmoothTransformation
                )
        else:
            self.pixmap = self.original_pixmap.scaled(
                self.size, self.size, Qt.KeepAspectRatio, Qt.SmoothTransformation
            )

        # 오프셋은 초기 분석값의 비율로 환산 (슬라이더 valueChanged마다
        # 전픽셀 스캔 2회를 돌리면 드래그 중 UI가 정지함)
        _h = self.pixmap.height()
        self.foot_offset = int(self._foot_ratio * _h)
        self.head_offset = int(self._head_ratio * _h)

        self._make_directional_pixmaps(self.pixmap)

        self.setFixedSize(
            self.size + 120, self.size + 150
        )  # 높이 추가로 말풍선 + 점프 스케일 공간 확보

        # foot_offset 제한 (캐릭터 높이의 1/2 이하로)
        self._clamp_foot_offset()

        # foot_offset 제한 및 ground_level 계산
        screen_y = getattr(self, "screen_y", 0)
        # 위젯 하단이 화면 하단(작업표시줄 위)에 딱 붙도록
        self.ground_level = screen_y + self.screen_height - self.height()

        # 현재 y 위치가 ground_level 아래로 내려갔으면 ground_level로 재조정
        current_y = self.y()
        if current_y > self.ground_level:
            self.move(self.x(), self.ground_level)

        self.update()

    def on_gif_frame_changed(self, frame_number):
        """GIF 프레임 변경 시 호출"""
        try:
            if self.gif_movie and self.is_gif:
                current_pixmap = self.gif_movie.currentPixmap()
                if not current_pixmap.isNull():
                    # 현재 크기로 스케일
                    self.pixmap = current_pixmap.scaled(
                        self.size,
                        self.size,
                        Qt.KeepAspectRatio,
                        Qt.SmoothTransformation,
                    )
                    # 방향에 따라 pixmap 업데이트
                    self._make_directional_pixmaps(self.pixmap)
                    self.update()
        except Exception as e:
            print(f"[GIF] 프레임 업데이트 오류: {e}")

    def paintEvent(self, event):
        try:
            painter = QPainter(self)
            painter.setRenderHint(QPainter.Antialiasing)
            painter.setRenderHint(QPainter.SmoothPixmapTransform)

            # pixmap_right가 없으면 리턴
            if not hasattr(self, "pixmap_right") or self.pixmap_right is None:
                return

            # 캐릭터 그리기 - 위젯 하단에 배치 (말풍선 공간은 위에)
            char_x = 60
            # 캐릭터를 위젯 하단에 정확히 맞춤 + foot_offset 적용 (투명 영역만큼 아래로)
            foot_offset = getattr(self, "foot_offset", 0)
            char_y = self.height() - self.pixmap_right.height() + foot_offset

            # 그릴 픽스맵 선택
            if self.initial_facing == "front":
                current_pixmap = self.pixmap_right
            else:
                if getattr(self, "facing_right", True):
                    current_pixmap = self.pixmap_right
                else:
                    current_pixmap = getattr(self, "pixmap_left", self.pixmap_right)

            # 말풍선 그리기 (캐릭터 그리기 전에 먼저 - 캐릭터 머리 위에)
            if self.speech_bubble and self.bubble_timer > 0:
                self.draw_speech_bubble(painter, char_x, char_y, current_pixmap.width())

            # 캐릭터 그리기 (스케일 없이 단순하게)
            painter.drawPixmap(char_x, char_y, current_pixmap)

            # AI 대사 생성 중 표시
            if getattr(self, "generating_status", ""):
                self.draw_generating_status(painter, char_y)
        except Exception:
            # 오류 시 기본 그리기 시도 (기존 painter가 active면 재생성 불가)
            try:
                if painter.isActive():
                    painter.end()
                if hasattr(self, "pixmap_right") and self.pixmap_right:
                    painter = QPainter(self)
                    painter.drawPixmap(60, 10, self.pixmap_right)
            except Exception:
                pass

    def draw_generating_status(self, painter, char_y):
        """AI 대사 생성 중 상태 표시 (연한 글씨)"""
        if not hasattr(self, "pixmap_right") or self.pixmap_right is None:
            return

        painter.save()

        font = QFont(KOREAN_FONT, 8)
        font.setWeight(QFont.Bold)
        painter.setFont(font)

        # 연한 회색
        painter.setPen(QColor(150, 150, 150, 180))

        # 캐릭터 바로 아래에 표시
        text = self.generating_status
        metrics = painter.fontMetrics()
        text_width = metrics.horizontalAdvance(text)

        # 캐릭터 이미지 위치 기준
        char_x = 60
        char_height = self.pixmap_right.height()

        x = char_x + self.pixmap_right.width() // 2 - text_width // 2
        y = char_y + char_height + 12  # 캐릭터 바로 아래

        painter.drawText(x, y, text)
        painter.restore()

    def draw_speech_bubble(self, painter, char_x, char_y, char_width):
        """말풍선 그리기 - 캐릭터 머리 위 중앙에서 위로 확장"""
        # painter 상태 저장
        painter.save()

        # 말풍선 크기 스케일 적용
        size_scale = self.bubble_size / 100.0

        # 이모티콘인지 체크 - 한글/영문이 없고 길이가 짧은 경우만
        def has_text(s):
            for c in s:
                if "\uac00" <= c <= "\ud7a3":  # 한글
                    return True
                if "a" <= c.lower() <= "z":  # 영문
                    return True
            return False

        is_emoji = len(self.speech_bubble) <= 2 and not has_text(self.speech_bubble)

        # 텍스트 크기 - 크기 스케일 적용
        base_font_size = 12 if is_emoji else 10
        scaled_font_size = max(8, int(base_font_size * size_scale))

        font = QFont(KOREAN_FONT, scaled_font_size)
        # 이모티콘은 Medium, 텍스트는 Bold
        if is_emoji:
            font.setWeight(QFont.Medium)
        else:
            font.setWeight(QFont.Bold)
        painter.setFont(font)
        metrics = painter.fontMetrics()

        # 최대 너비 설정 (긴 텍스트 줄바꿈용) - 스케일 적용
        max_bubble_width = int(160 * size_scale)

        # 텍스트 줄바꿈 처리
        text = self.speech_bubble
        text_width = metrics.horizontalAdvance(text)

        # 패딩 스케일 적용
        base_padding_x = 6 if is_emoji else 12
        base_padding_y = 4 if is_emoji else 8
        padding_x = int(base_padding_x * size_scale)
        padding_y = int(base_padding_y * size_scale)

        lines = []
        if text_width > max_bubble_width - padding_x * 2:
            # 단어 단위로 줄바꿈 (띄어쓰기 기준)
            words = text.split(" ")
            current_line = ""

            for word in words:
                if not current_line:
                    test_line = word
                else:
                    test_line = current_line + " " + word

                if (
                    metrics.horizontalAdvance(test_line)
                    > max_bubble_width - padding_x * 2
                ):
                    # 현재 줄이 있으면 저장
                    if current_line:
                        lines.append(current_line)
                        current_line = word
                    else:
                        # 단어가 너무 길면 글자 단위로 나눔
                        for char in word:
                            test_char = current_line + char
                            if (
                                metrics.horizontalAdvance(test_char)
                                > max_bubble_width - padding_x * 2
                            ):
                                if current_line:
                                    lines.append(current_line)
                                current_line = char
                            else:
                                current_line = test_char
                else:
                    current_line = test_line

            if current_line:
                lines.append(current_line)
        else:
            lines = [text]

        # 가장 긴 줄의 너비 계산
        max_line_width = max(metrics.horizontalAdvance(line) for line in lines)
        text_height = metrics.height()
        total_text_height = text_height * len(lines)

        # 말풍선 크기 계산
        bubble_width = max_line_width + padding_x * 2
        bubble_height = total_text_height + padding_y * 2

        # 꼬리 크기
        tail_size = int(6 * size_scale)
        tail_height = int(8 * size_scale)

        # 말풍선 위치 - 캐릭터 중앙 위에 배치
        char_center_x = char_x + char_width // 2
        bubble_x = char_center_x - bubble_width // 2

        # head_offset을 적용하여 실제 캐릭터 머리 바로 위에 말풍선 배치
        head_offset = getattr(self, "head_offset", 0)
        actual_head_y = char_y + head_offset  # 실제 캐릭터 머리 위치

        bubble_bottom = (
            actual_head_y - tail_height - 2
        )  # 캐릭터 머리 위 (꼬리 공간 확보)
        bubble_y = bubble_bottom - bubble_height  # 위로 확장

        # 말풍선이 위젯 영역을 벗어나지 않도록 조정
        if bubble_y < 2:
            bubble_y = 2
            bubble_bottom = bubble_y + bubble_height
        if bubble_x < 2:
            bubble_x = 2
        if bubble_x + bubble_width > self.width() - 2:
            bubble_x = self.width() - bubble_width - 2

        # 색상 - 더 진하게
        base_color = self.bubble_color
        h, s, v, a = base_color.getHsv()
        darker_color = QColor.fromHsv(h, min(255, s + 40), max(0, v - 50))

        # 전체 말풍선 패스 (라운드 사각형 + 아래쪽 꼬리)
        full_path = QPainterPath()

        # 라운드 사각형 시작 - 스케일 적용
        radius = int(8 * size_scale)

        # 상단 왼쪽부터 시계방향으로 그리기
        full_path.moveTo(bubble_x + radius, bubble_y)

        # 상단 라인
        full_path.lineTo(bubble_x + bubble_width - radius, bubble_y)
        full_path.arcTo(
            bubble_x + bubble_width - radius * 2,
            bubble_y,
            radius * 2,
            radius * 2,
            90,
            -90,
        )

        # 오른쪽 라인
        full_path.lineTo(bubble_x + bubble_width, bubble_bottom - radius)
        full_path.arcTo(
            bubble_x + bubble_width - radius * 2,
            bubble_bottom - radius * 2,
            radius * 2,
            radius * 2,
            0,
            -90,
        )

        # 하단 라인 (꼬리 직전까지) - 꼬리가 아래쪽(캐릭터 쪽)을 향함
        tail_center_x = bubble_x + bubble_width // 2

        full_path.lineTo(tail_center_x + tail_size, bubble_bottom)

        # 꼬리 삼각형 (아래쪽으로)
        full_path.lineTo(tail_center_x, bubble_bottom + tail_height)
        full_path.lineTo(tail_center_x - tail_size, bubble_bottom)

        # 하단 라인 계속
        full_path.lineTo(bubble_x + radius, bubble_bottom)
        full_path.arcTo(
            bubble_x, bubble_bottom - radius * 2, radius * 2, radius * 2, 270, -90
        )

        # 왼쪽 라인
        full_path.lineTo(bubble_x, bubble_y + radius)
        full_path.arcTo(bubble_x, bubble_y, radius * 2, radius * 2, 180, -90)

        full_path.closeSubpath()

        # 말풍선 그리기 - 테두리 두께도 스케일 적용
        border_width = max(1.5, 2.5 * size_scale)
        painter.setBrush(QColor(255, 255, 255, 240))
        painter.setPen(QPen(darker_color, border_width))
        painter.drawPath(full_path)

        # 텍스트 (진한 색상) - 여러 줄 지원
        painter.setPen(darker_color)
        for i, line in enumerate(lines):
            text_x = bubble_x + padding_x
            text_y = bubble_y + padding_y + metrics.ascent() + (i * text_height)
            painter.drawText(text_x, text_y, line)

        # painter 상태 복원
        painter.restore()

    def _finish_move(self, new_x, new_y):
        """update_position / _apply_physics 공통 마무리 로직:
        방향(마주보기) 업데이트, 실제 이동, 말풍선 타이머 감소, 상호작용 쿨다운 감소, 리페인트 요청.
        (두 메서드에서 완전히 동일했던 꼬리 블록만 추출 - 중력/벽충돌/착지 로직은
        경로별로 미묘하게 달라 각자 자리에 그대로 둠. 자세한 사유는 update_position/
        _apply_physics 주석 참고.)"""
        # 방향 업데이트 (이벤트 중에는 방향 유지 - 마주보기)
        if not self.in_event:
            if self.velocity_x > 0:
                self.facing_right = True
            elif self.velocity_x < 0:
                self.facing_right = False

        self.move(int(new_x), int(new_y))

        # 말풍선 타이머
        if self.bubble_timer > 0:
            self.bubble_timer -= 1
            if self.bubble_timer == 0:
                self.speech_bubble = None

        # 상호작용 쿨다운
        if self.interaction_cooldown > 0:
            self.interaction_cooldown -= 1

        self.update()

    def update_position(self):
        """위치 업데이트 - 통통 뛰어다니기"""
        # 필수 속성 체크
        if not hasattr(self, "pixmap_right") or self.pixmap_right is None:
            return

        if self.dragging:
            return

        # 긴 이벤트 진행 중
        if self.in_event:
            self.update_long_event()
            # 이벤트 중에도 중력과 위치 업데이트는 적용
            self._apply_physics()
            return

        # 기본 대사 랜덤 표시 (0.2% 확률, 혼자서도 말함)
        if random.random() < 0.002 and self.bubble_timer == 0:
            # 이모티콘 fallback
            solo_emojis = ["😊", "✨", "💭", "🎵", "😌", "🌸", "💫", "🍀"]

            # 캐시된 AI 대사가 있으면 API 꺼져도 표시
            ai_dialogue = (
                get_cached_dialogue(self.char_id, "solo")
                if getattr(self, "personality", "")
                else None
            )

            # AI 대사만 사용 (수동 대사는 말투 참고용으로만 사용)
            all_dialogues = []
            if ai_dialogue:
                all_dialogues.append(ai_dialogue)

            if all_dialogues:
                self.speech_bubble = random.choice(all_dialogues)
                self.bubble_timer = 120
            else:
                # 이모티콘
                self.speech_bubble = random.choice(solo_emojis)
                self.bubble_timer = 90

        # 시간/계절 대사 타이머 (1시간마다 체크)
        self.time_dialogue_timer += 1
        if self.time_dialogue_timer > 108000:  # 1시간마다 체크 (30fps * 60 * 60)
            if random.random() < 0.85 and self.bubble_timer == 0 and self.personality:
                try:
                    from datetime import datetime

                    current_time = datetime.now()
                    current_period = get_time_period(current_time.hour)

                    # 1. 먼저 기존 시간대 대사가 있는지 확인
                    existing_dialogue = get_temp_dialogue(
                        self.char_id, "time", current_period
                    )

                    if existing_dialogue:
                        # 기존 대사 사용 (API 꺼져도 가능)
                        self.speech_bubble = existing_dialogue
                        self.bubble_timer = 120
                        print(
                            f"[AI] 기존 시간대 대사 사용 ({current_period}): {existing_dialogue}"
                        )
                    elif is_ai_enabled():
                        # API 켜져있으면 새 대사 생성
                        def on_time_dialogue(dialogue):
                            if dialogue:
                                self.time_dialogue_ready.emit(dialogue)

                        generate_time_weather_dialogue(
                            self.char_id,
                            self.char_name,
                            self.personality,
                            current_time,
                            None,
                            on_time_dialogue,
                        )
                except Exception as e:
                    print(f"[오류] 시간 대사 처리 오류: {e}")
            self.time_dialogue_timer = 0

        x = self.x()
        y = self.y()

        # 창 위에서 활동 체크
        self.check_window_position()

        # 상태 전환 (걷기 <-> 멈춤)
        self.state_timer -= 1
        if self.state_timer <= 0:
            self.is_moving = not self.is_moving
            if self.is_moving:
                self.velocity_x = random.choice([-2, -1.5, 1.5, 2])
                self.state_timer = random.randint(60, 180)
            else:
                self.velocity_x = 0
                self.state_timer = random.randint(30, 90)

        # 점프 쿨다운
        if self.jump_cooldown > 0:
            self.jump_cooldown -= 1

        # 자동 점프 (바닥에 있고 움직이고 있을 때)
        if self.on_ground and self.is_moving and self.jump_cooldown == 0:
            if random.random() < 0.05:
                self.velocity_y = self.jump_power
                self.is_jumping = True
                self.on_ground = False
            self.jump_cooldown = random.randint(30, 60)

        # 중력 적용
        if not self.on_ground:
            self.velocity_y += self.gravity

        # 새 위치 계산
        new_x = x + self.velocity_x
        new_y = y + self.velocity_y

        # 좌우 벽 충돌 (멀티모니터 고려)
        screen_left, screen_right = self.get_current_x_bounds()
        if new_x <= screen_left or new_x >= screen_right:
            self.velocity_x = -self.velocity_x
            new_x = max(screen_left, min(new_x, screen_right))

        # 바닥 또는 윈도우 창 위 충돌
        # 현재 위치의 모니터에 맞는 ground_level 동적 계산
        ground = self.get_current_ground_level(new_x)

        # 낙하 중이면 윈도우 위 착지 감지
        if self.velocity_y > 0 and not self.on_window:
            window_top = self.detect_window_below(new_x, new_y, prev_y=y, ground=ground)
            if window_top is not None and new_y >= window_top:
                # 윈도우 위에 착지
                self.on_window = True
                self.window_top = window_top
                ground = window_top

        if self.on_window:
            ground = self.window_top

        if new_y >= ground:
            new_y = ground
            self.velocity_y = 0
            self.on_ground = True
            self.is_jumping = False
        else:
            self.on_ground = False

        self._finish_move(new_x, new_y)

    def _apply_physics(self):
        """물리 적용 (이벤트 중에도 중력, 충돌 처리)"""
        x = self.x()
        y = self.y()

        # 중력 적용
        if not self.on_ground:
            self.velocity_y += self.gravity
            self.velocity_y = min(self.velocity_y, self.max_fall_speed)

        # 새 위치 계산
        new_x = x + self.velocity_x
        new_y = y + self.velocity_y

        # 이벤트 중 파트너와 최소 거리 유지
        if self.in_event and self.event_partner:
            partner = self.event_partner

            # 애정 관련 이벤트는 더 가깝게 허용
            motion = self.event_data.get("motion") or self.event_type
            if motion in ["hug", "heart", "blush"]:
                min_distance = self.size * 0.35  # 포옹/하트는 아주 가깝게
            elif (
                motion == "dance"
                and self.event_data.get("relationship") == "연인"
            ):
                min_distance = self.size * 0.45  # 연인 춤도 가깝게
            else:
                min_distance = self.size * 0.6  # 기본 거리

            dx = new_x - partner.x()
            distance = abs(dx)

            if distance < min_distance:
                # 너무 가까우면 밀어내기
                push = (min_distance - distance) / 2
                if dx > 0:
                    new_x += push
                else:
                    new_x -= push

        # 좌우 벽 충돌 (멀티모니터 고려)
        screen_left, screen_right = self.get_current_x_bounds()
        if new_x <= screen_left or new_x >= screen_right:
            self.velocity_x = 0
            new_x = max(screen_left, min(new_x, screen_right))

        # 바닥 충돌 - 현재 위치의 모니터에 맞는 ground_level 동적 계산
        ground = self.get_current_ground_level(new_x)
        if self.on_window:
            ground = self.window_top

        if new_y >= ground:
            new_y = ground
            self.velocity_y = 0
            self.on_ground = True
            self.is_jumping = False
        else:
            self.on_ground = False

        self._finish_move(new_x, new_y)

    def check_window_position(self):
        """창 위에 있는지 확인하고 자동으로 떨어지기"""
        # 윈도우 위에 있다가 가장자리를 벗어나면 떨어지기
        if self.on_window:
            # 점프 중에는 검사하지 않음 (착지 높이는 window_top 유지)
            if not self.on_ground:
                return
            # 서 있는 동안은 5프레임마다만 검사 (EnumWindows 비용 절감)
            self._window_check_counter = (
                getattr(self, "_window_check_counter", 0) + 1
            ) % 5
            if self._window_check_counter != 0:
                return
            # 현재 위치에서 윈도우가 여전히 있는지 확인
            window_top = self.detect_window_below(self.x(), self.y())
            if window_top is None or abs(window_top - self.window_top) > 10:
                # 윈도우가 없거나 이동했으면 떨어지기
                self.on_window = False
                self.window_top = 0
                self.on_ground = False

    def detect_window_below(self, x, y, prev_y=None, ground=None):
        """윈도우 착지/지지 감지 - 캐릭터 위젯 y(상단) 기준 값 반환
        prev_y가 있으면 낙하 교차 판정(이전 프레임 y -> 이번 y 사이에 창 상단 통과),
        없으면 현재 서 있는 창이 발밑에 아직 있는지 판정
        (이 앱 자신의 창/최소화/최대화/전체화면/가려진 창은 후보에서 제외)"""
        if not winplat._win32_available:
            return None

        try:
            rects = winplat._enum_landing_window_rects()
            if not rects:
                return None

            h = self.height()
            char_center_x = x + self.width() // 2

            if prev_y is not None:
                if ground is None:
                    ground = self.get_current_ground_level(x)
                top = winplat._find_landing_window_top(
                    rects, char_center_x, prev_y + h, y + h, ground + h
                )
            else:
                top = winplat._find_supporting_window_top(rects, char_center_x, y + h)

            if top is None:
                return None
            return top - h  # 창 상단(화면 y) -> 캐릭터 위젯 y
        except Exception:
            return None

    def mousePressEvent(self, event):
        """클릭 이벤트"""
        if event.button() == Qt.LeftButton:
            self.was_clicked = True
            self.dragging = False
            self.drag_start_pos = event.globalPos()
            self.drag_start_widget_pos = self.pos()

    def mouseMoveEvent(self, event):
        """드래그 이벤트"""
        if self.was_clicked and self.drag_start_pos:
            delta = event.globalPos() - self.drag_start_pos
            if delta.manhattanLength() > 5:  # 5픽셀 이상 이동하면 드래그로 간주
                if not self.dragging:
                    # 집어 들면 진행 중인 긴 이벤트를 양쪽 모두 끝낸다
                    self.cancel_long_event()
                self.dragging = True
                new_pos = self.drag_start_widget_pos + delta
                self.move(new_pos)

    def mouseReleaseEvent(self, event):
        """마우스 릴리즈 이벤트"""
        if event.button() == Qt.LeftButton:
            if self.dragging:
                # 드래그 종료 - 그냥 떨어지게
                self.dragging = False
                self.on_ground = False  # 낙하 시작
                self.velocity_y = 2  # 약간의 초기 낙하 속도
                self.on_window = False
                self.window_top = 0
            elif self.was_clicked:
                # 단순 클릭 - 혼잣말 대사 출력
                all_dialogues = []

                # AI 대사 수집
                if self.personality:
                    ai_dialogue = get_cached_dialogue(self.char_id, "solo")
                    if ai_dialogue:
                        all_dialogues.append(ai_dialogue)

                # 수동 대사는 말투 참고용으로만 사용 (출력 안 함)

                # 대사 선택
                if all_dialogues:
                    dialogue = random.choice(all_dialogues)
                else:
                    # 이모티콘
                    reactions = ["❤️", "💕", "❗", "❓", "😊", "✨", "💫", "🎵"]
                    dialogue = random.choice(reactions)

                self.speech_bubble = dialogue
                self.bubble_timer = 90  # 3초

                # 클릭하면 점프
                if self.on_ground:
                    self.velocity_y = self.jump_power * 0.8
                    self.is_jumping = True
                    self.on_ground = False
                self.update()

            self.was_clicked = False
            self.drag_start_pos = None

    def check_collision_with(self, other_char):
        """다른 캐릭터와의 충돌 체크"""
        # 드래그 중이면 충돌 무시
        if self.dragging or other_char.dragging:
            return False

        if self.interaction_cooldown > 0 or other_char.interaction_cooldown > 0:
            return False

        distance = math.sqrt(
            (self.x() - other_char.x()) ** 2 + (self.y() - other_char.y()) ** 2
        )

        if distance < self.size * 0.8:
            return True
        return False

    def interact_with(self, other_char):
        """다른 캐릭터와 상호작용 - 감정 기반 시스템"""
        if self.interaction_cooldown > 0 or other_char.interaction_cooldown > 0:
            return

        # 이미 이벤트 중이면 무시
        if self.in_event or other_char.in_event:
            return

        # 각자의 감정 확인 (새 시스템: 각 캐릭터가 상대에게 느끼는 감정)
        try:
            my_feeling = (
                self.relationships.get(other_char.char_id, "무관심")
                if isinstance(self.relationships, dict)
                else "무관심"
            )
            their_feeling = (
                other_char.relationships.get(self.char_id, "무관심")
                if isinstance(other_char.relationships, dict)
                else "무관심"
            )
            # 문자열이 아니면 기본값
            if not isinstance(my_feeling, str):
                my_feeling = "무관심"
            if not isinstance(their_feeling, str):
                their_feeling = "무관심"
        except Exception as e:
            print(f"[interact_with] 감정 확인 오류: {e}")
            my_feeling = "무관심"
            their_feeling = "무관심"

        # 50% 대사, 50% 이벤트 (이모티콘) - 5:5 비율
        use_dialogue = random.random() < 0.5

        # 캐시된 대사가 있으면 대사 상호작용 (API 꺼져도)
        has_cached_dialogue = (
            self.personality
            and get_cached_dialogue(
                self.char_id, "interaction", other_char.char_id, other_char.char_name
            )
        ) or (
            other_char.personality
            and get_cached_dialogue(
                other_char.char_id, "interaction", self.char_id, self.char_name
            )
        )

        if use_dialogue and has_cached_dialogue:
            # 대사 상호작용 (이벤트 없이 대사만)
            self.dialogue_interaction(other_char, my_feeling, their_feeling)
        else:
            # 이벤트 상호작용 (이모티콘만)
            if random.random() < 0.7:
                self.short_interaction(other_char, my_feeling, their_feeling)
            else:
                # 바닥에 있을 때만 긴 이벤트 시작
                if self.on_ground and other_char.on_ground:
                    self.start_long_event(other_char, my_feeling, their_feeling)
                else:
                    self.short_interaction(other_char, my_feeling, their_feeling)

    def dialogue_interaction(self, other_char, my_feeling, their_feeling):
        """대사 상호작용 - AI 대사와 수동 대사 표시"""
        my_dialogues = []
        other_dialogues = []

        # 내 대사 수집
        if self.personality:
            ai_dialogue = get_cached_dialogue(
                self.char_id, "interaction", other_char.char_id, other_char.char_name
            )
            if ai_dialogue:
                my_dialogues.append(ai_dialogue)
        # 수동 대사는 말투 참고용으로만 사용 (출력 안 함)

        # 상대 대사 수집
        if other_char.personality:
            ai_dialogue = get_cached_dialogue(
                other_char.char_id, "interaction", self.char_id, self.char_name
            )
            if ai_dialogue:
                other_dialogues.append(ai_dialogue)
        # 상대 수동 대사도 말투 참고용으로만 사용 (출력 안 함)

        # 대사가 하나라도 있으면 표시
        if my_dialogues or other_dialogues:
            if my_dialogues:
                self.speech_bubble = random.choice(my_dialogues)
                self.bubble_timer = random.randint(120, 180)
            if other_dialogues:
                other_char.speech_bubble = random.choice(other_dialogues)
                other_char.bubble_timer = random.randint(120, 180)

            # 쿨다운
            self.interaction_cooldown = 120
            other_char.interaction_cooldown = 120

            # 마주보기
            if self.x() < other_char.x():
                self.facing_right = True
                other_char.facing_right = False
            else:
                self.facing_right = False
                other_char.facing_right = True
        else:
            # 대사 없으면 이벤트로 대체
            self.short_interaction(other_char, my_feeling, their_feeling)

    def short_interaction(self, other_char, my_feeling, their_feeling):
        """짧은 상호작용 - 감정 기반 이모티콘 표시"""

        # 감정별 이모티콘 정의 (11가지 감정 x 12개) - interaction_data.FEELING_EMOJIS 참고
        feeling_emojis = FEELING_EMOJIS

        # 각자의 이모티콘 선택
        my_emoji = random.choice(feeling_emojis.get(my_feeling, ["😐"]))
        other_emoji = random.choice(feeling_emojis.get(their_feeling, ["😐"]))

        # 점프 확률 (감정별로 다르게) - interaction_data.JUMP_PROBS 참고
        jump_probs = JUMP_PROBS
        my_jump = jump_probs.get(my_feeling, 0.1)
        other_jump = jump_probs.get(their_feeling, 0.1)

        # 이모티콘 표시
        self.speech_bubble = my_emoji
        other_char.speech_bubble = other_emoji
        self.bubble_timer = random.randint(60, 120)
        other_char.bubble_timer = random.randint(60, 120)

        # 쿨다운
        self.interaction_cooldown = 90
        other_char.interaction_cooldown = 90

        # 밀어내기 강도 (감정별로 다르게) - interaction_data.PUSH_STRENGTHS 참고
        push_strengths = PUSH_STRENGTHS
        dx = self.x() - other_char.x()
        my_push = push_strengths.get(my_feeling, 1.5)
        other_push = push_strengths.get(their_feeling, 1.5)

        if dx > 0:
            self.velocity_x = my_push
            other_char.velocity_x = -other_push
        else:
            self.velocity_x = -my_push
            other_char.velocity_x = other_push

        # 점프
        if random.random() < my_jump and self.on_ground:
            self.velocity_y = self.jump_power * 0.3
            self.on_ground = False
        if random.random() < other_jump and other_char.on_ground:
            other_char.velocity_y = other_char.jump_power * 0.3
            other_char.on_ground = False

    def start_long_event(self, other_char, my_feeling, their_feeling):
        """긴 이벤트 시작 - 감정 기반 시스템"""

        # 감정별 이모티콘 시퀀스 정의 (12개씩) - 깨지는 이모티콘 대체됨
        feeling_sequences = FEELING_SEQUENCES

        # 감정 조합에 따른 이벤트 타입과 지속 시간 결정
        # 같은 감정끼리의 조합 (이모티콘 시퀀스 10개)
        same_feeling_events = SAME_FEELING_EVENTS

        # 비대칭 감정 조합 (각 감정별 이벤트 최소 6개)
        asymmetric_events = ASYMMETRIC_EVENTS

        # 이벤트 정보 결정
        feeling_pair = (my_feeling, their_feeling)
        reverse_pair = (their_feeling, my_feeling)

        if feeling_pair in same_feeling_events:
            event_type, duration, emojis = same_feeling_events[feeling_pair]
            is_asymmetric = False
        elif feeling_pair in asymmetric_events or reverse_pair in asymmetric_events:
            # 두 방향 모두 정의된 조합은 매번 둘 중 하나를 무작위로 고른다.
            # (전에는 먼저 추가한 캐릭터의 감정 쪽 이벤트만 나와, 같은 감정 조합인데도
            #  캐릭터를 추가한 순서에 따라 한쪽 이벤트는 영영 안 나왔다)
            event_type, duration = random.choice(
                [
                    asymmetric_events[pair]
                    for pair in (feeling_pair, reverse_pair)
                    if pair in asymmetric_events
                ]
            )
            emojis = feeling_sequences.get(my_feeling, ["😐"])
            is_asymmetric = True
        else:
            # 기본 이벤트
            event_type = "interaction"
            duration = 120
            emojis = feeling_sequences.get(my_feeling, ["😐"])
            is_asymmetric = True

        # 이벤트 이름 -> 각자의 실제 동작 (interaction_data.EVENT_MOTIONS 참고)
        motion_spec = EVENT_MOTIONS.get(event_type)
        if isinstance(motion_spec, list):
            motion_spec = random.choice(motion_spec)

        def motion_for(feeling):
            if isinstance(motion_spec, dict):
                return motion_spec.get(feeling, event_type)
            return motion_spec or event_type

        my_motion = motion_for(my_feeling)
        other_motion = motion_for(their_feeling)
        # 둘 다 일찍 끝나는 동작이면 가만히 서 있는 시간이 길어지지 않게 줄임
        if my_motion in MOTION_MAX_DURATION and other_motion in MOTION_MAX_DURATION:
            duration = min(
                duration,
                max(MOTION_MAX_DURATION[my_motion], MOTION_MAX_DURATION[other_motion]),
            )

        print(
            f"[긴 이벤트] {event_type} 시작 ({self.char_id}:{my_feeling}/{my_motion} ↔ {other_char.char_id}:{their_feeling}/{other_motion})"
        )

        # 각 캐릭터의 이모티콘 시퀀스 설정
        my_emojis = (
            emojis if not is_asymmetric else feeling_sequences.get(my_feeling, ["😐"])
        )
        other_emojis = (
            emojis
            if not is_asymmetric
            else feeling_sequences.get(their_feeling, ["😐"])
        )

        # 둘 다 이벤트 상태로
        self.in_event = True
        self.event_type = event_type
        self.event_partner = other_char
        self.event_frame = 0
        self.event_duration = duration
        self.event_data = {
            "emojis": my_emojis,
            "my_feeling": my_feeling,
            "their_feeling": their_feeling,
            "is_asymmetric": is_asymmetric,
            "motion": my_motion,
        }

        other_char.in_event = True
        other_char.event_type = event_type
        other_char.event_partner = self
        other_char.event_frame = 0
        other_char.event_duration = duration
        other_char.event_data = {
            "emojis": other_emojis,
            "my_feeling": their_feeling,
            "their_feeling": my_feeling,
            "is_asymmetric": is_asymmetric,
            "motion": other_motion,
        }

        # 쿨다운 설정 (이벤트 끝나고 적용)
        self.interaction_cooldown = duration + 150
        other_char.interaction_cooldown = duration + 150

        # 이동 멈춤
        self.velocity_x = 0
        other_char.velocity_x = 0

        # 마주보게
        if self.x() < other_char.x():
            self.facing_right = True
            other_char.facing_right = False
        else:
            self.facing_right = False
            other_char.facing_right = True

        # 첫 이모티콘
        self.speech_bubble = random.choice(my_emojis)
        other_char.speech_bubble = random.choice(other_emojis)
        self.bubble_timer = 60
        other_char.bubble_timer = 60

    def update_long_event(self):
        """긴 이벤트 업데이트 (매 프레임 호출) - 풍부한 모션"""
        if not self.in_event or not self.event_partner:
            return

        self.event_frame += 1
        partner = self.event_partner
        emojis = self.event_data.get("emojis", ["✨"])
        # 실제 동작 이름 (start_long_event가 정함. 없으면 이벤트 이름 그대로)
        event_type = self.event_data.get("motion") or self.event_type
        duration = self.event_duration

        # 이모티콘 업데이트 헬퍼
        def update_emoji(interval=30):
            if self.event_frame % interval == 0:
                idx = (self.event_frame // interval) % len(emojis)
                self.speech_bubble = emojis[idx]
                self.bubble_timer = interval + 10

        # ========== 춤 이벤트 (가장 화려하게) ==========
        if (
            event_type == "dance"
            or event_type == "love_dance"
            or event_type == "friend_dance"
        ):
            update_emoji(25)
            relationship = self.event_data.get("relationship", "")
            # love_dance는 연인 춤으로 처리
            if event_type == "love_dance":
                relationship = "연인"

            # 페이즈별 모션
            phase = self.event_frame % 90  # 3초 주기

            if phase < 15:
                # 좌우로 흔들기 (왼쪽)
                self.velocity_x = -1.5
            elif phase < 30:
                # 좌우로 흔들기 (오른쪽)
                self.velocity_x = 1.5
            elif phase < 45:
                # 점프!
                if self.on_ground:
                    self.velocity_y = self.jump_power * 0.5
                    self.on_ground = False
                self.velocity_x = 0
            elif phase < 60:
                # 다시 좌우 (오른쪽)
                self.velocity_x = 1.5
            elif phase < 75:
                # 다시 좌우 (왼쪽)
                self.velocity_x = -1.5
            else:
                # 제자리
                self.velocity_x = 0
                # 작은 점프
                if self.on_ground and phase == 80:
                    self.velocity_y = self.jump_power * 0.3
                    self.on_ground = False

            # 연인일 때 가끔 서로 가까워지기
            if relationship == "연인" and partner:
                dx = partner.x() - self.x()
                close_phase = self.event_frame % 120
                if 90 < close_phase < 110:
                    # 가까이 다가가기
                    if abs(dx) > self.size * 0.5:
                        self.velocity_x = 0.8 if dx > 0 else -0.8

            # 마지막에 동시 큰 점프
            if self.event_frame == duration - 30 and self.on_ground:
                self.velocity_y = self.jump_power * 0.7
                self.on_ground = False
                self.speech_bubble = "✨"
                self.bubble_timer = 40

        # ========== 하이파이브/주먹 인사 ==========
        elif event_type == "high_five" or event_type == "fist_bump":
            update_emoji(30)

            if partner:
                dx = partner.x() - self.x()
                min_dist = self.size * 0.7

                if self.event_frame < 25:
                    # 1단계: 다가가기 (최소 거리까지만)
                    if abs(dx) > min_dist:
                        self.velocity_x = 1.5 if dx > 0 else -1.5
                    else:
                        self.velocity_x = 0
                elif self.event_frame < 35:
                    # 2단계: 점프하며 터치!
                    self.velocity_x = 0
                    if self.event_frame == 25 and self.on_ground:
                        self.velocity_y = self.jump_power * 0.6
                        self.on_ground = False
                        self.speech_bubble = "🙌" if event_type == "high_five" else "👊"
                        self.bubble_timer = 40
                elif self.event_frame < 60:
                    # 3단계: 물러나기
                    self.velocity_x = -1.2 if dx > 0 else 1.2
                else:
                    # 4단계: 마무리 (서로 마주보고 작은 점프)
                    self.velocity_x = 0
                    if self.event_frame == 70 and self.on_ground:
                        self.velocity_y = self.jump_power * 0.3
                        self.on_ground = False

        # ========== 수다 ==========
        elif event_type == "chat":
            update_emoji(35)

            # 가끔 고개 끄덕이듯 작은 점프
            if self.event_frame % 50 == 0 and random.random() < 0.4 and self.on_ground:
                self.velocity_y = self.jump_power * 0.2
                self.on_ground = False

            # 가끔 좌우로 살짝 움직임
            if self.event_frame % 40 == 0:
                self.velocity_x = random.choice([-0.5, 0, 0.5])
            elif self.event_frame % 40 == 20:
                self.velocity_x = 0

        # ========== 같이 점프 ==========
        elif event_type == "jump_together":
            update_emoji(30)

            # 동시에 점프 (파트너와 싱크)
            if self.event_frame % 35 == 0 and self.on_ground:
                self.velocity_y = self.jump_power * 0.6
                self.on_ground = False

            # 점프 사이에 살짝 다가갔다 멀어졌다
            phase = self.event_frame % 70
            if partner:
                dx = partner.x() - self.x()
                min_dist = self.size * 0.7
                if phase < 20:
                    if abs(dx) > min_dist:
                        self.velocity_x = 0.8 if dx > 0 else -0.8
                    else:
                        self.velocity_x = 0
                elif phase < 40:
                    self.velocity_x = -0.5 if dx > 0 else 0.5
                else:
                    self.velocity_x = 0

        # ========== 하트/수줍 ==========
        elif event_type == "heart" or event_type == "blush":
            update_emoji(35)

            if partner:
                dx = partner.x() - self.x()
                min_dist = self.size * 0.7
                close_dist = self.size * 0.5  # 더 가까운 거리

                # 천천히 다가갔다 수줍게 물러남, 가끔 더 가까이
                cycle = self.event_frame % 100
                if cycle < 35:
                    # 살짝 다가가기
                    if abs(dx) > min_dist:
                        self.velocity_x = 0.6 if dx > 0 else -0.6
                    else:
                        self.velocity_x = 0
                elif cycle < 50:
                    # 더 가까이 다가가기 (설레는 순간)
                    if abs(dx) > close_dist:
                        self.velocity_x = 0.3 if dx > 0 else -0.3
                    else:
                        self.velocity_x = 0
                    if cycle == 45 and self.on_ground:
                        self.velocity_y = self.jump_power * 0.15  # 설레는 작은 점프
                        self.on_ground = False
                elif cycle < 70:
                    # 수줍게 물러나기
                    self.velocity_x = -0.4 if dx > 0 else 0.4
                else:
                    self.velocity_x = 0
                    # 설레는 작은 점프
                    if cycle == 85 and self.on_ground:
                        self.velocity_y = self.jump_power * 0.2
                        self.on_ground = False

        # ========== 포옹 ==========
        elif event_type == "hug":
            update_emoji(40)

            if partner:
                dx = partner.x() - self.x()
                min_dist = self.size * 0.6  # 포옹은 더 가깝게
                close_dist = self.size * 0.4  # 아주 가깝게

                if self.event_frame < 40:
                    # 1단계: 다가가기
                    if abs(dx) > min_dist:
                        self.velocity_x = 1.0 if dx > 0 else -1.0
                    else:
                        self.velocity_x = 0
                elif self.event_frame < 60:
                    # 2단계: 더 가까이 (포옹)
                    if abs(dx) > close_dist:
                        self.velocity_x = 0.5 if dx > 0 else -0.5
                    else:
                        self.velocity_x = 0
                elif self.event_frame < duration - 30:
                    # 3단계: 가까이 유지하며 행복
                    self.velocity_x = 0
                    if abs(dx) > close_dist + 5:
                        self.velocity_x = 0.2 if dx > 0 else -0.2
                    # 가끔 행복한 작은 점프
                    if (
                        self.event_frame % 45 == 0
                        and random.random() < 0.4
                        and self.on_ground
                    ):
                        self.velocity_y = self.jump_power * 0.12
                        self.on_ground = False
                else:
                    # 4단계: 살짝 물러나기
                    self.velocity_x = -0.5 if dx > 0 else 0.5

        # ========== 응원/훈련 ==========
        elif event_type == "cheer" or event_type == "training":
            update_emoji(25)

            # 힘찬 점프 + 좌우 움직임
            phase = self.event_frame % 50
            if phase < 15:
                self.velocity_x = -1.0
            elif phase < 30:
                self.velocity_x = 1.0
            else:
                self.velocity_x = 0
                if phase == 35 and self.on_ground:
                    self.velocity_y = self.jump_power * 0.55
                    self.on_ground = False

        # ========== 배틀 ==========
        elif event_type == "battle":
            update_emoji(20)

            if partner:
                dx = partner.x() - self.x()
                min_dist = self.size * 0.7

                # 공격적인 움직임
                phase = self.event_frame % 60
                if phase < 20:
                    # 돌진! (최소 거리까지만)
                    if abs(dx) > min_dist:
                        self.velocity_x = 2.0 if dx > 0 else -2.0
                    else:
                        self.velocity_x = 0
                    if phase == 15 and self.on_ground:
                        self.velocity_y = self.jump_power * 0.5
                        self.on_ground = False
                elif phase < 40:
                    # 물러나기
                    self.velocity_x = -1.5 if dx > 0 else 1.5
                else:
                    # 대기
                    self.velocity_x = 0
                    if phase == 50 and self.on_ground:
                        self.velocity_y = self.jump_power * 0.4
                        self.on_ground = False

        # ========== 경주 ==========
        elif event_type == "race":
            update_emoji(20)

            if partner:
                # 같은 방향으로 달리기!
                if "race_direction" not in self.event_data:
                    # 파트너가 이미 방향을 정했으면 같은 쪽으로 달림
                    partner_data = partner.event_data if partner.in_event else {}
                    self.event_data["race_direction"] = partner_data.get(
                        "race_direction", random.choice([-1, 1])
                    )

                direction = self.event_data["race_direction"]

                if self.event_frame < duration - 40:
                    # 달리기
                    self.velocity_x = 2.5 * direction
                    # 달리는 방향을 바라봄 (안 하면 한쪽이 뒷걸음질로 달림)
                    self.facing_right = direction > 0

                    # 달리면서 점프
                    if self.event_frame % 25 == 0 and self.on_ground:
                        self.velocity_y = self.jump_power * 0.4
                        self.on_ground = False

                    # 벽에 닿으면 방향 전환 (실제 이동 경계 기준, 벽 쪽으로 달릴 때만)
                    left_bound, right_bound = self.get_current_x_bounds()
                    if (direction < 0 and self.x() <= left_bound + 10) or (
                        direction > 0 and self.x() >= right_bound - 10
                    ):
                        self.event_data["race_direction"] = -direction
                        # 상대도 같은 쪽으로 돌려 둘이 갈라지지 않게 한다
                        if partner.in_event and partner.event_partner is self:
                            partner.event_data["race_direction"] = -direction
                else:
                    # 마무리 - 멈추기
                    self.velocity_x *= 0.8
                    if abs(self.velocity_x) < 0.1:
                        self.velocity_x = 0

        # ========== 눈싸움 ==========
        elif event_type == "stare":
            update_emoji(40)

            # 가만히 서서 마주보기 (가끔 위협적 점프)
            self.velocity_x = 0
            if self.event_frame % 60 == 30 and self.on_ground:
                self.velocity_y = self.jump_power * 0.3
                self.on_ground = False

        # ========== 다툼 ==========
        elif event_type == "argue":
            update_emoji(25)

            if partner:
                dx = partner.x() - self.x()

                # 화나서 펄쩍펄쩍
                phase = self.event_frame % 45
                if phase < 15:
                    self.velocity_x = 1.0 if dx > 0 else -1.0  # 다가감
                elif phase < 30:
                    self.velocity_x = -1.0 if dx > 0 else 1.0  # 물러남
                    if phase == 20 and self.on_ground:
                        self.velocity_y = self.jump_power * 0.4
                        self.on_ground = False
                else:
                    self.velocity_x = 0

        # ========== 무시 ==========
        elif event_type == "ignore":
            update_emoji(35)

            if partner:
                dx = partner.x() - self.x()

                if self.event_frame == 25:
                    self.facing_right = not self.facing_right  # 등 돌림

                # 등 돌리고 멀어지기
                if self.event_frame > 30:
                    self.velocity_x = -0.8 if dx > 0 else 0.8

        # ========== 자랑 ==========
        elif event_type == "showoff":
            update_emoji(25)

            # 뽐내듯이 높이 점프 + 좌우 어필
            phase = self.event_frame % 60
            if phase < 20:
                self.velocity_x = 1.5
            elif phase < 40:
                self.velocity_x = -1.5
            else:
                self.velocity_x = 0
                if phase == 45 and self.on_ground:
                    self.velocity_y = self.jump_power * 0.6
                    self.on_ground = False

        # ========== 도발 ==========
        elif event_type == "taunt":
            update_emoji(25)

            if partner:
                dx = partner.x() - self.x()
                min_dist = self.size * 0.7

                # 다가갔다가 도발하고 물러남
                phase = self.event_frame % 50
                if phase < 15:
                    if abs(dx) > min_dist:
                        self.velocity_x = 1.2 if dx > 0 else -1.2
                    else:
                        self.velocity_x = 0
                elif phase < 25:
                    self.velocity_x = 0
                    if phase == 18 and self.on_ground:
                        self.velocity_y = self.jump_power * 0.35
                        self.on_ground = False
                elif phase < 40:
                    self.velocity_x = -1.0 if dx > 0 else 1.0
                else:
                    self.velocity_x = 0

        # ========== 경쟁 ==========
        elif event_type == "compete":
            update_emoji(20)

            # 번갈아 높이 점프하며 경쟁
            if self.event_frame % 40 == 0 and self.on_ground:
                self.velocity_y = self.jump_power * 0.65
                self.on_ground = False

            # 좌우로 움직이며
            phase = self.event_frame % 40
            if phase < 10:
                self.velocity_x = 1.2
            elif phase < 20:
                self.velocity_x = -1.2
            else:
                self.velocity_x = 0

        # ========== 노려보기 ==========
        elif event_type == "glare":
            update_emoji(40)

            if partner:
                dx = partner.x() - self.x()
                min_dist = self.size * 0.7

                # 살금살금 다가갔다가 위협
                phase = self.event_frame % 70
                if phase < 30:
                    if abs(dx) > min_dist:
                        self.velocity_x = 0.5 if dx > 0 else -0.5
                    else:
                        self.velocity_x = 0
                elif phase < 40:
                    self.velocity_x = 0
                    if phase == 35 and self.on_ground:
                        self.velocity_y = self.jump_power * 0.3
                        self.on_ground = False
                elif phase < 60:
                    self.velocity_x = -0.5 if dx > 0 else 0.5
                else:
                    self.velocity_x = 0

        # ========== 냉담 ==========
        elif event_type == "cold":
            update_emoji(35)

            if partner:
                dx = partner.x() - self.x()

                # 시선 피하며 멀어지기
                if self.event_frame == 20:
                    self.facing_right = dx < 0  # 반대 방향 보기

                self.velocity_x = -0.4 if dx > 0 else 0.4

        # ========== 앙심 ==========
        elif event_type == "spite":
            update_emoji(25)

            if partner:
                dx = partner.x() - self.x()
                min_dist = self.size * 0.7

                # 분노로 펄쩍펄쩍
                phase = self.event_frame % 40
                if phase < 15:
                    if abs(dx) > min_dist:
                        self.velocity_x = 0.8 if dx > 0 else -0.8
                    else:
                        self.velocity_x = 0
                    if phase == 10 and self.on_ground:
                        self.velocity_y = self.jump_power * 0.4
                        self.on_ground = False
                elif phase < 30:
                    self.velocity_x = -0.8 if dx > 0 else 0.8
                else:
                    self.velocity_x = 0

        # ========== 긴장감 ==========
        elif event_type == "tension":
            update_emoji(35)

            if partner:
                dx = partner.x() - self.x()

                # 팽팽한 대치 - 가끔 위협
                phase = self.event_frame % 80
                if phase == 40 and self.on_ground:
                    self.velocity_y = self.jump_power * 0.4
                    self.on_ground = False
                    self.velocity_x = 1.0 if dx > 0 else -1.0
                elif phase > 40 and phase < 55:
                    self.velocity_x = -0.8 if dx > 0 else 0.8
                else:
                    self.velocity_x = 0

        # ========== 어색/인사 ==========
        elif event_type == "awkward" or event_type == "wave":
            update_emoji(35)

            # 어색하게 손 흔들기 (작은 점프)
            if self.event_frame == 20 and self.on_ground:
                self.velocity_y = self.jump_power * 0.15
                self.on_ground = False

        # ========== 호기심 ==========
        elif event_type == "curious":
            update_emoji(35)

            if partner:
                dx = partner.x() - self.x()
                min_dist = self.size * 0.7

                phase = self.event_frame % 80
                if phase < 30:
                    # 살금살금 다가가기 (최소 거리까지만)
                    if abs(dx) > min_dist:
                        self.velocity_x = 0.6 if dx > 0 else -0.6
                    else:
                        self.velocity_x = 0
                elif phase < 50:
                    # 깜짝 놀라 물러남
                    self.velocity_x = -1.0 if dx > 0 else 1.0
                    if phase == 35 and self.on_ground:
                        self.velocity_y = self.jump_power * 0.2
                        self.on_ground = False
                else:
                    self.velocity_x = 0

        # ========== 긴장 ==========
        elif event_type == "nervous":
            update_emoji(40)

            # 서성임
            phase = self.event_frame % 50
            if phase < 15:
                self.velocity_x = 0.6
            elif phase < 30:
                self.velocity_x = -0.6
            else:
                self.velocity_x = 0
                if phase == 40 and self.on_ground and random.random() < 0.4:
                    self.velocity_y = self.jump_power * 0.15
                    self.on_ground = False

        # ========== 예의 ==========
        elif event_type == "polite":
            update_emoji(35)

            if partner:
                dx = partner.x() - self.x()

                # 공손히 인사
                if self.event_frame == 30 and self.on_ground:
                    self.velocity_y = self.jump_power * 0.2  # 인사
                    self.on_ground = False

                if self.event_frame == 70 and self.on_ground:
                    self.velocity_y = self.jump_power * 0.15  # 다시 인사
                    self.on_ground = False

        # ========== 관찰 ==========
        elif event_type == "observe":
            update_emoji(40)

            if partner:
                dx = partner.x() - self.x()
                min_dist = self.size * 0.9  # 관찰은 더 멀리서

                # 거리 유지하며 관찰
                if abs(dx) < min_dist:
                    self.velocity_x = -0.5 if dx > 0 else 0.5
                elif abs(dx) > self.size * 1.5:
                    self.velocity_x = 0.3 if dx > 0 else -0.3
                else:
                    self.velocity_x = 0

        # ========== 경쟁심 관련 이벤트 ==========
        elif event_type in [
            "compete_battle",
            "intense_rivalry",
            "envious_competitor",
            "bitter_rival",
            "hateful_rival",
        ]:
            # 치열한 경쟁 - 번갈아 점프하며 대결
            update_emoji(25)

            if partner:
                dx = partner.x() - self.x()
                min_dist = self.size * 0.6

                phase = self.event_frame % 60
                if phase < 15:
                    # 다가가기
                    if abs(dx) > min_dist:
                        self.velocity_x = 2.0 if dx > 0 else -2.0
                    else:
                        self.velocity_x = 0
                elif phase < 25:
                    # 점프 공격
                    self.velocity_x = 0
                    if phase == 15 and self.on_ground:
                        self.velocity_y = self.jump_power * 0.7
                        self.on_ground = False
                elif phase < 40:
                    # 물러나기
                    self.velocity_x = -1.5 if dx > 0 else 1.5
                else:
                    # 대치
                    self.velocity_x = 0
                    if phase == 50 and self.on_ground:
                        self.velocity_y = self.jump_power * 0.3
                        self.on_ground = False

        elif event_type in [
            "love_rivalry",
            "passionate_love",
            "competitive_crush",
            "jealous_lover",
        ]:
            # 사랑+경쟁 혼합 - 다가갔다 부끄러워서 물러남
            update_emoji(30)

            if partner:
                dx = partner.x() - self.x()
                phase = self.event_frame % 80

                if phase < 25:
                    # 열정적으로 다가가기
                    self.velocity_x = 1.8 if dx > 0 else -1.8
                elif phase < 35:
                    # 점프
                    self.velocity_x = 0
                    if phase == 25 and self.on_ground:
                        self.velocity_y = self.jump_power * 0.5
                        self.on_ground = False
                elif phase < 55:
                    # 수줍게 물러나기
                    self.velocity_x = -1.2 if dx > 0 else 1.2
                else:
                    self.velocity_x = 0

        elif event_type in [
            "friendly_competition",
            "rival_friendship",
            "trusted_rival",
            "aspiring_rival",
        ]:
            # 우호적 경쟁 - 같이 뛰며 경쟁
            update_emoji(25)

            if partner:
                dx = partner.x() - self.x()
                phase = self.event_frame % 50

                if phase < 20:
                    # 나란히 달리기
                    self.velocity_x = 2.0 if dx > 0 else -2.0
                elif phase < 30:
                    # 동시 점프
                    self.velocity_x = 0
                    if phase == 20 and self.on_ground:
                        self.velocity_y = self.jump_power * 0.6
                        self.on_ground = False
                else:
                    # 제자리
                    self.velocity_x = 0

        elif event_type in [
            "one_sided_rival",
            "uninterested_rival",
            "ignored_rival",
            "one_sided_admire",
            "one_sided_love",
        ]:
            # 일방적 관심 - 한쪽만 다가가기
            update_emoji(35)

            my_feeling = self.event_data.get("my_feeling", "")
            if partner:
                dx = partner.x() - self.x()

                # 관심 있는 쪽만 다가감
                if my_feeling in ["경쟁심", "동경", "사랑", "질투"]:
                    phase = self.event_frame % 60
                    if phase < 25:
                        self.velocity_x = 1.0 if dx > 0 else -1.0
                    elif phase < 40:
                        self.velocity_x = 0
                    else:
                        self.velocity_x = -0.5 if dx > 0 else 0.5
                else:
                    # 무관심한 쪽은 거리 유지
                    self.velocity_x = 0
                    if self.event_frame % 40 == 0:
                        self.velocity_x = random.choice([-0.5, 0.5])

        elif event_type in [
            "frustrated_rival",
            "awkward_rival",
            "annoyed_by_prank",
            "annoyed_friend",
            "annoyed_by_love",
        ]:
            # 짜증+불편 - 펄쩍펄쩍 뛰며 짜증
            update_emoji(30)

            if partner:
                dx = partner.x() - self.x()

                # 가끔 짜증내며 점프
                if self.event_frame % 35 == 0 and self.on_ground:
                    self.velocity_y = self.jump_power * 0.4
                    self.on_ground = False

                # 거리 유지
                phase = self.event_frame % 50
                if phase < 20:
                    self.velocity_x = -1.0 if dx > 0 else 1.0
                else:
                    self.velocity_x = 0

        elif event_type in [
            "trusted_love",
            "reliable_friend",
            "playful_friend",
            "fan_meeting",
            "admire_to_love",
        ]:
            # 긍정적 관계 - 가까이 다가가서 함께
            update_emoji(30)

            if partner:
                dx = partner.x() - self.x()
                min_dist = self.size * 0.6

                phase = self.event_frame % 60
                if phase < 30:
                    if abs(dx) > min_dist:
                        self.velocity_x = 1.2 if dx > 0 else -1.2
                    else:
                        self.velocity_x = 0
                        if phase == 20 and self.on_ground:
                            self.velocity_y = self.jump_power * 0.4
                            self.on_ground = False
                else:
                    self.velocity_x = 0

        elif event_type in [
            "shy_crush",
            "building_trust",
            "hesitant_trust",
            "new_friendship",
            "awkward_friend",
        ]:
            # 어색한 긍정 - 조심스럽게 다가감
            update_emoji(40)

            if partner:
                dx = partner.x() - self.x()

                phase = self.event_frame % 80
                if phase < 30:
                    # 살금살금 다가가기
                    self.velocity_x = 0.5 if dx > 0 else -0.5
                elif phase < 50:
                    # 멈추고 어색
                    self.velocity_x = 0
                else:
                    # 조금 물러남
                    self.velocity_x = -0.3 if dx > 0 else 0.3

        elif event_type in [
            "cold_response",
            "distant_friend",
            "unbothered",
            "apathetic",
            "ignoring_prank",
            "mutual_disinterest",
        ]:
            # 냉담한 반응 - 거의 움직이지 않음
            update_emoji(50)

            if partner:
                dx = partner.x() - self.x()

                # 가끔 등 돌리듯 멀어지기
                if self.event_frame % 60 < 20:
                    self.velocity_x = -0.3 if dx > 0 else 0.3
                else:
                    self.velocity_x = 0

        elif event_type in [
            "broken_friendship",
            "hostile_friend",
            "hate_pranks",
            "mutual_hatred",
            "hateful_envy",
        ]:
            # 적대적 관계 - 서로 대치하며 위협
            update_emoji(25)

            if partner:
                dx = partner.x() - self.x()

                phase = self.event_frame % 70
                if phase < 20:
                    # 위협적으로 다가가기
                    self.velocity_x = 1.5 if dx > 0 else -1.5
                elif phase < 30:
                    # 위협 점프
                    self.velocity_x = 0
                    if phase == 20 and self.on_ground:
                        self.velocity_y = self.jump_power * 0.5
                        self.on_ground = False
                elif phase < 50:
                    # 물러나기
                    self.velocity_x = -1.2 if dx > 0 else 1.2
                else:
                    self.velocity_x = 0

        elif event_type in [
            "flirty_tease",
            "confused_by_prank",
            "testing_patience",
            "testing_trust",
        ]:
            # 장난+반응 - 장난치고 반응 보기
            update_emoji(30)

            if partner:
                dx = partner.x() - self.x()

                phase = self.event_frame % 60
                if phase < 20:
                    # 장난치러 다가가기
                    self.velocity_x = 1.5 if dx > 0 else -1.5
                elif phase < 35:
                    # 장난 점프
                    self.velocity_x = 0
                    if phase == 25 and self.on_ground:
                        self.velocity_y = self.jump_power * 0.5
                        self.on_ground = False
                elif phase < 50:
                    # 도망
                    self.velocity_x = -2.0 if dx > 0 else 2.0
                else:
                    self.velocity_x = 0

        elif event_type in [
            "mentor_admire",
            "unnoticed_trust",
            "jealous_friend",
            "competitive_admire",
        ]:
            # 복합 감정 - 다양한 모션 혼합
            update_emoji(35)

            if partner:
                dx = partner.x() - self.x()

                phase = self.event_frame % 90
                if phase < 30:
                    # 다가가기
                    if abs(dx) > self.size * 0.7:
                        self.velocity_x = 1.0 if dx > 0 else -1.0
                elif phase < 45:
                    self.velocity_x = 0
                    if phase == 35 and self.on_ground:
                        self.velocity_y = self.jump_power * 0.4
                        self.on_ground = False
                elif phase < 70:
                    self.velocity_x = -0.5 if dx > 0 else 0.5
                else:
                    self.velocity_x = 0

        # ========== 기본 이벤트 (매칭되지 않는 경우) ==========
        else:
            update_emoji(35)

            if partner:
                dx = partner.x() - self.x()
                min_dist = self.size * 0.7

                # 기본 상호작용: 다가갔다 물러나기
                phase = self.event_frame % 60
                if phase < 25:
                    if abs(dx) > min_dist:
                        self.velocity_x = 1.0 if dx > 0 else -1.0
                    else:
                        self.velocity_x = 0
                elif phase < 35:
                    self.velocity_x = 0
                    if phase == 25 and self.on_ground:
                        self.velocity_y = self.jump_power * 0.3
                        self.on_ground = False
                else:
                    self.velocity_x = -0.5 if dx > 0 else 0.5

        # 이벤트 종료 체크
        if self.event_frame >= self.event_duration:
            self.end_long_event()

    def end_long_event(self):
        """긴 이벤트 종료"""
        if not self.in_event:
            return

        print(f"[긴 이벤트] {self.event_type} 종료 ({self.char_id})")

        self.in_event = False
        self.event_type = None
        self.event_partner = None
        self.event_frame = 0
        self.event_duration = 0
        self.event_data = {}

        # 랜덤 방향으로 이동 재개
        self.velocity_x = random.choice([-2, -1.5, 1.5, 2])
        self.facing_right = self.velocity_x > 0

    def cancel_long_event(self):
        """진행 중인 긴 이벤트를 상대와 함께 끝낸다.
        (숨김, 닫힘, 드래그처럼 한쪽이 이벤트를 이어 갈 수 없게 될 때 사용)"""
        partner = self.event_partner
        if partner is not None and partner.event_partner is self:
            partner.end_long_event()
        self.end_long_event()

    def hideEvent(self, event):
        # 비활성화, 이미지 교체, 삭제 등으로 사라질 때 이벤트가 남지 않게 한다
        if not event.spontaneous():
            self.cancel_long_event()
        super().hideEvent(event)

    def closeEvent(self, event):
        self.timer.stop()
        # GIF movie 정리
        if self.gif_movie:
            self.gif_movie.stop()
            self.gif_movie = None
        event.accept()
