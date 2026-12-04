#!/usr/bin/env python3
import argparse
import re
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def ids(text, kind):
    found = set()
    pattern = rf"(?<![0-9A-Za-zА-Яа-яЁё_-]){re.escape(kind)}-(\d+)(?:–{re.escape(kind)}-(\d+))?"
    for start, end in re.findall(pattern, text):
        first, last = int(start), int(end) if end else int(start)
        if last < first:
            raise ValueError(f"Неверный диапазон {kind}-{start}–{kind}-{last}")
        found.update(range(first, last + 1))
    return found


def required(path, kind):
    result = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith(f"| {kind}-") and "Исключено" not in line:
            result.update(ids(line, kind))
    return result


def design_map():
    screens = {}
    ft_screens = defaultdict(set)
    for line in (ROOT / "docs/design.md").read_text(encoding="utf-8").splitlines():
        if not line.startswith("| Э-"):
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if len(cells) < 5:
            raise ValueError(f"Неверная строка карты design.md: {line}")
        screen_ids = ids(cells[0], "Э")
        if len(screen_ids) != 1:
            raise ValueError(f"Ожидался один экран в карте design.md: {cells[0]}")
        screen = screen_ids.pop()
        screens[screen] = ids(cells[3], "ФТ")
        for number in screens[screen]:
            ft_screens[number].add(screen)
    return screens, ft_screens


def directives(text):
    result = {}
    for part in text.split(";"):
        part = part.strip()
        if part == "—":
            continue
        if ":" not in part:
            raise ValueError(f"Ожидалась директива «имя: значение»: {part}")
        label, value = part.split(":", 1)
        label = label.strip()
        if label in result:
            raise ValueError(f"Повтор директивы {label} в tasks.md")
        result[label] = value.strip()
    return result


def before_acceptance(text):
    return re.split(r";\s*приёмка:", text, maxsplit=1)[0]


def epics():
    result = {}
    for line in (ROOT / "docs/tasks.md").read_text(encoding="utf-8").splitlines():
        match = re.match(r"\| (\d+)\. [^|]+\|", line)
        if not match:
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if len(cells) != 6:
            continue
        number = int(match.group(1))
        ft_directives = directives(cells[1])
        unknown = set(ft_directives) - {"затрагивает", "закрывает", "обзор", "приёмка"}
        if unknown:
            raise ValueError(f"Неизвестные директивы ФТ в эпике {number}: {sorted(unknown)}")
        ik_text = before_acceptance(cells[2])
        screens_text = before_acceptance(cells[3])
        result[number] = {
            "ft": ids(ft_directives.get("закрывает", ""), "ФТ"),
            "i": ids(ik_text, "И"),
            "k": ids(ik_text, "К"),
            "screens": ids(screens_text, "Э"),
            "nfr": ids(cells[4], "НФТ"),
        }
    return result


def statuses():
    result = {}
    in_statuses = False
    allowed = {"Не начат", "В работе", "На проверке", "Заблокирован", "Готов"}
    for line in (ROOT / "docs/tasks.md").read_text(encoding="utf-8").splitlines():
        if line == "## Статусы":
            in_statuses = True
            continue
        if in_statuses and line.startswith("## "):
            break
        if not in_statuses:
            continue
        match = re.match(r"\| (\d+)\. [^|]+\|", line)
        if not match:
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if len(cells) != 3:
            continue
        status = cells[1]
        if status not in allowed:
            raise ValueError(f"Неизвестный статус эпика {match.group(1)}: {status}")
        result[int(match.group(1))] = status
    return result


def markers(mapping):
    result = defaultdict(set)
    for path in (ROOT / "tests").rglob("test_*.py"):
        text = path.read_text(encoding="utf-8")
        for match in re.finditer(r"@pytest\.mark\.req\(\s*[\"']([^\"']+)[\"']\s*\)", text):
            found = ids(match.group(1), "ФТ")
            for epic, values in mapping.items():
                covered = found & values["ft"]
                result[epic].update(covered)
    return result


