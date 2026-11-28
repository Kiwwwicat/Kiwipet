"""AI 대사 생성: 프롬프트 구성, batch/time-weather 생성, 캐시 갱신 (Kiwipet.py에서 분리)."""

import json
import threading
import urllib.error
import urllib.request

from kiwipet.ai import cache as ai_cache
from kiwipet.ai import client as ai_client
from kiwipet.ai.cache import add_temp_dialogue
from kiwipet.ai.client import (
    _PROBE_MAX_TOKENS,
    clean_api_key,
    ensure_auto_model,
    extract_response_text,
    get_effective_gemini_model,
    handle_model_gone,
    is_model_gone_error,
)


# 시간대 구분
TIME_PERIODS = {
    "dawn": (0, 6),  # 새벽 (0-6시)
    "morning": (6, 12),  # 아침 (6-12시)
    "afternoon": (12, 15),  # 낮 (12-15시)
    "late_afternoon": (15, 18),  # 늦은 오후 (15-18시)
    "evening": (18, 21),  # 저녁 (18-21시)
    "night": (21, 24),  # 밤 (21-24시)
}

# 월별 계절/기온 정보
MONTH_SEASON_INFO = {
    1: ("한겨울", "매우 춥고 눈이 올 수 있음"),
    2: ("겨울", "춥지만 조금씩 해가 길어짐"),
    3: ("초봄", "아직 쌀쌀하지만 따뜻해지는 중"),
    4: ("봄", "따뜻하고 꽃이 피는 시기"),
    5: ("늦봄", "포근하고 화창함"),
    6: ("초여름", "더워지기 시작, 장마 가능성"),
    7: ("한여름", "매우 덥고 습함"),
    8: ("한여름", "무더위, 폭염 가능성"),
    9: ("초가을", "선선해지기 시작"),
    10: ("가을", "선선하고 단풍 시기"),
    11: ("늦가을", "쌀쌀하고 낙엽"),
    12: ("초겨울", "춥고 눈이 올 수 있음"),
}

def get_time_period(hour):
    """현재 시간의 시간대 반환"""
    for period, (start, end) in TIME_PERIODS.items():
        if start <= hour < end:
            return period
    return "night"

def get_season_info(month):
    """월에 따른 계절/기온 정보 반환"""
    return MONTH_SEASON_INFO.get(month, ("", ""))

def make_unique_names(other_chars_info):
    """
    같은 이름의 캐릭터가 있으면 구분자 추가
    예: [("키위", ...), ("키위", ...)] -> [("키위", ...), ("키위(2)", ...)]

    Args:
        other_chars_info: [(name, nicknames, relationship, story), ...]
    Returns:
        [(unique_name, nicknames, relationship, story), ...]
    """
    if not other_chars_info:
        return []

    # 이름별 등장 횟수 카운트
    name_counts = {}
    for info in other_chars_info:
        name = info[0]
        name_counts[name] = name_counts.get(name, 0) + 1

    # 중복 이름에 인덱스 추가
    name_indices = {}
    result = []

    for info in other_chars_info:
        name = info[0]

        if name_counts[name] > 1:
            # 중복 이름 - 인덱스 추가
            name_indices[name] = name_indices.get(name, 0) + 1
            idx = name_indices[name]
            if idx == 1:
                unique_name = name  # 첫 번째는 그대로
            else:
                unique_name = f"{name}({idx})"  # 두 번째부터 (2), (3)...
        else:
            unique_name = name

        # 튜플 재구성
        if len(info) == 4:
            result.append((unique_name, info[1], info[2], info[3]))
        else:
            result.append((unique_name,) + info[1:])

    return result

