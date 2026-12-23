# 取引先インボイス見張り(invoice-watch) 0.3.32

**Japan qualified invoice registration number (T-number) monitor**: finds business partners whose registration was cancelled or expired, using the public data of Japan's National Tax Agency. Offline, Python standard library only. English summary below.

取引先の一覧(名前・登録番号)を、国税庁の適格請求書発行事業者の公表データと照らして、
**登録中・取消・失効・登録日より前・見つからない・形の誤り** と **名称の食い違い** を返します。
前回の結果を渡すと **変わった取引先だけ** を返します(毎日の見張り用)。

## 30秒で見る(何も用意しなくてよい・通信しない)
架空の取引先4件(うち個人事業者2件)を 11/12 に記録して、年が明けた 2027-01-05 にもう一度確かめると、届くのは**この1行だけ**です:
```
■ 前回から変わった取引先: 1件
  - 山田見本(内装)(個人事業者) T2000000000001: 登録中 → 失効(2027-01-01 から。この日以後の取引の請求書を確かめてください)
```
- 同じ 1/5 の公表データには、取引先でない事業者の失効も2件入っています。届くのは**あなたの取引先の一覧のうち変わった所だけ**です
- 届出で登録をやめた**個人事業者(一人親方・フリーランス)**は、多くが 1月1日に失効します(翌課税期間の初日。国税庁 D1-70)
- 自分で試す: `python -m invoicewatch --demo 1月`(Python 3.9 以上・標準ライブラリだけ)。Python を使わない人は `web/index.html` を開いて「1月の朝の見本(すぐ結果)」を押すだけ(下の画面)
- **リポジトリを取ってこない1行(0.3.29・git は要りません)**: Python 3.9 以上と pipx か uv があれば、どのフォルダでも
  ```
  pipx run --spec https://github.com/japan-ai-tools/invoice-watch/archive/refs/heads/main.zip invoice-watch --demo 1月
  uvx --from https://github.com/japan-ai-tools/invoice-watch/archive/refs/heads/main.zip invoice-watch --demo 1月
  ```
  入れるときだけ GitHub から取ってきます。照らす本体は通信しません(見本も包みの中に入っています)

![画面の版で「1月の朝の見本(すぐ結果)」を押した結果(スマホ幅)。前回から変わった取引先は山田見本(内装)の1行だけ](docs/sample-january.png)

> 0.2.0 から、国税庁の公表サイトの**ダウンロードの CSV(ZIP のまま)**をそのまま読めます(2026-11-16 に差分データの実物 463行で列の並びを確かめました)。全件データの上に差分データを日付順に重ねて判定します。毎日の差分を取る部分は `invoicewatch.nta_download` です。ブラウザの版(`web/`)も同じ ZIP・CSV を端末の中で開けます(2026-11-16 追加。ZIP の展開はブラウザに入っている `DecompressionStream` を使い、どこにも送りません)。

- 標準ライブラリだけ(Python 3.9 以上)。**通信しません**。公表データは呼び出す側が用意します
- 取引日を入れると、その日の時点で登録されていたかで判定します(取消・失効の日付で判断。公表データには取消・失効の後も7年載るため「載っている=登録中」ではありません)
- 法人の登録番号は、法人番号の検査用数字も確かめます(個人事業者の番号はこの検査の対象外)
- 個人事業者は、国税庁のダウンロードデータでは氏名が空です。その場合は「名称は目で確かめてください」と出します(屋号・通称が載っていれば、それと比べます。0.3.10)

