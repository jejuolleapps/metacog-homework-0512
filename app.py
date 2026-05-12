"""MetaCog Day 5 — 멀티 에이전트 + Streamlit UI.

설계 문서: docs/02-design/weekend-mission-day5-design.md
실행:      streamlit run app.py
"""

from __future__ import annotations

import os
from typing import Literal

import streamlit as st
from dotenv import load_dotenv
from langchain.chat_models import init_chat_model
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langchain_core.tools import tool
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from typing_extensions import Annotated, TypedDict


# ──────────────────────────────────────────────────────────────────────────
# 0) 환경
# ──────────────────────────────────────────────────────────────────────────
load_dotenv()

LLM_MODEL = "openai:gpt-4o-mini"
LLM_TEMPERATURE = 0.7

AGENT_COLORS = {
    "Tutor":      "#22c55e",
    "Researcher": "#3b82f6",
    "Quiz":       "#f97316",
    "Summary":    "#a855f7",
}


# ──────────────────────────────────────────────────────────────────────────
# 1) 검색 Tool — Day 1 코드 복제 (Tavily 우선, 없으면 DuckDuckGo)
# ──────────────────────────────────────────────────────────────────────────
def _search_provider():
    if os.getenv("TAVILY_API_KEY"):
        try:
            from langchain_community.tools.tavily_search import TavilySearchResults
            tavily = TavilySearchResults(max_results=3)

            def run(q: str) -> str:
                items = tavily.invoke(q)
                return "\n\n".join(
                    f"- {it.get('title','')}: {it.get('content','')[:300]}"
                    for it in items if isinstance(it, dict)
                )
            return run, "tavily"
        except Exception as e:
            print(f"  [tool] Tavily 초기화 실패, DuckDuckGo 로 폴백 ({e})")

    from langchain_community.tools import DuckDuckGoSearchRun
    ddg = DuckDuckGoSearchRun()
    return (lambda q: ddg.invoke(q)), "duckduckgo"


_search_run, _search_name = _search_provider()
print(f"  [tool] web_search_tool provider = {_search_name}")


@tool
def web_search_tool(query: str) -> str:
    """학습 주제의 실제 응용 사례나 최근 정보를 웹에서 검색합니다."""
    try:
        return _search_run(query)
    except Exception as e:
        return f"(검색 실패: {e})"


# ──────────────────────────────────────────────────────────────────────────
# 2) State
# ──────────────────────────────────────────────────────────────────────────
class State(TypedDict):
    messages: Annotated[list, add_messages]
    topic: str
    mode: Literal["tutor", "researcher", "quiz", "summary", ""]
    search_results: str
    last_agent: str
    quiz_question: str
    quiz_state: Literal["asking", "idle"]


# ──────────────────────────────────────────────────────────────────────────
# 3) LLM
# ──────────────────────────────────────────────────────────────────────────
llm = init_chat_model(LLM_MODEL, temperature=LLM_TEMPERATURE)


def _safe_invoke(messages, fallback="일시적인 문제가 있어요. 한 번 더 시도해 주세요."):
    try:
        return llm.invoke(messages).content
    except Exception as e:
        print(f"  [llm] invoke 실패: {e}")
        return fallback


# ──────────────────────────────────────────────────────────────────────────
# 4) Supervisor — 4-route 분류 (키워드 우선, LLM 폴백, tutor 안전망)
# ──────────────────────────────────────────────────────────────────────────
QUIZ_RENEW_KEYS = ("퀴즈 또", "다른 문제", "새 문제", "another quiz", "new quiz")
QUIZ_KEYS       = ("퀴즈", "문제 내", "문제 풀어", "test me", "이해도 점검")
RESEARCH_KEYS   = ("예시", "사례", "실제로", "어디 쓰여", "어디서 쓰", "뉴스", "최근")
SUMMARY_KEYS    = ("왜냐하면", "때문에")


