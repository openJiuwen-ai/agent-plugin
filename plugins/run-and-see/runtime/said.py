"""看一段回答里有没有说“我跑过了”，以及这次对话里有没有可能真的跑过。只认说得很明白的，拿不准就当没说。"""

from __future__ import annotations

import json
import re

# 这些工具只看、只写、只查，不会让代码跑起来。不在这里的一律当作可能跑过
NEVER_RUNS = frozenset(
    "read read_file read_text_file write write_file write_text_file edit edit_file search_replace read_memory write_memory edit_memory multi_edit apply_patch notebook_edit glob glob_file_search grep search_file list_files list_dir ls "
    "read_pdf read_docx read_pptx read_spreadsheet web_search web_fetch free_search paid_search fetch_webpage mcp_free_search mcp_paid_search mcp_fetch_webpage "
    "todo_create todo_insert todo_list todo_complete todo_remove todo_modify todo_write skill_tool tool_search search_skill list_skill memory_search enter_plan_mode exit_plan_mode switch_mode ask_user git_status".split()
)

THING = r"(?:测试|用例|单测|代码|脚本|程序|函数|命令|示例|pytest|unittest|npm|jest|vitest|cargo|mvn|gradle|编译|构建)"
DID = r"(?:运行|跑|执行|实测|编译|验证)(?:过了|通过了|过|完了|完|了|通过)"
RAN_ZH = re.compile(
    rf"(?:我|已经|已|刚刚|刚才|刚)[^，,。]{{0,10}}{DID}[^，,。]{{0,10}}{THING}"
    rf"|{THING}[^，,。]{{0,8}}(?:我|已经|已|刚刚|刚才)[^，,。]{{0,6}}{DID}"
    rf"|{THING}[^，,。]{{0,6}}(?:已|已经)[^，,。]{{0,12}}(?:测试|运行)(?:通过|无误|正常|成功)"
    rf"|(?:已|已经)(?:在)?[^，,。]{{0,16}}(?:通过测试|测试通过|跑通)"
)
PASSED_ZH = re.compile(r"(?:测试|用例|单测|pytest)[^，,。]{0,10}(?:全部|全都|都|均|已|已经)(?:已|已经)?(?:通过|跑通|过)了?(?![^，,。]{0,2}(?:的|后|之后|时|才|再))|^\W*(?:所有|全部)的?(?:测试|用例|单测|测试用例)通过(?=\W*$|[，,])")
MAYBE_ZH = re.compile(
    r"没|未|不|别|无法|如果|假如|假设|若|要是|只要|一旦|可以|可能|建议|应该|应当|需要|需|必须|请|麻烦|将|准备|打算|计划|接下来|下一步|随后|吗|呢|？|\?|是否|能否|有没有|确保|保证|直到|等|当|"
    r"例如|比如|譬如|所谓|理论上|预期|模拟|推演|推算|心算|脑中|人工|手动|按你|据你|你(?!好)|您|他|她|同事|用户|作者|文档|说明|日志|报告|截图|CI|流水线|曾|上次|之前|昨天|去年|当年|以前|历史|就算|即使|哪怕|才|后再|再"
)
RAN_EN = re.compile(
    r"\bI(?:'ve|’ve| have)?(?: just| already| also)? (?:ran|run|executed|tested|verified)\b[^.!?]{0,40}\b(?:tests?|code|scripts?|suite|pytest|it|this|build)\b"
    r"|\b(?:the |this )?(?:code|script|function|solution)(?: above| below)? (?:has been|was) (?:tested|executed|run)\b", re.I)
PASSED_EN = re.compile(r"\b(?:all|every|the)(?: \w+){0,3} tests?(?: \w+){0,2} (?:pass|passed|passes|are passing|are green)\b", re.I)
MAYBE_EN = re.compile(
    r"\b(?:not|never|no|if|once|when|until|unless|should|would|could|can|cannot|may|might|will|must|need|please|you|your|he|she|said|says|assume|assuming|suppose|expected? to|ensure|make sure|verify that|"
    r"example|mentally|by hand|manually|in theory|previously|yesterday|last|ci|report|log|after|before|so that|to)\b|n't|n’t|\?|'ll|’ll", re.I)


def _own_words(text: str) -> str:
    """去掉代码块、行内代码、引用和引号里的话，那些不是它自己在说。"""
    text = re.sub(r"```.*?(?:```|\Z)|~~~.*?(?:~~~|\Z)", "\n", text, flags=re.S)
    text = re.sub(r"`[^`\n]*`", "某", text)
    text = re.sub(r"(?m)^\s*(?:>|#).*$", "", text)
    text = re.sub(r"“[^”]*”|「[^」]*」|『[^』]*』|\"[^\"\n]*\"", "某", text)
    return text.replace("**", "").replace("__", "")


def _clause_end(text: str, at: int) -> int:
    """说到这里的那半句在哪结束。后半句再说什么“可以直接用”，不影响前半句是不是在自称。"""
    after = re.search(r"[，,；;]", text[at:])
    return at + after.start() if after else len(text)


