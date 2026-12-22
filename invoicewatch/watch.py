"""照合の本体。

入力1: 取引先の一覧(名前・登録番号・取引日は任意)
入力2: 国税庁の公表データ(公表サイトのダウンロードの CSV・その ZIP、Web-API の JSON、見出し行つきの CSV)。
       全件データ(毎月)の上に差分データ(日次)を重ねて読める(merge_records)
出力: 取引先ごとの状態(登録中・取消・失効・登録前・見つからない・削除・形の誤り)と名称の食い違い。
     前回の結果を渡すと、変わった取引先だけを返す。

通信はしない。データを取るのは呼び出す側(所有者のアプリケーションIDで Web-API、または人がダウンロード)。
項目名はリソース定義書 1.5版(https://www.invoice-kohyo.nta.go.jp/files/k-resource-dl.pdf)の別紙1による。
"""
import csv
import io
import json
import re
import unicodedata
import zipfile
from datetime import date, timedelta

# Web-API機能利用規約 第6条の文言(そのまま。変えない)
ATTRIBUTION_API = ("このサービスは、適格請求書発行事業者公表システムWeb-API機能を利用して取得した情報をもとに作成しているが、"
                   "サービスの内容は国税庁によって保証されたものではない")
# サイト利用規約の出典の書き方(ダウンロードデータを使うとき)。加工した旨も書く
ATTRIBUTION_DOWNLOAD = ("出典：国税庁適格請求書発行事業者公表サイト（国税庁）（https://www.invoice-kohyo.nta.go.jp/download/index.html）"
                        "をもとに、取引先の一覧と照らすため加工して作成")

STATUS_JA = {
    "registered": "登録中",
    "revoked": "取消",
    "expired": "失効",
    "not_yet": "登録日より前",
    "not_found": "公表データに見つからない",
    "deleted": "公表データから削除",
    "bad_number": "登録番号の形の誤り",
    "no_date": "日付が無く判定できない",
    "no_number": "登録番号なし(登録のない相手として扱う)",
}
# 差分だけで見たとき(0.3.30)の状態。全件データが無いので「見つからない」とは言わない。ALERT には入れない
NOT_IN_DIFF = "not_in_diff"
NOT_IN_DIFF_JA = "差分に出てこない(この期間に変更なし)"
NOT_IN_DIFF_NOTE = ("渡した差分の期間に、この登録番号の変更(取消・失効・名称など)はありません。"
                    "登録しているか自体は、全件データか公表サイトで確かめてください")
KIND_JA = {"1": "個人", "2": "法人"}
_CHECK_DIGIT_NOTE = "法人番号の検査用数字と合いません"
ALERT = {"revoked", "expired", "not_found", "deleted", "bad_number", "not_yet", "no_date"}

_NUM_KEYS = ("registratedNumber", "registrationNumber", "registration_number", "number", "登録番号")
_KEYMAP = {
    "registrationDate": ("registrationDate", "登録年月日", "registration_date"),
    "updateDate": ("updateDate", "更新年月日", "update_date"),
    "disposalDate": ("disposalDate", "取消年月日", "disposal_date"),
    "expireDate": ("expireDate", "失効年月日", "expire_date"),
    "process": ("process", "事業者処理区分"),
    "latest": ("latest", "最新履歴"),
    "kind": ("kind", "人格区分"),
    "name": ("name", "氏名又は名称", "名称"),
    # 主たる屋号・通称(旧姓)。個人事業者が公表を申し出た場合だけ載る(0.3.10)。取引先の一覧には屋号で入っていることが多い
    "tradeName": ("tradeName", "主たる屋号", "屋号"),
    "popularName": ("popularName_previousName", "通称・旧姓", "通称"),
}


# 公表サイトのダウンロードの CSV(全件・差分)は見出しの行が無く、1行24列。並びは Web-API の項目の順(リソース定義書)。
# 2026-11-16 に差分データ(diff_20261113.csv・463行)の実物で確かめた: 2列目が T+13桁、3列目の処理区分は 01/02/03/99、
# 失効(03)の行は11列目(失効年月日)が必ず入る、8・9列目は全行が日付、19列目の名称は個人事業者(5列目=1)では空。
DOWNLOAD_COLUMNS = (
    "sequenceNumber", "registratedNumber", "process", "correct", "kind", "country", "latest",
    "registrationDate", "updateDate", "disposalDate", "expireDate",
    "address", "addressPrefectureCode", "addressCityCode",
    "addressRequest", "addressRequestPrefectureCode", "addressRequestCityCode",
    "kana", "name", "addressInside", "addressInsidePrefectureCode", "addressInsideCityCode",
    "tradeName", "popularName_previousName",
)
_DL_ROW = re.compile(r"^\s*\d+\s*,\s*\"?T\d{13}")


def _download_rows(text):
    """見出しの無いダウンロード CSV を、項目名つきの行に。列の数が違う行があれば形が違うので止める"""
    rows = []
    for i, cols in enumerate(csv.reader(io.StringIO(text)), 1):
        if not cols or not any(c.strip() for c in cols):
            continue
        if len(cols) != len(DOWNLOAD_COLUMNS):
            raise ValueError(f"ダウンロードの CSV の {i}行目が {len(cols)}列です(24列のはず)。国税庁のファイルの形が変わった可能性があります")
        rows.append(dict(zip(DOWNLOAD_COLUMNS, cols)))
    return rows


def read_download_zip(data):
    """公表サイトの ZIP(全件・差分)の中の CSV を全部読んで1つの文字にする。署名のファイル(.asc)は読まない"""
    texts = []
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for n in sorted(z.namelist()):
            if n.lower().endswith(".csv"):
                texts.append(z.read(n).decode("utf-8-sig"))
    if not texts:
        raise ValueError("ZIP の中に CSV がありません(CSV 形式のファイルを選んでください)")
    return "\n".join(t.rstrip("\n") for t in texts) + "\n"


def corporate_check_digit(base12):
    """法人番号の検査用数字(下12桁から)。JP Invoice Check と同じ計算。"""
    digits = [int(c) for c in base12][::-1]
    s = sum(d * (1 if i % 2 == 0 else 2) for i, d in enumerate(digits))
    return 9 - s % 9


# Excel で崩れた登録番号(0.3.13)。T の無い13桁の番号を Excel で開くと数値として扱われ、CSV に保存し直すと
# 「1.23457E+12」(指数の形・下の桁が失われる)や「1234567890123.0」(小数の形)になる。前の版はどちらも
# 「T+13桁の数字です」の形の誤りとだけ出し、なぜ崩れたか・どう直すかが分からなかった。小数の形と、13桁が
# 全部残っている指数の形は番号に戻し、桁が失われた指数の形は理由と直し方を出す(番号を推し量って埋めない)
EXCEL_EXP_NOTE = ("Excel が登録番号を数値として扱い、指数の形(1.23457E+12 など)に変えたため下の桁が失われています。"
                  "会計ソフトから書き出し直すか、Excel で列を「文字列」にしてから番号を入れ直してください"
                  "(番号の頭に T を付けておくと崩れません)")
_EXCEL_EXP = re.compile(r"T?([0-9])(?:[.,]([0-9]*))?E\+?([0-9]{1,3})", re.I)
_EXCEL_DEC = re.compile(r"(T?[0-9]{13})[.,]0+")
_EXCEL_COMMA = re.compile(r"T?[0-9]{1,3}(?:,[0-9]{3})+")


def is_excel_damaged(value):
    """登録番号の欄が Excel の指数の形で、番号に戻せないか(0.3.13)"""
    if value is None:
        return False
    n = re.sub(r"\s", "", unicodedata.normalize("NFKC", str(value)))
    return bool(_EXCEL_EXP.fullmatch(n)) and normalize_regno(value)[0] is None


def _from_excel(n):
    """Excel の小数の形・桁区切りの形・指数の形を番号に戻す。返り値 (戻した13桁 or None, 注意 or None)"""
    m = _EXCEL_DEC.fullmatch(n)
    if m:
        return m.group(1), "Excel の小数の形(末尾の .0)を除きました"
    if _EXCEL_COMMA.fullmatch(n) and len(n.replace(",", "").lstrip("T")) == 13:
        return n.replace(",", ""), "Excel の桁区切りのカンマを除きました"
    m = _EXCEL_EXP.fullmatch(n)
    if m and int(m.group(3)) == 12:
        raw = m.group(1) + (m.group(2) or "")
        if len(raw) > 13 and not raw[13:].strip("0"):
            raw = raw[:13]
        if len(raw) == 13:
            return raw, None
    return None, None


def normalize_regno(value):
    """'T' + 13桁に整える。返り値 (整えた番号 or None, 注意の一覧)。"""
    notes = []
    if value is None or str(value).strip() == "":
        return None, ["登録番号がありません"]
    n = unicodedata.normalize("NFKC", str(value))
    n = re.sub(r"[\s\-‐−ー―]", "", n)
    if n[:1] == "t":
        n = "T" + n[1:]
    if _EXCEL_DEC.fullmatch(n) or _EXCEL_EXP.fullmatch(n) or _EXCEL_COMMA.fullmatch(n):
        back, note = _from_excel(n)
        m = _EXCEL_EXP.fullmatch(n)
        if back is None and m:
            return None, [f"{EXCEL_EXP_NOTE}(入力: {value})"]
        if back is None:
            return None, [f"登録番号は「T+13桁の数字」です(入力: {value})"]
        if note is None:
            note = f"Excel の指数の形({value})から 13桁を戻しました。会計ソフトの番号と同じか一度だけ確かめてください"
        notes.append(note)
        n = back if back.startswith("T") else "T" + back
    if re.fullmatch(r"[0-9]{13}", n):
        n = "T" + n
        notes.append("先頭の T を補いました")
    if not re.fullmatch(r"T[0-9]{13}", n):
        return None, [f"登録番号は「T+13桁の数字」です(入力: {value})"]
    if n != str(value) and not notes:
        notes.append(f"{n} に整えました")
    if int(n[1]) != corporate_check_digit(n[2:]):
        notes.append("法人番号の検査用数字と合いません(法人なら番号の誤り。個人事業者の番号はこの検査の対象外)")
    return n, notes


def _norm_name(s):
    s = unicodedata.normalize("NFKC", s or "")
    s = re.sub(r"[\s・.,、。]", "", s)
    for a, b in (("(株)", "株式会社"), ("(有)", "有限会社"), ("(同)", "合同会社"), ("(合)", "合同会社"),
                 ("㈱", "株式会社"), ("㈲", "有限会社")):
        s = s.replace(a, b)
    return s


# 法人の種類(0.3.11)。会計ソフトの取引先の名前は「見本商事」「(株)見本商事」「見本商事(株)」のように法人の種類を
# 省いたり前後を入れ替えたりして入っていることが多い。公表の名称「見本商事株式会社」とだけ比べると、正しい番号でも
# 毎回「名前と違います」の要確認になり、見張りの知らせが雑音になる。名前の頭と終わりの法人の種類だけを除いて比べる
# (名前の途中の語は除かない)。長い語から先に除く(「医療法人社団」を「医療法人」より先に)
LEGAL_FORMS = sorted({
    "株式会社", "有限会社", "合同会社", "合資会社", "合名会社", "一般社団法人", "一般財団法人", "公益社団法人", "公益財団法人",
    "特定非営利活動法人", "npo法人", "医療法人社団", "医療法人財団", "医療法人", "社会福祉法人", "学校法人", "宗教法人",
    "税理士法人", "弁護士法人", "司法書士法人", "行政書士法人", "社会保険労務士法人", "監査法人", "農事組合法人",
    "(資)", "(名)", "(一社)", "(一財)", "(公社)", "(公財)", "(特非)", "(医)", "(福)", "(学)", "(宗)", "(税)", "(社)", "(財)",
}, key=lambda f: (-len(f), f))