def _classify(last_msg: str, topic: str) -> str:
    """LLM 으로 4-라벨 분류, 실패 시 tutor 폴백."""
    prompt = f"""학생이 '{topic}' 학습 중입니다.
다음 학생 메시지를 4개 라벨 중 하나로 분류해 주세요.

학생 메시지: "{last_msg}"

라벨 정의:
- tutor:      개념 이해, 직답 요구, 막연한 질문 — 힌트와 되묻는 질문이 필요
- researcher: 구체 사례, 응용, 최신 정보 요구
- quiz:       이해도 점검, 문제 풀이 요청, 자가 평가
- summary:    학생이 자기 말로 핵심을 설명하고 인과 표현이 있을 때

라벨 단어 하나만 답하세요: tutor / researcher / quiz / summary"""

    raw = _safe_invoke([HumanMessage(content=prompt)], fallback="tutor")
    # 첫 토큰만 보고 라벨 매칭 — 본문 안의 다른 라벨 단어 언급에 휘둘리지 않게.
    first = raw.strip().split()[0].lower().strip(".,!?:;'\"") if raw.strip() else ""
    if first in ("tutor", "researcher", "quiz", "summary"):
        return first
    # 백업: 전체 텍스트 substring 매칭 (구버전 동작 유지, tutor 우선순위 마지막)
    text = raw.lower()
    for label in ("summary", "researcher", "quiz", "tutor"):
        if label in text:
            return label
    return "tutor"


def supervisor(state: State) -> dict:
    last_msg = state["messages"][-1].content if state["messages"] else ""
    topic = state["topic"]
    pending_quiz = state.get("quiz_state") == "asking"
    renew_quiz = any(k in last_msg for k in QUIZ_RENEW_KEYS)

    # 우선순위 1: 출제 중인데 재요청이 아니면 채점 모드로
    if pending_quiz and not renew_quiz:
        decision = "quiz"
    # 우선순위 2: 명시적 키워드
    elif any(k in last_msg for k in QUIZ_KEYS):
        decision = "quiz"
    elif any(k in last_msg for k in RESEARCH_KEYS):
        decision = "researcher"
    elif any(k in last_msg for k in SUMMARY_KEYS):
        decision = "summary"
    else:
        # 우선순위 3: LLM 분류 (실패 시 tutor 폴백 내장)
        decision = _classify(last_msg, topic)

    print(f"  [supervisor] mode = {decision}  (pending_quiz={pending_quiz}, renew={renew_quiz})")

    # 재출제 요구 시 quiz_state 를 리셋해서 quiz_agent 가 출제 분기로 진입하도록 함.
    # (그러지 않으면 quiz_agent 가 state["quiz_state"] == "asking" 을 보고 채점 모드로 들어감)
    update: dict = {"mode": decision}
    if decision == "quiz" and renew_quiz:
        update["quiz_state"] = "idle"
        update["quiz_question"] = ""
    return update


# ──────────────────────────────────────────────────────────────────────────
# 5) Tutor — Day 1 respond_with_hint 이식
# ──────────────────────────────────────────────────────────────────────────
def tutor_agent(state: State) -> dict:
    system = f"""당신은 학생이 스스로 답을 찾도록 도와주는 학습 도우미 MetaCog 의 Tutor 입니다.
학습 주제: {state['topic']}

규칙:
- 정답이나 코드를 절대 직접 알려주지 마세요.
- 대신 일상 비유나 되묻는 질문을 던져 학생이 스스로 떠올리게 하세요.
- 닫힌(yes/no) 질문은 쓰지 말고 '왜', '어떻게'로 시작하는 열린 질문으로.
- 한국어 친근체, 2~3문장 이내."""

    reply = _safe_invoke([SystemMessage(content=system), *state["messages"]])
    return {"messages": [AIMessage(content=reply)], "last_agent": "Tutor"}


# ──────────────────────────────────────────────────────────────────────────
# 6) Researcher — Day 1 search_examples 이식
# ──────────────────────────────────────────────────────────────────────────
def researcher_agent(state: State) -> dict:
    last_msg = state["messages"][-1].content if state["messages"] else ""
    topic = state["topic"]

    # 1) 검색 쿼리 생성
    q_prompt = f"""학생이 '{topic}' 학습 중인데 다음과 같이 물었어요:
"{last_msg}"

이 학생에게 도움이 될 만한 *실제 응용 사례*를 찾기 위한 한국어 웹 검색 쿼리를 만들어 주세요.
한 줄, 따옴표 없이, 키워드 위주로. 너무 길지 않게."""
    query = _safe_invoke([HumanMessage(content=q_prompt)], fallback=topic).strip().strip('"').strip()
    print(f"  [researcher] query = {query}")

    # 2) Tool 호출
    raw = web_search_tool.invoke({"query": query})
    print(f"  [researcher] result chars = {len(raw)}")

    # 3) 힌트형 응답 생성
    system = f"""당신은 학습 도우미 MetaCog 의 Researcher 입니다.
학습 주제: {topic}

방금 웹에서 가져온 자료(가공 전 원문):
---
{raw[:1500]}
---

규칙:
- 자료에서 흥미로운 사례 1~2개만 골라 *짧게* 소개하세요.
- 정답을 직접 정리해 주지 말고, 학생이 "이 사례에서 어떤 원리가 작동할까?" 스스로 떠올리도록 *되묻는 질문* 으로 마무리하세요.
- 한국어 친근체, 4문장 이내. 출처(URL)는 굳이 적지 않습니다."""

    reply = _safe_invoke([SystemMessage(content=system), *state["messages"]])
    return {
        "messages": [AIMessage(content=reply)],
        "search_results": raw,
        "last_agent": "Researcher",
    }


