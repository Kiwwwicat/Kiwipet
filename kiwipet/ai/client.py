"""Gemini API 클라이언트: SSL, 키 정제, 모델 목록/EOL 마이그레이션, 자동 모델 선택
(Kiwipet.py에서 분리)."""

import json
import re
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from PyQt5.QtCore import QObject
from PyQt5.QtCore import pyqtSignal as Signal


# SSL 인증서 검증 컨텍스트 (certifi CA 번들 우선, 없으면 시스템 기본)
try:
    try:
        import certifi

        _ssl_context = ssl.create_default_context(cafile=certifi.where())
    except Exception:
        _ssl_context = ssl.create_default_context()
except Exception:
    _ssl_context = None

# ==================== AI 대사 생성 (Gemini API) ====================
# API 설정
_gemini_api_key = None
# 자동 모드 식별자: 사용 가능한 최신 모델을 실제 생성 테스트로 확인해 사용
GEMINI_AUTO_MODEL = "auto"
DEFAULT_GEMINI_MODEL = GEMINI_AUTO_MODEL  # 기본: 자동
_gemini_model = DEFAULT_GEMINI_MODEL
_ai_enabled = False

# 선택 가능한 Gemini 모델 목록 (2026-11 공식 문서 기준 정식 출시 모델만, preview 제외)
GEMINI_MODELS = [
    (
        GEMINI_AUTO_MODEL,
        "자동 (권장, 지금 쓸 수 있는 최신 모델을 직접 확인해 사용)",
    ),
    ("gemini-3.5-flash-lite", "Gemini 3.5 Flash Lite (최신 경량 모델, 빠름)"),
    (
        "gemini-3.1-flash-lite",
        "Gemini 3.1 Flash Lite (경량 모델, 2027년 5월 종료 예정)",
    ),
    ("gemini-2.5-flash-lite", "Gemini 2.5 Flash Lite (이전 경량 모델)"),
    ("gemini-3.6-flash", "Gemini 3.6 Flash (기본 모델, 경량보다 느림)"),
    ("gemini-3.8-flash", "Gemini 3.8 Flash (최신 고성능 모델, 가장 느림)"),
]

# 종료 예정 모델 -> 자동 모드 전환 (Google 공식 종료일(최소) 당일부터)
# 출처: https://ai.google.dev/gemini-api/docs/deprecations (2026-11-16 확인)
# 2.5-flash-lite는 공식 종료 일정 없음 (7월 표의 2026-10-16은 잘못 옮긴 값이라 정정)
from datetime import date as _date, timedelta as _timedelta

_MODEL_DEPRECATIONS = {
    "gemini-2.5-flash": (_date(2026, 12, 1), GEMINI_AUTO_MODEL),
    "gemini-2.5-pro": (_date(2026, 12, 1), GEMINI_AUTO_MODEL),
    "gemini-3.1-flash-lite": (_date(2027, 5, 7), GEMINI_AUTO_MODEL),
    # 이미 종료된 preview (구버전 자동 전환 대상이었음) - 방어용 매핑
    "gemini-3.1-flash-lite-preview": (_date(2026, 5, 25), GEMINI_AUTO_MODEL),
}
_DEPRECATION_GRACE_DAYS = 0

# ---- 자동 모델 선택 ----
_GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta"
# models.list 조회 실패 시 시험할 고정 후보 (선호 순)
_AUTO_FALLBACK_MODELS = [
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
    "gemini-2.5-flash-lite",
    "gemini-3.6-flash",
    "gemini-3.8-flash",
]
_AUTO_RECHECK_DAYS = 7  # 자동 선택 모델 재확인 주기
_AUTO_SOON_DAYS = 30  # 종료일이 이 기간 안이면 자동 후보에서 제외
_AUTO_MAX_PROBES = 10  # 한 번에 실제 생성 테스트할 최대 모델 수
_AUTO_RETRY_COOLDOWN = 3600  # 자동 선택 실패 후 재시도 대기(초)
_GONE_RETRY_COOLDOWN = 600  # 모델 종료 감지 후 재탐색 대기(초)
# 이름 규칙이 바뀌어 위 후보가 전부 실패할 때 마지막으로 시험하는 Google 별칭
# (Google이 가리키는 모델을 직접 최신으로 바꿔 줌. 2026-11-21 기준 3.5-flash-lite)
_AUTO_ALIAS_MODELS = ["gemini-flash-lite-latest", "gemini-flash-latest"]
# 짧은 대사용 출력 한도 (thinking 토큰 포함. flash 계열은 thinking만 1000 가까이 써서
# 1024면 본문이 잘리거나 비는 경우가 있음 - 2026-11-21 실제 응답으로 확인)
_PROBE_MAX_TOKENS = 4096
_PROBE_PROMPT = "귀여운 데스크톱 펫 캐릭터가 할 법한 짧은 인사 한마디를 한국어로 15자 이내로 써줘."
# 대사 생성용이 아닌 모델 이름에 들어가는 단어 (자동 후보에서 제외)
_AUTO_EXCLUDE_WORDS = (
    "preview",
    "exp",
    "latest",
    "tts",
    "image",
    "live",
    "embedding",
    "audio",
    "transcribe",
    "robotics",
    "computer",
    "customtools",
    "native",
    "learnlm",
    "gemma",
    "aqa",
    "imagen",
    "veo",
    "lyria",
    "omni",
    "nano",
    "banana",
    "decision",
    "research",
    "antigravity",
    "vision",
)