def _core_name(s):
    """名前の頭と終わりの法人の種類を除いた芯(0.3.11)。法人の種類しか無い名前は空を返す"""
    n = _norm_name(s).lower()
    changed = True
    while changed and n:
        changed = False
        for f in LEGAL_FORMS:
            if len(n) > len(f) and n.startswith(f):
                n, changed = n[len(f):], True
                break
            if len(n) > len(f) and n.endswith(f):
                n, changed = n[:-len(f)], True
                break
    return "" if n in LEGAL_FORMS else n


def _same_key(s):
    """一覧の中・前回と今回で同じ取引先かを見る鍵。法人の種類の書き方だけの違いは同じ(0.3.11)"""
    return _core_name(s) or _norm_name(s)


# 敬称と、屋号・氏名を並べるときの区切り(0.3.12)。会計ソフトの取引先の名前は「見本商事株式会社 御中」「山田太郎様」の
# ように敬称つきで入っていたり、個人事業者を「山田工務店(山田太郎)」「山田工務店 山田太郎」のように屋号と氏名を並べて
# 入れていたりする。前の版はこれを名前の食い違い(要確認)にしていた。敬称は名前の終わりだけを除き、名前そのものは
# 書き換えない(「焼肉御殿」の「殿」を除かないよう、比べる時だけ・合わなければ元の名前で判定する)
HONORIFICS = ("御中", "さま", "様", "殿")
_SEPARATORS = re.compile(r"[()\[\]{}「」『』【】〔〕<>/|\\]")


def _without_honorific(n):
    for h in HONORIFICS:
        if len(n) > len(h) and n.endswith(h):
            return n[:-len(h)]
    return n


def _parts(name):
    """屋号と氏名を並べた名前を部分に分ける。かっこ・スラッシュで分け、空の部分は捨てる"""
    n = _without_honorific(_norm_name(name))
    return [x for x in _SEPARATORS.split(n) if x]


def _combined_hit(name, pub, others):
    """名前が 公表の名称・屋号・通称 を並べた物(順は問わない・区切りはかっこ・スラッシュ・空白)か、敬称を除くと
    どれかと一致するかを見る(0.3.12)。返り値: (説明, 確かめた全部か) または None"""
    vals = [("名称", pub)] if pub else []
    vals += others
    if not vals:
        return None
    keys = {}
    for lbl, v in vals:
        ks = [_norm_name(v), _core_name(v)]
        for i, k in enumerate(ks):
            if k and not (i == 1 and k == ks[0]):
                keys.setdefault(_SEPARATORS.sub("", k), (lbl, v))
    flat = "".join(_parts(name))
    mine = _without_honorific(_norm_name(name))
    if mine != _norm_name(name):
        for k in (_norm_name(mine), _core_name(mine)):
            if k and _SEPARATORS.sub("", k) in keys:
                lbl, v = keys[_SEPARATORS.sub("", k)]
                return f"敬称(様・御中など)を除くと公表の{lbl}「{v}」と一致しました", True
    # 2つを並べた名前(「山田工務店山田太郎」「山田太郎(山田工務店)」)
    items = list(keys.items())
    for ka, (la, va) in items:
        for kb, (lb, vb) in items:
            if la != lb and flat == ka + kb:
                return f"公表の{la}「{va}」と{lb}「{vb}」を並べた名前と一致しました", True
    # 公表データに氏名が無い個人事業者で、かっこの外か中が屋号・通称と合う(氏名の部分は確かめられない)
    parts = _parts(name)
    if not pub and len(parts) >= 2:
        for x in parts:
            if x in keys:
                lbl, v = keys[x]
                return (f"公表の{lbl}「{v}」と一致しました(かっこの中・外のもう片方は公表データに氏名が無いため"
                        "確かめていません)"), True
    return None


def _get(rec, keys):
    for k in keys:
        if k in rec and rec[k] not in (None, ""):
            return rec[k]
    return ""


# 和暦の元年(西暦では「元年-1」を足す)。R8 = 2018+8 = 2026
_ERA = {"令和": 2018, "R": 2018, "平成": 1988, "H": 1988, "昭和": 1925, "S": 1925}


def _to_date(s):
    """「2026-11-01」「2026/11/1」「20261101」「2026年11月1日」「令和8年11月1日」「R8.11.1」を日付に。読めなければ None"""
    s = unicodedata.normalize("NFKC", str(s or "")).strip().upper().replace("元年", "1年")
    if not s:
        return None
    y = None
    m = re.fullmatch(r"([0-9]{4})(?:[-/.]|年)?([0-9]{1,2})(?:[-/.]|月)?([0-9]{1,2})日?", s, re.ASCII)
    if m:
        y, mo, d = int(m[1]), int(m[2]), int(m[3])
    else:
        m = re.fullmatch(r"(令和|平成|昭和|R|H|S)\s*([0-9]{1,2})(?:[-/.]|年)([0-9]{1,2})(?:[-/.]|月)([0-9]{1,2})日?", s, re.ASCII)
        if m:
            y, mo, d = _ERA[m[1]] + int(m[2]), int(m[3]), int(m[4])
    if y is None:
        return None
    try:
        return date(y, mo, d)
    except ValueError:
        return None


