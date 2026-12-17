"""python -m invoicewatch 取引先.csv(または 取引先.xlsx) 公表データ [公表データ ...] [--source download|api] [--prev 前回.json | --state 見張り.json]
                        [--date 2026-11-11] [--out 今回.json] [--text] [--changes-csv 変わった取引先.csv] [--ics 登録が終わる日.ics]
                        [--max-age 7] [--log 確認の記録.csv] [--period 2026]
python -m invoicewatch --demo   # 見本のデータで「前回から変わった取引先だけ」が出る所を見る(何も用意しなくてよい)

--state を付けると、前回の結果をそのファイルから読み、今回の結果を同じファイルに書く(毎日の見張りがコマンド1つ)。

公表データは古い順にいくつでも渡せる(例: 全件の ZIP → 差分の ZIP を日付順)。後のものが前のものに重なる。
フォルダを渡すと、その中の .zip・.csv・.json を全部読む(Windows のコマンドプロンプトは * を広げないので、毎日の見張りはフォルダで渡すと楽)。


終了コード: 0 = 要確認なし / 1 = 要確認あり(知らせる) / 2 = 動かせなかった(ファイルが無い・読めない・形が違う)
            か、--state の見張りで公表データが --max-age 日より古い(差分の取得が止まっている恐れ)。
--state のときの 1 は「前回から変わった取引先がある」(初回は要確認があるか)。変わらない日は 0 なので、知らせが毎日鳴らない。
定期実行では 2 を「見張りが止まった」として別に扱える。
"""
import argparse
import json
import os
import sys
import zipfile
from datetime import datetime
from pathlib import Path

from .report import format_text

from .watch import (ATTRIBUTION_API, ATTRIBUTION_DOWNLOAD, changes_to_csv, check_log_header, check_partners, count_records, decode_text, diff_results,
                    freshness, load_partners_csv, load_public_file, load_public_records, log_rows_csv, merge_records, partner_numbers)
from .watch import ICS_ALARM_DAYS, describe_columns, ending_to_ics, read_partners_file