_gemini_auto_resolved = None  # 자동 모드에서 확인된 모델 ID
_gemini_auto_checked = None  # 마지막 확인 날짜 "YYYY-MM-DD"
_auto_last_attempt = 0.0  # 마지막 자동 선택 시도 시각 (time.time)
_auto_resolve_lock = threading.RLock()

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


# ==================== 자동 모델 선택 ====================


def _is_scheduled_shutdown_soon(model_id, today=None):
    """공식 종료일이 _AUTO_SOON_DAYS 안이거나 지난 모델인지"""
    if today is None:
        today = _date.today()
    info = _MODEL_DEPRECATIONS.get(model_id)
    return bool(info) and today >= info[0] - _timedelta(days=_AUTO_SOON_DAYS)


def _model_rank_key(model_id):
    """자동 후보 정렬 키 (작을수록 우선). 대사 생성에 안 맞는 모델이면 None
    우선순위: flash-lite(경량) -> flash -> 그 외, 같은 계열은 최신 버전 우선"""
    mid = (model_id or "").lower()
    if any(w in mid for w in _AUTO_EXCLUDE_WORDS):
        return None
    m = re.match(r"^gemini-(\d+)(?:\.(\d+))?-([a-z][a-z0-9-]*)$", mid)
    if not m:
        return None
    variant = m.group(3)
    # 날짜/버전 접미사(-001, -09-2025 등) 붙은 ID는 제외하고 대표 ID만 사용
    if re.search(r"-\d{2,}", variant):
        return None
    if variant == "flash-lite":
        tier = 0
    elif variant == "flash":
        tier = 1
    else:
        tier = 2
    return (tier, -int(m.group(1)), -int(m.group(2) or 0))


def extract_response_text(result):
    """generateContent 응답에서 본문 텍스트 추출
    (thinking 파트는 제외하고 여러 파트로 나뉜 본문은 이어 붙임)"""
    if not isinstance(result, dict):
        return ""
    candidates = result.get("candidates") or []
    if not candidates or not isinstance(candidates[0], dict):
        return ""
    cand = candidates[0]
    content = cand.get("content") or {}
    text = ""
    if isinstance(content, dict):
        parts = content.get("parts") or []
        text = "".join(
            p.get("text", "")
            for p in parts
            if isinstance(p, dict) and not p.get("thought")
        )
        if not text:
            text = content.get("text") or ""
    if not text:
        text = cand.get("text") or cand.get("output") or ""
    return text if isinstance(text, str) else ""


def is_model_gone_error(code, body):
    """HTTP 오류가 '모델 종료/없음'을 뜻하는지"""
    b = (body or "").lower()
    if code == 404:
        return True
    if code == 400 and any(
        s in b
        for s in (
            "not found",
            "not_found",
            "is not supported for generatecontent",
            "no longer available",
            "has been shut down",
            "is deprecated",
            "unknown model",
        )
    ):
        return True
    return False


def classify_gemini_http_error(code, body):
    """HTTP 오류 분류: auth(키 문제) / gone(모델 종료) / quota(한도) / denied(권한) / error"""
    b = (body or "").lower()
    if (
        code == 401
        or "api_key_invalid" in b
        or "api key not valid" in b
        or "api key expired" in b
    ):
        return "auth"
    if is_model_gone_error(code, body):
        return "gone"
    if code == 429:
        return "quota"
    if code == 403:
        return "denied"
    return "error"