def generate_dialogues_batch(
    char_name_orig,
    personality_orig,
    sample_dialogues,
    other_chars_info,
    callback,
    background_story="",
    retry_count=0,
    existing_dialogues=None,
    _model_retried=False,
):
    """
    Gemini API를 사용해 대사 일괄 생성 (비동기)
    429 에러 시 120초 후 재시도 (최대 2회)
    모델 종료(404 등) 응답 시 사용 가능한 다른 모델을 찾아 1회 재시도

    Args:
        char_name_orig: 캐릭터 이름
        personality_orig: 캐릭터 성격
        sample_dialogues: 유저가 입력한 샘플 대사 리스트 (말투 참고 1순위)
        other_chars_info: [(other_name, nicknames_str, relationship, story), ...] 다른 캐릭터 정보
        callback: 생성 완료 후 호출 (solo_dialogues, interaction_dialogues, fallback_dialogues)
        background_story: 캐릭터 배경 스토리 (선택)
        retry_count: 재시도 횟수 (내부 사용)
        existing_dialogues: 기존 대사 dict {'solo': [...], 'interaction': {...}} (중복 방지용)
    """
    if not ai_client._gemini_api_key:
        callback([], {}, [])
        return

    def api_call():
        cleaned_key = ""  # 예외 핸들러가 참조 - try 진입 전 선초기화
        model = ""  # 모델 종료 처리에서 참조 - try 진입 전 선초기화
        try:
            import re

            # 모든 입력 텍스트에서 제어 문자 제거 (URL 오류 방지)
            def clean_text(text):
                if not text:
                    return ""
                text = str(text)
                # 유니코드 BOM 제거
                text = text.replace("\ufeff", "").replace("\ufffe", "")
                # 모든 제어 문자 제거 (줄바꿈/탭 제외)
                text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]", "", text)
                # 특수 유니코드 공백 문자 제거
                text = re.sub(r"[\u200b-\u200f\u2028-\u202f\u205f-\u206f]", "", text)
                return text.strip()

            char_name = clean_text(char_name_orig)
            personality = clean_text(personality_orig)
            background_story_clean = clean_text(background_story)

            print(
                f"[AI] 정리된 입력 - 이름: {char_name}, 성격 길이: {len(personality)}"
            )

            # other_chars_info도 정리
            cleaned_other_chars = []
            for info in other_chars_info:
                if len(info) == 4:
                    name, nicknames, rel, story = info
                    cleaned_other_chars.append(
                        (
                            clean_text(name),
                            clean_text(nicknames),
                            clean_text(rel),
                            clean_text(story),
                        )
                    )
                else:
                    cleaned_other_chars.append(tuple(clean_text(x) for x in info))

            # 샘플 대사로 말투 분석 (1순위) - 제어 문자 제거
            speech_style = ""
            has_ellipsis_in_samples = False  # 수동 대사에 말줄임표가 있는지
            if sample_dialogues:
                valid_samples = [
                    clean_text(d)
                    for d in sample_dialogues
                    if d and d.strip() and d != "(선택)"
                ]
                if valid_samples:
                    samples_text = "\n".join([f'  - "{s}"' for s in valid_samples[:8]])
                    speech_style = f"""
★★★ [최우선 - 말투 참고] ★★★
아래는 유저가 직접 입력한 이 캐릭터의 말투 예시입니다.
반드시 이 말투(어미, 존댓말/반말, 어조, 문장 스타일)를 그대로 따라해야 합니다:
{samples_text}

위 예시의 말투 특징을 분석하고, 생성하는 모든 대사에 동일한 말투를 적용하세요."""
                    # 수동 대사에 말줄임표('…' 또는 '...')가 있는지 체크
                    for sample in valid_samples:
                        if "…" in sample or "..." in sample:
                            has_ellipsis_in_samples = True
                            break

            # 말줄임표 제한 규칙 (수동 대사에 말줄임표가 없는 경우만)
            ellipsis_rule = ""
            if not has_ellipsis_in_samples:
                ellipsis_rule = "\n- [중요] 말줄임표(…)는 전체 대사 중 최대 2개에만 사용할 것 (남용 금지)"

            # 상호작용 대상 정보 (호칭, 관계, 서사 포함)
            interaction_targets = ""
            interaction_prompt_sections = ""
            if cleaned_other_chars:
                targets = []
                sections = []
                for info in cleaned_other_chars[:10]:  # 최대 10명까지 지원
                    name, nicknames, rel, story = (
                        info if len(info) == 4 else (*info, "")
                    )
                    target_str = f"{name}(호칭: {nicknames}, 관계: {rel})"
                    if story:
                        target_str += f" - {story}"
                    targets.append(target_str)
                    # 캐릭터별 상호작용 대사 섹션 추가
                    sections.append(
                        f"[{name}]\n{name}에게 하는 대사 5개 (관계: {rel}, 호칭: {nicknames}):"
                    )
                interaction_targets = "상호작용 대상: " + ", ".join(targets)
                interaction_prompt_sections = "\n\n".join(sections)

            # 서사 정보 추출
            story_context = ""
            if cleaned_other_chars:
                stories = []
                for info in cleaned_other_chars[:10]:  # 최대 10명까지 지원
                    name, nicknames, rel, story = (
                        info if len(info) == 4 else (*info, "")
                    )
                    if story:
                        stories.append(f"{name}: {story}")
                if stories:
                    story_context = "다른 캐릭터와의 서사:\n" + "\n".join(stories)

            # 캐릭터 배경 스토리
            bg_story_context = ""
            if background_story_clean:
                bg_story_context = f"캐릭터 배경 스토리: {background_story_clean}"

            # 상호작용 대사 섹션 (캐릭터별로 분리)
            interaction_section = ""
            if interaction_prompt_sections:
                interaction_section = f"""
[상호작용]
각 캐릭터에게 하는 대사를 캐릭터별로 작성하세요:

{interaction_prompt_sections}

- 성격이 드러나는 대화
- 호칭은 1~2개 대사에만 자연스럽게 포함
- 서사/관계를 반영한 대사"""
            else:
                interaction_section = """
[상호작용]
다른 캐릭터에게 하는 대사 10개 (줄바꿈 구분):
- 성격이 드러나는 대화"""

            # 기존 대사 중복 방지: 전체 대사의 앞 4글자를 금지 접두어로 전달
            # (캐시 반영 시 is_similar_dialogue가 앞 4글자 일치로 걸러내므로,
            #  같은 기준을 프롬프트에 직접 지시해 생성 후 버려지는 대사를 줄인다.
            #  샘플 40개 전달 방식과 달리 기존 대사 전체를 커버한다)
            existing_dialogues_text = ""
            if existing_dialogues:
                all_existing = list(existing_dialogues.get("solo", []))
                for char_dialogues in existing_dialogues.get(
                    "interaction", {}
                ).values():
                    if isinstance(char_dialogues, list):
                        all_existing.extend(char_dialogues)
                prefixes = []
                seen_prefixes = set()
                for d in all_existing:
                    if not d or not isinstance(d, str):
                        continue
                    prefix = clean_text(d)[:4]
                    if prefix and prefix not in seen_prefixes:
                        seen_prefixes.add(prefix)
                        prefixes.append(prefix)
                # 프롬프트 비대 방지 상한 - 초과 시 최근 접두어 우선 유지
                if len(prefixes) > 400:
                    print(
                        f"[AI] 금지 접두어 {len(prefixes)}개 - 최근 400개만 전달"
                    )
                    prefixes = prefixes[-400:]
                if prefixes:
                    # 접두어에 쉼표/공백이 섞여도 경계가 보이도록 따옴표로 감싼다
                    joined = ", ".join(f"'{x}'" for x in prefixes)
                    existing_dialogues_text = (
                        "\n[중복 금지] 다음 글자들로 시작하는 대사는 이미 존재하므로"
                        f" 절대 생성하지 마세요 (앞 4글자 기준):\n{joined}\n"
                    )
                    print(f"[AI] 중복 방지용 금지 접두어 {len(prefixes)}개 포함")

            # 프롬프트 - 성격, 서사, 기본 대사 포함
            prompt = f"""데스크톱 펫 캐릭터의 대사를 생성하세요.

캐릭터: {char_name}
성격: {personality if personality else "친근하고 귀여운 성격"}
{bg_story_context}
{speech_style}
{interaction_targets}
{story_context}
{existing_dialogues_text}

아래 형식으로 대사를 생성하세요. 반드시 성격과 서사를 반영해주세요.

[혼자]
혼자 중얼거리는 대사 15개 (줄바꿈 구분):
- 성격이 드러나는 혼잣말, 감탄사
- 서사가 있다면 서사를 반영한 대사
- 예: "심심해.", "뭐하지…", "오늘도 평화롭네."
- 시간/날씨/계절/요일 언급 금지
{interaction_section}

규칙:
★ [최우선] 위에 제시된 참고 대사의 말투를 반드시 따를 것! 어미(-요, -야, -다, -음 등), 존댓말/반말, 어조를 똑같이 사용!
★ [최우선] 참고 대사가 반말이면 반말로, 존댓말이면 존댓말로, 특수한 어미가 있으면 그 어미를 사용!
- [절대 금지] 이모티콘, 이모지, 특수문자 이모지(😀💕🎵 등) 절대 사용하지 말 것
- [절대 금지] ㅎㅎ, ㅋㅋ, ㅋㅋㅋ, ㅎㅎㅎ 사용 금지
- 각 대사 15자 이내
- 대사는 모두 서로 다른 단어로 시작할 것 (같은 첫 단어 반복 금지)
- 자연스러운 구어체, 올바른 띄어쓰기
- 모든 대사 끝에 마침표(.) 또는 느낌표(!) 또는 물음표(?) 붙이기
- 성격과 배경 스토리를 잘 반영할 것
- 호칭은 적당한 빈도로만 사용 (매번 부르지 말 것)
- 번호 붙이지 말 것
- 대사만 작성 (설명 금지)
- 말줄임표는 반드시 '…'로 통일 ('..', '...' 사용 금지){ellipsis_rule}
- 한글과 기본 문장부호(.,!?)만 사용"""

            # API 키에서 제어 문자 제거 (안전 조치)
            cleaned_key = clean_api_key(ai_client._gemini_api_key)
            if not cleaned_key:
                print("[AI] API 키가 비어 있습니다.")
                callback([], {}, [])
                return

            if len(cleaned_key) < 20:
                print(f"[AI] API 키 길이 오류: {len(cleaned_key)}자")
                callback([], {}, [])
                return

            # 자동 모드: 재확인 시점이면 사용 가능한 최신 모델 다시 확인
            ensure_auto_model(cleaned_key)
            model = get_effective_gemini_model()
            # 키는 URL 쿼리 대신 헤더로 전송 (예외 메시지에 URL이 실려도 키 미노출)
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
            print(f"[AI] URL 생성 완료 (모델: {model}, 키 길이: {len(cleaned_key)})")

            data = {
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {"temperature": 0.9, "maxOutputTokens": 8192},
            }

            req = urllib.request.Request(
                url,
                data=json.dumps(data).encode("utf-8"),
                headers={
                    "Content-Type": "application/json",
                    "x-goog-api-key": cleaned_key,
                },
                method="POST",
            )

            with urllib.request.urlopen(
                req, timeout=30, context=ai_client._ssl_context
            ) as response:
                result = json.loads(response.read().decode("utf-8"))

            # 디버깅: 응답 구조 출력
            print(f"[AI] 응답 키: {result.keys()}")

            if "candidates" in result and result["candidates"]:
                candidate = result["candidates"][0]
                print(f"[AI] candidate 키: {candidate.keys()}")

                # 텍스트 추출 (thinking 파트 제외, 여러 파트 이어 붙임, 여러 형식 지원)
                text = extract_response_text(result)

                if not text:
                    print(
                        f"[AI] 텍스트 추출 실패. candidate 내용: {str(candidate)[:300]}"
                    )
                    callback([], {}, [])
                    return

                print(f"[AI] 응답 텍스트 길이: {len(text)}")

                # 캐릭터 이름 목록 추출 (cleaned_other_chars에서 가져와야 AI 응답과 매칭됨)
                char_names_list = (
                    [info[0] for info in cleaned_other_chars]
                    if cleaned_other_chars
                    else []
                )
                print(f"[AI] 상호작용 대상 캐릭터 목록: {char_names_list}")

                # 파싱
                solo_dialogues = []
                interaction_dialogues = {}  # {캐릭터이름: [대사들]}

                current_section = None
                current_char_name = None

                for line in text.split("\n"):
                    line = line.strip()
                    if not line:
                        continue

                    # 섹션 감지
                    if (
                        "[혼자]" in line
                        or "혼자" in line
                        and ("중얼" in line or "대사" in line)
                    ):
                        current_section = "solo"
                        current_char_name = None
                        continue
                    elif "[상호작용]" in line:
                        current_section = "interaction"
                        current_char_name = None
                        continue
                    elif "[기본]" in line:
                        current_section = "solo"
                        current_char_name = None
                        continue
                    elif "[" in line and "]" in line:
                        # 캐릭터 이름 섹션인지 확인
                        bracket_content = line.split("[")[1].split("]")[0].strip()

                        # 정확히 매칭되는 이름 찾기
                        matched_name = None
                        for cand_name in char_names_list:
                            if bracket_content == cand_name:
                                matched_name = cand_name
                                break
                            # 부분 매칭 시도 (이름이 포함되어 있으면)
                            if (
                                cand_name in bracket_content
                                or bracket_content in cand_name
                            ):
                                matched_name = cand_name
                                break

                        if matched_name:
                            current_section = "char_interaction"
                            current_char_name = matched_name
                            if current_char_name not in interaction_dialogues:
                                interaction_dialogues[current_char_name] = []
                            print(f"[AI] 캐릭터 섹션 감지: {matched_name}")
                            continue
                        else:
                            # 다른 섹션은 무시
                            current_section = None
                            current_char_name = None
                            continue

                    # "캐릭터이름에게" 또는 "캐릭터이름:" 형식 감지
                    # (안쪽 for의 continue는 바깥 for line 루프를 건너뛰지 못해
                    #  헤더 줄이 대사로 저장되던 버그 - 플래그로 바깥 루프 continue)
                    matched_header = False
                    for other_name in char_names_list:
                        if (
                            line.startswith(f"{other_name}에게")
                            or line.startswith(f"{other_name}:")
                            or f"## {other_name}" in line
                        ):
                            current_section = "char_interaction"
                            current_char_name = other_name
                            if current_char_name not in interaction_dialogues:
                                interaction_dialogues[current_char_name] = []
                            print(f"[AI] 캐릭터 섹션 감지 (대체 형식): {other_name}")
                            matched_header = True
                            break
                    if matched_header:
                        continue

                    # 대사 정리
                    dialogue = line.strip("- ").strip("\"'").strip()
                    # 숫자로 시작하는 경우 제거 (1. 2. 등)
                    if dialogue and dialogue[0].isdigit() and "." in dialogue[:3]:
                        dialogue = dialogue.split(".", 1)[-1].strip()

                    # 메타 정보 패턴 제거 (관계:, 호칭: 등)
                    dialogue = re.sub(
                        r"\(관계:\s*[^,)]+,\s*호칭:\s*[^)]+\)", "", dialogue
                    )
                    dialogue = re.sub(
                        r"\(호칭:\s*[^,)]+,\s*관계:\s*[^)]+\)", "", dialogue
                    )
                    dialogue = re.sub(r"\[관계:\s*[^\]]+\]", "", dialogue)
                    dialogue = re.sub(r"\[호칭:\s*[^\]]+\]", "", dialogue)
                    dialogue = dialogue.strip()

                    # ㅎㅎ, ㅋㅋ 등 필터링
                    if dialogue in ["ㅎㅎ", "ㅋㅋ", "ㅋㅋㅋ", "ㅎㅎㅎ"]:
                        continue

                    # 이모티콘/이모지 필터링 (유니코드 범위 체크)
                    has_emoji = False
                    for char in dialogue:
                        code = ord(char)
                        # 이모지 유니코드 범위
                        if (
                            0x1F300 <= code <= 0x1F9FF  # 다양한 심볼
                            or 0x2600 <= code <= 0x26FF  # 기호
                            or 0x2700 <= code <= 0x27BF  # 딩뱃
                            or 0x1F600 <= code <= 0x1F64F  # 이모티콘
                            or 0x1F680 <= code <= 0x1F6FF
                        ):  # 교통/지도
                            has_emoji = True
                            break
                    if has_emoji:
                        continue

                    if dialogue and len(dialogue) <= 20 and current_section:
                        if current_section == "solo":
                            solo_dialogues.append(dialogue)
                        elif current_section == "interaction":
                            # 일반 상호작용은 'default'에 저장
                            if "default" not in interaction_dialogues:
                                interaction_dialogues["default"] = []
                            interaction_dialogues["default"].append(dialogue)
                        elif (
                            current_section == "char_interaction" and current_char_name
                        ):
                            interaction_dialogues[current_char_name].append(dialogue)

                total_interaction = sum(len(d) for d in interaction_dialogues.values())
                interaction_detail = {
                    k: len(v) for k, v in interaction_dialogues.items()
                }
                print(
                    f"[AI] {char_name} 대사 생성 완료: 혼자 {len(solo_dialogues)}개, 상호작용 {total_interaction}개"
                )
                print(f"[AI] 상호작용 상세: {interaction_detail}")
                callback(solo_dialogues, interaction_dialogues, [])
            else:
                print(f"[AI] 응답에 candidates 없음: {str(result)[:300]}")
                callback([], {}, [], True)  # 에러 플래그

        except urllib.error.HTTPError as e:
            # 본문 읽기 실패(연결 끊김 등)가 핸들러 밖으로 새면 callback이 호출되지
            # 않아 생성 큐/생성 중 표시가 영구히 멈춤
            try:
                error_body = e.read().decode("utf-8", "replace") if e.fp else ""
            except Exception:
                error_body = ""
            print(f"[AI] HTTP 오류 {e.code}: {e.reason}")
            print(f"[AI] 상세: {error_body[:200]}")

            # 모델 종료/없음 -> 사용 가능한 다른 모델을 찾아 1회 재시도
            if not _model_retried and is_model_gone_error(e.code, error_body):
                new_model = handle_model_gone(cleaned_key, model)
                if new_model and new_model != model:
                    print(f"[AI] 모델 '{model}' 종료 감지 -> '{new_model}'(으)로 재시도")
                    generate_dialogues_batch(
                        char_name_orig,
                        personality_orig,
                        sample_dialogues,
                        other_chars_info,
                        callback,
                        background_story,
                        retry_count,
                        existing_dialogues,
                        _model_retried=True,
                    )
                    return

            # 429 에러 시 재시도
            if e.code == 429 and retry_count < 2:
                wait_time = 120  # 2분 대기
                print(f"[AI] 429 에러 - {wait_time}초 후 재시도 ({retry_count + 1}/2)")
                import time as time_module

                time_module.sleep(wait_time)
                # 재귀 호출로 재시도
                generate_dialogues_batch(
                    char_name_orig,
                    personality_orig,
                    sample_dialogues,
                    other_chars_info,
                    callback,
                    background_story,
                    retry_count + 1,
                    existing_dialogues,
                )
                return

            # 에러 발생 시 _error 플래그와 함께 빈 데이터 전달 (기존 캐시 보존)
            callback([], {}, [], True)  # 4번째 인자: is_error
        except ValueError as e:
            # URL 관련 오류 상세 출력
            print(f"[AI] ValueError - URL 또는 데이터 오류: {e}")
            print(f"[AI] API 키 길이: {len(cleaned_key) if cleaned_key else 0}")
            print(f"[AI] 캐릭터 이름: '{char_name}' (길이: {len(char_name)})")
            # 제어 문자 확인
            for i, c in enumerate(cleaned_key or ""):
                if ord(c) < 32 or ord(c) > 126:
                    print(f"[AI] API 키 비정상 문자 발견: 위치 {i}, 코드 {ord(c)}")
            callback([], {}, [], True)  # 에러 플래그
        except Exception as e:
            print(f"[AI] 대사 생성 실패: {type(e).__name__}: {e}")
            import traceback

            print(f"[AI] 스택 트레이스:\n{traceback.format_exc()}")
            callback([], {}, [], True)  # 에러 플래그

    # 비동기 실행
    thread = threading.Thread(target=api_call, daemon=True)
    thread.start()

