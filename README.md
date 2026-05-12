# MetaCog (메타코그) — Day 5

학생이 ChatGPT 한테 정답만 묻고 스스로 안 푸는 문제를 해결하려고 만든 학습 도우미입니다.

정답을 바로 알려주지 않습니다.

대신 힌트와 되묻는 질문을 던져서 학생이 스스로 답에 도달하도록 옆에서 도와줍니다.

이름은 **Meta**(메타인지 — 자기 생각을 생각하는 능력)와 **Cog**(인지 / 톱니바퀴)를 합친 말입니다.

Day 1 에서는 노드 4개짜리 단일 그래프로 만들었습니다.

Day 5 에서는 그것을 **멀티 에이전트(Supervisor 패턴)** 로 한 단계 올리고 **Streamlit 채팅 UI** 를 새로 붙였습니다.

---

## 과제 요구사항 충족

**① 고급 패턴 — 멀티 에이전트 아키텍처 (Option A)**

Supervisor 가 학생 메시지를 보고 Tutor / Researcher / Quiz / Summary 네 에이전트 중 하나로 보냅니다.

**② Streamlit UI**

`streamlit run app.py` 한 줄로 브라우저 채팅 화면이 뜹니다.

사이드바에는 직전에 응답한 에이전트가 색상 배지로 표시됩니다.

**③ 처음부터 끝까지 동작**

학습 주제 입력 → 질문 → Supervisor 분류 → 에이전트 응답 → 사이드바 갱신까지 한 사이클이 끊김 없이 돕니다.

---

## 그래프 구조

```
START → supervisor → ┬─ tutor       → END
                     ├─ researcher  → END  (web_search)
                     ├─ quiz        → END
                     └─ summary     → END
```

각 에이전트가 하는 일은 이렇습니다.

**Tutor** — 정답 대신 비유와 되묻는 질문을 돌려줍니다.

**Researcher** — 학생이 "예시 보여줘", "실제로 어디 쓰여?" 처럼 사례를 물으면 발동합니다.

웹 검색으로 자료를 가져오지만 그대로 정리해 주지 않습니다.

"이 사례에서 어떤 원리가 보일까?" 식의 되묻는 질문으로 가공해서 돌려줍니다.

**Quiz** — 학생이 "퀴즈 내줘" 라고 하면 학습 주제에 대한 이해 점검 질문 하나를 냅니다.

학생이 답하면 정답을 직접 알려주지 않고 방향성 평가와 힌트형 피드백을 줍니다.

**Summary** — 학생이 "왜냐하면 ~기 때문에" 처럼 자기 말로 핵심을 정리했을 때 칭찬과 함께 핵심을 압축해 줍니다.

Supervisor 는 키워드 매칭(빠른 경로) 과 LLM 분류(폴백) 를 같이 쓰고, 분류가 실패하면 안전하게 Tutor 로 떨어집니다.

---

## 실행 방법

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # OPENAI_API_KEY 채우기 (TAVILY_API_KEY 는 선택)
streamlit run app.py
```

브라우저가 자동으로 안 열리면 콘솔에 뜬 `http://localhost:8501` 주소로 접속하면 됩니다.

---

## 분기 발동 예시

학습 주제를 입력한 뒤 자유롭게 대화하면 됩니다.

"클로저가 뭐야?" 같은 일반 질문은 Tutor 가 받습니다.

"클로저가 실제로 어디에 쓰여?" 처럼 사례를 물으면 Researcher 가 받습니다.

"퀴즈 내줘" 라고 하면 Quiz 가 질문을 던지고, 답하면 채점 모드로 들어갑니다.

도중에 "퀴즈 또 내줘" 라고 하면 새 질문이 나옵니다.

"클로저는 함수가 자기 외부 변수를 기억하는 거야, 왜냐하면 ~기 때문에" 처럼 자기 말로 정리하면 Summary 가 발동합니다.

---

## 사이드바 시각화

화면 왼쪽 사이드바에 네 가지 정보가 표시됩니다.

학습 주제, 직전 에이전트 색상 배지, 그래프 구조, 분기 발동 키워드 가이드.

배지 색상은 Tutor 초록 / Researcher 파랑 / Quiz 주황 / Summary 보라로 구분됩니다.

---

## 파일 구성

**`app.py`** — Streamlit + LangGraph 전체 코드. 한 파일에 다 들어 있어서 처음부터 끝까지 한 눈에 따라갈 수 있습니다.

**`metacog.ipynb`** — Day 1 결과물. Day 5 작업 중 절대 안 건드렸습니다(참조용 보존).

**`requirements.txt`** — 의존성 목록(langgraph, langchain-community, streamlit 등).

**`.env.example`** — OPENAI_API_KEY 필수, TAVILY_API_KEY 선택.

---

## Tavily 키 발급 (선택)

`https://app.tavily.com` 가입 후 대시보드에서 자동 발급되는 키를 `.env` 에 `TAVILY_API_KEY="tvly-..."` 로 추가하면 됩니다.

월 1,000 호출 무료이고 카드 등록도 필요하지 않습니다.

키가 없으면 자동으로 DuckDuckGo 가 사용됩니다.
