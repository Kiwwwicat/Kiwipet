"""Gemini API 클라이언트: SSL, 키 정제, 모델 목록/EOL 마이그레이션 (Kiwipet.py에서 분리)."""

import ssl

from PyQt5.QtCore import QObject
from PyQt5.QtCore import pyqtSignal as Signal


# SSL 컨텍스트 (기본 검증 활성화)
try:
    _ssl_context = ssl.create_default_context()
except Exception:
    _ssl_context = None

# ==================== AI 대사 생성 (Gemini API) ====================
# API 설정
_gemini_api_key = None
DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"  # 기본 모델 (2026-07 GA, 종료 미공지)
_gemini_model = DEFAULT_GEMINI_MODEL
_ai_enabled = False

# 사용 가능한 Gemini 모델 목록 (무료 할당량 많은 순)
GEMINI_MODELS = [
    (
        "gemini-3.5-flash-lite",
        "Gemini 3.5 Flash Lite (기본 경량 모델, 하루에 대사 많이 만들 수 있음)",
    ),
    ("gemini-3.6-flash", "Gemini 3.6 Flash (최신 모델, 하루 생성 횟수 보통)"),
    ("gemini-3.5-flash", "Gemini 3.5 Flash (상위 모델, 하루 생성 횟수 보통)"),
    (
        "gemini-3.1-flash-lite",
        "Gemini 3.1 Flash Lite (경량 모델, 2027년 5월 종료 예정)",
    ),
]

# 종료 예정 모델 -> 대체 Stable 모델 매핑 (2026-07-22 공식 일정 기준 갱신)
# Google 공식 종료일 당일부터 자동 전환
# 출처: https://ai.google.dev/gemini-api/docs/deprecations
from datetime import date as _date, timedelta as _timedelta

_MODEL_DEPRECATIONS = {
    "gemini-2.5-flash": (_date(2026, 10, 16), "gemini-3.5-flash"),
    "gemini-2.5-pro": (_date(2026, 10, 16), "gemini-3.6-flash"),
    "gemini-2.5-flash-lite": (_date(2026, 10, 16), "gemini-3.5-flash-lite"),
    "gemini-3.1-flash-lite": (_date(2027, 5, 7), "gemini-3.5-flash-lite"),
    # 이미 종료된 preview (구버전 자동 전환 대상이었음) - 방어용 매핑
    "gemini-3.1-flash-lite-preview": (_date(2026, 5, 25), "gemini-3.5-flash-lite"),
}
_DEPRECATION_GRACE_DAYS = 0

# 확인된 종료 모델 (동적 목록 조회로 gemini- 접두만 확인하는 완화된 stage1
# 검증에서도, 과거에 실제로 종료된 것으로 확인된 모델은 예외 없이 기본값으로
# 되돌린다. 신규로 등장한 모델(예: gemini-4.0-flash-lite)은 이 집합에 없으면
# gemini- 접두만 만족해도 그대로 유지된다.)
KNOWN_DEAD_MODELS = frozenset(
    {
        "gemini-1.5-flash",
        "gemini-1.5-flash-8b",
        "gemini-1.5-pro",
        "gemini-pro",
        "gemini-2.0-flash",
        "gemini-2.0-flash-lite",
        "gemini-3-flash-preview",
        "gemini-3.1-flash-lite-preview",
        "gemini-3-pro-preview",
    }
)


def migrate_deprecated_model(model_id, today=None):
    """
    종료일(+유예)이 지난 모델 ID를 대체 모델로 변환.
    - 종료일이 지나지 않았거나 매핑에 없으면 원본 그대로 반환
    - today 인자는 테스트용 주입 포인트(기본: 실제 오늘 날짜)
    """
    if today is None:
        today = _date.today()
    info = _MODEL_DEPRECATIONS.get(model_id)
    if info and today >= info[0] + _timedelta(days=_DEPRECATION_GRACE_DAYS):
        return info[1]
    return model_id


def clean_api_key(api_key):
    """API 키에서 모든 비정상 문자 제거 (ASCII 영숫자와 _-만 허용)"""
    if not api_key:
        return ""
    import re

    # 문자열로 변환
    api_key = str(api_key)
    # 1. 유니코드 BOM 제거
    api_key = api_key.replace("\ufeff", "").replace("\ufffe", "")
    # 2. 모든 공백, 줄바꿈, 탭, 제어 문자 제거
    api_key = re.sub(r"[\s\x00-\x1f\x7f-\x9f\u200b-\u200f\u2028-\u202f]", "", api_key)
    # 3. ASCII 영숫자와 _-. 만 허용 (신규 AQ. 접두사 키는 점을 포함)
    api_key = "".join(c for c in api_key if c.isascii() and (c.isalnum() or c in "_-."))
    return api_key


def set_gemini_api_key(api_key):
    """Gemini API 키 설정 (제어 문자 자동 제거)"""
    global _gemini_api_key
    _gemini_api_key = clean_api_key(api_key)


def set_gemini_model(model):
    """Gemini 모델 설정"""
    global _gemini_model
    _gemini_model = model


def get_gemini_model():
    """현재 선택된 Gemini 모델 반환"""
    return _gemini_model


def get_gemini_api_key():
    """현재 Gemini API 키 반환 (모듈 전역 직접 접근이 필요한 호출부용 접근자)"""
    return _gemini_api_key


def set_ai_enabled(enabled):
    """AI 기능 활성화/비활성화"""
    global _ai_enabled
    _ai_enabled = enabled