def generate_time_weather_dialogue(
    char_id, char_name, personality, current_time, weather_info=None, callback=None
):
    """시간/계절 기반 대사 생성 (임시 캐시에 저장)

    - 시간 대사: 삭제 안 함, 같은 시간대에만 출력
    - 날짜 대사: 날짜가 바뀌면 삭제
    - 월별 계절/기온 정보를 자동으로 추측해서 프롬프트에 포함
    """
    if not ai_client._gemini_api_key or not personality:
        if callback:
            callback(None)
        return

    # 현재 시간대 구하기
    hour = current_time.hour
    current_period = get_time_period(hour)

    # 월별 계절 정보 가져오기
    month = current_time.month
    season_name, season_desc = get_season_info(month)

    def api_call():
        cleaned_key = ""  # 예외 핸들러가 참조 - try 진입 전 선초기화
        model = ""  # 모델 종료 처리에서 참조 - try 진입 전 선초기화
        try:
            import re

            # 제어 문자 제거
            clean_char_name = (
                re.sub(r"[\x00-\x1f\x7f-\x9f]", "", str(char_name)) if char_name else ""
            )
            clean_personality = (
                re.sub(r"[\x00-\x1f\x7f-\x9f]", "", str(personality))
                if personality
                else ""
            )

            # 시간 정보 (6단계)
            if 0 <= hour < 6:
                time_desc = "새벽"
            elif 6 <= hour < 12:
                time_desc = "아침"
            elif 12 <= hour < 15:
                time_desc = "낮"
            elif 15 <= hour < 18:
                time_desc = "늦은 오후"
            elif 18 <= hour < 21:
                time_desc = "저녁"
            else:  # 21 <= hour < 24
                time_desc = "밤"

            weekday = [
                "월요일",
                "화요일",
                "수요일",
                "목요일",
                "금요일",
                "토요일",
                "일요일",
            ][current_time.weekday()]
            date_str = current_time.strftime("%m월 %d일")

            # 날짜 관련 키워드 체크 (월요일, 금요일, 특별한 날 등)
            is_date_specific = weekday in ["월요일", "금요일", "토요일", "일요일"]

            prompt = f"""캐릭터: {clean_char_name}
성격: {clean_personality}

현재 시간: {time_desc} ({weekday}, {date_str})
계절: {season_name} ({season_desc})

이 캐릭터가 현재 시간/계절/요일에 맞게 할 법한 짧은 혼잣말 1개만 생성하세요.
15자 이내로 작성하세요. 이모지 사용하지 마세요."""

            data = {
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {
                    "temperature": 0.9,
                    # 최신 모델은 thinking 토큰도 이 한도에 포함됨 (작으면 본문 없이 잘림)
                    "maxOutputTokens": _PROBE_MAX_TOKENS,
                    "topP": 0.95,
                },
            }

            # API 키에서 제어 문자 제거 (안전 조치)
            cleaned_key = clean_api_key(ai_client._gemini_api_key)
            if not cleaned_key or len(cleaned_key) < 20:
                print(
                    f"[AI] API 키 오류: 길이 {len(cleaned_key) if cleaned_key else 0}"
                )
                if callback:
                    callback(None)
                return

            ensure_auto_model(cleaned_key)
            model = get_effective_gemini_model()
            # 키는 URL 쿼리 대신 헤더로 전송 (예외 메시지에 URL이 실려도 키 미노출)
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"

            req = urllib.request.Request(
                url,
                data=json.dumps(data).encode("utf-8"),
                headers={
                    "Content-Type": "application/json",
                    "x-goog-api-key": cleaned_key,
                },
                method="POST",
            )

            with urllib.request.urlopen(
                req, timeout=15, context=ai_client._ssl_context
            ) as response:
                result = json.loads(response.read().decode("utf-8"))

            text = extract_response_text(result)
            if text.strip():
                dialogue = text.strip().strip('"').strip("'").strip()

                # 임시 캐시에 저장
                if is_date_specific:
                    # 날짜 대사 (날짜 바뀌면 삭제)
                    add_temp_dialogue(char_id, "date", dialogue)
                else:
                    # 시간 대사 (시간대별로 저장, 삭제 안 함)
                    add_temp_dialogue(char_id, "time", dialogue, current_period)

                if callback:
                    callback(dialogue)
            else:
                if callback:
                    callback(None)

        except urllib.error.HTTPError as e:
            # 429 오류 등은 조용히 실패
            print(f"[AI] 시간/계절 대사 생성 실패 (HTTP {e.code})")
            # 모델 종료/없음이면 다음 생성부터 쓸 모델을 찾아 둠
            try:
                error_body = e.read().decode("utf-8", "replace") if e.fp else ""
                if is_model_gone_error(e.code, error_body):
                    handle_model_gone(cleaned_key, model)
            except Exception as gone_err:
                print(f"[AI] 모델 전환 확인 실패: {type(gone_err).__name__}")
            if callback:
                callback(None)
        except Exception as e:
            print(f"[AI] 시간/계절 대사 생성 실패: {e}")
            if callback:
                callback(None)

    # 비동기 실행
    thread = threading.Thread(target=api_call, daemon=True)
    thread.start()