def main(argv=None):
    ap = argparse.ArgumentParser(prog="invoicewatch", description="取引先の登録番号を国税庁の公表データと照らす(通信しない)")
    ap.add_argument("partners", nargs="?", help="取引先の一覧(CSV か Excel の .xlsx。.xlsx は最初のシートを読む)")
    ap.add_argument("records", nargs="*", help="公表データ(ダウンロードの ZIP・CSV、Web-API の JSON)か、それを置いたフォルダ。古い順")
    ap.add_argument("--source", choices=("download", "api"), default="download",
                    help="公表データの出どころ(取得元の表示が変わる)。既定は download(公表サイトのダウンロード)")
    ap.add_argument("--prev", help="前回の結果(JSON)。変わった取引先だけを changes に出す")
    ap.add_argument("--state", help="見張りの記録(JSON)。あれば前回として読み、今回の結果で上書きする")
    ap.add_argument("--date")
    ap.add_argument("--out")
    ap.add_argument("--text", action="store_true", help="JSON ではなく、人が読む日本語の報告を出す")
    ap.add_argument("--changes-csv", help="前回から変わった取引先だけを CSV(Excel で開ける)に書く。--prev か --state と一緒に使う")
    ap.add_argument("--ics", help="これから登録が終わる取引先を、その日の予定(7日前に知らせる)にしたカレンダーのファイル(.ics)に書く。"
                    "Google カレンダー・Outlook・iPhone に読み込める。毎日上書きしても同じ予定は増えない")
    ap.add_argument("--max-age", type=int, default=None,
                    help="公表データの一番新しい更新日が、判定の日より この日数より古いと知らせる(--state の既定は 7・0 で止める)")
    ap.add_argument("--log", help="確認の記録(CSV)。毎回、取引先ごとに いつ・どの時点の公表データで・どう判定したかを書き足す(消さない)")
    ap.add_argument("--period", help="期間の確かめ(年末・確定申告の前に): 2026 か 2026-01-01:2026-12-31。"
                    "その期間のうち登録が無かった日のある取引先と、その日付・経過措置の割合を出す")
    ap.add_argument("--demo", action="store_true", help="見本のデータ(examples/demo/)で2日分を動かして見せる")
    a = ap.parse_args(argv)
    if a.demo:
        return demo()
    if not a.partners or not a.records:
        ap.error("取引先の一覧(CSV か .xlsx)と公表データを渡してください(まず試すなら python -m invoicewatch --demo)")
    if a.prev and a.state:
        ap.error("--prev と --state は どちらか1つにしてください")
    if a.changes_csv and not (a.prev or a.state):
        ap.error("--changes-csv は --prev か --state と一緒に使ってください(前回と比べないと「変わった」が分かりません)")
    try:
        log_data = None
        if a.log:
            # 書き足す前に確かめる(別のファイル・Excel で保存し直した記録なら、何も書かずに止まる)
            lp = Path(a.log)
            log_data = lp.read_bytes() if lp.exists() else b""
            check_log_header(log_data)
        pinfo = read_partners_file(Path(a.partners).read_bytes())
        partners = pinfo["partners"]
        if describe_columns(pinfo):
            print("invoicewatch: " + describe_columns(pinfo), file=sys.stderr)
        files = expand_records(a.records)
        # 取引先の番号の記録だけを残す(0.3.20)。全件データ(数百万行)でもメモリをほとんど使わない。答えは全部を読んだときと同じ
        keep = partner_numbers(partners)
        stats = {}
        records = merge_records(*(load_public_file(f, keep=keep, stats=stats) for f in files))
        n = count_records(records)
        print(f"invoicewatch: 公表データを読みました({stats['rows']}行・ファイル {len(files)}つ。"
              f"うち取引先の登録番号 {n['numbers']}件・記録 {n['records']}件を使います)", file=sys.stderr)
        res = check_partners(partners, records, on=a.date, period=a.period)
        max_age = a.max_age if a.max_age is not None else (7 if a.state else 0)
        res["freshness"] = freshness(records, on=res["on"], max_age=max_age, names=[Path(f).name for f in files], as_of=stats["as_of"])
        if res["freshness"]["stale"]:
            f = res["freshness"]
            print(f"invoicewatch: 公表データが古いままです(一番新しい更新 {f['data_as_of']}・{f['age_days']}日前)。"
                  "差分の取得が止まっていないか確かめてください", file=sys.stderr)
        if a.prev:
            res["changes"] = diff_results(json.loads(Path(a.prev).read_text(encoding="utf-8")), res)
        elif a.state:
            st = Path(a.state)
            if st.exists():
                res["changes"] = diff_results(json.loads(st.read_text(encoding="utf-8")), res)
            else:
                res["first_run"] = True
    except (OSError, ValueError, UnicodeDecodeError, zipfile.BadZipFile) as e:  # json.JSONDecodeError は ValueError の仲間
        print(f"invoicewatch: 動かせませんでした: {e}", file=sys.stderr)
        return 2
    res["attribution"] = ATTRIBUTION_API if a.source == "api" else ATTRIBUTION_DOWNLOAD
    text = json.dumps(res, ensure_ascii=False, indent=2)
    if a.out:
        Path(a.out).write_text(text, encoding="utf-8")
    if a.changes_csv:
        # 初回(前回の記録が無い日)は見出しだけ。Excel で文字化けしないよう BOM をつける
        Path(a.changes_csv).write_text(changes_to_csv(res, res["attribution"]), encoding="utf-8-sig", newline="")
    if a.ics:
        # 終わる日の予定だけのカレンダー(0.3.24)。同じ取引先・同じ日は同じ UID なので、読み込み直しても増えない
        ics = ending_to_ics(res, res["attribution"])
        Path(a.ics).write_text(ics, encoding="utf-8", newline="")
        print(f"invoicewatch: これから登録が終わる取引先 {ics.count('BEGIN:VEVENT')}件の予定を {a.ics} に書きました"
              f"(終わる日の終日・{ICS_ALARM_DAYS}日前に知らせる)", file=sys.stderr)
    if a.state:
        _write_state(Path(a.state), text)
    if a.log:
        _append_log(Path(a.log), log_data, res, a.source)
    print(format_text(res) if a.text else text, end="" if a.text else "\n")
    if res["freshness"]["stale"]:
        return 2  # 見張りが止まっている恐れ。「変化なし」の 0 と分けて知らせる
    if a.state and not res.get("first_run"):
        return 1 if res["changes"] else 0
    return 1 if res["alerts"] else 0


