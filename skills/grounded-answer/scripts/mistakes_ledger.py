import json
import os
import re
import sys
import tempfile
from datetime import datetime, timezone

DEFAULT_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "mistakes.jsonl")
STORE_PATH = os.environ.get("MISTAKES_PATH", DEFAULT_PATH)

# 技能协议关键词：只有命中这些词才把历史错题作为警示带入，
# 避免无关 token 重叠把无关错题误判成「先查再答」的命中。
PROTOCOL_KEYWORDS = {"查证", "实测", "结论", "依据", "置信度", "不知道", "先查", "先检索", "检索"}


def tokens(text):
    words = re.findall(r"[a-zA-Z0-9_]+", text.lower())
    zh = "".join(re.findall(r"[一-鿿]", text))
    grams = [zh[i:i + 2] for i in range(len(zh) - 1)]
    return set(words + grams)


def load(path=STORE_PATH):
    if not os.path.exists(path):
        return []
    rows = []
    with open(path, encoding="utf-8") as fp:
        for line in fp:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def add(category, mistake, correction, path=STORE_PATH):
    row = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "category": category,
        "mistake": mistake,
        "correction": correction,
    }
    with open(path, "a", encoding="utf-8") as fp:
        fp.write(json.dumps(row, ensure_ascii=False) + "\n")
    return row


def check(query, path=STORE_PATH, top=3):
    query_tokens = tokens(query)
    scored = []
    for row in load(path):
        text = f"{row['category']} {row['mistake']} {row['correction']}"
        score = len(query_tokens & tokens(text))
        if score > 0:
            scored.append((score, row))
    scored.sort(key=lambda item: -item[0])
    return [row for _, row in scored[:top]]


def check_protocol(query):
    """判断查询是否命中技能协议关键词（查证/实测/结论/依据/置信度/不知道/先查/先检索/检索）。

    用于对「先查再答」流程做范围校验：仅当查询明确指向该技能时，才把历史错题作为警示带入；
    普通无关查询（如「groq 路由又挂了」）不作为协议命中，走原始重叠打分，避免误报。
    """
    return any(k in query for k in PROTOCOL_KEYWORDS)


def format_hits(rows):
    if not rows:
        return "无相关历史错题。"
    out = [f"== 历史错题提醒（命中 {len(rows)} 条，回答前先避开）=="]
    for i, row in enumerate(rows, 1):
        out.append(f"{i}. [{row['category']}] {row['mistake']} → 正确做法：{row['correction']}")
    return "\n".join(out)


def self_test():
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "m.jsonl")
        add("路由", "把 groq 误判为不可用", "先实测再下结论", path)
        add("签到", "cron 超时但已落账", "以接口返回为准", path)
        hits = check("groq 路由又挂了", path)
        assert len(hits) == 1 and hits[0]["category"] == "路由", hits
        assert check("xyz 完全无关", path) == []
        assert len(load(path)) == 2
        assert "历史错题提醒" in format_hits(hits)
        assert format_hits([]) == "无相关历史错题。"
    print("LEDGER_SELF_TEST_OK")


if __name__ == "__main__":
    args = sys.argv[1:]
    if args and args[0] == "--self-test":
        self_test()
    elif len(args) >= 4 and args[0] == "add":
        add(args[1], args[2], args[3])
        print("已记录错题。")
    elif len(args) >= 2 and args[0] == "check":
        print(format_hits(check(args[1])))
    elif args and args[0] == "list":
        rows = load()
        print(f"共 {len(rows)} 条错题")
        for row in rows:
            print(f"- [{row['category']}] {row['mistake']} → {row['correction']}")
    else:
        print("usage: add <类别> <错误> <正确做法> | check <任务描述> | list | --self-test")
