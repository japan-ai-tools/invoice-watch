"""結果を人が読む文にする(--text・--demo)。前回から変わった取引先を一番上に出す。"""

_CHANGE = {
    "status": lambda c: f"{c.get('before')} → {c.get('now')}" + (f"({c['since']} から。この日以後の取引の請求書を確かめてください)" if c.get("since") else ""),
    "name": lambda c: f"公表の名称 「{c.get('before')}」 → 「{c.get('now')}」",
    "trade_name": lambda c: f"公表の屋号 「{c.get('before')}」 → 「{c.get('now')}」",
    "popular_name": lambda c: f"公表の通称・旧姓 「{c.get('before')}」 → 「{c.get('now')}」",
    "date": lambda c: (f"公表の{c.get('field')} {c.get('before')} → {c.get('now')}(国税庁の訂正など。"
                       f"{c.get('from')} から {c.get('until')} までの取引の請求書を確かめてください)"),
    "new": lambda c: f"一覧に追加(今は {c.get('now')})",
    "removed": lambda c: f"一覧から外れた(前回は {c.get('before')})",
    "ending": lambda c: (f"{c.get('now')} に{c.get('as') or '登録が終わる'}になると公表されました(この日以後の取引の請求書を確かめてください)"
                         if c.get("now") else f"前回 公表されていた {c.get('before')} の取消・失効の予定が、公表データから消えました"),
}


STATUS_JA_END = {"revoked": "取消", "expired": "失効"}


def _who(name, number, kind):
    label = "(個人事業者)" if kind == "個人" else ""
    return f"{name or '(名前なし)'}{label} {number or ''}".rstrip()


def _yen(n):
    return f"{n:,}円"


def amount_lines(res):
    """金額の列があったときの「登録の無い相手との取引の金額」の段(0.3.23)。画面の版の amountLines と同じ文。無ければ空"""
    am = res.get("amounts")
    if not am:
        return []
    rates, nd, bad = am.get("rates") or [], am.get("no_date") or {}, am.get("unreadable") or 0
    n = sum(b["count"] for b in rates) + (nd.get("count") or 0)
    out = ["", f"■ 登録の無い相手との取引の金額(一覧の金額の列): {n}件" + ("(登録の無い日の取引はありません)" if not n else "")]
    for b in rates:
        label = f"経過措置 {b['rate']}%({b['from']}〜{b['to']})" if b["rate"] else "経過措置の後(控除できない)"
        out.append(f"  - {label}: {b['count']}件 {_yen(b['total'])}")
    if nd.get("count"):
        out.append(f"  - 取引日が無く割合を決められない: {nd['count']}件 {_yen(nd['total'])}(取引日の列を入れると割合ごとに分けます)")
    if bad:
        out.append(f"  - 金額が読めない行: {bad}件(合計に入れていません。金額の欄を数字にしてください)")
    if n:
        out.append("  金額は一覧の値をそのまま足しました(税込・税抜は一覧のとおり)。割合は取引日を課税仕入れの日として出しています。")
        out.append("  控除できる税額は、税率ごとに会計ソフトか税理士に確かめてください(国税庁 インボイスQ&A 問113-3)")
    return out