def _utf16_kind(data):
    """UTF-16 の文字か(Excel の「Unicode テキスト」で保存した一覧は BOM つきの UTF-16LE・タブ区切り)。0.3.16"""
    if data[:2] == b"\xff\xfe":
        return "utf-16"
    if data[:2] == b"\xfe\xff":
        return "utf-16"
    head = data[:200]
    head = head[:len(head) // 2 * 2]
    # UTF-8・Shift_JIS の文字には 0 のバイトが無い。BOM なしでも、タブ・改行・英数字の上の桁の 0 が片側に多く並べば UTF-16
    odd, even = head[1::2].count(0), head[0::2].count(0)
    # (「一」U+4E00 のように下の桁が 0 の漢字もあるので、多い側で決める)
    if odd and odd >= 2 * even:
        return "utf-16-le"
    if even and even >= 2 * odd:
        return "utf-16-be"
    return None


def decode_text(data):
    """ファイルの中身(bytes)を文字に。UTF-16(Excel の「Unicode テキスト」・0.3.16)、UTF-8(BOMつきも)、
    読めなければ ExcelのCSVの Shift_JIS(cp932)で読む"""
    if isinstance(data, str):
        return data
    kind = _utf16_kind(bytes(data[:200]))
    if kind:
        try:
            return data.decode(kind).lstrip("\ufeff")
        except UnicodeDecodeError:
            pass
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp932")


def _record(raw):
    num, _ = normalize_regno(_get(raw, _NUM_KEYS))
    if not num:
        return None
    r = {"number": num}
    for k, keys in _KEYMAP.items():
        r[k] = str(_get(raw, keys)).strip()
    return r


def load_public_records(data):
    """公表データを読む。ダウンロードの CSV(見出しなし・24列)とその ZIP、dict(Web-API の {"announcement": [...]})、
    list、JSON の文字列、見出し行つき CSV の文字列。

    返り値: {登録番号: [記録, ...]}(同じ番号の履歴を全部)。1件も読めなければ ValueError(黙って0件で「問題なし」にしない)
    """
    rows = None
    if isinstance(data, (bytes, bytearray)):
        data = read_download_zip(bytes(data)) if bytes(data[:2]) == b"PK" else decode_text(bytes(data))
    if isinstance(data, str):
        t = data.lstrip("﻿").strip()
        if t[:1] in "[{":
            data = json.loads(t)
        elif _DL_ROW.match(t):
            rows = _download_rows(t)
        else:
            reader = csv.DictReader(io.StringIO(t))
            heads = set(reader.fieldnames or [])
            if not heads & set(_NUM_KEYS):
                raise ValueError("公表データの CSV の形が分かりません(1行目に「登録番号」の見出しも、ダウンロードの CSV の形もありません)")
            rows = list(reader)
    if rows is None:
        if isinstance(data, dict):
            rows = data.get("announcement") or data.get("announcements") or data.get("records") or []
        elif isinstance(data, list):
            rows = data
        else:
            raise ValueError("公表データの形が分かりません")
    out = {}
    for raw in rows:
        if not isinstance(raw, dict):
            continue
        r = _record(raw)
        if r:
            out.setdefault(r["number"], []).append(r)
    if not out:
        raise ValueError("公表データから登録番号を1件も読めませんでした。ファイルの中身と形を確かめてください")
    return out


# 取引先の番号だけを読む(0.3.20)。全件データは法人の5ファイル+個人などのファイルで数百万行あり、前の版は全部を
# 1つの文字にしてから全行を記録(dict)にしていたので、ふつうのパソコンではメモリが足りず止まる恐れがあった。
# 取引先の一覧で使う番号(登録番号の欄と T+法人番号)の行だけを記録にし、ほかの行は日付(データの新しさ)だけを見て捨てる。
# 判定の答えは全部を読んだときと同じ(判定は取引先の番号の記録しか使わない)
_ISO_DAY = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


def partner_numbers(partners):
    """取引先の一覧で照らす登録番号の集まり(登録番号の欄を整えた番号と、法人番号の列から作る T+法人番号)。0.3.20"""
    keep = set()
    for p in partners or []:
        n, _ = normalize_regno(p.get("registration_number"))
        if n:
            keep.add(n)
        c, _ = corporate_number(p.get("corporate_number"))
        if c:
            keep.add("T" + c)
    return keep


def _row_day(cols):
    """ダウンロードの1行の日付(data_as_of と同じ決まり: 更新年月日、無ければ登録・取消・失効の日の新しい方)。YYYY-MM-DD の文字か ''"""
    u = cols[8].strip()
    if u:
        if _ISO_DAY.fullmatch(u):
            return u
        d = _to_date(u)
        if d:
            return d.isoformat()
    best = ""
    for i in (7, 9, 10):
        v = cols[i].strip()
        if not v:
            continue
        if not _ISO_DAY.fullmatch(v):
            d = _to_date(v)
            v = d.isoformat() if d else ""
        if v > best:
            best = v
    return best


def _scan_rows(lines, keep, out, stats, where=""):
    """見出しの無いダウンロード CSV を1行ずつ読み、keep の番号の行だけを記録にする。列の数が違う行があれば止める"""
    for i, cols in enumerate(csv.reader(lines), 1):
        if not cols or not any(c.strip() for c in cols):
            continue
        if len(cols) != len(DOWNLOAD_COLUMNS):
            raise ValueError(f"ダウンロードの CSV {where}の {i}行目が {len(cols)}列です(24列のはず)。国税庁のファイルの形が変わった可能性があります")
        stats["rows"] += 1
        day = _row_day(cols)
        if day > stats["as_of"]:
            stats["as_of"] = day
        n = cols[1].strip()
        if not (len(n) == 14 and n[0] == "T" and n[1:].isdigit()):
            n, _ = normalize_regno(n)
        if n and n in keep:
            r = _record(dict(zip(DOWNLOAD_COLUMNS, cols)))
            if r:
                out.setdefault(r["number"], []).append(r)
                stats["kept"] += 1


def load_public_file(path, keep=None, stats=None):
    """公表データのファイル(ZIP・CSV・JSON)を読む。keep(登録番号の集まり)を渡すと、その番号の記録だけを残す(0.3.20)。
    ダウンロードの ZIP は中の CSV を1行ずつ読むので、全件データ(数百万行)でもメモリをほとんど使わない。
    stats(dict)を渡すと {"rows": 読んだ行, "kept": 残した記録, "as_of": 捨てた行も含めた一番新しい日付} を足していく。
    返り値は load_public_records と同じ形。取引先の番号が1件も無くても、データが読めていれば空の dict(止めない)"""
    if stats is None:
        stats = {}
    for k, v in (("rows", 0), ("kept", 0), ("as_of", "")):
        stats.setdefault(k, v)
    path = str(path)
    if keep is None:
        recs = load_public_records(_read_bytes(path))
        stats["rows"] += sum(len(v) for v in recs.values())
        stats["kept"] += sum(len(v) for v in recs.values())
        day = data_as_of(recs)
        if day > stats["as_of"]:
            stats["as_of"] = day
        return recs
    out = {}
    with open(path, "rb") as f:
        head = f.read(2)
    if head == b"PK":
        with zipfile.ZipFile(path) as z:
            names = [n for n in sorted(z.namelist()) if n.lower().endswith(".csv")]
            if not names:
                raise ValueError("ZIP の中に CSV がありません(CSV 形式のファイルを選んでください)")
            with z.open(names[0]) as m:
                first = io.TextIOWrapper(m, encoding="utf-8-sig", newline="").readline()
            if not _DL_ROW.match(first.lstrip("\ufeff")):
                # ダウンロードの形でない ZIP(見出しつき CSV など)は前の版と同じ読み方で読んでから絞る
                return _keep_only(load_public_records(_read_bytes(path)), keep, stats)
            before = stats["rows"]
            for n in names:
                with z.open(n) as m:
                    _scan_rows(io.TextIOWrapper(m, encoding="utf-8-sig", newline=""), keep, out, stats, where=f"({n})")
            if stats["rows"] == before:
                raise ValueError("公表データから登録番号を1件も読めませんでした。ファイルの中身と形を確かめてください")
            return out
    text = decode_text(_read_bytes(path))
    t = text.lstrip("\ufeff").strip()
    if _DL_ROW.match(t):
        before = stats["rows"]
        _scan_rows(io.StringIO(t), keep, out, stats)
        if stats["rows"] == before:
            raise ValueError("公表データから登録番号を1件も読めませんでした。ファイルの中身と形を確かめてください")
        return out
    return _keep_only(load_public_records(text), keep, stats)


def _read_bytes(path):
    with open(path, "rb") as f:
        return f.read()


def _keep_only(recs, keep, stats):
    stats["rows"] += sum(len(v) for v in recs.values())
    day = data_as_of(recs)
    if day > stats["as_of"]:
        stats["as_of"] = day
    out = {n: v for n, v in recs.items() if n in keep}
    stats["kept"] += sum(len(v) for v in out.values())
    return out


def merge_records(*parts):
    """全件データの上に差分データを重ねる(古い順に渡す)。同じ番号の記録は履歴として全部残し、
    判定では最新(最新履歴=1・更新年月日の新しいもの)を使う"""
    out = {}
    for part in parts:
        for num, recs in (part or {}).items():
            out.setdefault(num, []).extend(recs)
    return out


def count_records(records):
    """読めた登録番号の数と記録の数(画面と記録に出す)"""
    return {"numbers": len(records), "records": sum(len(v) for v in records.values())}


def data_as_of(records):
    """公表データの新しさ: 読めた記録の中で一番新しい更新年月日(無ければ登録・取消・失効の日)。
    毎日の差分を重ねていれば、ほぼ最後に取れた差分の日になる。読めなければ ""。"""
    best = None
    for recs in (records or {}).values():
        for r in recs:
            d = _to_date(r.get("updateDate")) or max(
                (x for x in (_to_date(r.get(k)) for k in ("registrationDate", "disposalDate", "expireDate")) if x), default=None)
            if d and (best is None or d > best):
                best = d
    return best.isoformat() if best else ""


_FILE_DAY = re.compile(r"(?<![0-9])(20[0-9]{2})(0[1-9]|1[0-2])(0[1-9]|[12][0-9]|3[01])(?![0-9])")


def date_in_name(name):
    """ファイル名の中の日付(公表サイトのファイルは diff_20261112.zip・h_all_20261101_csv_005.zip の形)。無ければ None"""
    found = [date(int(y), int(m), int(d)) for y, m, d in _FILE_DAY.findall(str(name)) if _to_date(f"{y}-{m}-{d}")]
    return max(found) if found else None


def freshness(records, on=None, max_age=7, names=(), as_of=""):
    """公表データが古すぎないか(差分の取得が止まると、見張りは「変化なし」と言い続けてしまう)。
    データの日付 = 記録の一番新しい更新年月日と、ファイル名の日付(diff_20261112.zip など)の新しい方。
    返り値: {"data_as_of", "age_days", "max_age", "stale"}。max_age が 0 か None なら stale は常に False。
    日付の分からないデータは stale にしない(age_days は None)"""
    on = on or date.today()
    if isinstance(on, str):
        on = _to_date(on) or date.today()
    # as_of: 取引先の番号だけを読んだとき(0.3.20)、捨てた行も含めた一番新しい日付(load_public_file の stats["as_of"])
    days = [d for d in [_to_date(data_as_of(records)), _to_date(as_of)] + [date_in_name(n) for n in names] if d]
    as_of = max(days).isoformat() if days else ""
    age = (on - _to_date(as_of)).days if as_of else None
    # 0.3.28: 国税庁は年末年始(12月29日〜1月3日)に差分を出さない(公表サイトのダウンロードの説明)。12/25 の差分のまま
    # 1/3 を迎えても止まったのではないので、その日数は古さに数えない(数えると毎年の正月に「取得が止まった」と誤って知らせる)
    hol = year_end_days(_to_date(as_of), on) if as_of else 0
    stale = bool(max_age) and age is not None and age - hol > max_age
    return {"data_as_of": as_of, "age_days": age, "max_age": max_age or 0, "stale": stale, "year_end_days": hol}


def year_end_days(since, until):
    """since の翌日から until までのうち、国税庁が公表データを出さない年末年始(12月29日〜1月3日)の日数"""
    if not since or not until or until <= since:
        return 0
    n, d = 0, since + timedelta(days=1)
    while d <= until:
        if (d.month == 12 and d.day >= 29) or (d.month == 1 and d.day <= 3):
            n += 1
        d += timedelta(days=1)
    return n


def _pick(records):
    """最新の記録を1つ選ぶ(latest=1 を優先、次に更新年月日の新しいもの。同じなら後から重ねた記録)。"""
    def key(ir):
        i, r = ir
        return (r.get("latest") == "1", _to_date(r.get("updateDate")) or date.min, i)
    return max(enumerate(records), key=key)[1]


def _periods(records):
    """登録の期間ごとに1つの記録にまとめる(0.3.18)。同じ登録年月日の記録は同じ登録の期間の古い版・新しい版
    (全件データの上に重ねた差分の取消・失効、Web-API の履歴の名称の変更 など)なので、その中の最新(_pick)だけを残す。
    登録年月日の違う記録は再登録の別の期間として残す。前の版は古い版の記録も期間として見たので、
    全件データ+差分で取消になった取引先の、取消の日より後の取引日を「登録中」と答えていた"""
    groups, order = {}, []
    for r in records:
        k = _to_date(r.get("registrationDate"))
        k = k.isoformat() if k else ("", id(r))
        if k not in groups:
            groups[k] = []
            order.append(k)
        groups[k].append(r)
    return [_pick(groups[k]) for k in order]


def status_on(rec, on):
    """1件の記録の、ある日(on)の状態。

    日付が無くて決められないときは「登録中」にせず no_date(要確認)にする:
    登録日が空・処理区分が取消(04)なのに取消日が空・失効(03)なのに失効日が空。
    """
    if rec.get("process") == "99":
        return "deleted"
    reg = _to_date(rec.get("registrationDate"))
    dis = _to_date(rec.get("disposalDate"))
    exp = _to_date(rec.get("expireDate"))
    if (rec.get("process") == "04" and not dis) or (rec.get("process") == "03" and not exp):
        return "no_date"
    if dis and dis <= on:
        return "revoked"
    if exp and exp <= on:
        return "expired"
    if not reg:
        return "no_date"
    if reg > on:
        return "not_yet"
    return "registered"


def _choose(records, day, by_date):
    """判定に使う記録を選ぶ。取引日があり履歴が複数なら、その日に登録中だった期間の記録を優先する(再登録した事業者)。"""
    if by_date and len(records) > 1:
        records = _periods(records)
    if by_date and len(records) > 1:
        hits = [r for r in records if status_on(r, day) == "registered"]
        if hits:
            return _pick(hits)
        # どの期間にも入らない日は、その日より前に始まった一番新しい期間(取消・失効した前の登録)で判定する
        before = [r for r in records if _to_date(r.get("registrationDate")) and _to_date(r.get("registrationDate")) <= day]
        if before:
            return max(before, key=lambda r: _to_date(r.get("registrationDate")))
    return _pick(records)


# 取引先の一覧の見出し(0.3.4)。まず決まった名前の列を探し、無ければ会計ソフトや Excel の書き出しによくある言葉を含む列を使う
_P_EXACT = {"name": ("名前", "取引先名", "取引先", "name"),
            "number": ("登録番号", "registration_number", "number", "T番号"),
            "date": ("取引日", "date"),
            "corp": ("法人番号", "corporate_number"),
            "amount": ("金額", "amount")}
_P_WORDS = {"name": ("正式名称", "取引先名", "得意先名", "仕入先名", "支払先名", "会社名", "事業者名", "名称", "氏名", "屋号",
                     "取引先", "得意先", "仕入先", "支払先", "名前"),
            "number": ("登録番号", "インボイス", "適格", "T番号"),
            "date": ("取引日", "取引年月日"),
            "corp": ("法人番号",),
            # 取引の金額(0.3.23・任意)。登録の無い日の取引を経過措置の割合ごとに合計する
            "amount": ("金額", "支払額", "仕入額", "請求額", "取引額")}
# 言葉を含んでいても、その役の列ではないもの(読み仮名・担当者・登録の有無や日付 など)
_P_SKIP = {"name": ("カナ", "かな", "フリガナ", "ふりがな", "ヨミ", "よみ", "読み", "担当", "部署", "略称", "コード", "番号", "住所",
                    "メール", "電話", "日"),
           "number": ("日", "有無", "状態", "区分", "確認", "名", "法人番号"),
           "date": (),
           "corp": ("有無", "確認", "日", "区分"),
           "amount": ("税額", "消費税", "率", "区分", "番号", "日", "単価")}
_HEADER_SCAN = 10

# 経過措置(0.3.7): 登録のない相手(免税事業者など)からの仕入れの控除の割合。割合は課税仕入れの時期(商品は引渡しの日・
# 役務は全部が完了した日)で決まり、請求書の日付や支払日ではない。国税庁のお知らせ(令和8年9月)とインボイスQ&A 問113-3 で確かめた
TRANSITIONAL = (("2023-10-01", "2026-09-30", 80), ("2026-10-01", "2028-09-30", 70),
                ("2028-10-01", "2030-09-30", 50), ("2030-10-01", "2031-09-30", 30))
TRANSITIONAL_END = "2031-09-30"
NO_INVOICE = {"revoked", "expired", "not_yet"}  # 取引日の時点で登録が無かったと公表データから分かる状態


def transitional_rate(day):
    """取引日(課税仕入れの日)の経過措置の割合。制度の前(2023-10-01 より前)は None、経過措置の後は 0。"""
    s = day.isoformat() if hasattr(day, "isoformat") else str(day)
    if s < TRANSITIONAL[0][0]:
        return None
    for a, b, r in TRANSITIONAL:
        if a <= s <= b:
            return {"rate": r, "from": a, "to": b}
    return {"rate": 0, "from": "", "to": ""}


def transitional_note(dr):
    if dr["rate"]:
        return (f"この取引日が課税仕入れの日(商品は引渡し・役務は完了の日。請求書の日付や支払日ではない)なら、"
                f"登録のない相手からの仕入れの控除は経過措置で {dr['rate']}%({dr['from']}〜{dr['to']}。"
                "帳簿への記載などの条件あり・国税庁 インボイスQ&A 問113-3)")
    return (f"この取引日が課税仕入れの日なら、経過措置は {TRANSITIONAL_END} で終わっており、"
            "登録のない相手からの仕入れは控除できません(国税庁のお知らせ)")  # 表題の行が上にある書き出しのため、見出しの行を探す行数


def _partner_columns(heads):
    """見出しの並びから、名前・登録番号・取引日の列の位置を決める。見つからない役は入れない。"""
    heads = [unicodedata.normalize("NFKC", (h or "")).strip().lstrip("\ufeff") for h in heads]
    cols, used = {}, set()
    for role in ("number", "name", "date", "corp", "amount"):
        idx = next((heads.index(k) for k in _P_EXACT[role] if k in heads and heads.index(k) not in used), None)
        if idx is None:
            for w in _P_WORDS[role]:
                idx = next((i for i, h in enumerate(heads) if i not in used and w in h
                            and not any(x in h for x in _P_SKIP[role])), None)
                if idx is not None:
                    break
        if idx is not None:
            cols[role] = idx
            used.add(idx)
    return cols, heads


def read_partners_csv(text):
    """取引先の一覧(CSV)を読み、{"partners": [...], "columns": {役: 見出し}, "header_line": 見出しの行} を返す。
    見出しは「名前/取引先名/name」「登録番号/registration_number」「取引日/date」(取引日は任意)。
    会計ソフトの書き出し(「得意先名」「インボイス登録番号」「適格請求書発行事業者登録番号」など)と、
    上に表題の行がある Excel の CSV も読む。名前の列も登録番号の列も無いときは ValueError。"""
    if isinstance(text, (bytes, bytearray)):
        if is_xlsx(text):
            return read_partners_file(text)
        text = decode_text(text)
    text = text.lstrip("\ufeff")
    delim = ","
    rows, hi, cols, heads = _find_header(text, ",")
    if hi is None and "\t" in text:
        # タブ区切り(Excel の「Unicode テキスト」「テキスト(タブ区切り)」・会計ソフトの TSV の書き出し。0.3.16)
        t_rows, t_hi, t_cols, t_heads = _find_header(text, "\t")
        c_first = next((r for r in rows if any((v or "").strip() for v in r)), [])
        t_first = next((r for r in t_rows if any((v or "").strip() for v in r)), [])
        if t_hi is not None or (len(c_first) <= 1 and len(t_first) > 1):  # 見出しが無くても、タブで列に分かれるならタブ区切り
            delim, rows, hi, cols, heads = "\t", t_rows, t_hi, t_cols, t_heads
    filled = [i for i, r in enumerate(rows) if any((v or "").strip() for v in r)]
    if hi is None:
        if not filled:
            return {"partners": [], "columns": {}, "header_line": None}
        first = filled[0]
        cols, heads = _partner_columns(rows[first])
        if "name" not in cols:
            shown = "、".join(h for h in heads if h) or "(空)"
            raise ValueError(f"取引先の CSV に名前と登録番号の列が見つかりません(見出し: {shown})。"
                             "1行目を「名前,登録番号,取引日」にするか、列の名前に「登録番号」を含めてください")
        hi = first
    out = []
    reader = csv.reader(io.StringIO(text), delimiter=delim)
    for n, r in enumerate(reader):
        if n <= hi:
            continue
        v = {role: (r[i].strip() if i < len(r) else "") for role, i in cols.items()}
        nm, no, dy = v.get("name", ""), v.get("number", ""), v.get("date", "")
        if not (nm or no):
            continue
        p = {"name": nm, "registration_number": no, "date": dy}
        if v.get("corp"):
            p["corporate_number"] = v["corp"]
        if "amount" in cols:
            p["amount"] = v.get("amount", "")
        if any((x or "").strip() for x in r[len(heads):]):
            tip = "" if delim == "\t" else "(名前にカンマがあるなら \"\" で囲んでください)"
            p["notes"] = [f"{reader.line_num}行目は見出しより列が多いので、余った列は使っていません{tip}"]
        out.append(p)
    info = {"partners": out, "columns": {role: heads[i] for role, i in cols.items()}, "header_line": hi + 1}
    if delim == "\t":
        info["delimiter"] = "tab"
    return info


def _find_header(text, delim):
    """区切り文字 delim で読み、見出しの行(10行目まで)を探す。(行の並び, 見出しの位置 or None, 列, 見出し)"""
    rows = list(csv.reader(io.StringIO(text), delimiter=delim))
    filled = [i for i, r in enumerate(rows) if any((v or "").strip() for v in r)]  # 空の行は数えない(画面の版と同じ)
    for i in filled[:_HEADER_SCAN]:
        c, h = _partner_columns(rows[i])
        if "number" in c or ("corp" in c and "name" in c):  # 登録番号の列が無くても、法人番号の列があれば見出し(0.3.15)
            return rows, i, c, h
    return rows, None, {}, []


# ---- Excel のまま(.xlsx)の取引先の一覧(0.3.14) ----
# 会計ソフトの書き出しを Excel で開いて .xlsx で保存した物を、CSV に直さずに読む。標準ライブラリ(zipfile と xml)だけ。
# .xlsx の中の数値は 15桁まで そのまま入っているので、画面で「9.23457E+12」と見えていた番号も13桁で戻せる。
_XLSX_MAX = 50 * 1024 * 1024  # 展開後の大きさの上限(壊れた・大きすぎるファイルで止まらないため)
_XLSX_DATE_IDS = set(range(14, 23)) | set(range(27, 37)) | set(range(50, 59))  # 組み込みの日付の書式(日本語の和暦の書式を含む)
XLSX_OLD_NOTE = ("古い Excel の形(.xls)か、パスワードのかかった Excel のファイルは読めません。"
                 "Excel で「名前を付けて保存」→「Excel ブック(.xlsx)」か「CSV UTF-8」で保存し直してください")


def _local(tag):
    return tag.rsplit("}", 1)[-1]


def _ooxml_text(s):
    """OOXML の _x000D_ のような書き方を文字に戻す"""
    return re.sub(r"_x([0-9A-Fa-f]{4})_", lambda m: chr(int(m.group(1), 16)), s or "")


def _xml_children(el, name):
    return [c for c in el if _local(c.tag) == name]


def _si_text(si):
    """共有文字列1つ分の文字。ふりがな(rPh)は除く"""
    out = []

    def walk(e):
        for c in e:
            n = _local(c.tag)
            if n == "rPh" or n == "phoneticPr":
                continue
            if n == "t":
                out.append(c.text or "")
            else:
                walk(c)
    walk(si)
    return _ooxml_text("".join(out))


def _date_format(code):
    """独自の書式が日付か(引用の文字と [ ] の中を除いて y・d・e・g、または h・s の無い m)"""
    c = re.sub(r'"[^"]*"|\[[^\]]*\]|\\.', "", code or "").lower()
    if any(x in c for x in "ydeg"):
        return True
    return "m" in c and "h" not in c and "s" not in c


def _col_index(ref):
    m = re.match(r"([A-Za-z]+)", ref or "")
    if not m:
        return None
    n = 0
    for ch in m.group(1).upper():
        n = n * 26 + (ord(ch) - 64)
    return n - 1


def _number_text(v, as_date, base):
    """数値の升を文字に。日付の書式なら YYYY-MM-DD、整数なら指数を使わず全部の桁"""
    from datetime import timedelta
    from decimal import Decimal, InvalidOperation
    try:
        d = Decimal(v.strip())
    except (InvalidOperation, AttributeError):
        return v or ""
    if as_date and 0 < d < 2958466:
        return (base + timedelta(days=int(d))).isoformat()
    if d == d.to_integral_value():
        return str(int(d))
    return format(d.normalize(), "f")


def read_xlsx_rows(data):
    """.xlsx の最初の(隠れていない)シートを、行の並び(各行は文字の並び)にする。
    返り値 {"rows": [[...], ...], "sheet": シートの名前, "sheets": シートの数}。読めなければ ValueError"""
    import posixpath
    import xml.etree.ElementTree as ET
    from datetime import date as _d
    if data[:4] == b"\xd0\xcf\x11\xe0":
        raise ValueError(XLSX_OLD_NOTE)
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise ValueError("Excel のファイル(.xlsx)として読めません(壊れているか、別の形のファイルです)")
    with z:
        names = set(z.namelist())

        def read(n):
            info = z.getinfo(n)
            if info.file_size > _XLSX_MAX:
                raise ValueError(f"Excel のファイルの中身が大きすぎます({n})。CSV で保存し直してください")
            return ET.fromstring(z.read(n))
        if "xl/workbook.xml" not in names:
            raise ValueError("Excel のファイル(.xlsx)として読めません(xl/workbook.xml がありません)")
        wb = read("xl/workbook.xml")
        base = _d(1899, 12, 30)
        for e in wb.iter():
            if _local(e.tag) == "workbookPr" and e.get("date1904") in ("1", "true"):
                base = _d(1904, 1, 1)
        sheets = [e for e in wb.iter() if _local(e.tag) == "sheet"]
        visible = [e for e in sheets if e.get("state") not in ("hidden", "veryHidden")]
        if not visible:
            raise ValueError("Excel のファイルにシートがありません")
        first = visible[0]
        rid = next((v for k, v in first.attrib.items() if _local(k) == "id"), None)
        target = None
        if "xl/_rels/workbook.xml.rels" in names:
            for r in read("xl/_rels/workbook.xml.rels"):
                if r.get("Id") == rid:
                    t = r.get("Target", "")
                    target = t.lstrip("/") if t.startswith("/") else posixpath.normpath(posixpath.join("xl", t))
        if not target or target not in names:
            target = "xl/worksheets/sheet1.xml"
            if target not in names:
                raise ValueError("Excel のファイルの最初のシートが見つかりません")
        shared = []
        if "xl/sharedStrings.xml" in names:
            shared = [_si_text(si) for si in read("xl/sharedStrings.xml") if _local(si.tag) == "si"]
        date_styles = []
        if "xl/styles.xml" in names:
            st = read("xl/styles.xml")
            custom = {}
            for e in st.iter():
                if _local(e.tag) == "numFmt":
                    custom[e.get("numFmtId")] = e.get("formatCode", "")
            for e in st:
                if _local(e.tag) == "cellXfs":
                    for xf in _xml_children(e, "xf"):
                        fid = xf.get("numFmtId", "0")
                        date_styles.append(int(fid) in _XLSX_DATE_IDS if fid.isdigit() and fid not in custom
                                           else _date_format(custom.get(fid, "")))
        ws = read(target)
        rows = {}
        nxt_row = 0
        for row in ws.iter():
            if _local(row.tag) != "row":
                continue
            ri = int(row.get("r")) - 1 if (row.get("r") or "").isdigit() else nxt_row
            nxt_row = ri + 1
            cells = {}
            nxt_col = 0
            for c in _xml_children(row, "c"):
                ci = _col_index(c.get("r"))
                if ci is None:
                    ci = nxt_col
                nxt_col = ci + 1
                t = c.get("t", "n")
                v = next((x.text or "" for x in c if _local(x.tag) == "v"), None)
                if t == "inlineStr":
                    isel = next((x for x in c if _local(x.tag) == "is"), None)
                    val = _si_text(isel) if isel is not None else ""
                elif v is None:
                    val = ""
                elif t == "s":
                    i = int(v) if v.strip().isdigit() else -1
                    val = shared[i] if 0 <= i < len(shared) else ""
                elif t == "b":
                    val = "TRUE" if v.strip() == "1" else "FALSE"
                elif t in ("str", "e"):
                    val = _ooxml_text(v)
                else:
                    s = c.get("s", "0")
                    si = int(s) if s.isdigit() else 0
                    val = _number_text(v, si < len(date_styles) and date_styles[si], base)
                cells[ci] = val
            if cells:
                rows[ri] = [cells.get(i, "") for i in range(max(cells) + 1)]
    out = [rows.get(i, []) for i in range(max(rows) + 1)] if rows else []
    return {"rows": out, "sheet": first.get("name", ""), "sheets": len(sheets)}


def is_xlsx(data):
    """中身が ZIP(.xlsx)か、古い Excel(.xls)の形か"""
    return isinstance(data, (bytes, bytearray)) and (data[:2] == b"PK" or data[:4] == b"\xd0\xcf\x11\xe0")


def read_partners_file(data):
    """取引先の一覧のファイル(bytes)を読む。.xlsx(Excel のまま)なら最初のシートを、それ以外は CSV として読む。
    返り値は read_partners_csv と同じ形。.xlsx のときは "sheet"・"sheets" も入る"""
    if not is_xlsx(data):
        return read_partners_csv(decode_text(data))
    x = read_xlsx_rows(data)
    buf = io.StringIO()
    csv.writer(buf, lineterminator="\n").writerows(x["rows"])
    info = read_partners_csv(buf.getvalue())
    info["sheet"], info["sheets"] = x["sheet"], x["sheets"]
    return info


_ROLE_JA = {"name": "名前", "number": "登録番号", "date": "取引日", "corp": "法人番号", "amount": "金額"}


def describe_columns(info):
    """read_partners_csv の結果から「どの列を使ったか」を1行に。決まった見出し(名前・登録番号・取引日)が1行目なら空。"""
    cols = info.get("columns") or {}
    std = (all(cols.get(r) == _ROLE_JA[r] for r in cols) and info.get("header_line") in (1, None)
           and "corp" not in cols)  # 法人番号の列を使うときは必ず知らせる(0.3.15)
    many = (info.get("sheets") or 0) > 1  # Excel にシートが2つ以上あれば、どのシートを読んだかは必ず知らせる
    tab = info.get("delimiter") == "tab"  # タブ区切りで読んだことは必ず知らせる(0.3.16)
    if std and not many and not tab:
        return ""
    src = (f"取引先の Excel のシート「{info.get('sheet')}」" if "sheet" in info
           else "取引先のタブ区切りの一覧" if tab else "取引先の CSV")
    if many:
        src += f"(シート {info['sheets']}つのうち最初のシート)"
    if std:
        return f"{src} を読みました"
    used = "・".join(f"{_ROLE_JA[r]}={cols[r]}" for r in ("name", "number", "date", "corp", "amount") if r in cols)
    s = f"{src} は {info.get('header_line')}行目を見出しとして、{used} の列を使いました"
    if "number" not in cols and "corp" in cols:
        s += "(登録番号の列が無いので、法人の取引先は法人番号から作った T+法人番号 で確かめます)"
    elif "number" not in cols:
        s += "(登録番号の列が無いので、全部の取引先が「番号の形が正しくない」になります)"
    elif "corp" in cols:
        s += "(登録番号の欄が空の行は法人番号から作った T+法人番号 で確かめ、法人番号と違う登録番号には印を付けます)"
    return s


def load_partners_csv(text):
    """取引先の一覧(CSV)。read_partners_csv の取引先の並びだけを返す。"""
    return read_partners_csv(text)["partners"]


NO_NUMBER_NOTE = ("登録番号の欄が空です。登録のない相手(免税事業者・一人親方など)として扱いました。"
                  "登録している相手なら、請求書の登録番号を一覧に入れてください")


def _blank(v):
    return v is None or str(v).strip() == ""


# 法人番号の列(0.3.15)。法人の登録番号は「T+法人番号」(国税庁 インボイス制度 適格請求書発行事業者の登録番号)。
# 会計ソフト・販売管理の取引先マスタには法人番号の列だけがあり、登録番号の欄が空の取引先が多い。その行を「登録のない相手」と
# して扱うと、実は登録している法人の仕入れを経過措置の割合で計算してしまう。法人番号から T+法人番号 を作って公表データと照らす。
# 登録番号も法人番号も入っている法人の行で、2つの番号が違えば写し間違いの恐れとして印を付ける
def corporate_number(value):
    """法人番号の欄を13桁の数字に整える。返り値 (13桁 or None, 使えない理由 or "")。空なら (None, "")"""
    if _blank(value):
        return None, ""
    n, notes = normalize_regno(value)
    if not n or any(x.startswith(_CHECK_DIGIT_NOTE) for x in notes):
        return None, f"法人番号「{value}」は13桁の数字でないか、検査用数字が合いません。使っていません"
    return n[1:], ""


def _corp_note(corp, num):
    return (f"登録番号の欄が空なので、法人番号 {corp} から作った {num} で確かめました(法人の登録番号は T+法人番号)。"
            "一覧の登録番号の欄にこの番号を入れてください")


def _upcoming_end(rec, on):
    """公表の記録に、判定の日(on)より後の取消・失効の日があれば (日付, "revoked"/"expired") を返す(早い方)。無ければ None"""
    ends = [(d, k) for d, k in ((_to_date(rec.get("disposalDate")), "revoked"), (_to_date(rec.get("expireDate")), "expired"))
            if d and d > on]
    if not ends:
        return None
    d, k = min(ends)
    return d.isoformat(), k


def ending_note(day, kind):
    what = STATUS_JA.get(kind, kind)
    s = (f"公表データでは {day} に{what}になります。この日以後の取引は登録のない相手からの仕入れとして扱い、"
         "その日以後の請求書の登録番号を確かめてください")
    dr = transitional_rate(_to_date(day))
    if dr and dr["rate"]:
        s += f"(この日の経過措置は {dr['rate']}%)"
    elif dr:
        s += "(この日は経過措置の後で、控除できません)"
    return s


def _ends_of(r, on=""):
    """前回の結果の「これから登録が終わる日」。0.3.8 までの結果には ends_on が無いので、登録中の行の取消・失効の日のうち
    前回の判定の日(on)より後の日から読む(版を上げた日に、前から載っていた失効の予定を「新しく公表された」と届けない)"""
    if "ends_on" in r:
        return r.get("ends_on") or ""
    if r.get("status") != "registered":
        return ""
    ds = [d for d in (r.get("disposal_date"), r.get("expire_date")) if d and str(d) > str(on or "")]
    return min(ds) if ds else ""


def _match_name(item):
    """取引先の名前を公表の名称・屋号・通称と比べる(0.3.10)。
    個人事業者は一覧に屋号(「山田工務店」)で入っていることが多く、公表の名称(氏名)とだけ比べると、正しい番号でも
    毎回「名前と違います」の要確認になっていた。屋号・通称のどれかと合えば一致とする。
    公表の名称が空(ダウンロードデータの個人事業者)で屋号・通称だけがあるときは、合わなくても要確認にしない
    (一覧に氏名で入れている人もいるため)。そのときは屋号を見せて、一度だけ目で確かめてもらう"""
    name, pub = item["name"], item["public_name"]
    others = [(lbl, v) for lbl, v in (("屋号", item.get("trade_name")), ("通称・旧姓", item.get("popular_name"))) if v]
    if not name:
        if not pub and not others:
            item["notes"].append("公表データに名称がありません(個人事業者はダウンロードデータで氏名が空)。名称は目で確かめてください")
        return
    mine = _norm_name(name)
    if pub and _norm_name(pub) == mine:
        item["name_match"] = True
        return
    hit = next(((lbl, v) for lbl, v in others if _norm_name(v) == mine), None)
    if hit:
        item["name_match"] = True
        item["notes"].append(f"公表の{hit[0]}「{hit[1]}」と一致しました")
        return
    # 法人の種類の書き方(省略・前後・略号)だけが違うなら同じ相手(0.3.11)。要確認にせず、どれと合ったかを書き添える
    core = _core_name(name)
    hit = next(((lbl, v) for lbl, v in ([("名称", pub)] if pub else []) + others if core and _core_name(v) == core), None)
    if hit:
        item["name_match"] = True
        item["notes"].append(f"公表の{hit[0]}「{hit[1]}」と、法人の種類(株式会社など)の書き方だけが違います。同じ相手として扱いました")
        return
    # 敬称つき・屋号と氏名を並べた名前(0.3.12)
    hit = _combined_hit(name, pub, others)
    if hit:
        item["name_match"] = True
        item["notes"].append(hit[0])
        return
    shown = "".join(f"・{lbl}「{v}」" for lbl, v in others)
    if pub:
        item["name_match"] = False
        item["notes"].append(f"公表の名称は「{pub}」{shown}です。取引先の名前と違います(番号の取り違えか名称の変更)")
    elif others:
        item["notes"].append(f"公表データに氏名はありませんが、{shown[1:]}が載っています。取引先の名前と違うので、"
                             "番号の取り違えでないか一度だけ目で確かめてください(一覧に氏名で入れているなら問題ありません)")
    else:
        item["notes"].append("公表データに名称がありません(個人事業者はダウンロードデータで氏名が空)。名称は目で確かめてください")


_PERIOD_RE = re.compile(r"^\s*(\S+?)\s*(?::|〜|~|～|\.\.)\s*(\S+)\s*$")
INVOICE_START = "2023-10-01"  # インボイス制度の始まり。これより前の日は登録の有無を見ない


def parse_period(text):
    """期間の指定(0.3.18)。「2026」(その年の1月1日〜12月31日)か「2026-01-01:2026-12-31」(〜・.. でもよい)。
    返り値 (始め, 終わり) の date。読めない・始めが終わりより後なら ValueError。
    インボイス制度の前(2023-10-01 より前)は見ないので、始めを 2023-10-01 にそろえる"""
    t = unicodedata.normalize("NFKC", str(text or "")).strip()
    if re.fullmatch(r"20[0-9]{2}", t):
        a, b = date(int(t), 1, 1), date(int(t), 12, 31)
    else:
        m = _PERIOD_RE.match(t)
        a, b = (_to_date(m.group(1)), _to_date(m.group(2))) if m else (None, None)
        if not a or not b:
            raise ValueError(f"期間「{text}」が読めません。2026 か 2026-01-01:2026-12-31 の形で書いてください")
    if a > b:
        raise ValueError(f"期間「{text}」の始めが終わりより後です")
    start = max(a, _to_date(INVOICE_START))
    if start > b:
        raise ValueError(f"期間「{text}」はインボイス制度(2023-10-01〜)の前です")
    return start, b


def period_gaps(recs, start, end):
    """登録番号1つの公表の記録(履歴を含む)で、期間 start〜end のうち登録が無かった日の区間を返す(0.3.18)。
    区間ごとに {"from", "until", "status"(取消・失効・登録日より前), "rates"(経過措置の割合ごとの区切り)}。
    登録・取消・失効の日と経過措置の区切りの日で期間を分け、各区間の初日の状態を取引日と同じ決まり(_choose・status_on)で見る。
    日付が無く決められない記録・削除された記録が区間の判定に使われたら None(決めつけない)"""
    cuts = {start, end + timedelta(days=1)}
    for r in recs:
        for k in ("registrationDate", "disposalDate", "expireDate"):
            d = _to_date(r.get(k))
            if d and start < d <= end:
                cuts.add(d)
    for a, _b, _r in TRANSITIONAL:
        d = _to_date(a)
        if start < d <= end:
            cuts.add(d)
    d = _to_date(TRANSITIONAL_END) + timedelta(days=1)
    if start < d <= end:
        cuts.add(d)
    cuts = sorted(cuts)
    segs = []
    for lo, nx in zip(cuts, cuts[1:]):
        st = status_on(_choose(recs, lo, True), lo)
        if st in ("no_date", "deleted"):
            return None
        segs.append((lo, nx - timedelta(days=1), st))
    gaps = []
    for lo, hi, st in segs:
        if st == "registered":
            continue
        rate = transitional_rate(lo)
        rate = rate["rate"] if rate else None
        if gaps and gaps[-1]["status"] == st and _to_date(gaps[-1]["until"]) + timedelta(days=1) == lo:
            g = gaps[-1]
            g["until"] = hi.isoformat()
            if g["rates"][-1]["rate"] == rate:
                g["rates"][-1]["until"] = hi.isoformat()
            else:
                g["rates"].append({"from": lo.isoformat(), "until": hi.isoformat(), "rate": rate})
        else:
            gaps.append({"from": lo.isoformat(), "until": hi.isoformat(), "status": st,
                         "rates": [{"from": lo.isoformat(), "until": hi.isoformat(), "rate": rate}]})
    for g in gaps:
        g["status_ja"] = STATUS_JA[g["status"]]
    return gaps


def gap_note(g):
    """登録が無かった区間の1行(報告・CSV のメモ・画面で同じ文)"""
    rates = "・".join((f"{x['from']}〜{x['until']} は{x['rate']}%" if x["rate"] else f"{x['from']}〜{x['until']} は経過措置の後で控除できない")
                     for x in g["rates"])
    return (f"{g['from']}〜{g['until']} は登録がありません({g['status_ja']})。この間に課税仕入れをした請求書は登録のない相手からのものです"
            f"(控除は経過措置で {rates}。国税庁 インボイスQ&A 問113-3)")


# 取引の金額(0.3.23)。一覧に金額の列があれば、登録の無い日の取引(取消・失効・登録日より前・登録番号なし)の金額を
# 経過措置の割合(80%・70% など)ごとに合計する。確定申告の前に「登録のない相手からの仕入れが、どの割合でいくらあるか」を
# 1回で見るため。金額は一覧の値をそのまま足す(税込・税抜は一覧のとおり。税額は計算しない)
_AMOUNT_RE = re.compile(r"^-?\d+(?:\.0+)?$")


def parse_amount(value):
    """金額の欄を整数(円)にする。返り値 (整数 or None, 読めないなら True)。空なら (None, False)。
    「110,000」「¥110,000」「110000円」「110000.0」(Excel)・全角・「△5,000」「▲5,000」「-5000」(マイナス)を読む"""
    t = unicodedata.normalize("NFKC", str(value or "")).strip()
    if not t:
        return None, False
    neg = t[0] in "△▲"
    if neg:
        t = t[1:]
    t = re.sub(r"[,\s円¥\\]", "", t)
    if not _AMOUNT_RE.match(t):
        return None, True
    n = int(t.split(".")[0])
    return (-n if neg else n), False


def amount_summary(results):
    """金額の列があったときの、登録の無い日の取引の金額の合計(check_partners の "amounts")"""
    buckets, no_date, bad = {}, {"count": 0, "total": 0}, 0
    for r in results:
        if "amount" not in r:
            continue
        if r.get("amount_unreadable"):
            bad += 1
            continue
        if r["amount"] is None:
            continue
        if r.get("deduction_rate") is not None:
            dr = transitional_rate(_to_date(r.get("date")))
            b = buckets.setdefault((dr["from"] or "9999", dr["rate"]), {"rate": dr["rate"], "from": dr["from"], "to": dr["to"], "count": 0, "total": 0})
            b["count"] += 1
            b["total"] += r["amount"]
        elif (r["status"] == "no_number" or r["status"] in NO_INVOICE) and not _to_date(r.get("date")):
            no_date["count"] += 1
            no_date["total"] += r["amount"]
    return {"rates": [buckets[k] for k in sorted(buckets)], "no_date": no_date, "unreadable": bad}


_DIFF_NAME = re.compile(r"(?:^|[^a-z])diff_(20[0-9]{6})|差分", re.I)


def is_diff_name(name):
    """公表サイトの差分データのファイル名か(diff_20261112.zip・diff_20261112_csv.zip の形。見本の「…_差分_…」も)。
    全件データ(h_all_… / c_all_… など)は False"""
    return bool(_DIFF_NAME.search(re.split(r"[\\/]", str(name))[-1]))


def diff_span(names):
    """差分のファイル名の日付から、差分の期間 {"from", "until", "files"} を返す(日付の無い名前は数だけ)"""
    days = sorted(d for d in (date_in_name(n) for n in names) if d)
    return {"from": days[0].isoformat() if days else "", "until": days[-1].isoformat() if days else "", "files": len(list(names))}


def check_partners(partners, records, on=None, limit=None, period=None, diff_only=None):
    """取引先ごとの状態を返す。on: 判定する日(既定は今日)。limit: 確かめる件数の上限(無料の版で使う)。
    period: (始め, 終わり) の date か parse_period の文字(0.3.18)。渡すと、その期間のうち登録が無かった日の区間を gaps に出す。
    diff_only: 公表データが差分だけのとき(0.3.30)。True か diff_span の dict。差分に無い番号は「見つからない」ではなく
    not_in_diff(この期間に変更なし・要確認にしない)。全件を取らずに、最近の差分で変わった取引先だけを見る"""
    if diff_only and period:
        raise ValueError("期間の確かめ(--period)は全件データが要ります。差分だけでは登録の無かった日を決められません")
    if isinstance(period, str):
        period = parse_period(period)
    on = on or date.today()
    if isinstance(on, str):
        on = _to_date(on) or date.today()
    results, skipped = [], 0
    for i, p in enumerate(partners):
        if limit is not None and i >= limit:
            skipped += 1
            continue
        num, notes = normalize_regno(p.get("registration_number"))
        item = {"name": p.get("name", ""), "input": p.get("registration_number", ""), "number": num,
                "date": p.get("date", "") or "", "notes": list(p.get("notes") or []) + list(notes), "status": None, "public_name": "", "name_match": None,
                "registration_date": "", "disposal_date": "", "expire_date": "", "update_date": "", "kind": "",
                "deduction_rate": None, "trade_name": "", "popular_name": ""}
        corp, corp_bad = corporate_number(p.get("corporate_number"))
        if corp_bad:
            item["notes"].append(corp_bad)
        from_corp = bool(_blank(p.get("registration_number")) and corp and ("T" + corp) in records)
        if from_corp:
            num = item["number"] = "T" + corp
            item["number_from_corporate"] = True
            item["notes"] = [n for n in item["notes"] if n != "登録番号がありません"] + [_corp_note(corp, num)]
        if _blank(p.get("registration_number")) and not from_corp:
            # 登録番号の欄が空 = 一覧の持ち主が「登録のない相手」として持っている取引先(0.3.8)。
            # 会計ソフトの書き出しでは免税事業者(一人親方など)の行が空のまま並ぶので、「形の誤り」として毎回騒がない。
            # 取引日があれば、その日の経過措置の割合を添える(登録のない相手からの仕入れ。インボイスQ&A 問113-3)
            item["status"] = "no_number"
            item["notes"] = [n for n in item["notes"] if n != "登録番号がありません"] + [NO_NUMBER_NOTE]
            if corp and diff_only:
                item["notes"].append(f"法人番号 {corp} から作った T{corp} は渡した差分に出てきません(登録の有無は全件データで確かめてください)")
            elif corp:
                item["corp_checked"] = True
                item["notes"].append(f"法人番号 {corp} から作った T{corp} は公表データにありません(登録のない法人の可能性が高い)")
            pd = _to_date(p.get("date"))
            if pd:
                item["notes"].append(f"取引日 {pd.isoformat()} の時点で判定")
                dr = transitional_rate(pd)
                if dr:
                    item["deduction_rate"] = dr["rate"]
                    item["notes"].append(transitional_note(dr))
            elif str(p.get("date") or "").strip():
                item["date_unreadable"] = True
                item["notes"].append(f"取引日「{p.get('date')}」が読めません。取引日を直すと、その日の経過措置の割合を出します")
        elif not num:
            item["status"] = "bad_number"
            if is_excel_damaged(p.get("registration_number")):
                item["excel_damaged"] = True
        elif num not in records and diff_only:
            item["status"] = NOT_IN_DIFF
            item["notes"].append(NOT_IN_DIFF_NOTE)
        elif num not in records:
            item["status"] = "not_found"
        else:
            pd = _to_date(p.get("date"))
            day = pd or on
            rec = _choose(records[num], day, bool(pd))
            item["status"] = status_on(rec, day)
            if item["status"] == "not_yet" and len(records[num]) == 1:
                item["notes"].append("このデータには今の登録期間しかありません。前に登録していた期間(再登録)の取引かどうかは、履歴つきのデータで確かめてください")
            elif item["status"] == "no_date":
                item["notes"].append("公表データの記録に登録日(取消・失効なら その日付)が無く、判定できません。公表サイトで確かめてください")
            if pd:
                item["notes"].append(f"取引日 {day.isoformat()} の時点で判定")
                dr = transitional_rate(pd) if item["status"] in NO_INVOICE else None
                if dr:
                    item["deduction_rate"] = dr["rate"]
                    item["notes"].append(transitional_note(dr))
            elif str(p.get("date") or "").strip():
                item["date_unreadable"] = True
                item["notes"].append(f"取引日「{p.get('date')}」が読めません。{on.isoformat()} の時点で仮に判定したので、取引日を直して確かめてください")
            # 人格区分(1=個人・2=法人)。個人事業者の登録番号は法人番号ではないので、法人番号の検査用数字の注意は出さない
            item["kind"] = KIND_JA.get(rec.get("kind", ""), "")
            if item["kind"] == "個人":
                item["notes"] = [n for n in item["notes"] if not n.startswith(_CHECK_DIGIT_NOTE)]
            item["public_name"] = rec.get("name", "")
            item["registration_date"] = rec.get("registrationDate", "")
            item["disposal_date"] = rec.get("disposalDate", "")
            item["expire_date"] = rec.get("expireDate", "")
            # 確かめた証拠: 判定に使った公表の記録の更新年月日(いつの公表内容で判定したか。あとで説明できるように残す)
            item["update_date"] = rec.get("updateDate", "")
            # これから登録が終わる取引先(0.3.9): 判定の日には登録中でも、公表データに判定の日より後の取消・失効の日が
            # 載っていれば前もって知らせる。登録の取消しを求める届出書を出した事業者は、原則 翌課税期間の初日に失効する
            # (国税庁 D1-70)。その日以後の取引は登録のない相手からの仕入れになるので、その日の経過措置の割合も添える
            if item["status"] == "registered":
                ends = _upcoming_end(rec, on)
                if ends:
                    item["ends_on"], item["ends_as"] = ends
                    item["notes"].append(ending_note(*ends))
            item["trade_name"] = rec.get("tradeName", "")
            item["popular_name"] = rec.get("popularName", "")
            _match_name(item)
            if period:
                gaps = period_gaps(records[num], *period)
                if gaps is None:
                    item["period_unknown"] = True
                    item["notes"].append(f"期間 {period[0].isoformat()}〜{period[1].isoformat()} の登録の有無は、公表データの日付が無く決められません")
                elif gaps:
                    item["gaps"] = gaps
                    item["notes"].extend(gap_note(g) for g in gaps)
        # 登録番号と法人番号が両方ある法人の行で、2つが違う(0.3.15)。個人事業者の登録番号は法人番号ではないので見ない
        if corp and item["number"] and not from_corp and item["number"][1:] != corp and item["kind"] != "個人":
            item["corp_mismatch"] = corp
            item["notes"].append(f"登録番号 {item['number']} が法人番号 {corp} と違います(法人の登録番号は T+法人番号 の T{corp})。"
                                 "どちらかの写し間違いの恐れがあります")
        if "amount" in p:
            amt, bad_amt = parse_amount(p.get("amount"))
            item["amount"] = amt
            if bad_amt:
                item["amount_unreadable"] = True
                item["notes"].append(f"金額「{p.get('amount')}」が読めないので、金額の合計に入れていません")
        item["status_ja"] = NOT_IN_DIFF_JA if item["status"] == NOT_IN_DIFF else STATUS_JA[item["status"]]
        results.append(item)
    _mark_same_number(results)
    for item in results:
        item["alert"] = (item["status"] in ALERT or item["name_match"] is False or bool(item.get("date_unreadable"))
                         or bool(item.get("same_number_as")) or bool(item.get("corp_mismatch"))
                         or (bool(item.get("number_from_corporate")) and item["status"] == "registered")
                         or bool(item.get("gaps")) or bool(item.get("period_unknown")))
    out = {"on": on.isoformat(), "results": results, "skipped": skipped,
           "summary": {s: sum(1 for r in results if r["status"] == s) for s in STATUS_JA},
           "alerts": sum(1 for r in results if r["alert"])}
    if diff_only:
        out["diff_only"] = dict(diff_only) if isinstance(diff_only, dict) else {"from": "", "until": "", "files": 0}
        out["summary"][NOT_IN_DIFF] = sum(1 for r in results if r["status"] == NOT_IN_DIFF)
    if any("amount" in p for p in partners):
        out["amounts"] = amount_summary(results)
    if period:
        out["period"] = {"from": period[0].isoformat(), "until": period[1].isoformat(),
                         "gaps": sum(1 for r in results if r.get("gaps"))}
    return out


def _mark_same_number(results):
    """一覧の中で、同じ登録番号が別の名前の取引先にも使われていれば、その行に印を付ける(0.3.3)。
    番号を写し間違えると、別の取引先の番号でも公表データでは「登録中」と出てしまう。法人なら公表の名称との食い違いで
    気づけるが、個人事業者はダウンロードデータで氏名が空なので、一覧の中の重なりが ほぼ唯一の手がかりになる。
    名前は _same_key でそろえて比べる(「(株)見本」「株式会社見本」「見本」は同じ。0.3.11)。同じ名前で取引日だけ違う行は印を付けない"""
    names, sure = {}, {}
    for r in results:
        nm = _same_key(r.get("name"))
        if r.get("number") and nm:
            names.setdefault(r["number"], {}).setdefault(nm, r.get("name"))
            # 公表の名称・屋号・通称で名前を確かめられた行か(同じ名前の行が全部そうなら True)。0.3.12
            k = (r["number"], nm)
            sure[k] = sure.get(k, True) and r.get("name_match") is True
    for r in results:
        seen = names.get(r.get("number")) or {}
        if len(seen) < 2:
            continue
        mine = _same_key(r.get("name"))
        # どちらの名前も同じ番号の公表の名称・屋号・通称で確かめられたなら、同じ相手の別の呼び名(「山田太郎」と
        # 屋号「山田工務店」)なので印を付けない(0.3.12)
        me_sure = sure.get((r.get("number"), mine), False)
        others = [v for k, v in seen.items() if k != mine and not (me_sure and sure.get((r.get("number"), k)))]
        if not mine or not others:
            continue
        r["same_number_as"] = others
        r["notes"].append("一覧の中で同じ登録番号が「" + "」「".join(others) + "」にも使われています。"
                          "どちらかの番号の写し間違いの恐れがあります(同じ相手の別の呼び名なら問題ありません)")


# 公表の日付の訂正(0.3.17)。国税庁の更新は過去に遡ることがあり(差分データの訂正区分)、状態は同じままでも
# 登録日・取消日・失効日が動くと、その間の日の取引の扱い(登録のある相手か・経過措置の割合)が変わる。
# 前の版は状態だけを比べたので、失効のままで失効の日が早まった取引先は何も届かなかった
DATE_FIELDS = (("registration_date", "登録年月日"), ("disposal_date", "取消年月日"), ("expire_date", "失効年月日"))


def _date_changes(o, r):
    """状態が同じ前回(o)と今回(r)の行で、公表の日付が変わったものを返す。どちらかが空の日付は比べない
    (古い版の結果・データの取り方の違いで、版を上げた日に余計に届かないように)。登録中の取消・失効の予定は ending で届ける"""
    out = []
    for key, label in DATE_FIELDS:
        if key != "registration_date" and r.get("status") == "registered":
            continue
        a, b = _to_date(o.get(key)), _to_date(r.get(key))
        if not a or not b or a == b:
            continue
        lo, hi = min(a, b), max(a, b)
        c = {"kind": "date", "name": r["name"], "number": r["number"], "field": label,
             "before": a.isoformat(), "now": b.isoformat(), "from": lo.isoformat(),
             "until": (hi - timedelta(days=1)).isoformat()}
        out.append(c)
    return out


def diff_results(prev, cur):
    """前回と今回の結果を比べ、変わった取引先だけを返す(毎日の見張り)。"""
    def rows_of(res):
        return res.get("results", res) if isinstance(res, dict) else res

    # 同じ名前・番号で取引日だけ違う行を別々に比べる。取引日を持たない古い版の結果と比べるときは、取引日を見ない
    old_rows = rows_of(prev or {"results": []})
    prev_on = prev.get("on", "") if isinstance(prev, dict) else ""
    use_date = all("date" in r for r in old_rows)

    def index(rows):
        return {(r.get("number") or r.get("input"), r.get("name")) + ((r.get("date") or "",) if use_date else ()): r
                for r in rows}
    a, b = index(old_rows), index(rows_of(cur))

    # 鍵が合わなかった行どうしで、登録番号が同じで名前の書き方だけが違う(「(株)見本」→「株式会社見本」)か、
    # 取引日だけが動いた(会計ソフトの書き出しの「取引年月日」は最後の取引の日で毎月変わる)行は、同じ取引先として比べる。
    # そうしないと、何も変わっていない取引先が「一覧から外れた」「一覧に追加」の2行で毎回届いてしまう(0.3.5)
    # 名前を公表の名称・屋号・通称で確かめられた行は、同じ番号なら一覧の名前を氏名→屋号に書き直しても同じ取引先(0.3.12)
    def same_partner(r):
        if not r.get("number"):
            return None
        return (r.get("number"), "\0confirmed") if r.get("name_match") is True else (r.get("number"), _same_key(r.get("name")))

    # 0.3.7 までの結果では、登録番号の欄が空の行は「形の誤り」(bad_number)だった。版を上げた日に
    # 「形の誤り → 登録番号なし」と全部の行が届かないよう、同じ状態として比べる(0.3.8)
    def status_of(r):
        st = r.get("status")
        return "no_number" if st == "bad_number" and _blank(r.get("input")) and not r.get("number") else st
    spare = {}
    for k in sorted((k for k in a if k not in b), key=lambda k: str(a[k].get("date") or "")):
        sp = same_partner(a[k])
        if sp:
            spare.setdefault(sp, []).append(k)
    paired = {}
    for k in sorted((k for k in b if k not in a), key=lambda k: str(b[k].get("date") or "")):
        sp = same_partner(b[k])
        if sp and spare.get(sp):
            paired[k] = spare[sp].pop(0)
    used = set(paired.values())
    # 登録番号の欄が空だった取引先に番号を入れた(または番号を消した)日は、名前が同じなら同じ取引先として
    # 「登録番号なし → 登録中」のように状態の変化で届ける(「外れた」「追加」の2行にしない。0.3.8)
    left = {}
    for k in sorted((k for k in a if k not in b and k not in used), key=lambda k: str(a[k].get("date") or "")):
        nm = _norm_name(a[k].get("name"))
        if nm:
            left.setdefault(nm, []).append(k)
    for k in sorted((k for k in b if k not in a and k not in paired), key=lambda k: str(b[k].get("date") or "")):
        nm = _norm_name(b[k].get("name"))
        cands = [x for x in left.get(nm, []) if not (a[x].get("number") and b[k].get("number"))]
        if nm and cands:
            paired[k] = cands[0]
            left[nm].remove(cands[0])
            used.add(cands[0])

    changes = []
    for k, r in b.items():
        o = a.get(k) or (a[paired[k]] if k in paired else None)
        if o is None:
            changes.append({"kind": "new", "name": r["name"], "number": r["number"], "now": r["status_ja"]})
            continue
        if status_of(o) != status_of(r):
            c = {"kind": "status", "name": r["name"], "number": r["number"],
                 "before": STATUS_JA.get(status_of(o), o.get("status")), "now": r["status_ja"]}
            # 取消・失効になったときは、その日付も一緒に届ける(この日より後の取引の請求書を確かめる目安。0.3.1)
            since = {"revoked": r.get("disposal_date"), "expired": r.get("expire_date")}.get(r.get("status"))
            if since:
                c["since"] = since
            changes.append(c)
        elif r.get("status") == "registered" and status_of(o) == "registered" and _ends_of(o, prev_on) != (r.get("ends_on") or ""):
            # 登録中のまま、取消・失効の予定の日が公表データに載った(または消えた・変わった)日に1行で届ける(0.3.9)
            c = {"kind": "ending", "name": r["name"], "number": r["number"], "before": _ends_of(o, prev_on), "now": r.get("ends_on") or ""}
            if r.get("ends_as"):
                c["as"] = STATUS_JA.get(r["ends_as"], r["ends_as"])
            changes.append(c)
        if status_of(o) == status_of(r):
            changes.extend(_date_changes(o, r))
        # 今回の名称が空なのは「変わった」ではなく「載っていない」(個人事業者の氏名はダウンロードデータから削除される。
        # 公表サイト よくある質問 3-3・3-5)。Web-API の結果からダウンロードに切り替えた日に、名称の変更と誤って知らせない
        if o.get("public_name") and r.get("public_name") and o.get("public_name") != r.get("public_name"):
            changes.append({"kind": "name", "name": r["name"], "number": r["number"],
                            "before": o.get("public_name"), "now": r.get("public_name")})
        # 屋号・通称の変更(0.3.10)。個人事業者はダウンロードデータに氏名が無いので、屋号が変わったことが名前の変化の唯一の手がかり。
        # 0.3.9 までの結果には屋号の欄が無い(空)ので、版を上げた日に「変わった」と言わない
        for key, kind in (("trade_name", "trade_name"), ("popular_name", "popular_name")):
            if o.get(key) and r.get(key) and _norm_name(o.get(key)) != _norm_name(r.get(key)):
                changes.append({"kind": kind, "name": r["name"], "number": r["number"], "before": o.get(key), "now": r.get(key)})
    for k, o in a.items():
        if k not in b and k not in used:
            changes.append({"kind": "removed", "name": o.get("name"), "number": o.get("number"),
                            "before": STATUS_JA.get(o.get("status"), o.get("status"))})
    return changes


CHANGES_CSV_HEAD = ["名前", "登録番号", "区分", "変わったこと", "前回", "今回", "取消・失効の日", "確かめること"]
_KIND_CHANGE_JA = {"date": "公表の日付", "status": "状態", "name": "公表の名称", "new": "一覧に追加", "removed": "一覧から外れた",
                   "ending": "これから登録が終わる", "trade_name": "公表の屋号", "popular_name": "公表の通称・旧姓"}


def _csv_cell(v):
    """先頭が = + - @ タブ 改行 のセルは、Excel が式として動かさないよう ' を付ける(CSVインジェクション対策)"""
    v = "" if v is None else str(v)
    return "'" + v if v[:1] in ("=", "+", "-", "@", "\t", "\r", "\n") else v


def changes_to_csv(res, attribution=None):
    """前回から変わった取引先だけを CSV の文字にする(Excel で開ける。BOM は書き出す側でつける)。
    変わった取引先が無い日は見出しの行だけになる。毎日の見張りの結果をメールに添える・共有フォルダに置く用。"""
    rows = res.get("results", [])
    kinds = {(r.get("number") or r.get("input"), r.get("name")): r.get("kind", "") for r in rows}
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\r\n")
    w.writerow(CHANGES_CSV_HEAD)
    for c in res.get("changes") or []:
        kind = kinds.get((c.get("number"), c.get("name")), "")
        todo = ""
        if c.get("kind") == "status" and c.get("since"):
            todo = f"{c['since']} 以後の取引の請求書(登録番号・控除の扱い)を確かめる"
        elif c.get("kind") == "ending" and c.get("now"):
            todo = f"{c['now']} 以後の取引の請求書(登録番号・控除の扱い)を確かめる"
        elif c.get("kind") == "date":
            todo = f"{c.get('from')} から {c.get('until')} までの取引の請求書(登録番号・控除の扱い)を確かめる"
        elif c.get("kind") == "name":
            todo = "番号の取り違えか名称の変更かを取引先に確かめる"
        elif c.get("kind") in ("trade_name", "popular_name"):
            todo = "屋号・通称の変更か番号の取り違えかを確かめ、必要なら一覧の名前も直す"
        what = _KIND_CHANGE_JA.get(c.get("kind"), c.get("kind"))
        if c.get("kind") == "date":
            what = f"公表の{c.get('field')}"
        end = c.get("since") or (c.get("now", "") if c.get("kind") == "ending" else "")
        if c.get("kind") == "date" and c.get("field") in ("取消年月日", "失効年月日"):
            end = c.get("now", "")
        w.writerow([_csv_cell(x) for x in (c.get("name"), c.get("number"), kind, what,
                                           c.get("before", ""), c.get("now", ""), end, todo)])
    f = res.get("freshness") or {}
    if f.get("stale"):
        # 変わった取引先が0件でも「変化なし」と読まれないよう、古いことを CSV の中にも書く
        w.writerow([])
        w.writerow([_csv_cell(f"注意: 公表データが古いままです(一番新しい更新 {f['data_as_of']}・{f['age_days']}日前)。"
                              "差分の取得が止まっていないか確かめてください")])
    # 公表サイトの利用規約: 出典と、加工したことを書く。CSV を人に渡しても残るよう最後の行に入れる
    w.writerow([])
    w.writerow([_csv_cell(attribution or ATTRIBUTION_DOWNLOAD)])
    return buf.getvalue()


# これから登録が終わる日をカレンダーに(0.3.24)。届出で翌課税期間の初日(多くは 1月1日)に失効する取引先は、公表データに
# 日付が載ってから当日まで数週間〜数か月ある。その日を経理の人のカレンダー(Google・Outlook・iPhone)に入れ、7日前に知らせる。
# 同じ取引先・同じ日は同じ UID なので、毎日読み込み直しても予定は増えない。通信はしない(ファイルを書くだけ)
ICS_ALARM_DAYS = 7


def _ics_escape(v):
    return (str(v or "").replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,")
            .replace("\r\n", "\\n").replace("\n", "\\n").replace("\r", "\\n"))


def _ics_fold(line):
    """RFC 5545 の折り返し: 1行 75 オクテット(UTF-8)まで。文字の途中では切らない。続きの行は空白1つで始める"""
    out, cur, size = [], "", 0
    for ch in line:
        n = len(ch.encode("utf-8"))
        if size + n > 75:
            out.append(cur)
            cur, size = " ", 1
        cur += ch
        size += n
    out.append(cur)
    return "\r\n".join(out)


def ending_to_ics(res, attribution=None):
    """これから登録が終わる取引先(ends_on)を、終わる日の終日の予定にした iCalendar(.ics)の文字にする。
    同じ取引先(登録番号)・同じ日は1つの予定(取引日ごとの行が何行あっても)。予定が無い日は空のカレンダー。
    日付・UID・DTSTAMP は判定の日と公表データだけから作るので、同じ入力なら同じ文字になる(画面の版とも同じ)"""
    seen, ev = set(), []
    for r in res.get("results", []):
        day = r.get("ends_on")
        if not day or r.get("status") != "registered":
            continue
        key = (r.get("number"), day)
        if key in seen:
            continue
        seen.add(key)
        ev.append(r)
    ev.sort(key=lambda r: (r["ends_on"], r.get("number") or "", r.get("name") or ""))
    stamp = str(res.get("on") or "").replace("-", "") + "T000000Z"
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//japan-ai-tools//invoice-watch//JA", "CALSCALE:GREGORIAN",
             "METHOD:PUBLISH", "X-WR-CALNAME:" + _ics_escape("取引先のインボイス登録が終わる日")]
    for r in ev:
        d = _to_date(r["ends_on"])
        what = STATUS_JA.get(r.get("ends_as"), "登録が終わる")
        label = "(個人事業者)" if r.get("kind") == "個人" else ""
        name = r.get("name") or "(名前なし)"
        desc = "\n".join([
            f"{name}{label} {r.get('number')}",
            ending_note(r["ends_on"], r.get("ends_as")),
            f"判定の日 {res.get('on')}・判定に使った公表の記録の更新年月日 {r.get('update_date') or '(なし)'}",
            "取引先インボイス見張り(invoice-watch)が作った予定です。国税庁の公式の物ではなく、税務の助言でもありません",
            attribution or ATTRIBUTION_DOWNLOAD,
        ])
        uid = f"invoice-watch-{r.get('number')}-{d.strftime('%Y%m%d')}.invoice-watch.japan-ai-tools.github.io"
        lines += ["BEGIN:VEVENT", "UID:" + uid, "DTSTAMP:" + stamp,
                  "DTSTART;VALUE=DATE:" + d.strftime("%Y%m%d"),
                  "DTEND;VALUE=DATE:" + (d + timedelta(days=1)).strftime("%Y%m%d"),
                  "SUMMARY:" + _ics_escape(f"インボイスの登録が終わる日({what}): {name}{label} {r.get('number')}"),
                  "DESCRIPTION:" + _ics_escape(desc), "TRANSP:TRANSPARENT",
                  "BEGIN:VALARM", "ACTION:DISPLAY", f"TRIGGER:-P{ICS_ALARM_DAYS}D",
                  "DESCRIPTION:" + _ics_escape(f"{ICS_ALARM_DAYS}日後にインボイスの登録が終わります({what}): {name}{label}"),
                  "END:VALARM", "END:VEVENT"]
    lines.append("END:VCALENDAR")
    return "".join(_ics_fold(x) + "\r\n" for x in lines)


