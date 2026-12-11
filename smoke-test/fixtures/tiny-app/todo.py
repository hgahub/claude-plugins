"""tiny-app: a to-do list kept in todo.json in the current folder."""
import json
import sys
from pathlib import Path

STORE = Path("todo.json")


def load() -> list:
    return json.loads(STORE.read_text(encoding="utf-8")) if STORE.exists() else []


def save(items: list) -> None:
    STORE.write_text(json.dumps(items, indent=2), encoding="utf-8")


def main(argv: list) -> int:
    if len(argv) >= 2 and argv[0] == "add":
        items = load()
        items.append({"text": " ".join(argv[1:])})
        save(items)
        return 0
    if argv == ["list"]:
        for n, item in enumerate(load(), 1):
            print(f"{n}. {item['text']}")
        return 0
    print("usage: todo.py add <text> | list", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