def main():
    parser = argparse.ArgumentParser(description="Проверка трассировки требований Let's Go")
    parser.add_argument("--docs-only", action="store_true", help="не требовать тесты, проверить только документы")
    args = parser.parse_args()
    errors = []
    ft = required(ROOT / "docs/spec.md", "ФТ")
    nfr = required(ROOT / "docs/spec.md", "НФТ")
    stories = required(ROOT / "docs/product.md", "И")
    examples = required(ROOT / "docs/product.md", "К")
    design_screens, ft_screens = design_map()
    screens = set(design_screens)
    mapping = epics()
    epic_statuses = statuses()
    for epic in sorted(mapping):
        if epic not in epic_statuses:
            errors.append(f"Эпик {epic}: нет статуса")
    for epic in sorted(set(epic_statuses) - set(mapping)):
        errors.append(f"Эпик {epic}: статус назначен без карты требований")

    closed = defaultdict(list)
    for epic, values in mapping.items():
        for number in values["ft"]:
            closed[number].append(epic)
    for number in sorted(ft):
        if len(closed[number]) != 1:
            errors.append(f"ФТ-{number}: закрывающих эпиков {len(closed[number])}, ожидается 1")
        if number not in ft_screens:
            errors.append(f"ФТ-{number}: нет экрана в карте design.md 2.1")
    for number in sorted(set(closed) - ft):
        errors.append(f"ФТ-{number}: закрывающий эпик назначен исключённому или неизвестному требованию")
    for number, owners in sorted(closed.items()):
        if len(owners) == 1:
            expected = ft_screens.get(number, set())
            actual = mapping[owners[0]]["screens"]
            for screen in sorted(expected - actual):
                errors.append(f"ФТ-{number}: закрывающий эпик {owners[0]} не перечисляет Э-{screen:02}")

    for kind, required_ids, key in (("И", stories, "i"), ("К", examples, "k"), ("Э", screens, "screens")):
        owners = defaultdict(list)
        for epic, values in mapping.items():
            for number in values[key]:
                owners[number].append(epic)
        for number in sorted(required_ids):
            if not owners[number]:
                errors.append(f"{kind}-{number}: нет эпика")
        for number in sorted(set(owners) - required_ids):
            errors.append(f"{kind}-{number}: неизвестный идентификатор в tasks.md")

    assigned_nfr = set().union(*(values["nfr"] for values in mapping.values()))
    for number in sorted(nfr - assigned_nfr):
        errors.append(f"НФТ-{number}: нет эпика")
    for number in sorted(assigned_nfr - nfr):
        errors.append(f"НФТ-{number}: неизвестный идентификатор в tasks.md")

    gated_epics = {
        epic for epic, values in mapping.items()
        if epic_statuses.get(epic) in {"На проверке", "Готов"} and values["ft"]
    }
    test_files = list((ROOT / "tests").rglob("test_*.py")) if (ROOT / "tests").exists() else []
    if not args.docs_only:
        if gated_epics and not test_files:
            errors.append("Для эпиков «На проверке» или «Готов» нет tests/test_*.py")
        elif gated_epics:
            test_markers = markers(mapping)
            for epic in sorted(gated_epics):
                missing = mapping[epic]["ft"] - test_markers[epic]
                for number in sorted(missing):
                    errors.append(f"ФТ-{number}: нет @pytest.mark.req в тестах эпика {epic}")

    print(
        f"Документы: ФТ={len(ft)}, И={len(stories)}, К={len(examples)}, "
        f"Э={len(screens)}, НФТ={len(nfr)}, эпики={len(mapping)}"
    )
    if args.docs_only:
        print("Проверка тестовых маркеров пропущена (--docs-only)")
    elif gated_epics:
        print(f"Тестовых файлов: {len(test_files)}; эпики с обязательными метками: {sorted(gated_epics)}")
    else:
        print("Обязательные метки тестов не требуются по статусам эпиков")
    if errors:
        print("ОШИБКИ ТРАССИРОВКИ:")
        for error in errors:
            print(f"- {error}")
        return 1
    print("Трассировка документов: OK")
    if not args.docs_only and gated_epics:
        print("Метки требований в тестах: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