def is_ai_enabled():
    """AI 기능 활성화 여부"""
    return _ai_enabled and bool(_gemini_api_key)


class _ApiTestBridge(QObject):
    """API 키 테스트 결과를 워커 스레드 -> 메인 스레드로 안전하게 전달"""

    finished = Signal(bool, str, str)  # success, message, style_color


class _ModelListBridge(QObject):
    """models.list 조회 결과를 워커 스레드 -> 메인 스레드로 안전하게 전달"""

    finished = Signal(bool, list)  # ok, models


# models.list 결과에서 제외할 모델 id 부분 문자열
# (이미지/실시간/음성/임베딩 등 대사 생성용 텍스트 채팅 모델이 아닌 것들)
_MODEL_LIST_EXCLUDE = (
    "image",
    "live",
    "tts",
    "audio",
    "embedding",
    "robotics",
    "computer-use",
    "deep-research",
    "omni",
    "-exp",
    # -latest 별칭은 실험 모델을 가리켜 불안정 + 레이트리밋 제한적 (2026-07 리서치)
    "-latest",
    # 특수 목적 변형은 대사 생성 용도에 부적합
    "customtools",
    # 프리뷰 모델은 예고 없이 종료되어 목록에서 제외 (2026-07-29 결정)
    "preview",
    # 2.5 계열은 2026-10 종료 예정이라 목록에서 제외 (기존 사용자는
    # _MODEL_DEPRECATIONS 자동 전환이 처리)
    "gemini-2.5",
)


def list_generation_models(api_key, timeout=10):
    """Gemini models.list API로 generateContent 지원 텍스트 모델 목록을 동적 조회.

    성공 시 [{"id": str, "display_name": str, "is_preview": bool}, ...] 를
    (프리뷰 아닌 모델 우선 -> 버전 내림차순 -> id 오름차순) 정렬해 반환한다.
    네트워크/HTTP/파싱 오류 등 어떤 이유로든 실패하면 None을 반환하며,
    호출부는 반드시 내장 GEMINI_MODELS로 폴백해야 한다.
    """
    import json
    import re
    import urllib.error
    import urllib.parse
    import urllib.request

    cleaned_key = clean_api_key(api_key)
    if not cleaned_key:
        return None

    base_url = "https://generativelanguage.googleapis.com/v1beta/models"

    items = []
    page_token = None
    try:
        while True:
            # 키는 URL 쿼리 대신 헤더로 전송 (예외 메시지 키 노출 방지)
            url = f"{base_url}?pageSize=1000"
            if page_token:
                url += f"&pageToken={urllib.parse.quote(page_token, safe='')}"
            req = urllib.request.Request(
                url, headers={"x-goog-api-key": cleaned_key}, method="GET"
            )
            with urllib.request.urlopen(
                req, timeout=timeout, context=_ssl_context
            ) as response:
                page = json.loads(response.read().decode("utf-8"))
            items.extend(page.get("models", []))
            page_token = page.get("nextPageToken")
            if not page_token:
                break
    except Exception:
        return None

    seen = set()
    filtered = []
    for item in items:
        name = item.get("name", "") or ""
        model_id = name[len("models/") :] if name.startswith("models/") else name
        if not model_id or model_id in seen:
            continue
        if not model_id.startswith("gemini-"):
            continue
        methods = item.get("supportedGenerationMethods") or []
        if "generateContent" not in methods:
            continue
        if any(bad in model_id for bad in _MODEL_LIST_EXCLUDE):
            continue
        # 종료된 모델이 목록에 남아있는 경우 제외 (models.list 노출 != 실제 서비스)
        if model_id in KNOWN_DEAD_MODELS:
            continue
        # 고정 버전 별칭(-001 등)은 기본 별칭과 중복이라 제외
        if re.search(r"-\d{3}$", model_id):
            continue
        seen.add(model_id)
        filtered.append(
            {
                "id": model_id,
                "display_name": item.get("displayName") or model_id,
                "is_preview": "preview" in model_id,
            }
        )

    def _version(model_id):
        m = re.search(r"gemini-(\d+(?:\.\d+)?)", model_id)
        if not m:
            return 0.0
        try:
            return float(m.group(1))
        except ValueError:
            return 0.0

    filtered.sort(key=lambda m: (m["is_preview"], -_version(m["id"]), m["id"]))
    return filtered


_MODEL_LABEL_MAP = dict(GEMINI_MODELS)


def label_for_model(model_id):
    """모델 id에 대한 한국어 표시 라벨을 반환.

    내장 GEMINI_MODELS에 있으면 그 라벨을 그대로 쓰고, 없으면 id에서 보기
    좋은 이름 + 등급 힌트를 조합해 즉석 생성한다(프리뷰면 안내 문구 추가).
    """
    if model_id in _MODEL_LABEL_MAP:
        return _MODEL_LABEL_MAP[model_id]

    is_preview = "preview" in model_id
    pretty = " ".join(part.capitalize() for part in model_id.split("-"))

    if "flash-lite" in model_id or model_id.endswith("-lite"):
        tier = "(경량 모델, 빠르고 무료 사용량 많음)"
    elif "flash" in model_id:
        tier = "(표준 모델, 품질·속도 균형)"
    elif "pro" in model_id:
        tier = "(고성능 모델, 무료 사용량 적음)"
    else:
        tier = "(모델)"

    label = f"{pretty} {tier}"
    if is_preview:
        label += " - 프리뷰, 예고 없이 종료될 수 있음"
    return label