def list_gemini_candidate_models(api_key, timeout=10):
    """models.list로 대사 생성(generateContent)이 되는 정식 모델을 선호 순으로 반환
    조회 실패 시 None"""
    key = clean_api_key(api_key)
    if not key:
        return None
    found = []
    page_token = ""
    try:
        for _ in range(5):  # 최대 5페이지
            url = f"{_GEMINI_API_BASE}/models?pageSize=1000"
            if page_token:
                url += "&pageToken=" + urllib.parse.quote(page_token, safe="")
            # 키는 URL 쿼리 대신 헤더로 전송 (예외 메시지에 URL이 실려도 키 미노출)
            req = urllib.request.Request(
                url, headers={"x-goog-api-key": key}, method="GET"
            )
            with urllib.request.urlopen(
                req, timeout=timeout, context=_ssl_context
            ) as response:
                result = json.loads(response.read().decode("utf-8"))
            for m in result.get("models") or []:
                if not isinstance(m, dict):
                    continue
                if "generateContent" not in (m.get("supportedGenerationMethods") or []):
                    continue
                mid = str(m.get("name", "")).split("/")[-1]
                if (
                    mid
                    and _model_rank_key(mid) is not None
                    and mid not in KNOWN_DEAD_MODELS
                    and mid not in found
                ):
                    found.append(mid)
            page_token = result.get("nextPageToken") or ""
            if not page_token:
                break
    except Exception as e:
        print(f"[AI 자동] 모델 목록 조회 실패: {type(e).__name__}")
        return None
    found.sort(key=_model_rank_key)
    return found


def probe_gemini_model(api_key, model, timeout=20):
    """실제 짧은 대사 생성 요청으로 모델을 쓸 수 있는지 확인
    반환: (status, detail)
      ok(본문 텍스트 받음) / empty(빈 응답) / gone(모델 종료) / quota(한도 초과·무료 미지원)
      / denied(권한 없음) / auth(키 문제) / network(연결 실패) / error"""
    key = clean_api_key(api_key)
    if not key:
        return "auth", "키 없음"
    data = {
        "contents": [{"parts": [{"text": _PROBE_PROMPT}]}],
        "generationConfig": {"temperature": 0.9, "maxOutputTokens": _PROBE_MAX_TOKENS},
    }
    try:
        req = urllib.request.Request(
            f"{_GEMINI_API_BASE}/models/{model}:generateContent",
            data=json.dumps(data).encode("utf-8"),
            headers={"Content-Type": "application/json", "x-goog-api-key": key},
            method="POST",
        )
        with urllib.request.urlopen(
            req, timeout=timeout, context=_ssl_context
        ) as response:
            result = json.loads(response.read().decode("utf-8"))
        text = extract_response_text(result).strip()
        if text:
            return "ok", text[:40]
        return "empty", str(result)[:200]
    except urllib.error.HTTPError as e:
        body = ""
        try:
            body = e.read().decode("utf-8", "replace")
        except Exception:
            pass
        return classify_gemini_http_error(e.code, body), f"HTTP {e.code}"
    except urllib.error.URLError as e:
        return "network", str(getattr(e, "reason", ""))[:100]
    except (TimeoutError, OSError) as e:
        return "network", type(e).__name__
    except Exception as e:
        return "error", type(e).__name__


def resolve_auto_model(api_key, exclude=(), commit=True, today=None):
    """자동 모드: 최신 모델 후보를 순서대로 실제 생성 테스트해 처음 성공한 모델을 반환
    반환: (model_id 또는 None, {model_id: status})
    commit=False면 결과를 전역 상태에 반영하지 않음 (설정창 테스트용)"""
    global _gemini_auto_resolved, _gemini_auto_checked, _auto_last_attempt
    if today is None:
        today = _date.today()
    with _auto_resolve_lock:
        if commit:
            _auto_last_attempt = time.time()
        listed = list_gemini_candidate_models(api_key)
        pool = listed if listed else []
        if not listed:
            # 목록 조회 실패/빈 목록 -> 고정 후보로 시험
            pool = list(_AUTO_FALLBACK_MODELS)
        candidates = [
            m
            for m in pool
            if m not in exclude and not _is_scheduled_shutdown_soon(m, today)
        ]
        to_probe = candidates[:_AUTO_MAX_PROBES] + [
            m for m in _AUTO_ALIAS_MODELS if m not in exclude
        ]
        results = {}
        for mid in to_probe:
            status, _detail = probe_gemini_model(api_key, mid)
            results[mid] = status
            print(f"[AI 자동] 모델 확인 {mid}: {status}")
            if status == "ok":
                if commit:
                    _gemini_auto_resolved = mid
                    _gemini_auto_checked = today.isoformat()
                return mid, results
            if status in ("auth", "network"):
                break  # 키 문제/연결 문제는 다른 모델로 바꿔도 같음
        return None, results