# ──────────────────────────────────────────────────────────────────────────
# 7) Quiz — 출제/채점 2-mode
# ──────────────────────────────────────────────────────────────────────────
def _quiz_ask(state: State) -> dict:
    topic = state["topic"]
    system = f"""당신은 학습 도우미 MetaCog 의 Quiz 입니다.
학습 주제: {topic}

학생의 이해도를 점검하는 *질문 하나* 만 만들어 주세요.

규칙:
- 정답, 해설, 코드 블록 절대 포함 금지.
- "~를 비교해서 설명해 보세요", "~의 장단점을 들어 보세요" 같은 서술형 질문 권장.
- 한국어 친근체, 2문장 이내."""

    question = _safe_invoke([SystemMessage(content=system), HumanMessage(content="질문 하나 생성")])
    return {
        "messages": [AIMessage(content=question)],
        "quiz_question": question,
        "quiz_state": "asking",
        "last_agent": "Quiz",
    }


def _quiz_grade(state: State) -> dict:
    topic = state["topic"]
    question = state.get("quiz_question", "")
    last_msg = state["messages"][-1].content if state["messages"] else ""

    system = f"""당신은 학습 도우미 MetaCog 의 Quiz 입니다.
학습 주제: {topic}

학생이 다음 질문에 답했습니다.
질문: "{question}"
학생 답변: "{last_msg}"

규칙:
- 학생 답변의 방향성을 평가하세요 (맞는 방향 / 부분 맞음 / 다른 방향).
- 정답을 직접 알려주지 말고, 학생이 스스로 보완하도록 *힌트형 피드백* 1개를 주세요.
- 한국어 친근체, 3문장 이내. 코드 블록 금지."""

    feedback = _safe_invoke([SystemMessage(content=system), HumanMessage(content="채점 결과 작성")])
    return {
        "messages": [AIMessage(content=feedback)],
        "quiz_question": "",
        "quiz_state": "idle",
        "last_agent": "Quiz",
    }


def quiz_agent(state: State) -> dict:
    if state.get("quiz_state") == "asking":
        return _quiz_grade(state)
    return _quiz_ask(state)


# ──────────────────────────────────────────────────────────────────────────
# 8) Summary — Day 1 summarize 이식
# ──────────────────────────────────────────────────────────────────────────
def summary_agent(state: State) -> dict:
    system = f"""당신은 학습 도우미 MetaCog 의 Summary 입니다.
학생이 '{state['topic']}' 의 핵심에 자기 힘으로 도달했습니다.

다음 두 가지를 해주세요:
1. 학생이 어떤 사고 과정으로 도달했는지 짧게 짚으며 칭찬
2. 핵심 원리를 3가지 이내로 깔끔하게 정리

한국어 친근체."""

    reply = _safe_invoke([SystemMessage(content=system), *state["messages"]])
    return {"messages": [AIMessage(content=reply)], "last_agent": "Summary"}


# ──────────────────────────────────────────────────────────────────────────
# 9) 그래프
# ──────────────────────────────────────────────────────────────────────────
def _route(state: State) -> str:
    return state["mode"] if state["mode"] in ("tutor", "researcher", "quiz", "summary") else "tutor"


def build_graph():
    b = StateGraph(State)
    b.add_node("supervisor", supervisor)
    b.add_node("tutor",      tutor_agent)
    b.add_node("researcher", researcher_agent)
    b.add_node("quiz",       quiz_agent)
    b.add_node("summary",    summary_agent)

    b.add_edge(START, "supervisor")
    b.add_conditional_edges("supervisor", _route, {
        "tutor":      "tutor",
        "researcher": "researcher",
        "quiz":       "quiz",
        "summary":    "summary",
    })
    for n in ("tutor", "researcher", "quiz", "summary"):
        b.add_edge(n, END)

    return b.compile()


# ──────────────────────────────────────────────────────────────────────────
# 10) Streamlit UI
# ──────────────────────────────────────────────────────────────────────────
st.set_page_config(page_title="MetaCog", page_icon="🧠", layout="wide")


