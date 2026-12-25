"""記帳小工具:把 CSV(項目,金額)加總。"""
import sys


def main(argv):
    if len(argv) != 2:
        print("用法:python3 src/ledger.py <檔案.csv>", file=sys.stderr)
        return 2
    total = 0
    with open(argv[1], encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            parts = line.split(",")
            total += int(parts[1])
    print(f"合計:{total}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
