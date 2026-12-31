"""Show what this installation selects, without credentials or network requests."""

import argparse
import json

from .core.memory import ConversationMemory


def _recall(query: str) -> dict:
    memory = ConversationMemory()
    requirements = (
        "重复记录只留一个，保持原有顺序。",
        "无线网络断开时，草稿必须写进本地数据库。",
        "导出日报时金额保留两位小数。",
    )
    for message in (*requirements, *(f"解释调试日志 {i}" for i in range(20))):
        memory.add_user_message(message)
        memory.add_assistant_message("已记录")
    memory.add_user_message(query)
    memory.get_messages()
    use = memory.last_context
    return {"question": query, "mode": use.semantic_status,
            "hits": [{"turn": hit.turn, "method": hit.label, "text": hit.text} for hit in use.recalled]}


def diagnose() -> dict:
    memory = ConversationMemory()
    for message in ("连接超时为 19 秒，重试 3 次。", "请把连接超时改为 7 秒。"):
        memory.add_user_message(message)
        memory.add_assistant_message("已记录")
    memory.add_user_message("现在如何连接？")
    context = "\n".join(row["content"] for row in memory.get_messages())
    return {
        "model_calls": 0,
        "retrieval": [_recall("数据应该如何去重？"), _recall("离线编辑的内容应该放在哪里？")],
        "amendment_kept_retry": "重试 3 次" in context and "7 秒" in context,
        "old_timeout_absent": "19 秒" not in context,
    }


def main():
    parser = argparse.ArgumentParser(description="在本机检查长对话检索与要求修订")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    data = diagnose()
    if args.json:
        print(json.dumps(data, ensure_ascii=False))
    else:
        for probe in data["retrieval"]:
            print(f"[{probe['mode']}] {probe['question']}")
            for hit in probe["hits"]:
                print(f"  第 {hit['turn']} 轮 · {hit['method']} · {hit['text']}")
            if not probe["hits"]:
                print("  未召回可用要求")
        print("重试次数和新超时生效", data["amendment_kept_retry"])
        print("旧超时已排除", data["old_timeout_absent"])
    return 0 if data["amendment_kept_retry"] and data["old_timeout_absent"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