def get_effective_gemini_model():
    """실제 API 호출에 쓸 모델 ID (자동 모드면 확인된 모델)"""
    if _gemini_model == GEMINI_AUTO_MODEL:
        return _gemini_auto_resolved or _AUTO_FALLBACK_MODELS[0]
    return _gemini_model


def auto_model_check_due(today=None):
    """자동 모드에서 모델 재확인이 필요한지"""
    if _gemini_model != GEMINI_AUTO_MODEL:
        return False
    if today is None:
        today = _date.today()
    if not _gemini_auto_resolved or not _gemini_auto_checked:
        return True
    try:
        last = _date.fromisoformat(_gemini_auto_checked)
    except (TypeError, ValueError):
        return True
    return (today - last).days >= _AUTO_RECHECK_DAYS or _is_scheduled_shutdown_soon(
        _gemini_auto_resolved, today
    )


def ensure_auto_model(api_key):
    """자동 모드에서 재확인 시점이면 모델 재확인 (작업 스레드에서 호출, 네트워크 사용)
    실패 직후에는 _AUTO_RETRY_COOLDOWN 동안 재시도하지 않음"""
    with _auto_resolve_lock:
        if not auto_model_check_due():
            return
        if time.time() - _auto_last_attempt < _AUTO_RETRY_COOLDOWN:
            return
        resolve_auto_model(api_key)


def handle_model_gone(api_key, failed_model):
    """생성 중 '모델 종료' 응답을 받았을 때 호출 (작업 스레드)
    선택 모델이 종료됐으면 자동 모드로 바꾸고, 다른 사용 가능 모델을 찾아 반환 (없으면 None)"""
    global _gemini_model
    with _auto_resolve_lock:
        if _gemini_model != GEMINI_AUTO_MODEL:
            print(f"[AI 자동] 선택한 모델 '{failed_model}' 종료 감지 -> 자동 모드로 전환")
            _gemini_model = GEMINI_AUTO_MODEL
        current = get_effective_gemini_model()
        # 다른 스레드가 방금 새 모델을 찾았으면 그대로 사용
        if current != failed_model and _gemini_auto_checked == _date.today().isoformat():
            return current
        if time.time() - _auto_last_attempt < _GONE_RETRY_COOLDOWN:
            return None  # 10분 안에 이미 찾다가 실패함
        new_model, _ = resolve_auto_model(api_key, exclude=(failed_model,))
        return new_model


def commit_auto_model(model_id):
    """설정창 테스트에서 확인된 자동 모델을 반영"""
    global _gemini_auto_resolved, _gemini_auto_checked
    with _auto_resolve_lock:
        _gemini_auto_resolved = model_id
        _gemini_auto_checked = _date.today().isoformat()


def get_auto_model_state():
    """(확인된 자동 모델, 마지막 확인 날짜) - 설정 저장용"""
    return _gemini_auto_resolved, _gemini_auto_checked


def set_auto_model_state(model_id, checked):
    """설정 로드 시 자동 모델 상태 복원"""
    global _gemini_auto_resolved, _gemini_auto_checked
    with _auto_resolve_lock:
        _gemini_auto_resolved = model_id if isinstance(model_id, str) and model_id else None
        _gemini_auto_checked = checked if isinstance(checked, str) and checked else None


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
)
# 종료 예정 모델(2.5-flash/pro 등)은 _MODEL_DEPRECATIONS 종료일 기준으로
# list_generation_models에서 제외한다 (2.5-flash-lite는 종료 일정 없음 - 2026-11 정정)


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
        if not isinstance(item, dict):
            continue
        name = str(item.get("name", "") or "")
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
        # 자동 모드와 같은 기준 적용: 이미지(nano-banana)/받아쓰기(transcribe) 등
        # 대사 생성용이 아닌 모델과 이름 형식이 다른 모델은 목록에서 제외
        if _model_rank_key(model_id) is None:
            continue
        # 종료된 모델이 목록에 남아있는 경우 제외 (models.list 노출 != 실제 서비스)
        if model_id in KNOWN_DEAD_MODELS:
            continue
        # 공식 종료일이 지났거나 30일 안인 모델 제외
        if _is_scheduled_shutdown_soon(model_id):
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