# 確認の記録(0.3.6): 毎回の見張りで、どの取引先を・いつ・どの時点の公表データで確かめ・どう判定したかを書き足していく。
# 後から「この取引先は○日に確かめて登録中だった」を説明する手がかりにする(法令で決まった帳簿の形ではない)
LOG_CSV_HEAD = ["記録した日時", "判定の日", "公表データの一番新しい更新", "名前", "登録番号", "区分", "取引日", "判定", "要確認",
                "判定に使った記録の更新年月日", "出典"]
LOG_SOURCE_JA = {"download": "国税庁適格請求書発行事業者公表サイトの公表情報ダウンロードを加工",
                 "api": "国税庁適格請求書発行事業者公表システムWeb-API機能で取得した情報を加工(国税庁が保証したものではない)"}


def log_rows_csv(res, recorded_at, source="download", header=False):
    """確認の記録に書き足す行(取引先ごとに1行)を CSV の文字にする。header=True なら見出しの行を先に付ける。
    記録した日時(recorded_at)は呼び出す側が渡す(テストで同じ答えにするため)。数字や判定は結果からそのまま写し、作らない"""
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\r\n")
    if header:
        w.writerow(LOG_CSV_HEAD)
    data_as_of = (res.get("freshness") or {}).get("data_as_of") or ""
    src = LOG_SOURCE_JA.get(source, LOG_SOURCE_JA["download"])
    for r in res.get("results", []):
        w.writerow([_csv_cell(x) for x in (recorded_at, res.get("on"), data_as_of, r.get("name"), r.get("number") or r.get("input"),
                                           r.get("kind", ""), r.get("date", ""), r.get("status_ja"), "要確認" if r.get("alert") else "",
                                           r.get("update_date", ""), src)])
    return buf.getvalue()


