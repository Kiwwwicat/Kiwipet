"""AI 대사 캐시 + 임시(시간/계절/날짜) 캐시 (Kiwipet.py에서 분리)."""

import random
import threading
import time


_ai_dialogues_cache = {}  # {char_id: {'solo': [], 'interaction': [], 'generated_at': time}}
_temp_dialogues_cache = {}  # 시간/날짜 임시 대사
_cache_lock = threading.RLock()  # 위 두 캐시 dict 접근 보호용


def is_similar_dialogue(new_dialogue, existing_dialogues, prefix_len=4):
    """
    새 대사가 기존 대사와 유사한지 체크
    - 앞 N글자가 같으면 유사하다고 판단
    - 정확히 같은 대사도 유사로 처리
    """
    if not new_dialogue or not existing_dialogues:
        return False

    new_clean = new_dialogue.strip()
    if len(new_clean) < prefix_len:
        # 짧은 대사는 정확히 같은 경우만 체크
        return new_clean in [d.strip() for d in existing_dialogues if d]

    new_prefix = new_clean[:prefix_len]

    for existing in existing_dialogues:
        if not existing:
            continue
        existing_clean = existing.strip()

        # 정확히 같은 경우
        if new_clean == existing_clean:
            return True

        # 앞 N글자가 같은 경우
        if (
            len(existing_clean) >= prefix_len
            and existing_clean[:prefix_len] == new_prefix
        ):
            return True

    return False

def sync_dialogues_to_ai_cache(char_id, dialogues):
    """수동 대사를 AI 캐시의 reference 필드에 동기화 (AI 생성 시 참고용으로만 사용, 실제 대사로는 출력 안 함)"""
    global _ai_dialogues_cache

    if not dialogues:
        return

    with _cache_lock:
        if char_id not in _ai_dialogues_cache:
            _ai_dialogues_cache[char_id] = {
                "solo": [],
                "interaction": {},
                "fallback": [],
                "reference": {},  # 참고용 수동 대사 (AI 생성 시에만 사용)
                "generated_at": time.time(),
            }

        cache = _ai_dialogues_cache[char_id]

        # reference 필드 초기화
        if "reference" not in cache:
            cache["reference"] = {}

        # 기본 대사 → reference['기본'] (참고용으로만 저장)
        if "기본" in dialogues:
            if "기본" not in cache["reference"]:
                cache["reference"]["기본"] = []
            for d in dialogues["기본"]:
                if (
                    d
                    and isinstance(d, str)
                    and d.strip()
                    and d != "(선택)"
                    and d not in cache["reference"]["기본"]
                ):
                    cache["reference"]["기본"].append(d)

        # 상호작용 대사 → reference (참고용으로만 저장)
        for key, values in dialogues.items():
            if key == "기본":
                continue
            if not isinstance(values, list):
                continue

            # 키 형식 통일: 'char_X' → int X, int → int, str 숫자 → int
            cache_key = None
            if isinstance(key, str):
                if key.startswith("char_"):
                    try:
                        cache_key = int(key.replace("char_", ""))
                    except ValueError:
                        cache_key = key
                else:
                    try:
                        cache_key = int(key)
                    except ValueError:
                        cache_key = key
            elif isinstance(key, int):
                cache_key = key
            else:
                cache_key = key

            if cache_key is None:
                continue

            ref_key = f"char_{cache_key}" if isinstance(cache_key, int) else cache_key
            if ref_key not in cache["reference"]:
                cache["reference"][ref_key] = []

            for d in values:
                if (
                    d
                    and isinstance(d, str)
                    and d.strip()
                    and d != "(선택)"
                    and d not in cache["reference"][ref_key]
                ):
                    cache["reference"][ref_key].append(d)

def init_temp_cache(char_id):
    """캐릭터 임시 캐시 초기화"""
    global _temp_dialogues_cache
    from datetime import datetime
    import time

    with _cache_lock:
        if char_id not in _temp_dialogues_cache:
            _temp_dialogues_cache[char_id] = {
                "time": {
                    "dawn": [],  # 새벽
                    "morning": [],  # 아침
                    "afternoon": [],  # 낮
                    "late_afternoon": [],  # 늦은 오후
                    "evening": [],  # 저녁
                    "night": [],  # 밤
                },
                "season": [],  # 계절 대사
                "date": [],  # 날짜 대사
                "last_date": datetime.now().strftime("%Y-%m-%d"),
                "last_month": datetime.now().month,
                "last_cleanup": time.time(),
            }

def cleanup_temp_dialogues():
    """임시 대사 정리
    - 시간 대사: 삭제하지 않음 (계속 쌓임)
    - 계절 대사: 월이 바뀌면 삭제
    - 날짜 대사: 자정에 삭제
    """
    global _temp_dialogues_cache
    from datetime import datetime

    today = datetime.now().strftime("%Y-%m-%d")
    current_month = datetime.now().month

    with _cache_lock:
        for char_id in list(_temp_dialogues_cache.keys()):
            cache = _temp_dialogues_cache[char_id]
            last_date = cache.get("last_date", today)
            last_month = cache.get("last_month", current_month)

            # 자정이 지나면 날짜 대사 삭제
            if last_date != today:
                cache["date"] = []
                cache["last_date"] = today
                print(f"[AI] 캐릭터 {char_id} 날짜 대사 초기화 (자정)")

            # 월이 바뀌면 계절 대사 삭제
            if last_month != current_month:
                cache["season"] = []
                cache["last_month"] = current_month
                print(f"[AI] 캐릭터 {char_id} 계절 대사 초기화 (새로운 달)")