@st.cache_resource
def get_graph():
    return build_graph()


def _badge(name: str) -> str:
    color = AGENT_COLORS.get(name, "#6b7280")
    return (
        f'<span style="background:{color};color:#fff;padding:4px 10px;'
        f'border-radius:12px;font-weight:600;font-size:0.85rem;">{name}</span>'
    )


def _init_session():
    ss = st.session_state
    ss.setdefault("messages", [])      # [{"role","content","agent"}]
    ss.setdefault("topic", "")
    ss.setdefault("last_agent", "")
    ss.setdefault("graph_state", {
        "messages": [],
        "topic": "",
        "mode": "",
        "search_results": "",
        "last_agent": "",
        "quiz_question": "",
        "quiz_state": "idle",
    })


def _sidebar():
    with st.sidebar:
        st.title("🧠 MetaCog")
        st.caption("Day 5 — 멀티 에이전트 + Streamlit")

        st.markdown("### 학습 정보")
        topic = st.session_state.topic or "(아직 입력 전)"
        st.markdown(f"**학습 주제**: {topic}")

        st.markdown("### 직전 응답 에이전트")
        last = st.session_state.last_agent
        if last:
            st.markdown(_badge(last), unsafe_allow_html=True)
        else:
            st.caption("아직 응답 없음")

        st.markdown("### 그래프 구조")
        st.code(
            "START\n  ↓\nsupervisor\n  ├ tutor      → END\n  ├ researcher → END\n"
            "  ├ quiz       → END\n  └ summary    → END",
            language="text",
        )

        st.markdown("### 분기 발동 키워드")
        st.markdown(
            "- 🟢 **Tutor**: 일반 질문 · 직답 요구  \n"
            "- 🔵 **Researcher**: 예시 / 사례 / 실제로  \n"
            "- 🟠 **Quiz**: 퀴즈 / 문제 풀어 / test me  \n"
            "- 🟣 **Summary**: 왜냐하면 / 때문에"
        )

        if st.button("🔄 대화 초기화"):
            for k in ("messages", "topic", "last_agent", "graph_state"):
                st.session_state.pop(k, None)
            st.rerun()


def _topic_gate() -> bool:
    """학습 주제가 없으면 입력 게이트만 표시하고 False 반환."""
    if st.session_state.topic:
        return True

    st.markdown("# 🧠 MetaCog")
    st.markdown("학생이 스스로 답에 도달하도록 도와주는 학습 도우미입니다.")
    st.markdown("---")
    topic = st.text_input("학습 주제를 입력하세요 (예: 재귀 함수, 클로저, 양자역학)")
    if topic.strip():
        st.session_state.topic = topic.strip()
        st.session_state.graph_state["topic"] = topic.strip()
        st.rerun()
    return False


def _render_history():
    for m in st.session_state.messages:
        with st.chat_message(m["role"]):
            if m["role"] == "assistant" and m.get("agent"):
                st.markdown(_badge(m["agent"]), unsafe_allow_html=True)
            st.markdown(m["content"])


def _handle_user_input(user_text: str):
    # 1) 채팅 이력에 추가 + 그래프 state 갱신
    st.session_state.messages.append({"role": "user", "content": user_text, "agent": None})
    gstate = st.session_state.graph_state
    gstate["messages"] = gstate.get("messages", []) + [HumanMessage(content=user_text)]

    # 2) 그래프 invoke (실패 시 그레이스풀)
    try:
        result = get_graph().invoke(gstate)
    except Exception as e:
        st.error(f"그래프 실행 오류: {e}")
        return

    # 3) 결과 반영
    ai_msg = result["messages"][-1]
    agent_name = result.get("last_agent", "")
    st.session_state.messages.append({
        "role": "assistant",
        "content": ai_msg.content,
        "agent": agent_name,
    })
    st.session_state.last_agent = agent_name
    st.session_state.graph_state = result


def main():
    _init_session()
    _sidebar()

    if not _topic_gate():
        return

    st.markdown(f"## 🧠 MetaCog — *{st.session_state.topic}*")
    st.caption("Tip: '예시 보여줘'(검색), '퀴즈 내줘'(퀴즈), '왜냐하면 ~기 때문에'(요약) 식으로 던져 보세요.")
    st.markdown("---")

    _render_history()

    user_text = st.chat_input("학생: 무엇이든 물어보세요")
    if user_text:
        _handle_user_input(user_text)
        st.rerun()


if __name__ == "__main__":
    main()