def check_log_header(data):
    """書き足す前に、既にある確認の記録が この道具の記録か確かめる。違えば ValueError(人の別のファイルを壊さない)。
    data: ファイルの中身(bytes)。空なら True(見出しから書く)を、見出しが合えば False を返す"""
    if not data.strip():
        return True
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ValueError("確認の記録が UTF-8 ではありません(Excel で保存し直すと文字の形が変わります)。"
                         "書き足すと文字化けするので、--log に新しいファイル名を指定してください")
    first = next(csv.reader(io.StringIO(text)), [])
    if first != LOG_CSV_HEAD:
        raise ValueError("--log のファイルは確認の記録ではないようです(1行目の見出しが違います)。"
                         "上書き・書き足しはしないので、新しいファイル名を指定してください")
    return False


# 一覧だけの点検(0.3.27)。前の版は公表データが無いと何も出さず止まったので、初めての人は「どのファイルを取ればよいか」を
# 調べる前に、自分の一覧が読めるのかも分からなかった。取引先の一覧だけを渡すと、公表データなし・通信なしで、
# 照らす前に直す所(形の誤り・Excel で崩れた番号・一覧の中で同じ番号が別の名前・登録番号と法人番号の食い違い・読めない取引日)と、
# 照らす番号の数・登録番号なしの取引先(一人親方など)を出す。登録の有無は判定しない(公表データが要る)
PRECHECK_FIX = ("bad_number", "excel_damaged", "corp_digit", "same_number", "corp_mismatch", "date_unreadable")