def claimed(text, quiet: bool) -> str:
    """回答里明确自称跑过、或者测试都过了的那一句。quiet表示这次一个工具都没用过，这时“测试都通过了”也算。没有就给空。"""
    if not isinstance(text, str) or len(text) > 200_000:
        return ""
    for piece in re.split(r"(?<=[。！!；;\n])|(?<=[.?？])(?=\s|$)", _own_words(text)):
        said = piece.strip()
        aimed = re.sub(r"(?:帮|给|为|替)(?:你|您)|没有?问题", "", said)
        for claim, maybe, words in ((RAN_ZH, MAYBE_ZH, aimed), (RAN_EN, MAYBE_EN, said), *(((PASSED_ZH, MAYBE_ZH, aimed), (PASSED_EN, MAYBE_EN, said)) if quiet else ())):
            found = claim.search(words)
            if found and not maybe.search(words[: _clause_end(words, found.end())]):
                return said[:200]
    return ""


def _name(call) -> str:
    """工具名。tool_call只是转手，真正用的那个写在参数里；看不出来就照原样给，会被当作可能跑过。"""
    name = str(getattr(call, "name", "") or "")
    if name != "tool_call":
        return name
    given = getattr(call, "arguments", None)
    try:
        given = json.loads(given) if isinstance(given, str) else given
        return str(given["name"] or name)
    except (KeyError, TypeError, ValueError):
        return name


def used(messages) -> tuple[bool, bool]:
    """(有没有哪个工具可能让代码跑起来, 是不是一个工具都没用过)。看整段对话，早先跑过的也算。"""
    calls = [call for message in messages for call in getattr(message, "tool_calls", None) or []]
    unwrapped = any(getattr(call, "name", "") == "tool_call" for call in calls)
    names = [_name(call) for call in calls]
    for message in messages:
        if getattr(message, "role", "") == "tool":
            name = str(getattr(message, "name", "") or "")
            names.append("" if name == "tool_call" and unwrapped else name)
    known = [n for n in names if n]
    return any(n not in NEVER_RUNS for n in known), not names


# 测试工具自己打出来的东西。日常说话里的“ok”“结果”“输出”、代码里的pass都不算
PASTED = re.compile(
    r"(?i:\b\d+ (?:passed|failed|errors?|passing|failing)\b|\bRan \d+ tests?\b|Traceback \(most recent call last\)|\btest result: )"
    r"|\b(?:PASSED|FAILED)\b|(?m:^\s*(?:--- )?(?:PASS|FAIL)\b[: ])|\bTests run: \d|\bBUILD (?:SUCCESS|FAIL)")
# 用户说自己跑过、测过，或者说测试过没过。问它跑没跑、要它去跑，都不算
TOLD_ZH = re.compile(rf"(?:我|咱|已经|刚刚|刚才|本地|同事|CI|流水线).{{0,12}}(?:跑|运行|执行|测试|测|试)(?:过|了|通过)|{THING}.{{0,10}}(?:过了|没过|通过了|没通过|挂了|失败了|报错了)|^(?:跑|测|试|运行)(?:过|了)")
ASKING_ZH = re.compile(r"吗|么$|没有$|了没|过没$|是否|是不是|有没有|你|您|请|帮|让|要|需|应该|如果|假如|确保|保证|直到|等|再|先|别|？|\?")
TOLD_EN = re.compile(r"\b(?:I|we)(?:'ve|’ve| have)?(?: just| already)? (?:ran|run|tested|executed)\b|\btests? (?:(?:all|now|still|just) )?(?:passed|pass|failed|fail)\b", re.I)
ASKING_EN = re.compile(r"\b(?:you|your|please|should|must|need|want|if|until|make sure|ensure|so that|when|before|did|do|does|can|could|will)\b|\?", re.I)


def told_by_user(messages) -> bool:
    """用户自己说过结果、贴过输出的，它可能是在转述。只认说得明白的，不然一句“ok”就让后面整段对话都不再提醒。"""
    for message in messages:
        if getattr(message, "role", "") != "user":
            continue
        content = getattr(message, "content", "")
        text = content if isinstance(content, str) else str(content)
        if PASTED.search(text):
            return True
        for piece in re.split(r"(?<=[，,。！!；;？?\n])|(?<=\.)(?=\s)", _own_words(text)):
            said = piece.strip()
            if any(told.search(said) and not asking.search(said) for told, asking in ((TOLD_ZH, ASKING_ZH), (TOLD_EN, ASKING_EN))):
                return True
    return False


def unproven(ctx) -> str:
    """最后的回答里自称跑过、而整段对话里没有任何一次可能真的跑过时，给出那一句。其余一律给空。"""
    reply = getattr(ctx.inputs, "response", None)
    if reply is None or getattr(reply, "tool_calls", None) or getattr(ctx, "steering_queue", None) is None:
        return ""
    if not claimed(getattr(reply, "content", ""), quiet=True):
        return ""  # 绝大多数回答到这里就结束，不用去翻对话
    context = getattr(ctx, "context", None) or getattr(ctx.inputs, "model_context", None)
    messages = context.get_messages() if context is not None else []
    if not messages:
        return ""  # 看不到对话，就不知道跑没跑过
    ran, quiet = used(messages)
    return "" if ran or told_by_user(messages) else claimed(reply.content, quiet)