def add_temp_dialogue(char_id, dialogue_type, dialogue, sub_type=None):
    """임시 대사 추가

    Args:
        char_id: 캐릭터 ID
        dialogue_type: 'time', 'season', 'date'
        dialogue: 대사 텍스트
        sub_type: 시간대 (time 타입일 때)
    """
    global _temp_dialogues_cache

    with _cache_lock:
        init_temp_cache(char_id)

        if dialogue_type == "time" and sub_type:
            # 시간 대사는 시간대별로 저장 (계속 쌓임)
            if sub_type not in _temp_dialogues_cache[char_id]["time"]:
                _temp_dialogues_cache[char_id]["time"][sub_type] = []
            _temp_dialogues_cache[char_id]["time"][sub_type].append(dialogue)
            print(f"[AI] 시간 대사 추가 ({sub_type}): {dialogue}")
        elif dialogue_type == "season":
            # 계절 대사
            _temp_dialogues_cache[char_id]["season"].append(dialogue)
            print(f"[AI] 계절 대사 추가: {dialogue}")
        else:
            # 날짜 대사
            _temp_dialogues_cache[char_id]["date"].append(dialogue)
            print(f"[AI] 날짜 대사 추가: {dialogue}")

def get_temp_dialogue(char_id, dialogue_type, sub_type=None):
    """임시 대사 가져오기

    Args:
        char_id: 캐릭터 ID
        dialogue_type: 'time', 'season', 'date'
        sub_type: 시간대
    """
    with _cache_lock:
        if char_id not in _temp_dialogues_cache:
            return None

        cache = _temp_dialogues_cache[char_id]

        if dialogue_type == "time":
            # 현재 시간대의 대사만 반환
            if sub_type and sub_type in cache.get("time", {}):
                dialogues = cache["time"][sub_type]
                if dialogues:
                    return random.choice(dialogues)
            return None
        elif dialogue_type == "season":
            dialogues = cache.get("season", [])
            if dialogues:
                return random.choice(dialogues)
            return None
        else:  # date
            dialogues = cache.get("date", [])
            if dialogues:
                return random.choice(dialogues)
            return None

def get_cached_dialogue(
    char_id, dialogue_type="solo", other_char_id=None, other_char_name=None
):
    """캐시에서 랜덤 대사 가져오기

    Args:
        char_id: 캐릭터 ID
        dialogue_type: 'solo', 'interaction', 'fallback' 중 하나
        other_char_id: 상호작용 상대 ID (interaction 타입일 때)
        other_char_name: 상호작용 상대 이름 (interaction 타입일 때, 이름으로 저장된 경우)
    """
    import re

    with _cache_lock:
        if char_id not in _ai_dialogues_cache:
            return None

        cache = _ai_dialogues_cache[char_id]
        if not isinstance(cache, dict):
            return None

        # 설정/백업 파일에서 온 값이라 타입이 어긋날 수 있음 - 문자열 리스트만 사용
        # (dict/숫자가 섞이면 random.choice/re.sub가 타이머 슬롯 안에서 예외를 내
        #  PyQt5가 프로세스를 강제 종료함)
        def _valid(values):
            if not isinstance(values, list):
                return []
            return [d for d in values if isinstance(d, str)]

        if dialogue_type == "solo":
            dialogues = _valid(cache.get("solo", []))
        elif dialogue_type == "fallback":
            dialogues = _valid(cache.get("fallback", []))
        else:  # interaction
            interaction_cache = cache.get("interaction", {})
            if not isinstance(interaction_cache, dict):
                interaction_cache = {}
            # 1. 먼저 char_id로 조회
            dialogues = _valid(interaction_cache.get(other_char_id, []))
            # 2. 없으면 캐릭터 이름으로 조회
            if not dialogues and other_char_name:
                dialogues = _valid(interaction_cache.get(other_char_name, []))
            # 3. 그래도 없으면 default로 조회
            if not dialogues:
                dialogues = _valid(interaction_cache.get("default", []))

        if dialogues:
            dialogue = random.choice(dialogues)
            # 메타 정보 패턴 제거 (관계:, 호칭: 등)
            dialogue = re.sub(r"\(관계:\s*[^,)]+,\s*호칭:\s*[^)]+\)", "", dialogue)
            dialogue = re.sub(r"\(호칭:\s*[^,)]+,\s*관계:\s*[^)]+\)", "", dialogue)
            dialogue = re.sub(r"\[관계:\s*[^\]]+\]", "", dialogue)
            dialogue = re.sub(r"\[호칭:\s*[^\]]+\]", "", dialogue)
            # 앞뒤 공백 제거
            dialogue = dialogue.strip()
            return dialogue if dialogue else None
        return None
