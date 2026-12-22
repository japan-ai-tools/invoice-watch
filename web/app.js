/* 取引先インボイス見張り — 画面の動き。通信しない(fetch も外部の読み込みも使わない)。 */
(function () {
  "use strict";
  var IW = window.InvoiceWatch;
  var SAMPLE_PARTNERS = "名前,登録番号,取引日\n見本商事株式会社,T9234567890123,\n(株)見本工業,T9111111111111,\n見本運輸合同会社,Ｔ３９８７６５４３２１０９８,\n見本デザイン(個人),T9555555555555,\n番号まちがい株式会社,T123,\n載っていない株式会社,T1234567890123,\n";
  var SAMPLE_RECORDS = {"lastUpdateDate": "2026-11-10", "count": "5", "divideNumber": "1", "divideSize": "1", "announcement": [{"sequenceNumber": "1", "registratedNumber": "T9234567890123", "process": "01", "correct": "0", "kind": "2", "country": "1", "latest": "1", "registrationDate": "2023-10-01", "updateDate": "2023-10-01", "disposalDate": "", "expireDate": "", "name": "見本商事株式会社"}, {"sequenceNumber": "2", "registratedNumber": "T9111111111111", "process": "04", "correct": "0", "kind": "2", "country": "1", "latest": "1", "registrationDate": "2023-10-01", "updateDate": "2026-11-05", "disposalDate": "2026-11-01", "expireDate": "", "name": "株式会社見本工業"}, {"sequenceNumber": "3", "registratedNumber": "T3987654321098", "process": "02", "correct": "0", "kind": "2", "country": "1", "latest": "1", "registrationDate": "2024-04-01", "updateDate": "2026-10-20", "disposalDate": "", "expireDate": "", "name": "新見本ロジスティクス合同会社"}, {"sequenceNumber": "4", "registratedNumber": "T9555555555555", "process": "01", "correct": "0", "kind": "1", "country": "1", "latest": "1", "registrationDate": "2023-10-01", "updateDate": "2023-10-01", "disposalDate": "", "expireDate": "2026-06-30", "name": ""}]};
  // 結果は判定した日ごとに保存する(同じ日に2回確かめても、前の日の結果=比較の土台は残る)
  var STORE_PREFIX = "invoice-watch:result:";
  var LEGACY_KEY = "invoice-watch:last";
  var $ = function (id) { return document.getElementById(id); };
  var last = null, lastChanges = null;

  $("freeLimit").textContent = IW.FREE_LIMIT;
  $("attribution").textContent = IW.ATTRIBUTION_DOWNLOAD + "。Web-API の結果を使うとき: " + IW.ATTRIBUTION_API + "。";
  var t = new Date();
  $("onDate").value = t.getFullYear() + "-" + String(t.getMonth() + 1).padStart(2, "0") + "-" + String(t.getDate()).padStart(2, "0");

  function storedKeys() {
    var ks = [];
    try {
      for (var i = 0; i < localStorage.length; i++) {
        var k = localStorage.key(i);
        if (k && (k.indexOf(STORE_PREFIX) === 0 || k === LEGACY_KEY)) ks.push(k);
      }
    } catch (e) { /* 使えない端末 */ }
    return ks;
  }
  // 判定する日(before)より前の、一番新しい保存結果。無ければ null
  function stored(before) {
    try {
      var dates = storedKeys().filter(function (k) { return k !== LEGACY_KEY; })
        .map(function (k) { return k.slice(STORE_PREFIX.length); })
        .filter(function (d) { return !before || d < before; }).sort();
      var k = dates.length ? STORE_PREFIX + dates[dates.length - 1] : LEGACY_KEY;
      var s = localStorage.getItem(k);
      return s ? JSON.parse(s) : null;
    } catch (e) { return null; }
  }
  function store(res) { try { localStorage.setItem(STORE_PREFIX + res.on, JSON.stringify(res)); } catch (e) { /* 保存できなくても動く */ } }
  function refreshStoreButtons() {
    var n = storedKeys().length;
    $("usePrevBtn").disabled = n === 0;
    $("clearBtn").disabled = n === 0;
  }
  refreshStoreButtons();
  $("clearBtn").addEventListener("click", function () {
    try { storedKeys().forEach(function (k) { localStorage.removeItem(k); }); } catch (e) { /* 何もしない */ }
    prev = null;
    $("usePrevBtn").textContent = "この端末の前回を使う";
    refreshStoreButtons();
    $("msg").textContent = "この端末に残した結果(取引先の名前を含む)を消しました";
  });

  function readFile(input, cb) {
    var f = input.files && input.files[0];
    if (!f) return;
    var rd = new FileReader();
    rd.onload = function () { cb(IW.decodeBytes(rd.result)); };
    rd.readAsArrayBuffer(f);
  }
  // 取引先の一覧: CSV か、Excel のまま(.xlsx の最初のシート。0.3.14)。.xlsx は端末の中で CSV の文字にして下の欄に入れる
  var partnersSheet = null, partnersFromFile = "";
  $("partnersFile").addEventListener("change", function () {
    var f = this.files && this.files[0];
    if (!f) return;
    partnersSheet = null;
    f.arrayBuffer().then(IW.partnersFileText).then(function (r) {
      $("partnersText").value = r.text; partnersFromFile = r.text;
      partnersSheet = r.sheet !== undefined ? { sheet: r.sheet, sheets: r.sheets } : null;
      $("msg").textContent = partnersSheet ? "Excel のシート「" + r.sheet + "」を読みました" + (r.sheets > 1 ? "(シート " + r.sheets + "つのうち最初のシート)" : "") : "";
    }).catch(function (e) { $("msg").textContent = f.name + ": " + (e.message || e); });
  });
  // 公表データのファイル(ZIP・見出しの無いダウンロード CSV・JSON・見出しつき CSV)。複数を選ぶと全件の上に差分を重ねる
  // 0.3.21: 選んだ時には読まない。「確かめる」の時に、取引先の一覧の番号の行だけを少しずつ読む(全件データ・数百万行でも止まらない)
  var recordFiles = null, fileNote = "", fileCache = null;
  function fileOrder(a, b) {
    var fa = /all/i.test(a.name) ? 0 : 1, fb = /all/i.test(b.name) ? 0 : 1;   // 全件(h_all…)を先、次に名前(日付)の順
    return fa - fb || (a.name < b.name ? -1 : a.name > b.name ? 1 : 0);
  }
  function mb(n) { return n >= 1048576 ? (Math.round(n / 104857.6) / 10) + "MB" : Math.max(1, Math.round(n / 1024)) + "KB"; }
  $("recordsFile").addEventListener("change", function () {
    var files = Array.prototype.slice.call(this.files || []).sort(fileOrder);
    if (!files.length) return;
    recordFiles = files; fileCache = null;
    var size = files.reduce(function (a, f) { return a + f.size; }, 0);
    fileNote = "(ファイル " + files.length + "個・" + mb(size) + " を選びました。「確かめる」で、取引先の番号の行だけを読みます)";
    $("recordsText").value = fileNote;
    $("msg").textContent = "";
  });
  // 選んだファイルを、取引先の番号の行だけ読む。同じ番号の集まりなら前に読んだ物を使う
  function readRecordFiles(keep) {
    var key = Object.keys(keep).sort().join(",");
    if (fileCache && fileCache.key === key) return Promise.resolve(fileCache);
    var stats = {}, parts = [], chain = Promise.resolve();
    recordFiles.forEach(function (f, i) {
      chain = chain.then(function () {
        return IW.loadPublicFile(f, keep, stats, function (rows) {
          $("msg").textContent = "公表データを読み込み中…(" + f.name + "・" + (i + 1) + "/" + recordFiles.length + "・" + rows + "行)";
        }).then(function (r) { parts.push(r); }).catch(function (e) { throw new Error(f.name + ": " + (e.message || e)); });
      });
    });
    return chain.then(function () {
      var recs = IW.mergeRecords.apply(null, parts), c = IW.countRecords(recs);
      fileCache = { key: key, records: recs, note: "公表データを読みました(" + stats.rows + "行・ファイル " + recordFiles.length + "つ。うち取引先の登録番号 " + c.numbers + "件・記録 " + c.records + "件を使います)" };
      return fileCache;
    });
  }
  $("recordsText").addEventListener("input", function () { recordFiles = null; fileCache = null; });
  var prev = null;
  $("prevFile").addEventListener("change", function () {
    readFile(this, function (s) { try { prev = JSON.parse(s); $("msg").textContent = ""; } catch (e) { prev = null; $("msg").textContent = "前回の結果の JSON が読めません"; } });
  });
  $("usePrevBtn").addEventListener("click", function () {
    prev = stored($("onDate").value);
    $("msg").textContent = prev ? "" : "この端末に、判定する日より前の結果がありません";
    this.textContent = prev ? "この端末の前回(" + prev.on + ")を使います" : "この端末の前回を使う";
  });
  // 期間の確かめ(0.3.19): 「去年」「今年」は判定する日の年で入れる(暦年。事業年度は手で書く)
  function yearOf() { var v = $("onDate").value; return /^\d{4}/.test(v) ? +v.slice(0, 4) : new Date().getFullYear(); }
  $("lastYearBtn").addEventListener("click", function () { $("period").value = String(yearOf() - 1); });
  $("thisYearBtn").addEventListener("click", function () { $("period").value = String(yearOf()); });
  $("sampleBtn").addEventListener("click", function () {
    $("partnersText").value = SAMPLE_PARTNERS;
    $("recordsText").value = JSON.stringify(SAMPLE_RECORDS, null, 1);
    $("onDate").value = "2026-11-11";
    $("period").value = "2026";   // 見本では期間の確かめも見せる(途中で取消・失効した2件が並ぶ)
  });
  // 1月の朝の見本(0.3.26。Python の --demo 1月 と同じ材料): 11/12 の結果を前回にして 2027-01-05 に確かめる。
  // 1月1日に失効した個人事業者の取引先だけが「変わった取引先」に届き、取引先でない事業者の失効2件は届かない。押せばすぐ結果が出る
  $("januaryBtn").addEventListener("click", function () {
    var d = IW.januaryDemo();
    recordFiles = null; fileCache = null; partnersSheet = null;
    $("partnersText").value = d.partnersText;
    $("recordsText").value = d.recordsText;
    $("onDate").value = d.on;
    $("period").value = "";
    prev = d.prev;
    $("usePrevBtn").textContent = "見本の前回(" + d.prevOn + ")を使います";
    $("runBtn").click();
    prev = null;   // 見本の前回は、この1回だけ。次に本当の一覧を確かめる時に混ざらない
    $("usePrevBtn").textContent = "この端末の前回を使う";
    if (!running) $("msg").textContent = "見本(架空の取引先・架空の番号): " + d.prevOn + " に記録 → 年が明けた " + d.on +
      " にもう一度確かめた結果です。届出で登録をやめた個人事業者は、多くが 1月1日に失効します(国税庁 D1-70)。" +
      "公表データの 1/5 の差分には取引先でない事業者の失効も2件ありますが、一覧の取引先だけが届きます";
    try { $("changesBox").scrollIntoView({ block: "start" }); } catch (e) { /* 古い端末はそのまま */ }
  });
  // 見本の結果はこの端末に残さない(残すと、本当の一覧を確かめる日に見本が「前回」になってしまう)
  function isSample() {
    var t = $("partnersText").value;
    return t === SAMPLE_PARTNERS || t === IW.DEMO_FILES["取引先.csv"];
  }

  function el(tag, text, cls) { var e = document.createElement(tag); if (text != null) e.textContent = text; if (cls) e.className = cls; return e; }

  function render(res, changes) {
    $("resultCard").hidden = false;
    $("resultOn").textContent = "(" + res.on + " の時点)";
    var sm = $("summary"); sm.textContent = "";
    sm.appendChild(el("span", "要確認 " + res.alerts + " 件", "pill" + (res.alerts ? " alert" : "")));
    Object.keys(IW.STATUS_JA).forEach(function (k) {
      if (res.summary[k]) sm.appendChild(el("span", IW.STATUS_JA[k] + " " + res.summary[k], "pill"));
    });
    if (res.summary.not_in_diff) sm.appendChild(el("span", IW.NOT_IN_DIFF_JA + " " + res.summary.not_in_diff, "pill"));
    // Excel で崩れた登録番号(0.3.13)は、一覧の書き出し方の問題として1回だけ知らせる
    var broken = res.results.filter(function (r) { return r.excel_damaged; }).length;
    if (broken) sm.appendChild(el("span", "登録番号が Excel で崩れた行 " + broken + " 件(列を「文字列」にして書き出し直してください)", "pill alert"));
    // 登録番号の欄が空でも、法人番号(T+法人番号)で見ると登録中の取引先(0.3.15)
    var filled = res.results.filter(function (r) { return r.number_from_corporate && r.status === "registered"; }).length;
    if (filled) sm.appendChild(el("span", "登録番号の欄が空でも法人番号で見ると登録中 " + filled + " 件(一覧に T+法人番号 を入れてください)", "pill alert"));
    var tb = $("rows"); tb.textContent = "";
    res.results.forEach(function (r) {
      var tr = el("tr", null, r.alert ? "alert" : "okrow");
      tr.appendChild(el("td", r.name));
      tr.appendChild(el("td", r.number || r.input));
      tr.appendChild(el("td", (r.alert ? "要確認・" : "") + r.status_ja, "st"));
      tr.appendChild(el("td", r.public_name));
      tr.appendChild(el("td", r.notes.join(" / ")));
      tb.appendChild(tr);
    });
    $("skipped").textContent = res.skipped ? ("無料の版は先頭の " + IW.FREE_LIMIT + " 件まで。残り " + res.skipped + " 件は確かめていません。") : "";
    // 差分だけで見た時の欄(0.3.31)。文は Python の報告と同じ(IW.diffOnlyLines)
    var db = $("diffBox"), dl = IW.diffOnlyLines(res), dr = $("diffRows"); dr.textContent = "";
    if (dl.length) {
      db.hidden = false;
      $("diffHead").textContent = dl[0].replace(/^■ /, "");
      $("diffSeen").textContent = dl[1].replace(/^■ /, "");
      dl.slice(2).forEach(function (line) { if (/^  - /.test(line)) dr.appendChild(el("li", line.replace(/^  - /, ""))); });
      $("diffNote").textContent = dl.filter(function (x) { return /^  [^-]/.test(x); }).map(function (x) { return x.trim(); })[0] || "";
    } else db.hidden = true;
    // 期間の確かめの欄(0.3.19)。文は Python の報告と同じ(IW.periodLines)
    var pb = $("periodBox"), pl = IW.periodLines(res), pg = $("periodGaps"); pg.textContent = "";
    if (pl.length) {
      pb.hidden = false;
      $("periodHead").textContent = pl[0].replace(/^■ /, "");
      pl.slice(1).forEach(function (line) {
        if (/^  - /.test(line)) pg.appendChild(el("li", line.replace(/^  - /, "")));
      });
      $("periodNote").textContent = pl.length > 1 ? pl[pl.length - 1].trim() : "";
      if (res.period.gaps) sm.insertBefore(el("span", "期間中に登録の無い日 " + res.period.gaps + " 件", "pill alert"), sm.children[1] || null);
    } else pb.hidden = true;
    // 登録の無い相手との取引の金額(0.3.23)。文は Python の報告と同じ(IW.amountLines)
    var ab = $("amountBox"), al = IW.amountLines(res).filter(function (x) { return x; }), ar = $("amountRows"); ar.textContent = "";
    if (al.length) {
      ab.hidden = false;
      $("amountHead").textContent = al[0].replace(/^■ /, "");
      al.slice(1).forEach(function (line) { if (/^  - /.test(line)) ar.appendChild(el("li", line.replace(/^  - /, ""))); });
      $("amountNote").textContent = al.filter(function (x) { return /^  [^-]/.test(x); }).map(function (x) { return x.trim(); }).join("");
    } else ab.hidden = true;
    var cb = $("changesBox"), ul = $("changes"); ul.textContent = "";
    if (changes) {
      cb.hidden = false;
      if (!changes.length) ul.appendChild(el("li", "変わった取引先はありません"));
      changes.forEach(function (c) {
        var s = c.name + "(" + (c.number || "番号なし") + "): ";
        if (c.kind === "new") s += "今回から加わった(" + c.now + ")";
        else if (c.kind === "removed") s += "一覧から外れた(前回 " + c.before + ")";
        else if (c.kind === "name") s += "公表の名称が「" + c.before + "」→「" + c.now + "」";
        else if (c.kind === "date") s += "公表の" + c.field + "が " + c.before + " → " + c.now + "(国税庁の訂正など。" + c.from + " から " + c.until + " までの取引の請求書を確かめる)";
        else if (c.kind === "trade_name") s += "公表の屋号が「" + c.before + "」→「" + c.now + "」";
        else if (c.kind === "popular_name") s += "公表の通称・旧姓が「" + c.before + "」→「" + c.now + "」";
        else if (c.kind === "ending") s += c.now ? (c.now + " に" + (c.as || "登録が終わる") + "になると公表された(この日以後の請求書を確かめる)")
          : ("前回 公表されていた " + c.before + " の取消・失効の予定が消えた");
        else s += c.before + " → " + c.now + (c.since ? "(" + c.since + " から。この日以後の取引の請求書を確かめてください)" : "");
        ul.appendChild(el("li", s));
      });
    } else cb.hidden = true;
  }

  // 一覧だけの点検の結果(0.3.28)。端末には残さない(前回の結果にしない)。通信しない
  function showPrecheck(partners, pinfo) {
    var pre = IW.precheckPartners(partners, $("onDate").value), box = $("precheckBody"), ul = null, sec = "";
    box.textContent = "";
    IW.precheckLines(pre).slice(1).forEach(function (line) {
      if (!line) { ul = null; return; }
      if (/^■ /.test(line)) { sec = line.slice(2); box.appendChild(el("h2", sec)); ul = null; return; }
      if (/^  - /.test(line)) {
        if (!ul) { ul = el("ul", null, "changes"); box.appendChild(ul); }
        ul.appendChild(el("li", line.slice(4), sec.indexOf("照らす前に直す所") === 0 ? "alert" : null));
        return;
      }
      box.appendChild(el("p", line.trim(), "note")); ul = null;
    });
    $("precheckHead").textContent = "一覧の点検 — 取引先 " + pre.total + "件(直す所 " + pre.fix.length + "件)";
    $("precheckCard").hidden = false;
    $("resultCard").hidden = true;
    last = null; lastChanges = null;
    $("msg").textContent = [IW.describeColumns(pinfo)].filter(function (x) { return x; }).join(" ");
    return pre;
  }

  var running = false;
  $("runBtn").addEventListener("click", function () {
    if (running) return;
    $("msg").textContent = "";
    var pinfo, partners;
    try {
      pinfo = IW.readPartnersCsv($("partnersText").value);
      if (partnersSheet && $("partnersText").value === partnersFromFile) { pinfo.sheet = partnersSheet.sheet; pinfo.sheets = partnersSheet.sheets; }
      partners = pinfo.partners;
      if (!partners.length) throw new Error("取引先の一覧が空です(1行目は見出し: 名前,登録番号,取引日)");
    } catch (e) { $("msg").textContent = e.message || String(e); return; }
    // 公表データがまだ無い時は止めずに、一覧だけを点検する(0.3.28・Python の「python -m invoicewatch 取引先.csv」と同じ)
    if (!$("recordsText").value.trim()) { showPrecheck(partners, pinfo); return; }
    $("precheckCard").hidden = true;
    function finish(records, note, names) {
      var period = $("period").value.trim();
      // 選んだ公表データが全部 差分なら、差分だけで見る(0.3.31・Python の自動と同じ)。前回と比べる・期間の確かめの時は今までどおり
      var diffOnly = IW.autoDiffOnly(names, !!prev || !!period);
      var res = IW.checkPartners(partners, records, $("onDate").value, IW.FREE_LIMIT, period || null, diffOnly);
      var changes = prev ? IW.diffResults(prev, res) : null;
      last = res; lastChanges = changes;
      // 差分だけの結果は「前回」にしない(次に全件で確かめた日に、差分に出てこなかった取引先が全部「変わった」と届いてしまう)
      if (!isSample() && !diffOnly) { store(res); refreshStoreButtons(); }
      if (diffOnly) note = [note, "選んだ公表データが全部 差分なので、差分だけで見ました(差分に出てこない取引先は「この期間に変更なし」。登録の有無まで見るなら全件データも選んでください)"].filter(function (x) { return x; }).join(" ");
      // 前回と比べた日だけ「変わった取引先だけ CSV」を出す(0.3.22。Python の --changes-csv と同じ中身)
      $("changesCsvBtn").hidden = !changes;
      // これから登録が終わる取引先がある日だけ「カレンダーに入れる(.ics)」を出す(0.3.24。Python の --ics と同じ中身)
      var nEnd = IW.endingCount(res);
      $("icsBtn").hidden = !nEnd;
      if (nEnd) $("icsBtn").textContent = "登録が終わる日をカレンダーに(.ics・" + nEnd + "件)";
      render(res, changes);
      // 会計ソフトの書き出しなど、決まった見出しでない時だけ「どの列を使ったか」を出す
      $("msg").textContent = [note, IW.describeColumns(pinfo)].filter(function (x) { return x; }).join(" ");
    }
    if (recordFiles && $("recordsText").value === fileNote) {
      running = true; $("runBtn").disabled = true;
      $("msg").textContent = "公表データを読み込み中…";
      readRecordFiles(IW.partnerNumbers(partners)).then(function (c) { finish(c.records, c.note, recordFiles.map(function (f) { return f.name; })); })
        .catch(function (e) { $("msg").textContent = e.message || String(e); })
        .then(function () { running = false; $("runBtn").disabled = false; });
      return;
    }
    try { finish(IW.loadPublicRecords($("recordsText").value), ""); } catch (e) { $("msg").textContent = e.message || String(e); }
  });

  function download(name, text, type) {
    var b = new Blob([text], { type: type });
    var a = document.createElement("a");
    a.href = URL.createObjectURL(b); a.download = name;
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(function () { URL.revokeObjectURL(a.href); }, 1000);
  }
  $("csvBtn").addEventListener("click", function () { if (last) download("取引先の確認_" + last.on + ".csv", "﻿" + IW.resultsToCsv(last), "text/csv"); });
  $("changesCsvBtn").addEventListener("click", function () {
    if (last && lastChanges) download("変わった取引先_" + last.on + ".csv", "\ufeff" + IW.changesToCsv(last, lastChanges), "text/csv");
  });
  $("icsBtn").addEventListener("click", function () {
    if (last) download("登録が終わる日_" + last.on + ".ics", IW.endingToIcs(last), "text/calendar");
  });
  $("jsonBtn").addEventListener("click", function () { if (last) download("取引先の確認_" + last.on + ".json", JSON.stringify(last, null, 1), "application/json"); });
})();
