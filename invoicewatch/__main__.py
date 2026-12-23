"""python -m invoicewatch 取引先.csv(または 取引先.xlsx) 公表データ [公表データ ...] [--source download|api] [--prev 前回.json | --state 見張り.json]
                        [--date 2026-11-11] [--out 今回.json] [--text] [--changes-csv 変わった取引先.csv] [--ics 登録が終わる日.ics]
                        [--max-age 7] [--log 確認の記録.csv] [--period 2026]
python -m invoicewatch 取引先.csv   # 一覧だけの点検(公表データなし・通信しない): 照らす前に直す所と、照らす番号の数(0.3.27)
python -m invoicewatch --demo   # 見本のデータで「前回から変わった取引先だけ」が出る所を見る(何も用意しなくてよい)
python -m invoicewatch --demo 1月   # 1月1日に個人事業者の取引先の登録が終わった後の1月の朝の見本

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

from .report import format_precheck, format_text

from .watch import (ATTRIBUTION_API, ATTRIBUTION_DOWNLOAD, changes_to_csv, check_log_header, check_partners, count_records, decode_text, diff_results,
                    freshness, load_partners_csv, load_public_file, load_public_records, log_rows_csv, merge_records, partner_numbers)
from .watch import ICS_ALARM_DAYS, describe_columns, diff_span, ending_to_ics, is_diff_name, precheck_partners, read_partners_file


def main(argv=None):
    ap = argparse.ArgumentParser(prog="invoicewatch", description="取引先の登録番号を国税庁の公表データと照らす(通信しない)")
    ap.add_argument("partners", nargs="?", help="取引先の一覧(CSV か Excel の .xlsx。.xlsx は最初のシートを読む)")
    ap.add_argument("records", nargs="*", help="公表データ(ダウンロードの ZIP・CSV、Web-API の JSON)か、それを置いたフォルダ。古い順。"
                    "省くと一覧だけの点検(照らす前に直す所を出す・通信しない)")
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
    ap.add_argument("--demo", nargs="?", const="11月", choices=("11月", "1月"),
                    help="見本のデータ(examples/demo/ と同じ物)で2日分を動かして見せる。"
                    "「--demo 1月」は 1月1日に個人事業者の取引先の登録が終わった後の朝(2027-01-05)を見せる")
    ap.add_argument("--diff-only", action="store_true",
                    help="公表データが差分だけ(全件データなし)のとき、差分に出てこない取引先を「見つからない」にせず"
                    "「この期間に変更なし」として、差分に出てきた取引先だけを出す(0.3.30)。"
                    "渡したファイルが全部 差分(diff_….zip)なら、--state・--prev・--period が無い時は自動でこうする")
    a = ap.parse_args(argv)
    if a.demo:
        return demo(month=a.demo)
    if not a.partners:
        ap.error("取引先の一覧(CSV か .xlsx)と公表データを渡してください(まず試すなら python -m invoicewatch --demo)")
    if not a.records:
        # 一覧だけの点検(0.3.27): 公表データなし・通信なしで、照らす前に直す所と照らす番号の数を出す
        later = [o for o, v in (("--state", a.state), ("--prev", a.prev), ("--changes-csv", a.changes_csv), ("--ics", a.ics),
                                ("--log", a.log), ("--period", a.period)) if v]
        if later:
            ap.error(f"{'・'.join(later)} は公表データと照らすときに使います。公表データ(ZIP・CSV かそのフォルダ)も渡してください"
                     "(一覧だけの点検なら 取引先の一覧 だけを渡す)")
        return precheck(a)
    if a.prev and a.state:
        ap.error("--prev と --state は どちらか1つにしてください")
    if a.diff_only and (a.state or a.prev or a.period):
        ap.error("--diff-only は --state・--prev・--period と一緒には使えません(差分だけでは、差分に出てこない取引先の登録の有無が分からず、"
                 "前回との比べ・期間の確かめが正しくできません)。全件データも渡してください")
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
        names = [Path(f).name for f in files]
        all_diff = bool(names) and all(is_diff_name(x) for x in names)
        prev_state = None
        if a.state and Path(a.state).exists():
            prev_state = json.loads(Path(a.state).read_text(encoding="utf-8"))
        base = None
        if a.state and all_diff and prev_state is not None:
            # 0.3.32: 見張りの記録に残した取引先の公表の記録の上に、今日の差分だけを重ねる(毎日 全件データを取らなくてよい)
            base = state_records(prev_state, keep)
        records = merge_records(*([base["records"]] if base else []), *(load_public_file(f, keep=keep, stats=stats) for f in files))
        n = count_records(records)
        print(f"invoicewatch: 公表データを読みました({stats['rows']}行・ファイル {len(files)}つ。"
              f"うち取引先の登録番号 {n['numbers']}件・記録 {n['records']}件を使います)", file=sys.stderr)
        if base:
            print(f"invoicewatch: 見張りの記録に残した取引先の公表の記録({base['as_of'] or '日付不明'} 時点・{base['from']})に、"
                  f"渡した差分 {len(files)}つを重ねました(全件データは要りません)", file=sys.stderr)
        diff_only = None
        if a.diff_only or (not (a.state or a.prev or a.period) and all_diff):
            # 差分だけ(0.3.30): 全件データ(数GB)を取る前でも、最近の差分で変わった取引先だけを見られる
            diff_only = diff_span(names)
            if not a.diff_only:
                print("invoicewatch: 渡した公表データが全部 差分なので、差分だけで見ます(差分に出てこない取引先は「この期間に変更なし」。"
                      "登録の有無まで見るなら全件データも渡してください)", file=sys.stderr)
        res = check_partners(partners, records, on=a.date, period=a.period, diff_only=diff_only)
        max_age = a.max_age if a.max_age is not None else (7 if a.state else 0)
        res["freshness"] = freshness(records, on=res["on"], max_age=max_age, names=names, as_of=stats["as_of"])
        if res["freshness"]["stale"]:
            f = res["freshness"]
            print(f"invoicewatch: 公表データが古いままです(一番新しい更新 {f['data_as_of']}・{f['age_days']}日前)。"
                  "差分の取得が止まっていないか確かめてください", file=sys.stderr)
        if a.prev:
            res["changes"] = diff_results(json.loads(Path(a.prev).read_text(encoding="utf-8")), res)
        elif a.state:
            if prev_state is not None:
                res["changes"] = diff_results(prev_state, res)
            else:
                res["first_run"] = True
        if base:
            res["state_records"] = {"as_of": base["as_of"], "from": base["from"], "diff_files": len(files)}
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
        saved = dict(res)
        if base or not all_diff:
            # 全件データ(か Web-API の記録)と照らした時と、前回の記録に差分を重ねた時だけ、次の回の土台を残す。
            # 差分だけで初めて動かした記録は土台にしない(差分に出てこない取引先の登録の有無が分からないため)
            saved["public_records"] = public_records_for_state(records, keep, res["freshness"].get("data_as_of", ""),
                                                               base["from"] if base else ("・".join(names[:3]) + ("…" if len(names) > 3 else "")))
        _write_state(Path(a.state), json.dumps(saved, ensure_ascii=False, indent=2))
    if a.log:
        _append_log(Path(a.log), log_data, res, a.source)
    print(format_text(res) if a.text else text, end="" if a.text else "\n")
    if res["freshness"]["stale"]:
        return 2  # 見張りが止まっている恐れ。「変化なし」の 0 と分けて知らせる
    if a.state and not res.get("first_run"):
        return 1 if res["changes"] else 0
    return 1 if res["alerts"] else 0


def precheck(a):
    """取引先の一覧だけの点検(0.3.27)。公表データを読まず・通信せず、照らす前に直す所を出す。
    終了コード: 0 = 直す所なし / 1 = 直す所あり / 2 = 一覧が読めない"""
    try:
        pinfo = read_partners_file(Path(a.partners).read_bytes())
    except (OSError, ValueError, UnicodeDecodeError, zipfile.BadZipFile) as e:
        print(f"invoicewatch: 動かせませんでした: {e}", file=sys.stderr)
        return 2
    if describe_columns(pinfo):
        print("invoicewatch: " + describe_columns(pinfo), file=sys.stderr)
    pre = precheck_partners(pinfo["partners"], on=a.date)
    if a.out:
        Path(a.out).write_text(json.dumps(pre, ensure_ascii=False, indent=2), encoding="utf-8")
    print(format_precheck(pre, partners_path=a.partners), end="")
    return 1 if pre["fix"] else 0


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


STATE_RECORDS_VERSION = 1


def public_records_for_state(records, keep, as_of, source):
    """見張りの記録(--state)に残す、取引先の番号の公表の記録(0.3.32)。次の回は全件データなしで、差分だけを重ねて見張れる。
    numbers: 全件データで確かめた番号(公表データに無かった番号も入る=次の回も「見つからない」のまま。差分で新しく登録されれば出る)。
    同じ記録は1つにまとめる(同じ差分を何度渡しても増えない)。並びは最初に出てきた順のまま(判定の選び方を変えない)"""
    out = {}
    for num in sorted(keep):
        seen, rows = set(), []
        for r in records.get(num, []):
            k = json.dumps(r, ensure_ascii=False, sort_keys=True)
            if k not in seen:
                seen.add(k)
                rows.append(r)
        if rows:
            out[num] = rows
    return {"version": STATE_RECORDS_VERSION, "as_of": as_of, "from": source, "numbers": sorted(keep), "records": out}


def state_records(state, keep):
    """見張りの記録から、差分を重ねる土台を取り出す(0.3.32)。使えない時は ValueError(何も書かずに止める)"""
    pr = state.get("public_records") if isinstance(state, dict) else None
    if not isinstance(pr, dict) or not isinstance(pr.get("records"), dict) or not isinstance(pr.get("numbers"), list):
        raise ValueError("渡した公表データが全部 差分ですが、見張りの記録に取引先の公表の記録が残っていません"
                         "(0.3.31 以前の版で作った記録か、差分だけで始めた記録)。1回だけ全件データも一緒に渡してください。"
                         "次の回からは差分だけで見張れます")
    if pr.get("version") != STATE_RECORDS_VERSION:
        raise ValueError(f"見張りの記録の公表の記録の版({pr.get('version')})が読めません。1回だけ全件データも一緒に渡してください")
    new = sorted(set(keep) - set(pr["numbers"]))
    if new:
        raise ValueError(f"取引先の一覧に、前回の見張りの後に足した登録番号が {len(new)}件あります({'・'.join(new[:3])}"
                         f"{'…' if len(new) > 3 else ''})。差分だけでは その取引先の登録の有無が分からないので、"
                         "1回だけ全件データも一緒に渡してください(次の回からは差分だけで見張れます)")
    recs = {n: [dict(r) for r in v] for n, v in pr["records"].items() if n in keep and isinstance(v, list)}
    return {"records": recs, "as_of": pr.get("as_of") or "", "from": pr.get("from") or "前回の全件データ"}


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


# 0.3.29: 見本は包みの中(invoicewatch/demo/)にも入れた。pip・pipx・uvx で入れた時(リポジトリを取ってこない時)も
# --demo が動く。中身は examples/demo/ と1文字まで同じ(テストで比べる)
DEMO_DIR = Path(__file__).resolve().parent / "demo"


def demo(out=None, month="11月"):
    """見本で2日分を動かす。
    11月: 11/10 の全件で記録 → 11/12 の差分を重ねて、変わった取引先だけを出す
    1月: 11/12 の記録 → 2027-01-05。1月1日に失効した個人事業者の取引先だけが届き、
         公表データにある取引先以外の失効(差分 20270105)は届かない"""
    out = out or sys.stdout
    d = DEMO_DIR
    if not d.is_dir():
        print(f"invoicewatch: 見本のフォルダ {d} がありません(入れ直すか、リポジトリを丸ごと取ってきてから試してください)", file=sys.stderr)
        return 2
    partners = load_partners_csv(decode_text((d / "取引先.csv").read_bytes()))
    full = load_public_records((d / "公表データ_全件_20261110.csv").read_bytes())
    diff = load_public_records((d / "公表データ_差分_20261112.csv").read_bytes())
    names = ["公表データ_全件_20261110.csv", "公表データ_差分_20261112.csv"]
    day1 = check_partners(partners, full, on="2026-11-10")
    nov = merge_records(full, diff)
    day2 = check_partners(partners, nov, on="2026-11-12")
    if month == "1月":
        jan_name = "公表データ_差分_20270105.csv"
        jan = merge_records(nov, load_public_records((d / jan_name).read_bytes()))
        prev, day2, recs, on, names = day2, check_partners(partners, jan, on="2027-01-05"), jan, "2027-01-05", names + [jan_name]
        head = ("見本(架空の取引先・架空の番号)で、11/12 に記録 → 年が明けた 2027-01-05 にもう一度動かした結果です。\n"
                "届出で登録をやめた個人事業者は、多くが 1月1日に失効します(翌課税期間の初日。国税庁 D1-70)。\n"
                "公表データの 1/5 の差分には取引先でない事業者の失効も2件ありますが、あなたの一覧の取引先だけが届きます。\n")
    else:
        prev, recs, on = day1, nov, "2026-11-12"
        head = "見本(架空の取引先・架空の番号)で、11/10 に記録 → 11/12 にもう一度動かした結果です。\n"
    day2["changes"] = diff_results(prev, day2)
    day2["freshness"] = freshness(recs, on=on, max_age=7, names=names)
    day2["attribution"] = ATTRIBUTION_DOWNLOAD
    print(head + "ふだんは: python -m invoicewatch 取引先.csv 公表データ.zip --state 見張り.json --text\n", file=out)
    print(format_text(day2), file=out, end="")
    if month != "1月":
        print("\n1月1日に登録が終わった後の朝の見本: python -m invoicewatch --demo 1月", file=out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