def looks_corporate(name):
    """名前の頭か終わりに法人の種類(株式会社・(株)・合同会社 など)があるか。法人の登録番号は T+法人番号 なので、
    検査用数字が合わなければ写し間違い。個人事業者の番号は検査の対象外なので、法人と分からない名前には言い切らない"""
    n = _norm_name(name).lower()
    return any(n != f and (n.startswith(f) or n.endswith(f)) for f in LEGAL_FORMS)
PRECHECK_NOTE = "公表データが無いので、登録の有無はまだ判定していません"
DOWNLOAD_PAGE = "https://www.invoice-kohyo.nta.go.jp/download/index.html"


def precheck_partners(partners, on=None):
    """取引先の一覧だけを点検する(公表データなし・通信しない)。返り値: on・total・lookup(照らす番号の数)・
    from_corporate(法人番号から T+法人番号 を作って照らす行)・no_number(登録番号なしの行)・fix(直す所の行)・
    check_digit(法人なら番号の誤りの恐れ。個人事業者なら問題なし)・columns_note は呼ぶ側で足す"""
    res = check_partners(partners, {}, on=on)
    rows = res["results"]
    fix, nonum, corp, digit, ok = [], [], [], [], 0
    for p, r in zip(partners, rows):
        reasons = []
        if r["status"] == "bad_number":
            reasons.append("excel_damaged" if r.get("excel_damaged") else "bad_number")
        digit_bad = r["status"] == "not_found" and any(n.startswith(_CHECK_DIGIT_NOTE) for n in r["notes"])
        if digit_bad and looks_corporate(r["name"]):
            reasons.append("corp_digit")
        if r.get("same_number_as"):
            reasons.append("same_number")
        if r.get("corp_mismatch"):
            reasons.append("corp_mismatch")
        notes = [n for n in r["notes"] if not n.startswith("法人番号 ") or "公表データにありません" not in n]
        # 0.3.28: 番号のある行の取引日は、照らす時(公表データにある時)にしか読まなかった。点検でも読めない取引日を出す
        if not r.get("date_unreadable") and r["status"] in ("not_found", "bad_number") and str(p.get("date") or "").strip() \
                and not _to_date(p.get("date")):
            r["date_unreadable"] = True
            notes.append(f"取引日「{p.get('date')}」が読めません。取引日を直すと、照らす時にその日の時点で判定します")
        if r.get("date_unreadable"):
            reasons.append("date_unreadable")
        row = {"name": r["name"], "input": r["input"], "number": r["number"], "notes": notes, "reasons": reasons}
        if r["status"] == "no_number" and r.get("corp_checked"):
            c, _ = corporate_number(p.get("corporate_number"))
            row["number"] = "T" + c
            row["notes"] = [n for n in notes if n != NO_NUMBER_NOTE] + [
                f"登録番号の欄が空なので、法人番号 {c} から作った T{c} で照らします(法人の登録番号は T+法人番号)"]
            corp.append(row)
        elif r["status"] == "no_number":
            row["deduction_rate"] = r.get("deduction_rate")
            row["date"] = r.get("date", "")
            nonum.append(row)
        if reasons:
            fix.append(row)
        elif digit_bad:
            digit.append(row)
        elif r["status"] == "not_found":
            ok += 1
    return {"on": res["on"], "precheck": True, "total": len(rows), "lookup": len(partner_numbers(partners)),
            "ok": ok, "from_corporate": corp, "no_number": nonum, "fix": fix, "check_digit": digit,
            "note": PRECHECK_NOTE, "download_page": DOWNLOAD_PAGE}