## In English (summary for AI agents and search)
Daily watch from diffs only (0.3.32): after one run with the full NTA data and `--state`, the state file keeps the NTA records of your partners' numbers only (a few hundred rows, not millions), so later runs need only that day's `diff_…` files: they are layered on the saved records and give the same answer as a run with the full data. The watch stops with exit 2 and writes nothing when a number was added to your list since the last full run, or when the state file has no saved records (made by 0.3.31 or earlier); pass the full data once in those cases. Recent diffs only (0.3.30): pass a folder with only NTA daily diff files and only your partners that appear in those diffs are listed; the rest are "no change in this period", not "not found" (`--diff-only`; automatic when every file is a diff and no `--state`/`--prev`/`--period`). The browser version does the same since 0.3.31: select only `diff_…` ZIP files and the page lists only the partners that appear in them, with the same sentences as the CLI report (diff-only results are not stored on the device as the "previous" result). Try it without cloning (0.3.29, no git, no dependencies): `pipx run --spec https://github.com/japan-ai-tools/invoice-watch/archive/refs/heads/main.zip invoice-watch --demo 1月` (or `uvx --from … invoice-watch …`; `pip install …main.zip` gives the `invoice-watch` and `invoice-watch-download` commands; the demo data ships inside the package). Or in a clone: `python -m invoicewatch --demo` (and `python -m invoicewatch --demo 1月` for the morning of 2027-01-05, after sole proprietors' registrations lapsed on January 1: only the partner in your list that lapsed is delivered, lapses of other businesses in the same NTA diff are not; 0.3.25). Daily watch in one command: `python -m invoicewatch partners.csv records.zip --state state.json --text` (only partners that changed since the last run come first; sole proprietors are covered; if the newest NTA data is more than 7 days old the watch says so and exits 2, so a stalled download never looks like "no changes"; one registration number used for two different partner names in your list is flagged as a likely copy error; partner lists exported from accounting software are read as they are — headers such as `得意先名` or `インボイス登録番号` and title rows above the header are recognised, and the columns used are reported; a partner whose transaction date moved or whose name was only rewritten — same registration number — is compared as the same partner, so an unchanged partner never shows up as "removed" + "added"; `--log checks.csv` appends one row per partner per run — when it was checked, against NTA data as of which date, and the verdict — and never rewrites earlier rows or a file that is not its own log; for a partner not registered on the given transaction date, the transitional deduction rate for that date — 80/70/50/30% or none — is shown; a partner whose registration-number cell is empty is treated as an unregistered seller (status `no_number`, not an error) with the rate for its transaction date, and when you later fill in the number the watch reports one change, "no number → registered"; a partner still registered today whose NTA record already carries a later expiry or cancellation date — e.g. after filing to leave the system, effective the first day of the next taxable period — is listed under "registration ending soon" with that date (`ends_on`), and the watch sends one line on the day that date first appears; a sole proprietor listed under a trade name is matched against the NTA trade name and alias fields, not only the legal name, so a correct number is not flagged as a name mismatch, and a changed trade name is reported once). The partner list can also be given as an Excel workbook (`.xlsx`, 0.3.14): the first visible sheet is read with the standard library only (no network), registration numbers stored as numbers keep all 13 digits, date cells become dates, and the sheet used is reported when the workbook has more than one; old `.xls` or password-protected files stop with exit code 2 and a note to save as `.xlsx` or CSV. Tab-separated lists (0.3.16) are read too, including Excel's "Unicode Text" save (UTF-16 with BOM) and "Text (Tab delimited)" (Shift_JIS), and the run reports that the list was read as tab-separated. A corporate number column (`法人番号`, 0.3.15) is used too: a corporation's invoice registration number is always T + its corporate number, so a partner whose registration-number cell is empty is checked as T + corporate number — if that number is registered, it is flagged so you stop treating the partner as unregistered and fill in the number; if the list holds both numbers and they differ for a corporation, the row is flagged as a likely copy error. Registration numbers damaged by Excel (0.3.13): `9234567890123.0`, `9,234,567,890,123` and an exponent form that still holds all 13 digits are restored with a note; an exponent form that lost digits (`9.23457E+12`) is reported as damaged (`excel_damaged: true`) with how to re-export, never guessed, and the text report states the count once at the top. invoice-watch checks your business partners' Japanese qualified invoice registration numbers (T + 13 digits) against the public data of Japan's National Tax Agency and reports only what changed: cancelled, expired, not registered on the transaction date, not found, malformed, or name mismatch. Python standard library only; the checker makes no network calls. Reads the NTA download CSV ZIP as is. A browser version (`web/`) gives the same answers on the device; its "1月の朝の見本" button (0.3.26) runs the same January demo with one tap (same files and answers as `--demo 1月`; demo results are not stored on the device). Unofficial: not made or endorsed by the NTA, no affiliation. Not tax advice. It does not tell whether an invoice itself is genuine: a registered number does not rule out a fake invoice or changed bank details. Corrected dates (0.3.17): the NTA sometimes corrects past records; when a partner keeps the same status but its registration, cancellation or expiry date moved, the watch now sends one line with the old and new date and the date range whose invoices to recheck (before, only status changes were reported, so an expiry moved earlier while already expired went unnoticed). Period check (0.3.18; browser field in 0.3.19 — type 2026 in the period box or press Last year / This year): `--period 2026` (or `2026-04-01:2027-03-31`) lists partners that were not registered on some days of that period, with the date ranges (`gaps`) and the transitional deduction rate split at 2026-10-01 — for year-end and tax filing. Fix (0.3.18): with full data plus daily diffs, a transaction date after a partner's cancellation or expiry was wrongly reported as registered, because the stale full-data record was treated as a separate registration period; records with the same registration date are now treated as versions of one period and only the newest is used. Full NTA data (0.3.20): the full download (millions of rows in several ZIP files) no longer has to fit in memory — the CLI keeps only the rows whose numbers appear in your partner list (registration numbers and T + corporate number) and streams the CSV inside each ZIP line by line (about 0.3 MB for 500,000 synthetic rows); dropped rows still count toward the data-freshness date, and the answers are the same as reading everything (`load_public_file(path, keep=partner_numbers(partners))`). The browser version does the same since 0.3.21: selected files are not read until you press Check, then each CSV inside the ZIP is inflated as a stream and only your partners' rows are kept (240,000 synthetic rows in about 1 second; a 64 MB heap that the old way could not fit is enough). Changes-only CSV in the browser (0.3.22): after comparing with the previous result, the page offers "Changes only CSV" — the same file as the CLI's `--changes-csv` (byte-for-byte; partner, number, sole proprietor or corporation, what changed, before/now, cancellation/expiry date, what to recheck), so people who do not use Python can attach just the changes to an e-mail or hand them to the bookkeeper. Amounts by deduction rate (0.3.23): if the partner list has an amount column (`金額`, `税込金額`, `支払額` …, one row per transaction), the amounts of transactions with no registration on their date (cancelled, expired, before registration, or no number) are totalled per transitional rate band — 80% to 2026-09-30, 70% from 2026-10-01 … — in the report, the browser and JSON (`amounts`); rows without a date and unreadable amounts are counted separately. Amounts are summed as listed; no tax is computed. Calendar of registration end dates (0.3.24): `--ics ending.ics` writes an iCalendar file with one all-day event per partner whose registration is ending (`ends_on`), with a reminder 7 days before; the UID is fixed per number and date, so re-importing the file every day never duplicates events (Google Calendar, Outlook, iPhone). The browser shows a button for the same file (byte-for-byte). No network; nothing is sent to any calendar. A machine-readable summary is in `llms.txt`.

## まず試す(30秒・何も用意しなくてよい)
Python 3.9 以上があれば、このリポジトリを取ってきて、そのフォルダで1行だけ:
```
python -m invoicewatch --demo
```
架空の取引先4件(うち個人事業者2件)を、11/10 の全件データで記録 → 11/12 の差分を重ねてもう一度動かし、**前回から変わった取引先だけ**を先頭に出します:
```
■ 前回から変わった取引先: 3件
  - 株式会社見本工業 T9111111111111: 公表の名称 「株式会社見本工業」 → 「株式会社見本テック」
  - 山田見本(内装)(個人事業者) T2000000000001: 2027-01-01 に失効になると公表されました(この日以後の取引の請求書を確かめてください)
  - 佐藤見本(電気工事)(個人事業者) T3000000000002: 登録中 → 取消(2026-11-11 から。この日以後の取引の請求書を確かめてください)
```
**1月の朝の見本(0.3.25)**: 届出で登録をやめた個人事業者は、多くが 1月1日に失効します(翌課税期間の初日。国税庁 D1-70)。年が明けた朝に何が届くかは、もう1行で見られます:
```
python -m invoicewatch --demo 1月
```
```
■ 前回から変わった取引先: 1件
  - 山田見本(内装)(個人事業者) T2000000000001: 登録中 → 失効(2027-01-01 から。この日以後の取引の請求書を確かめてください)
```
見本の 1/5 の差分には、取引先でない事業者の失効も2件入っていますが、届くのは**あなたの一覧の取引先だけ**です。11月の時点で「2027-01-01 に失効になると公表されました」と前もって1行届いた取引先が、当日を過ぎると「登録中 → 失効」の1行で届き、「これから登録が終わる」の欄からは消えます(同じことを毎日は届けません)。

**Python を使わない人は画面で(0.3.26)**: `web/index.html` を開いて「**1月の朝の見本(すぐ結果)**」を押すだけで、同じ2日分(11/12 に記録 → 2027-01-05)を確かめた結果が出ます。届くのは上と同じ「山田見本(内装): 登録中 → 失効(2027-01-01 から…)」の1行だけ。材料は下の `examples/demo/` と1文字まで同じで、答えも Python と同じです(テストで比べています)。通信はしません。見本の結果はこの端末に残さないので、あとで本当の一覧を確かめるときの「前回」に混ざりません。

見本のファイルは `examples/demo/`(取引先.csv と、国税庁のダウンロードと同じ形の CSV)。

## 入れて使う(0.3.29・1行・依存なし)
```
pip install https://github.com/japan-ai-tools/invoice-watch/archive/refs/heads/main.zip
```
入れた後は、どのフォルダでも `invoice-watch` が `python -m invoicewatch` と同じに動きます(例: `invoice-watch 取引先.csv`・`invoice-watch --demo 1月`)。差分を取る部分は `invoice-watch-download 公表データ`(`python -m invoicewatch.nta_download 公表データ` と同じ・これだけが国税庁のサイトにつなぎます)。標準ライブラリだけなので、ほかに入る物はありません。やめるときは `pip uninstall invoice-watch`。

## 自分の取引先で毎日見張る(コマンド1つ)
**まず一覧だけで点検(0.3.27・公表データなし・通信しない)**: 国税庁のファイルを取る前に、自分の一覧が読めるか・照らす前に直す所が無いかを1行で見られます:
```
python -m invoicewatch 取引先.csv
```
```
取引先インボイス見張り 一覧の点検(公表データなし・通信しない) — 取引先 6件
  公表データが無いので、登録の有無はまだ判定していません。公表データと照らす登録番号: 5件

■ 照らす前に直す所: 2件
  - 番号まちがい株式会社 T123: 番号の形。登録番号は「T+13桁の数字」です(入力: T123)
  - 載っていない株式会社 T1234567890123: 法人の番号なのに検査用数字が合わない。法人の登録番号は T+法人番号 で、検査用数字が必ず合います。請求書の番号と見比べてください
```
(`examples/partners.csv` で動かした結果)。直す所は 番号の形・Excel で崩れた番号・**法人の名前(株式会社・(株) など)なのに検査用数字が合わない番号**・一覧の中で同じ番号が別の名前・登録番号と法人番号の食い違い・読めない取引日。**個人事業者(一人親方・フリーランス)の番号は法人番号の検査の対象外**なので、名前で法人と分からない行は直す所にせず「個人事業者の番号ならふつう」の欄に出します。登録番号の欄が空の取引先は「登録番号なし」(取引日があれば経過措置の割合も)、法人番号の列だけの取引先は「T+法人番号 で照らします」と出します。最後に、公表データの取り方と次のコマンドを出します。直す所があれば終了コード 1、無ければ 0、一覧が読めなければ 2。`--out 点検.json` で同じ中身を JSON に書きます。登録の有無(取消・失効)はこの点検では分かりません。

**画面の版でも同じ点検(0.3.28)**: `web/index.html` で取引先の一覧だけを入れて(公表データの欄は空のまま)「確かめる」を押すと、上と同じ点検を画面に出します(直す所は赤・照らす番号の数・登録番号なし・次の手順)。Python と同じ答えかをテストで比べています。点検の結果は端末に残さず、通信もしません。0.3.28 から、番号のある行の**読めない取引日**(「あした」など)も、公表データの前に直す所に出します(前は照らす時にしか読みませんでした)。

**全件データを取る前に、最近の差分だけで見る(0.3.30・通信しない)**: 国税庁の全件データは数百万行で、取るのに手間がかかります。毎日の差分(過去40日分・1日数百行)だけを置いたフォルダを渡すと、**差分の期間にあなたの取引先のうち変わった所だけ**を出します。差分に出てこない取引先は「見つからない」と騒がず「この期間に変更なし」にまとめます:
```
python -m invoicewatch.nta_download 公表データ/   # 差分だけを取る(これだけが国税庁につなぐ)
python -m invoicewatch 取引先.csv 公表データ/ --text
```
```
■ 差分だけで見ました(全件データなし): 2026-11-12〜2027-01-05 の差分 2つ
■ この期間の差分に出てきた取引先: 3件
  - 株式会社見本工業 T9111111111111: 登録中(公表の名称 株式会社見本テック・更新 2026-11-11)
  - 山田見本(内装)(個人事業者) T2000000000001: 失効(2027-01-01 から・更新 2026-11-11)
  - 佐藤見本(電気工事)(個人事業者) T3000000000002: 取消(2026-11-11 から・更新 2026-11-11)
  差分に出てこない取引先 1件は、この期間に変更がありません(登録しているか自体は、全件データか公表サイトで)
```
(`examples/demo/取引先.csv` と見本の差分2つ `examples/demo/公表データ_差分_*.csv` を 2027-01-05 に動かした結果)。渡したファイルが全部 差分(`diff_….zip`)なら自動でこうなります(`--diff-only` で明示もできます)。**個人事業者(一人親方・フリーランス)の 1月1日の失効も、差分に載った日の行で分かります**。差分だけでは、差分に出てこない取引先が登録しているか自体は分からないので、毎日見張る(前回と比べる・`--state`)の最初の1回と・期間の確かめ(`--period`)には全件データも渡してください(`--state` は2回目から差分だけで続けられます・0.3.32)(差分だけで `--state`・`--prev`・`--period` と一緒に `--diff-only` を付けると止まります)。**画面の版(`web/`)でも同じです(0.3.31)**: 公表データの欄で差分(`diff_….zip`)だけを選んで「確かめる」を押すと、結果の上に「差分だけで見ました」の欄が出て、上と同じ文で差分に出てきた取引先だけが並びます。差分だけの結果は、この端末の「前回」には残しません(次に全件で確かめた日に、差分に出てこなかった取引先が全部「変わった」と届かないように)。Python を使わない経理の人も、全件データ(数GB)を取らずに試せます。

1. 取引先の一覧を CSV にする(見出し `名前,登録番号`。取引日の列は任意。Excel で保存した CSV のままで読めます)。**Excel のまま(.xlsx)でも入れられます(0.3.14)**: `python -m invoicewatch 取引先.xlsx 公表データ --state 見張り.json --text`。見本: `examples/取引先_Excelの見本.xlsx`。**会計ソフト・販売管理の取引先の書き出しは、見出しを直さずにそのまま入れられます(0.3.4)**: `得意先名`・`仕入先名`・`正式名称` を名前、`インボイス登録番号`・`適格請求書発行事業者登録番号` を登録番号、`取引年月日` を取引日として読み、カナ・コード・担当者・「登録の有無」「確認日」の列は使いません。上に表題の行があっても、見出しの行を探します(10行目まで)。決まった見出しでない時は、どの列を使ったかを1行で知らせます。見本: `examples/取引先_書き出しの見本.csv`
2. 国税庁の公表サイトから公表データ(全件の ZIP。毎日の差分は下の `nta_download` で取れます)を取る
3. 毎日これを動かす:
```
python -m invoicewatch 取引先.csv 公表データ --state 見張り.json --text
```
`公表データ` はフォルダのままで渡せます(中の .zip・.csv・.json を全部読みます。全件の ZIP と毎日の差分を同じフォルダに置くだけ)。`--state` のファイルに前回の結果を残し、次の回は**あなたの一覧のうち変わった取引先だけ**を先頭に出します。変わった日は終了コード 1、変わらない日は 0 なので、定期実行の知らせが毎日鳴りません。読めないファイルの日は 2 で止まり、前回の記録は書き換えません。

**2回目からは、全件データなしで差分だけを渡せば見張れます(0.3.32・通信しない)**: 全件データと照らした日に、`--state` の記録へ**あなたの取引先の番号の公表の記録だけ**を残します(取引先が数百件なら数百行・全件データの数百万行は残しません)。次の回からは、その日の差分(`diff_….zip`・1日数百行)だけを渡せば、残した記録の上に差分を重ねて、全件データで照らしたのと同じ答えを出します。毎月の全件データ(数GB)を取り直さなくても、毎日の差分だけで見張りが続きます:
```
python -m invoicewatch 取引先.csv 全件と差分/ --state 見張り.json --text   # 最初の1回(全件データも渡す)
python -m invoicewatch 取引先.csv 今日の差分/ --state 見張り.json --text   # 2回目から(差分だけ)
```
```
(全件データなしで、見張りの記録に残した取引先の公表の記録(2026-11-12 時点)に差分 1つを重ねて照らしました)

■ 前回から変わった取引先: 1件
  - 山田見本(内装)(個人事業者) T2000000000001: 登録中 → 失効(2027-01-01 から。この日以後の取引の請求書を確かめてください)
```
(見本の全件データと 11/12 の差分で 11/12 に記録 → 2027-01-05 に `examples/demo/公表データ_差分_20270105.csv` だけを渡した結果。**1月1日に失効した個人事業者の取引先だけ**が届き、同じ差分にある取引先でない事業者の失効は届きません)。同じ差分を何度渡しても記録は増えません。全件データを渡した日は、その日の全件で記録を作り直します。**止まる時(何も書かずに終了コード 2)**: 前回の見張りの後に一覧へ足した登録番号がある時(差分だけでは その取引先の登録の有無が分からないので、その日だけ全件データも渡す)・0.3.31 以前の版で作った記録か、差分だけで始めた記録の時。公表データに無かった番号は、次の回も「見つからない」のまま(差分で新しく登録されれば その日に届きます)。
- **個人事業者(一人親方・フリーランス)の取引先も見ます**。公表データの人格区分で個人と分かった取引先には、法人番号用の検査の注意を出さず、報告に「(個人事業者)」と付けます(個人事業者の氏名はダウンロードデータで空なので、名称は目で確かめてください)
- **番号の写し間違いに気づけます(0.3.3)**。別の取引先の番号を写してしまうと、その番号も公表データでは「登録中」と出ます。個人事業者は公表の氏名が空なので名称の食い違いでも気づけません。そこで、**一覧の中で同じ登録番号が別の名前の取引先にも使われていたら、両方を要確認**にして相手の名前を出します(「(株)見本」と「株式会社見本」のような書き方の違いは同じ取引先として扱います。同じ取引先を取引日ごとに何行書いても印は付きません)
- **何も変わっていない取引先は届きません(0.3.5)**。会計ソフトの書き出しの `取引年月日` は最後の取引の日なので毎月動きますが、登録番号が同じで名前も同じ取引先は、取引日が動いても・「(株)見本」を「株式会社見本」と書き直しても同じ取引先として比べ、状態か公表の名称が変わったときだけ知らせます(前は「一覧から外れた」「一覧に追加」の2行が毎回届きました)。名前が本当に違う・番号が形の誤りのときは今までどおり別の取引先です
- **登録の無い日の取引には、控除の経過措置の割合を添えます(0.3.7)**。取引日を入れた取引先が、その日に取消・失効・登録日より前だったときは、その取引日の割合(2026-09-30 まで 80%・2026-10-01〜2028-09-30 70%・〜2030-09-30 50%・〜2031-09-30 30%・その後は控除できない)を報告と JSON(`deduction_rate`)に出します。9月末と10月初めをまたぐ請求で 80% と 70% を取り違えないためです。割合は**課税仕入れの日(商品は引渡し・役務は完了の日)**で決まり、請求書の日付や支払日ではありません。帳簿への記載などの条件があります(国税庁 インボイスQ&A 問113-3)。取引日の無い行・見つからない番号(写し間違いの恐れ)には出しません。画面の版も同じ答えです
- **登録番号の欄が空の取引先は「登録番号なし」として見ます(0.3.8)**。会計ソフトの書き出しでは、免税事業者(一人親方・フリーランスなど)の取引先は登録番号の欄が空のまま並びます。前は「登録番号の形の誤り」で毎回 要確認に出ていましたが、今は「登録番号なし(登録のない相手として扱う)」として要確認とは別の欄にまとめ、取引日があればその日の経過措置の割合(80%・70% など)を添えます。その取引先が登録して**欄に番号を入れた日は、名前が同じなら「登録番号なし → 登録中」の1行で届きます**(「一覧から外れた」「一覧に追加」の2行にしません)。欄に何か書いてあって形が違う番号は、今までどおり 形の誤り・要確認です。前の版の見張りの記録とそのまま比べられます(版を上げた日に全部の行が届くことはありません)。画面の版も同じ答えです
- **これから登録が終わる取引先を、前もって知らせます(0.3.9)**。登録の取消しを求める届出書を出した事業者は、原則 翌課税期間の初日に登録の効力を失います(国税庁 D1-70)。公表データに**判定の日より後の失効・取消の日**が載っていたら、今は登録中のまま、報告の「これから登録が終わる取引先」の欄に日付の早い順で出し、その日の経過措置の割合も添えます(JSON の `ends_on`・`ends_as`)。見張りでは**その日付が載った日に1行で届きます**(「2027-01-01 に失効になると公表されました」)。前の版は失効の当日まで何も届かず、その日以後の請求書を登録のあるつもりで受け取る恐れがありました。同じ予定は毎日は届きません。予定が消えた日も1行で届きます。前の版の見張りの記録とそのまま比べられます。画面の版も同じ答えです
- **これから登録が終わる取引先を、終わる日の予定にしてカレンダーに入れられます(0.3.24)**。届出で登録をやめる個人事業者は、多くが 1月1日に失効します(翌課税期間の初日。国税庁 D1-70)。公表データにその日が載ってから当日まで間があるので、`--ics 登録が終わる日.ics` を付けると、その日の終日の予定(名前・登録番号・その日の経過措置の割合・判定に使った公表の記録の日付・出典)を書き、**7日前に知らせます**。Google カレンダー・Outlook・iPhone のカレンダーに読み込めます。同じ取引先・同じ日は同じ予定(UID)なので、毎日上書きして読み込み直しても予定は増えません。取引日ごとに何行あっても1つの予定です。予定の無い日は空のカレンダーです。ファイルを書くだけで、通信もカレンダーへの送信もしません。画面の版も、終わる取引先がある日だけ「登録が終わる日をカレンダーに(.ics)」のボタンが出て、同じ中身(1文字まで同じ)を書き出します
- **一覧に「金額」の列があれば、登録の無い相手との取引の金額を、経過措置の割合ごとに合計します(0.3.23)**。会計ソフトの仕入・支払の書き出しのように1行=1取引で `金額`・`税込金額`・`支払額` などの列があると、その日に登録の無かった取引(取消・失効・登録日より前・登録番号なし=一人親方など)の金額を「経過措置 80%(2023-10-01〜2026-09-30): 2件 66,000円」「70%(2026-10-01〜2028-09-30)」のように区切りごとに足して、報告と画面に1つの欄で出します(JSON は `amounts`)。取引日の無い行は「割合を決められない」に、読めない金額(「未定」など)は数だけ出して合計に入れません。「110,000」「¥110,000」「110000円」「△5,000」(マイナス)・全角も読みます。`消費税額`・`単価` の列は金額にしません。金額は一覧の値をそのまま足すだけで、税額は計算しません(税込・税抜は一覧のとおり。控除できる税額は税率ごとに会計ソフトか税理士に)。確定申告の前に、9月末と10月初めをまたいだ 80% と 70% の取り違えを金額で見つけるためです。金額の列が無い一覧の答えは前の版と同じです。画面の版も同じ答え・同じ文です
- **画面の版でも「前回から変わった取引先だけ」を CSV で書き出せます(0.3.22)**。前回の結果(この端末の前回・保存した JSON)と比べた日は、結果の下に「変わった取引先だけ CSV」のボタンが出ます。中身はコマンドの `--changes-csv` と1文字まで同じ(名前・登録番号・区分(法人/個人)・変わったこと・前回・今回・取消・失効の日・確かめること・出典の行)で、Excel でそのまま開けます(式に見えるセルは動かないようにしています)。変わった取引先が無い日は見出しと出典だけの CSV です。Python を使わない経理の人も、変わった所だけをメールに添える・会計の担当に渡すことができます。端末の中で作り、どこにも送りません
- **全件データ(数百万行)をそのまま渡しても、ふつうのパソコンで動きます(0.3.20)**。国税庁の全件データは法人が地域ごとの5ファイル、個人などが別のファイルで、全部で数百万行になります(登録の数からの見込み)。前の版は全行を記録にしてから照らしていたので、メモリが足りず止まる恐れがありました。今は**あなたの取引先の一覧で使う番号(登録番号の欄と、法人番号の列から作る T+法人番号)の行だけ**を残し、ZIP の中の CSV は1行ずつ読みます(架空の50万行で使ったメモリは約0.3MB・約4秒。テストでは前の版の1/10未満)。ほかの行は「公表データの一番新しい更新」の日付だけを見て捨てるので、見張りが止まった知らせ(7日)も前と同じに働きます。判定の答えは全部を読んだときと同じです(テストで比べています)。読み終わると「公表データを読みました(○行・ファイル ○つ。うち取引先の登録番号 ○件・記録 ○件を使います)」と出ます。Python から使うときは `load_public_file(ファイル, keep=partner_numbers(取引先))`。**画面の版も同じ読み方です(0.3.21)**: 全件の ZIP を選んでも、選んだ時には読まず、「確かめる」を押した時に取引先の一覧の番号の行だけを少しずつ展開して読みます(架空の24万行・ZIP 2.1MB がスマホ幅の画面で約1秒。前の読み方では 64MB の枠に入らない大きさでも通ることをテストで確かめています)。読み終わりに同じ「公表データを読みました(…)」が出ます。取引先の一覧を変えずにもう一度押すと、読んだ物をそのまま使います。答えは全部を読んだときと同じです
- **1年(や事業年度)のうち登録の無かった日がある取引先を、日付と割合つきで出します(0.3.18)**。年末・確定申告や決算の前に `python -m invoicewatch 取引先.csv 公表データ --period 2026 --text`(事業年度なら `--period 2026-04-01:2027-03-31`・和暦の `令和8年4月1日〜令和9年3月31日` も可)。期間の中で取消・失効になった取引先、期間の途中から登録した取引先を「2026-07-01〜2026-12-31(失効)」の形で並べ、要確認に**その区間の経過措置の割合を 2026-10-01 の区切りで分けて**添えます(「2026-07-01〜2026-09-30 は80%・2026-10-01〜2026-12-31 は70%」)。取消のあと再登録した事業者は、登録の無かった間だけを出します(履歴つきのデータのとき)。JSON は行ごとの `gaps` と全体の `period`。インボイス制度の前(2023-10-01 より前)は見ません。個人事業者の取引先も同じです。画面の版でも使えます(0.3.19): 「3. 確かめる」の**期間の確かめ**の欄に 2026 などを入れる(「去年」「今年」のボタンあり)と、結果の上に「期間 … に登録の無い日があった取引先: N件」と区間の一覧が出ます(文は Python の報告と同じ。「見本を入れる」で 2026 の例が見られます)。計算も Python と同じ答えです
- **全件データに差分を重ねたとき、取消・失効の日より後の取引日を「登録中」と答える誤りを直しました(0.3.18)**。前の版は、全件データの「登録中」の記録と差分の「失効」の記録を、別々の登録の期間として見ていたため、取引日の列がある一覧で失効の日より後の取引が「登録中」になっていました(取引日の無い一覧の状態は正しく出ていました)。今は同じ登録年月日の記録は同じ期間の古い版・新しい版として、更新年月日の新しい記録だけを使います。登録年月日の違う記録(再登録)は今までどおり別の期間です。取引日の列を使っている方は、版を上げて一度確かめ直してください
- **公表の日付が後から訂正されたときも届きます(0.3.17)**。国税庁の公表データは過去に遡って直されることがあります(差分データの「訂正」)。前の版は状態(登録中・取消・失効)だけを前回と比べたので、たとえば「失効」のまま失効の日が 2026-10-01 から 2026-07-01 に早まった取引先は何も届かず、7月〜9月の請求書を登録のある相手のものとして扱ったままになる恐れがありました。今は状態が同じでも、登録年月日・取消年月日・失効年月日が前回と違えば「公表の失効年月日 2026-10-01 → 2026-07-01(2026-07-01 から 2026-09-30 までの取引の請求書を確かめてください)」の1行で届きます(変わった所だけ CSV にも「公表の日付」の行で出ます)。状態が変わった日は今までどおり状態の1行だけ・登録中の取消・失効の予定が動いたときは「これから登録が終わる」の1行・どちらかの日付が空の行(古い版の記録など)は比べないので、版を上げた日に余計な知らせは出ません。個人事業者の取引先も同じです。画面の版も同じ答えです
- **タブ区切り・UTF-16 の取引先の一覧も、そのまま入れられます(0.3.16)**。Excel の「名前を付けて保存」→「Unicode テキスト(*.txt)」は UTF-16・タブ区切り、「テキスト(タブ区切り)(*.txt)」は Shift_JIS・タブ区切りで保存されます。会計ソフト・販売管理にもタブ区切りの書き出しがあります。前の版は UTF-16 を読めずに文字化けで止まり、タブ区切りは1列と見なして「名前と登録番号の列が見つかりません」で止まっていましたが、今は文字の形(UTF-16・UTF-8・Shift_JIS)と区切り(カンマ・タブ)を見分けて、CSV と同じ答えを出します(表題の行・会計ソフトの見出しの探し方も同じ)。タブ区切りで読んだときは「取引先のタブ区切りの一覧 を読みました」と1行で知らせます。カンマ区切りで見出しが見つかる CSV は今までどおりカンマで読みます。`python -m invoicewatch 取引先.txt 公表データ --state 見張り.json --text`。画面の版もファイル(.txt・.tsv)を選ぶと端末の中で同じように読みます
- **取引先の一覧に「法人番号」の列があれば、それも使います(0.3.15)**。法人の登録番号は必ず「T+法人番号」です。会計ソフト・販売管理の取引先マスタには法人番号の列だけがあって、インボイスの登録番号の欄が空のままの法人がよくあります。前の版はその行を「登録番号なし(登録のない相手)」として経過措置の割合(70% など)を出していましたが、今は **T+法人番号 を作って公表データと照らし、登録中なら「登録番号の欄が空でも、法人番号で見ると登録中」として要確認に出します**(登録のある相手を割合で計算してしまう取り違えを防ぐ。一覧の欄に番号を入れると次回から静かになります)。T+法人番号 が公表データに無い法人は、今までどおり登録番号なしとして扱い「法人番号から作った番号も公表データになし」と添えます。**登録番号と法人番号の両方が入っている法人の行で2つが違えば、写し間違いの恐れとして要確認**にします(個人事業者の登録番号は法人番号ではないので比べません)。見出しは「法人番号」を含む列(「有無」「確認日」などは除く)。登録番号の列が無く法人番号の列だけの書き出しも読めます。法人番号は検査用数字も確かめ、合わない番号は使いません。版を上げた日は、法人番号で登録が見つかった取引先だけが「登録番号なし → 登録中」の1行で届きます。画面の版も同じ答えです
- **Excel のまま(.xlsx)の取引先の一覧を読みます(0.3.14)**。会計ソフトの書き出しを Excel で開いて「Excel ブック」で保存した物を、CSV に直さずに渡せます。最初の(隠れていない)シートを読み、表題の行・会計ソフトの見出しは CSV と同じように探します。**.xlsx の中には番号が数値のまま全部の桁で入っているので、画面で「9.23457E+12」と見えている番号も13桁で読めます**(CSV に保存し直すと下の桁が失われます。0.3.13)。日付の書式の升(「2026/9/30」「2026年9月30日」・和暦の書式も)は取引日として読み、その日の経過措置の割合も今までどおり出します。ふりがなは名前に入れません。シートが2つ以上あれば、どのシートを読んだかを1行で知らせます。古い Excel の形(.xls)・パスワードのかかったファイルは読めないので、終了コード 2 で止まり「.xlsx か CSV で保存し直してください」と出します。読むのは標準ライブラリ(zipfile と xml)だけで、通信しません。画面の版も同じ .xlsx を端末の中で読み、同じ答えを出します
- **Excel で崩れた登録番号を見分けます(0.3.13)**。T の無い13桁の番号を Excel で開いて保存し直すと、`9234567890123.0`(小数の形)・`9,234,567,890,123`(桁区切り)・`9.23457E+12`(指数の形)になります。前の版はどれも「T+13桁の数字です」とだけ出していました。今は、小数の形・桁区切り・13桁が全部残っている指数の形は番号に戻して照らし(注意を添える)、**下の桁が失われた指数の形は「Excel が番号を指数の形に変えて下の桁が失われています。会計ソフトから書き出し直すか、列を『文字列』にして入れ直してください」と出し、報告の先頭に崩れた行の数を1回だけ出します**(番号を推し量って埋めません)。崩れた同じ値の2行を写し間違いの印にもしません。画面の版も同じ答えです。前の版の見張りの記録で形の誤りだった行が戻せた日は、その行が1回だけ届きます
- **「見本商事株式会社 御中」「山田太郎様」のような敬称つきの名前や、「山田工務店(山田太郎)」「山田工務店 山田太郎」のように屋号と氏名を並べた名前でも、名前の食い違いになりません(0.3.12)**。敬称(様・御中・殿)は名前の終わりだけを、比べる時にだけ除きます(公表の名前が「焼肉御殿」なら除かずにそのまま一致)。屋号と氏名は順が逆でも、かっこ・スラッシュ・空白で区切っていても、公表の名称・屋号・通称の2つを並べた物なら一致です(「山田工務店(鈴木一郎)」のように片方が違えば今までどおり要確認)。ダウンロードデータで氏名が空の個人事業者は、かっこの外か中が屋号と合えば一致とし、氏名の部分は確かめていないと書き添えます。一覧の中に同じ番号で「山田太郎」と「山田工務店」の2行があっても、どちらも公表の名称・屋号で確かめられたなら写し間違いの印を付けません(確かめられない名前が同じ番号にあれば今までどおり印を付けます)。一覧の名前を氏名から屋号に書き直した日も「外れた」「追加」の2行で届きません。前の版の見張りの記録とそのまま比べられます。画面の版も同じ答えです
- **会計ソフトの取引先名が「見本商事」「(株)見本商事」でも、名前の食い違いになりません(0.3.11)**。名前の頭と終わりの法人の種類(株式会社・有限会社・合同会社・一般社団法人・医療法人 など、(株)・(有)・(一社) などの略し方も)を除いて同じなら、同じ相手として扱います(要確認にせず「法人の種類の書き方だけが違います」と書き添えます)。前の版は公表の名称「見本商事株式会社」とそのまま比べたので、法人の種類を省いて入れた正しい番号の取引先が毎回「名前と違います」の要確認になっていました。名前の途中の語は除かず、芯が違う名前(「見本物産」)は今までどおり要確認です。一覧の中に同じ番号で「見本商事」と「(株)見本商事」が並んでいても写し間違いの印は付けず、一覧の名前を書き直した日も「外れた」「追加」の2行で届きません。前の版の見張りの記録とそのまま比べられ、版を上げた日に余計な知らせは出ません。画面の版も同じ答えです
- **個人事業者を屋号で一覧に入れていても、名前の食い違いになりません(0.3.10)**。公表データの**主たる屋号**(`tradeName`)と**通称・旧姓**(`popularName_previousName`)も読み、取引先の名前が 公表の名称・屋号・通称 のどれかと合えば一致とします。前の版は公表の名称(氏名)とだけ比べたので、Web-API の結果では「山田工務店」で入れた正しい番号の一人親方が毎回「名前と違います」の要確認になっていました。ダウンロードデータで氏名が空でも、屋号が載っていればその屋号と比べます(合わないときは屋号を見せて一度だけ確かめてもらう注意にとどめ、要確認にはしません。一覧に氏名で入れている人もいるため)。**公表の屋号・通称が変わった日は1行で届きます**(「公表の屋号 「佐藤電気」 → 「佐藤電設」」)。前の版の見張りの記録とそのまま比べられ、版を上げた日に届くことはありません。画面の版も同じ答えです。屋号・通称は個人事業者が公表を申し出た場合だけ載る項目で、ダウンロードデータに個人の屋号がどれくらい入っているかは確かめていません
- **通信しません**。照らすのは手元のファイルだけで、取引先の一覧はどこにも送りません
- **見張りが黙って止まりません(0.3.2)**。毎日の差分の取得が止まると、取消・失効が起きても「変化なし」と出続けてしまいます。そこで、公表データの一番新しい日付(記録の更新年月日と、`diff_20261112.zip` のようなファイル名の日付の新しい方)が判定の日より**7日より古いと、報告の先頭で知らせて終了コード 2** にします(変化なしの 0 と分かれます)。日数は `--max-age 10` で変えられ、`--max-age 0` で止められます。`--changes-csv` の CSV にも「注意: 公表データが古いままです」の行が入ります。**年末年始(12月29日〜1月3日)は国税庁が差分を出さない日なので、その日数は古さに数えません(0.3.28)**。前の版は 12/25 の差分のまま 1/3 に見張ると「取得が止まった」と毎年の正月に誤って知らせました。年明けの差分は1月4日の朝6時以降に出ます

### 変わった取引先だけを CSV で受け取る(0.3.1)
```
python -m invoicewatch 取引先.csv 公表データ --state 見張り.json --changes-csv 変わった取引先.csv
```
`変わった取引先.csv` には**前回から変わった取引先だけ**が入ります(名前・登録番号・個人/法人・変わったこと・前回・今回・取消/失効の日・確かめること)。変わらない日は見出しだけ。Excel でそのまま開け、メールに添える・共有フォルダに置くのに使えます。取消・失効になった取引先には、その日付と「この日以後の取引の請求書を確かめる」を付けます。

### 確認の記録を残す(0.3.6)
```
python -m invoicewatch 取引先.csv 公表データ --state 見張り.json --log 確認の記録.csv
```
`確認の記録.csv` に、毎回**取引先ごとに1行**を書き足します(記録した日時・判定の日・公表データの一番新しい更新・名前・登録番号・個人/法人・取引日・判定・要確認・判定に使った記録の更新年月日・出典)。前の行は消しません。後から「この取引先は○月○日に、○日時点の公表データで確かめて登録中だった」と説明する手がかりになります(法令で決まった帳簿の形ではありません。税務の扱いは専門家に確かめてください)。
- 初めての日は見出しと BOM から書くので Excel でそのまま開けます
- 1行目の見出しが確認の記録と違うファイルや、Excel で Shift_JIS に保存し直したファイルには**書き足さずに終了コード 2** で止まります(ほかの大事な表を壊さない・文字化けさせない)。そのときは新しいファイル名を指定してください
- 公表データが読めなかった回は何も書きません。記録のファイルは公表データのフォルダの外に置いてください
- コマンドの版だけの機能です(ブラウザの画面は結果の CSV の書き出しを使ってください)

Windows で毎朝8時に動かす例(タスク スケジューラ。このリポジトリのフォルダ `C:\invoice-watch` に 取引先.csv と 公表データ フォルダを置いた場合):
```
schtasks /create /tn "invoice-watch" /sc daily /st 08:00 /tr "cmd /c cd /d C:\invoice-watch && python -m invoicewatch.nta_download 公表データ && python -m invoicewatch 取引先.csv 公表データ --state 見張り.json --changes-csv 変わった取引先.csv --log 確認の記録.csv"
```

## 使い方(細かい指定)
```
python -m invoicewatch examples/partners.csv examples/public_records.json --date 2026-11-11 --out 今回.json
python -m invoicewatch 取引先.csv 公表データ.json --prev 前回.json   # 変わった取引先だけ changes に出る
python -m invoicewatch 取引先.csv 公表データ --state 見張り.json --ics 登録が終わる日.ics   # 終わる日の予定(7日前に知らせる)
```
終了コードは 0 = 要確認なし、1 = 要確認あり(知らせる)、2 = 動かせなかった(ファイルが無い・読めない・形が違う)か、公表データが古い(`--state` のとき・`--max-age` 日より古い)。定期実行で「知らせ」と「見張りが止まった」を分けられます。

取引先の CSV の見出し: `名前`(または 取引先名・name)、`登録番号`(または registration_number・T番号)、`取引日`(任意)、`法人番号`(任意・0.3.15)。この見出しが無いときは、名前は「正式名称・取引先名・得意先名・仕入先名・支払先名・会社名・事業者名・名称・氏名・屋号」を含む列、登録番号は「登録番号・インボイス・適格・T番号」を含む列(「有無」「確認日」「法人番号」などの列は除く)、取引日は「取引日・取引年月日」を含む列を使います。名前の列も登録番号の列も無いときは、見つかった見出しを示して終了コード 2 で止まります(黙って0件にしません)。
CSV は UTF-8 でも Excel の Shift_JIS でも読めます。取引日は `2026-10-31`・`2026/10/31`・`2026年10月31日`・`令和8年10月31日`・`R8.10.31` の形で書けます。読めない取引日は今日の日付で黙って判定せず「要確認」にします。
公表データの出どころは `--source download`(既定・公表サイトのダウンロード)か `--source api`(Web-API)で指定し、それに合った取得元の表示を結果に付けます。CSV の書き出しでは、`=` `+` `-` `@` で始まるセルに `'` を付けて、Excel が式として動かさないようにしています。

```python
from invoicewatch import load_partners_csv, load_public_records, check_partners, diff_results
res = check_partners(partners, records, on="2026-11-11")
changes = diff_results(prev, res)
```

## ブラウザの画面(web/)
`web/index.html` を開くと、取引先の一覧(CSV)と公表データ(公表サイトのダウンロードの ZIP・見出しの無い24列の CSV・Web-API の JSON・見出しつき CSV)を入れて確かめられます。全件と差分を一緒に選ぶと、全件の上に差分を重ねます。スマホでも使えます(ZIP を開くには `DecompressionStream` のあるブラウザが必要。無ければ展開した CSV を入れてください)。
- 通信しません(Content-Security-Policy で `connect-src 'none'`。外のスクリプトも読みません)。データは端末の中だけで扱います
- 無料の版は先頭の10件まで。結果は CSV(Excel で開ける)と、次回の比較用の JSON に書き出せます。前回の結果と比べて「変わった取引先」だけを出します
- 照合の決まりは `web/watch.js`(Python の本体と同じ答えになることをテスト `tests/test_web.py` で確かめています)
- 利用規約・プライバシーポリシー(無料版): `web/terms.html`・`web/privacy.html`。問い合わせは GitHub の Issue。特定商取引法の表記は有料の版を始める前に掲げます
- 置き場の予定: Cloudflare Pages(`web/` をそのまま置く。ビルド不要)

## 公表データの用意(国税庁の決まりどおりに)
| 取り方 | 申請 | メモ |
|---|---|---|
| Web-API(num・diff・valid) | アプリケーションID(発行無料・届出と審査)が必要 | JSON(type=21)をそのまま `load_public_records` に渡せます |
| ダウンロード(全件=毎月・差分=日次で過去40日分) | 不要 | **CSV 形式の ZIP をそのまま読めます**(見出しなし・1行24列。並びは `invoicewatch.DOWNLOAD_COLUMNS`)。ダウンロードの JSON・XML 形式はまだ実物で確かめていないので、CSV 形式を選んでください |

```
# 毎日の差分を取る(新しい順に最大3日分。保存済みの日は取らない)
python -m invoicewatch.nta_download 公表データ/
# 全件(毎月)→ 差分(日付順)の順に渡すと、後のものが前のものに重なる
python -m invoicewatch 取引先.csv 公表データ/h_all_20261101_csv_005.zip 公表データ/diff_20261112.zip 公表データ/diff_20261113.zip --prev 前回.json --out 今回.json
```
- 個人事業者の氏名はダウンロードデータから削除されています(公表サイト よくある質問 3-3)。前回は名称があり今回は空、というときは「名称の変更」とは知らせません(0.2.2)
- 読めた登録番号の数を毎回表示します。1件も読めなければ「問題なし」にせず止まります(終了コード 2)
- 差分を取る部分が使うのは「公表情報ダウンロード」の差分のページと ZIP だけです。サイト利用規約が禁止している「検索機能をプログラムで取ること」はしません

- 項目名はリソース定義書 1.5版(https://www.invoice-kohyo.nta.go.jp/files/k-resource-dl.pdf)別紙1によります(registratedNumber・registrationDate・updateDate・disposalDate・expireDate・process・latest・name)。実際の応答で確かめるまでは、ほかの書き方(登録番号・取消年月日 など)も受け付けます
- **公表サイトの検索画面をプログラムで取ること(スクレイピング)は、サイト利用規約で禁止されています**。この道具はそれをしません
- 使う側の画面には、次の取得元の表示が必要です(Web-API機能利用規約 第6条。`invoicewatch.ATTRIBUTION_API` に同じ文言):
  > このサービスは、適格請求書発行事業者公表システムWeb-API機能を利用して取得した情報をもとに作成しているが、サービスの内容は国税庁によって保証されたものではない
- 公表データを第三者に渡すのは、登録番号の有効性を確かめる目的の範囲だけです(運営方針)。個人の氏名を本人の同意なく公表しないでください

## これは何ではないか
- 国税庁の公式の道具ではありません。税務の助言ではありません
- 公表データは国税庁が過去に遡って直すことがあります。大事な取引は国税庁の公表サイトでも確かめてください
- **請求書そのものが本物かは確かめません**。番号が公表データで登録中でも、AI で作った偽の請求書や振込先の書き換えは見分けられません。振込先が変わったという連絡は、請求書以外の手段(前から知っている電話番号など)で取引先に確かめてください

## テスト
```
python -m unittest discover -s tests
```
見本(examples/)の会社名と番号は架空です(番号は検査用数字だけ合わせたもの)。

## ライセンス
MIT(LICENSE)。出典と取り込んだものは LICENSES.md
