#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""日をまたいで状態を持つファイルの読み書き。

守ること:
  - 「まだ無い」と「壊れている」を区別する。壊れたファイルを空とみなして
    続けると、次の保存で蓄積した履歴を黙って消してしまう。
  - 書き込みの途中で失敗しても、前の内容を残す。
"""
import json
import os
import tempfile
from pathlib import Path


class StateFileError(RuntimeError):
    """状態ファイルが壊れていて、安全に続けられない。"""


def load_json(path, empty):
    """JSONの辞書を読む。ファイルが無ければemptyを返し、壊れていれば例外を出す。"""
    path = Path(path)
    if not path.exists():
        return empty
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as e:  # JSONの構文エラーと文字コードの破損はどちらもValueError
        raise StateFileError(
            f"{path.name} が壊れています({e})。上書きせずに中止します。"
            f"git log -- {path.name} で正常な版を探して戻してください。"
        ) from e
    if not isinstance(data, dict):
        raise StateFileError(f"{path.name} の形式が想定と違います。上書きせずに中止します。")
    return data


def write_text(path, text):
    """一時ファイルに書き切ってから置き換える。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.chmod(tmp, 0o644)  # mkstempは所有者しか読めない権限で作る
        os.replace(tmp, path)
    except BaseException:
        os.unlink(tmp)
        raise


def save_json(path, data, **dump_options):
    write_text(path, json.dumps(data, ensure_ascii=False, **dump_options))


def append_jsonl(path, rows):
    """1行1件で追記する。前回の書き込みが行の途中で切れていたら、改行を補う。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    with open(path, "ab+") as f:
        if f.tell():
            f.seek(-1, os.SEEK_END)
            if f.read(1) != b"\n":
                text = "\n" + text
        f.write(text.encode("utf-8"))