def format_text(res):
    """check_partners の結果(changes・attribution があれば それも)を、日本語の短い報告にする"""
    rows = res.get("results", [])
    kinds = {(r.get("number") or r.get("input"), r.get("name")): r.get("kind", "") for r in rows}
    n_ind = sum(1 for r in rows if r.get("kind") == "個人")
    head = f"取引先インボイス見張り {res.get('on')} の時点 — 取引先 {len(rows)}件"
    if n_ind:
        head += f"(うち個人事業者 {n_ind}件)"
    out = [head]
    f = res.get("freshness") or {}
    if f.get("stale"):
        out.append("")
        out.append(f"■ 公表データが古いままです: 一番新しい更新 {f['data_as_of']}({f['age_days']}日前・目安 {f['max_age']}日)")
        out.append("  差分の取得が止まっていると、取消・失効が起きても「変化なし」と出ます。公表データ(差分)を取り直してください")
    elif f.get("data_as_of") and f.get("year_end_days") and f.get("max_age"):
        out.append(f"(公表データの一番新しい更新: {f['data_as_of']}・{f['age_days']}日前。年末年始(12月29日〜1月3日)は"
                   f"国税庁が差分を出さないので、その {f['year_end_days']}日は古さに数えていません。年明けの差分は1月4日の朝6時以降に出ます)")
    elif f.get("data_as_of"):
        out.append(f"(公表データの一番新しい更新: {f['data_as_of']})")
    if res.get("state_records"):
        # 0.3.32: 全件データを渡さず、見張りの記録に残した取引先の公表の記録に差分を重ねた日
        sr = res["state_records"]
        out.append(f"(全件データなしで、見張りの記録に残した取引先の公表の記録({sr.get('as_of') or '日付不明'} 時点)に"
                   f"差分 {sr.get('diff_files') or 0}つを重ねて照らしました)")
    if res.get("skipped"):
        out.append(f"(上限のため {res['skipped']}件は確かめていません)")
    # 差分だけで見たとき(0.3.30)。全件データを取らずに、渡した差分の期間に変わった取引先だけを出す
    dlist = [r for r in rows if r.get("status") == "not_in_diff"]
    if res.get("diff_only") is not None:
        d = res["diff_only"]
        span = f"{d['from']}〜{d['until']} の" if d.get("from") and d["from"] != d.get("until") else (f"{d['from']} の" if d.get("from") else "")
        seen = [r for r in rows if r.get("number") and r.get("status") not in ("not_in_diff", "bad_number", "no_number")]
        out.append("")
        out.append(f"■ 差分だけで見ました(全件データなし): {span}差分 {d.get('files') or 0}つ")
        out.append(f"■ この期間の差分に出てきた取引先: {len(seen)}件" + ("(この期間に変わった取引先はありません)" if not seen else ""))
        for r in seen:
            since = r.get("disposal_date") if r.get("status") == "revoked" else (r.get("expire_date") if r.get("status") == "expired" else "")
            extra = "・".join(x for x in (f"{since} から" if since else "",
                                          f"公表の名称 {r['public_name']}" if r.get("public_name") else "",
                                          f"{r['ends_on']} に{STATUS_JA_END.get(r.get('ends_as'), '登録が終わる')}" if r.get("ends_on") else "",
                                          f"更新 {r['update_date']}" if r.get("update_date") else "") if x)
            out.append(f"  - {_who(r.get('name'), r.get('number'), r.get('kind'))}: {r.get('status_ja')}" + (f"({extra})" if extra else ""))
        out.append(f"  差分に出てこない取引先 {len(dlist)}件は、この期間に変更がありません(登録しているか自体は、全件データか公表サイトで)")
        out.append("  毎日見張るなら、全件データを1回取って --state で前回と比べてください(下の「次」)")
    if res.get("first_run"):
        out.append("")
        out.append("■ 初回です。今回の結果を記録しました。次回から、変わった取引先だけを先頭に出します")
    elif "changes" in res:
        ch = res["changes"]
        out.append("")
        out.append(f"■ 前回から変わった取引先: {len(ch)}件" + ("(変化なし)" if not ch else ""))
        for c in ch:
            kind = kinds.get((c.get("number"), c.get("name")), "")
            out.append(f"  - {_who(c.get('name'), c.get('number'), kind)}: {_CHANGE.get(c.get('kind'), lambda c: str(c))(c)}")
    alerts = [r for r in rows if r.get("alert")]
    # 法人番号から登録番号を作って確かめた取引先(0.3.15)。一覧の登録番号の欄が空のまま登録している法人を、1回で知らせる
    filled = [r for r in rows if r.get("number_from_corporate") and r.get("status") == "registered"]
    if filled:
        out.append("")
        out.append(f"■ 登録番号の欄が空でも、法人番号で見ると登録中の取引先: {len(filled)}件")
        out.append("  登録のない相手(経過措置の割合)として計算していないか確かめ、一覧の登録番号の欄に T+法人番号 を入れてください")
    # Excel で崩れた登録番号(0.3.13)。1行ずつの注意の前に、一覧の書き出し方の問題として1回だけ知らせる
    broken = [r for r in rows if r.get("excel_damaged")]
    if broken:
        out.append("")
        out.append(f"■ 登録番号が Excel で崩れています: {len(broken)}件(1.23457E+12 のような指数の形)")
        out.append("  下の桁が失われていて、どの取引先の番号か確かめられません。会計ソフトから書き出し直すか、")
        out.append("  Excel で登録番号の列を「文字列」にしてから入れ直してください(番号の頭に T を付けると崩れません)")
    # 期間の確かめ(0.3.18)。年末・確定申告の前に「この1年で登録の無かった日がある取引先」を1回で見る
    per = res.get("period")
    if per:
        gapped = [r for r in rows if r.get("gaps")]
        out.append("")
        out.append(f"■ 期間 {per['from']}〜{per['until']} に登録の無い日があった取引先: {len(gapped)}件" + ("(全員 期間中ずっと登録中か、登録番号なし)" if not gapped else ""))
        for r in gapped:
            spans = "、".join(f"{g['from']}〜{g['until']}({g['status_ja']})" for g in r["gaps"])
            out.append(f"  - {_who(r.get('name'), r.get('number'), r.get('kind'))}: {spans}")
        if gapped:
            out.append("  この間に課税仕入れをした請求書は、登録のない相手からのものです(割合は下の要確認の欄)")
    out.extend(amount_lines(res))
    out.append("")
    out.append(f"■ 要確認: {len(alerts)}件")
    for r in alerts:
        out.append(f"  - {_who(r.get('name'), r.get('number') or r.get('input'), r.get('kind'))}: {r.get('status_ja')}")
        for n in r.get("notes", []):
            out.append(f"      {n}")
    # これから登録が終わる取引先(0.3.9)。今は登録中なので要確認には入れず、別の欄で日付の早い順に見せる
    ending = sorted((r for r in rows if r.get("ends_on")), key=lambda r: r["ends_on"])
    if ending:
        out.append("")
        out.append(f"■ これから登録が終わる取引先: {len(ending)}件(今は登録中)")
        for r in ending:
            out.append(f"  - {_who(r.get('name'), r.get('number'), r.get('kind'))}: {r['ends_on']} に{STATUS_JA_END.get(r.get('ends_as'), '登録が終わる')}")
        out.append("  この日以後の取引は登録のない相手からの仕入れになります。その日以後の請求書を確かめてください")
    # 登録番号の欄が空の取引先(0.3.8)。誤りではないので要確認には入れず、別の欄で数と経過措置の割合だけ見せる
    nonum = [r for r in rows if r.get("status") == "no_number" and not r.get("alert")]
    if nonum:
        out.append("")
        out.append(f"■ 登録番号なし(登録のない相手として扱った): {len(nonum)}件")
        for r in nonum:
            rate = r.get("deduction_rate")
            tail = ""
            if rate is not None:
                tail = f": 取引日 {r.get('date')} の経過措置 {rate}%" if rate else f": 取引日 {r.get('date')} は経過措置の後(控除できない)"
            if r.get("corp_checked"):
                tail += "(法人番号から作った T+法人番号 も公表データになし)"
            out.append(f"  - {r.get('name') or '(名前なし)'}{tail}")
        out.append("  登録している相手なら、請求書の登録番号を一覧に入れると次回から見張ります")
    ok = len(rows) - len(alerts) - len(nonum) - len([r for r in dlist if not r.get("alert")])
    out.append("")
    out.append(f"■ 問題なし: {ok}件")
    if res.get("diff_only") is not None:
        out.append("")
        out.append("■ 次: 全件データ(公表サイトのダウンロードの「全件データ」)を1回取って、同じフォルダに置いて")
        out.append("  python -m invoicewatch 取引先.csv 公表データ --state 見張り.json --text")
        out.append("  を毎日動かすと、差分に出てこない取引先の登録の有無も確かめ、前回から変わった取引先だけを先頭に出します")
    if res.get("attribution"):
        out.append("")
        out.append(res["attribution"])
    out.append("国税庁の公式の道具ではなく、税務の助言でもありません。大事な取引は公表サイトでも確かめてください")
    return "\n".join(out) + "\n"


