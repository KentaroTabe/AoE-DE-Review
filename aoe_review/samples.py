"""画面から切り出した見本データの読み込み。ゲームの画像に由来するので、公開しているコードには含めていない。"""
import json
from pathlib import Path


def load(name, folder=Path(__file__).parent):
    p = Path(folder) / name
    if not p.is_file():
        raise SystemExit(f"見本データ {name} がありません。公開しているのはコードだけで、このままでは動きません(README の「公開の範囲」)。")
    return json.loads(p.read_text(encoding="utf-8"))
