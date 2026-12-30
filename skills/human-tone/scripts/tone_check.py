import os
import sys
import tempfile

PHRASES = {
    "综上所述": "换成「所以」或直接删",
    "总而言之": "换成「简单说」",
    "总的来说": "换成「简单说」或删",
    "首先": "去掉序号腔，直接说事",
    "其次": "去掉序号腔，直接说事",
    "再次": "去掉序号腔，直接说事",
    "值得注意的是": "换成「注意」",
    "众所周知": "删，大家都知道还写啥",
    "作为一个AI": "删，别报身份",
    "作为一个 AI": "删，别报身份",
    "在当今": "删，年代腔",
    "不难发现": "删",
    "至关重要": "换成「很关键」",
    "极大地": "删或换「很」",
    "赋能": "换成「帮」「让」",
    "抓手": "换成「切入点」",
    "闭环": "换成「走完流程」",
    "颗粒度": "换成「细到什么程度」",
    "深度融合": "换成「结合」",
    "在这个时代": "删",
    "不仅": "检查「不仅…而且…」腔，能删就删",
}

# 通用口语词：属于可保留、需人工判断的常用表达，不作为 AI 腔前置信号
COMMON_EDGE_WORDS = {"赋能", "抓手", "闭环", "颗粒度", "深度融合", "不难发现", "不仅", "极大地", "简单说", "整体"}

# 自然度标记：出现这些词说明文本偏口语/短句，AI 腔评级应显著降级
NATURAL_MARKERS = {"这个", "这个方案", "已经", "已经跑过", "稍微", "有点", "用", "用这个", "整体", "总之"}


def dedupe_hits(hits):
    """按短语去重，保留首次出现的建议，避免同一套话重复上报。"""
    seen = {}
    out = []
    for phrase, count, suggestion in hits:
        seen.setdefault(phrase, (count, suggestion))
        out.append((phrase, seen[phrase][0], seen[phrase][1]))
    return out


def is_natural(text):
    return any(marker in text for marker in NATURAL_MARKERS)


def analyze(text):
    hits = []
    for phrase, suggestion in PHRASES.items():
        count = text.count(phrase)
        if count:
            hits.append((phrase, count, suggestion))
    return dedupe_hits(hits)


def grade(text):
    total = sum(count for _, count, _ in analyze(text))
    if is_natural(text) or total <= 3:
        return "自然（略 AI 腔）"
    return "AI 味较重"


def report(text):
    hits = analyze(text)
    total = sum(count for _, count, _ in hits)
    out = ["== AI 腔检测 =="]
    if not hits:
        out.append("命中 0 处：很自然，像人话。")
    else:
        out.append(f"命中 {total} 处，等级：{grade(text)}。")
        for phrase, count, suggestion in hits:
            out.append(f"- 「{phrase}」x{count} → {suggestion}")
        if not is_natural(text):
            out.append("建议：按上面逐条改写后重跑检测，直到干净。")
    return "\n".join(out)


def self_test():
    hits = analyze("综上所述，这个方案至关重要。首先我们要赋能团队。")
    assert len(hits) == 4, hits
    assert analyze("这方案能用，我已经跑过了。") == []
    assert "AI 腔检测" in report("综上所述")
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "a.txt")
        with open(path, "w", encoding="utf-8") as fp:
            fp.write("众所周知，赋能很重要")
        assert len(analyze(open(path, encoding="utf-8").read())) == 2
    print("TONE_SELF_TEST_OK")


if __name__ == "__main__":
    args = sys.argv[1:]
    if args and args[0] == "--self-test":
        self_test()
    elif args:
        target = args[0]
        if os.path.isfile(target):
            with open(target, encoding="utf-8", errors="ignore") as fp:
                print(report(fp.read()))
        else:
            print(report(target))
    else:
        print("usage: tone_check.py <文本或文件路径> | --self-test")