_FIX_JA = {"bad_number": "番号の形", "excel_damaged": "Excel で崩れた番号", "same_number": "同じ番号が別の名前",
           "corp_mismatch": "登録番号と法人番号の食い違い",
           "corp_digit": "法人の番号なのに検査用数字が合わない", "date_unreadable": "取引日が読めない"}


def format_precheck(pre, partners_path="取引先.csv"):
    """precheck_partners の結果を日本語の短い報告にする(0.3.27・公表データなしの点検)"""
    fix, nonum, corp, digit = pre["fix"], pre["no_number"], pre["from_corporate"], pre["check_digit"]
    out = [f"取引先インボイス見張り 一覧の点検(公表データなし・通信しない) — 取引先 {pre['total']}件",
           f"  {pre['note']}。公表データと照らす登録番号: {pre['lookup']}件"
           + (f"(うち法人番号から作る番号 {len(corp)}件)" if corp else "")]
    out.append("")
    out.append(f"■ 照らす前に直す所: {len(fix)}件" + ("(ありません)" if not fix else ""))
    for r in fix:
        what = "・".join(_FIX_JA[x] for x in r["reasons"])
        if r["reasons"] == ["corp_digit"]:
            detail = "法人の登録番号は T+法人番号 で、検査用数字が必ず合います。請求書の番号と見比べてください"
        else:
            detail = next((n for n in r["notes"] if not n.startswith(("先頭の T", "取引日 ", "法人番号の検査用数字"))), "")
        out.append(f"  - {r['name'] or '(名前なし)'} {r['input'] or ''}".rstrip() + f": {what}" + (f"。{detail}" if detail else ""))
    if digit:
        out.append("")
        out.append(f"■ 法人番号の検査用数字と合わない番号: {len(digit)}件(個人事業者の番号ならふつうです。法人なら写し間違いの恐れ)")
        for r in digit:
            out.append(f"  - {r['name'] or '(名前なし)'} {r['number']}")
        out.append("  公表データと照らすと、個人事業者か・登録があるかが分かります")
    if corp:
        out.append("")
        out.append(f"■ 登録番号の欄が空で、法人番号から照らす取引先: {len(corp)}件")
        for r in corp:
            out.append(f"  - {r['name'] or '(名前なし)'}: {r['number']} で照らします")
    if nonum:
        out.append("")
        out.append(f"■ 登録番号なし(登録のない相手として扱う・一人親方など): {len(nonum)}件")
        for r in nonum:
            rate = r.get("deduction_rate")
            tail = ""
            if rate is not None:
                tail = f": 取引日 {r.get('date')} の経過措置 {rate}%" if rate else f": 取引日 {r.get('date')} は経過措置の後(控除できない)"
            out.append(f"  - {r['name'] or '(名前なし)'}{tail}")
        out.append("  誤りではありません。登録している相手なら、請求書の登録番号を一覧に入れてください")
    out.append("")
    out.append(f"■ 形の問題なし: {pre['ok']}件")
    out.append("")
    out.append("■ 次: 公表データを取って照らす(取消・失効・名称の食い違い・前回から変わった取引先が分かります)")
    out.append(f"  1. 国税庁の公表サイトのダウンロード {pre['download_page']} から、全件データ(CSV の ZIP)を1つのフォルダに置く")
    out.append("     (毎日の差分も同じフォルダへ。差分は python -m invoicewatch.nta_download そのフォルダ でも取れます。通信するのはこれだけ)")
    out.append(f"  2. python -m invoicewatch {partners_path} そのフォルダ --state 見張り.json --text")
    out.append("国税庁の公式の道具ではなく、税務の助言でもありません")
    return "\n".join(out) + "\n"