RECORD_SUFFIXES = (".zip", ".csv", ".json")


def expand_records(args):
    """公表データの指定を、読むファイルの並びにする。フォルダはその中の .zip・.csv・.json(名前順)、
    * や ? を含む指定はそれに合うファイル(名前順。Windows のコマンドプロンプトは * を広げないため)。
    重ねる順は判定に影響しない(同じ番号の記録は最新履歴・更新年月日で選ぶ)。何も見つからなければ止める"""
    out = []
    for a in args:
        p = Path(a)
        if p.is_dir():
            got = sorted(f for f in p.iterdir() if f.is_file() and f.suffix.lower() in RECORD_SUFFIXES)
            if not got:
                raise ValueError(f"フォルダ {a} に公表データ(.zip・.csv・.json)がありません")
            out.extend(str(f) for f in got)
        elif ("*" in a or "?" in a) and not p.exists():
            got = sorted(str(f) for f in p.parent.glob(p.name) if f.is_file())
            if not got:
                raise ValueError(f"{a} に合う公表データのファイルがありません")
            out.extend(got)
        else:
            out.append(a)
    return out


def _write_state(path, text):
    """途中で止まっても前回の記録が壊れないように、別のファイルに書いてから置き換える"""
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def _append_log(path, old, res, source, now=None):
    """確認の記録に書き足す。新しいファイルは BOM と見出しから(Excel で開ける)。今までの行は消さない"""
    stamp = (now or datetime.now()).isoformat(timespec="seconds")
    new = check_log_header(old)
    rows = log_rows_csv(res, stamp, source=source, header=new)
    with open(path, "a", encoding="utf-8-sig" if new else "utf-8", newline="") as f:
        if old and not old.endswith(b"\n"):
            f.write("\r\n")  # 最後の行に改行が無いファイルでも、行がくっつかないように
        f.write(rows)


DEMO_DIR =Path(__file__).resolve().parent.parent / "examples" / "demo"


def demo(out=None):
    """見本で2日分を動かす: 11/10 の全件で記録 → 11/12 の差分を重ねて、変わった取引先だけを出す"""
    out = out or sys.stdout
    d = DEMO_DIR
    if not d.is_dir():
        print(f"invoicewatch: 見本のフォルダ {d} がありません(リポジトリを丸ごと取ってきてから試してください)", file=sys.stderr)
        return 2
    partners = load_partners_csv(decode_text((d / "取引先.csv").read_bytes()))
    full = load_public_records((d / "公表データ_全件_20261110.csv").read_bytes())
    diff = load_public_records((d / "公表データ_差分_20261112.csv").read_bytes())
    day1 = check_partners(partners, full, on="2026-11-10")
    day2 = check_partners(partners, merge_records(full, diff), on="2026-11-12")
    day2["changes"] = diff_results(day1, day2)
    day2["freshness"] = freshness(merge_records(full, diff), on="2026-11-12", max_age=7,
                                  names=["公表データ_全件_20261110.csv", "公表データ_差分_20261112.csv"])
    day2["attribution"] = ATTRIBUTION_DOWNLOAD
    print("見本(架空の取引先・架空の番号)で、11/10 に記録 → 11/12 にもう一度動かした結果です。\n"
          "ふだんは: python -m invoicewatch 取引先.csv 公表データ.zip --state 見張り.json --text\n", file=out)
    print(format_text(day2), file=out, end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
