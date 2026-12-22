/* 取引先インボイス見張り — 照合の本体(ブラウザ版)。invoicewatch/watch.py と同じ決まり。
 * 通信しない。取引先の一覧と国税庁の公表データ(人が入れたもの)を照らすだけ。
 * 項目名はリソース定義書 1.5版(https://www.invoice-kohyo.nta.go.jp/files/k-resource-dl.pdf)の別紙1による。
 * ブラウザでは window.InvoiceWatch、node では module.exports。
 */
(function (root) {
  "use strict";

  // Web-API機能利用規約 第6条の文言(そのまま。変えない)
  var ATTRIBUTION_API = "このサービスは、適格請求書発行事業者公表システムWeb-API機能を利用して取得した情報をもとに作成しているが、" +
    "サービスの内容は国税庁によって保証されたものではない";
  var ATTRIBUTION_DOWNLOAD = "出典：国税庁適格請求書発行事業者公表サイト（国税庁）（https://www.invoice-kohyo.nta.go.jp/download/index.html）" +
    "をもとに、取引先の一覧と照らすため加工して作成";

  var FREE_LIMIT = 10; // 無料の版で確かめる取引先の数

  var STATUS_JA = {
    registered: "登録中",
    revoked: "取消",
    expired: "失効",
    not_yet: "登録日より前",
    not_found: "公表データに見つからない",
    deleted: "公表データから削除",
    bad_number: "登録番号の形の誤り",
    no_date: "日付が無く判定できない",
    no_number: "登録番号なし(登録のない相手として扱う)"
  };
  // 差分だけで見たとき(0.3.31・Python の NOT_IN_DIFF と同じ文)。差分に出てこない番号は「見つからない」と騒がない
  var NOT_IN_DIFF = "not_in_diff";
  var NOT_IN_DIFF_JA = "差分に出てこない(この期間に変更なし)";
  var NOT_IN_DIFF_NOTE = "渡した差分の期間に、この登録番号の変更(取消・失効・名称など)はありません。" +
    "登録しているか自体は、全件データか公表サイトで確かめてください";
  var STATUS_JA_END = { revoked: "取消", expired: "失効" };
  var ALERT = { revoked: 1, expired: 1, not_found: 1, deleted: 1, bad_number: 1, not_yet: 1, no_date: 1 };

  var NUM_KEYS = ["registratedNumber", "registrationNumber", "registration_number", "number", "登録番号"];
  var KEYMAP = {
    registrationDate: ["registrationDate", "登録年月日", "registration_date"],
    updateDate: ["updateDate", "更新年月日", "update_date"],
    disposalDate: ["disposalDate", "取消年月日", "disposal_date"],
    expireDate: ["expireDate", "失効年月日", "expire_date"],
    process: ["process", "事業者処理区分"],
    latest: ["latest", "最新履歴"],
    kind: ["kind", "人格区分"],
    name: ["name", "氏名又は名称", "名称"],
    // 主たる屋号・通称(旧姓)。個人事業者が公表を申し出た場合だけ載る(0.3.10)
    tradeName: ["tradeName", "主たる屋号", "屋号"],
    popularName: ["popularName_previousName", "通称・旧姓", "通称"]
  };

  function nfkc(s) { return String(s == null ? "" : s).normalize("NFKC"); }

  function corporateCheckDigit(base12) {
    var d = base12.split("").map(Number).reverse();
    var s = 0;
    for (var i = 0; i < d.length; i++) s += d[i] * (i % 2 === 0 ? 1 : 2);
    return 9 - (s % 9);
  }

  // Excel で崩れた登録番号(0.3.13。Python の normalize_regno と同じ)。小数の形・桁区切り・13桁が残る指数の形は戻し、
  // 桁が失われた指数の形(1.23457E+12)は理由と直し方を出す
  var EXCEL_EXP_NOTE = "Excel が登録番号を数値として扱い、指数の形(1.23457E+12 など)に変えたため下の桁が失われています。" +
    "会計ソフトから書き出し直すか、Excel で列を「文字列」にしてから番号を入れ直してください(番号の頭に T を付けておくと崩れません)";
  var EXCEL_EXP = /^T?([0-9])(?:[.,]([0-9]*))?E\+?([0-9]{1,3})$/i;
  var EXCEL_DEC = /^(T?[0-9]{13})[.,]0+$/;
  var EXCEL_COMMA = /^T?[0-9]{1,3}(?:,[0-9]{3})+$/;

  function fromExcel(n) {
    var m = EXCEL_DEC.exec(n);
    if (m) return [m[1], "Excel の小数の形(末尾の .0)を除きました"];
    if (EXCEL_COMMA.test(n) && n.replace(/,/g, "").replace(/^T/, "").length === 13) {
      return [n.replace(/,/g, ""), "Excel の桁区切りのカンマを除きました"];
    }
    m = EXCEL_EXP.exec(n);
    if (m && Number(m[3]) === 12) {
      var raw = m[1] + (m[2] || "");
      if (raw.length > 13 && raw.slice(13).replace(/0/g, "") === "") raw = raw.slice(0, 13);
      if (raw.length === 13) return [raw, null];
    }
    return [null, null];
  }

  function isExcelDamaged(value) {
    if (value == null) return false;
    var n = nfkc(value).replace(/\s/g, "");
    return EXCEL_EXP.test(n) && normalizeRegno(value)[0] === null;
  }

  function normalizeRegno(value) {
    var notes = [];
    if (value == null || String(value).trim() === "") return [null, ["登録番号がありません"]];
    var n = nfkc(value).replace(/[\s\-‐−ー―]/g, "");
    if (n.charAt(0) === "t") n = "T" + n.slice(1);
    if (EXCEL_DEC.test(n) || EXCEL_EXP.test(n) || EXCEL_COMMA.test(n)) {
      var fx = fromExcel(n);
      if (fx[0] === null && EXCEL_EXP.test(n)) return [null, [EXCEL_EXP_NOTE + "(入力: " + value + ")"]];
      if (fx[0] === null) return [null, ["登録番号は「T+13桁の数字」です(入力: " + value + ")"]];
      notes.push(fx[1] || ("Excel の指数の形(" + value + ")から 13桁を戻しました。会計ソフトの番号と同じか一度だけ確かめてください"));
      n = fx[0].charAt(0) === "T" ? fx[0] : "T" + fx[0];
    }
    if (/^\d{13}$/.test(n)) { n = "T" + n; notes.push("先頭の T を補いました"); }
    if (!/^T\d{13}$/.test(n)) return [null, ["登録番号は「T+13桁の数字」です(入力: " + value + ")"]];
    if (n !== String(value) && notes.length === 0) notes.push(n + " に整えました");
    if (Number(n.charAt(1)) !== corporateCheckDigit(n.slice(2))) {
      notes.push("法人番号の検査用数字と合いません(法人なら番号の誤り。個人事業者の番号はこの検査の対象外)");
    }
    return [n, notes];
  }

  // 一覧の中で同じ登録番号が別の名前の取引先にも使われていれば印を付ける(0.3.3。Python の _mark_same_number と同じ)
  function markSameNumber(results) {
    var names = new Map(), sure = new Map();
    results.forEach(function (r) {
      var nm = sameKey(r.name);
      if (!r.number || !nm) return;
      if (!names.has(r.number)) names.set(r.number, new Map());
      if (!names.get(r.number).has(nm)) names.get(r.number).set(nm, r.name);
      // 公表の名称・屋号・通称で名前を確かめられた行か(0.3.12)
      var k = r.number + "\u0000" + nm;
      sure.set(k, (sure.has(k) ? sure.get(k) : true) && r.name_match === true);
    });
    results.forEach(function (r) {
      var seen = names.get(r.number);
      if (!seen || seen.size < 2) return;
      var mine = sameKey(r.name), others = [];
      var meSure = sure.get(r.number + "\u0000" + mine) === true;
      seen.forEach(function (v, k) { if (k !== mine && !(meSure && sure.get(r.number + "\u0000" + k) === true)) others.push(v); });
      if (!mine || !others.length) return;
      r.same_number_as = others;
      r.notes.push("一覧の中で同じ登録番号が「" + others.join("」「") + "」にも使われています。" +
        "どちらかの番号の写し間違いの恐れがあります(同じ相手の別の呼び名なら問題ありません)");
    });
  }

  function normName(s) {
    s = nfkc(s).replace(/[\s・.,、。]/g, "");
    var pairs = [["(株)", "株式会社"], ["(有)", "有限会社"], ["(同)", "合同会社"], ["(合)", "合同会社"],
      ["㈱", "株式会社"], ["㈲", "有限会社"]];
    for (var i = 0; i < pairs.length; i++) s = s.split(pairs[i][0]).join(pairs[i][1]);
    return s;
  }

  // 法人の種類(Python の LEGAL_FORMS と同じ。0.3.11)。名前の頭と終わりの法人の種類だけを除いて比べる。長い語から先に
  var LEGAL_FORMS = ["株式会社", "有限会社", "合同会社", "合資会社", "合名会社", "一般社団法人", "一般財団法人", "公益社団法人", "公益財団法人",
    "特定非営利活動法人", "npo法人", "医療法人社団", "医療法人財団", "医療法人", "社会福祉法人", "学校法人", "宗教法人",
    "税理士法人", "弁護士法人", "司法書士法人", "行政書士法人", "社会保険労務士法人", "監査法人", "農事組合法人",
    "(資)", "(名)", "(一社)", "(一財)", "(公社)", "(公財)", "(特非)", "(医)", "(福)", "(学)", "(宗)", "(税)", "(社)", "(財)"]
    .filter(function (f, i, a) { return a.indexOf(f) === i; })
    .sort(function (x, y) { return y.length - x.length || (x < y ? -1 : (x > y ? 1 : 0)); });

  function coreName(s) {
    var n = normName(s).toLowerCase(), changed = true;
    while (changed && n) {
      changed = false;
      for (var i = 0; i < LEGAL_FORMS.length; i++) {
        var f = LEGAL_FORMS[i];
        if (n.length > f.length && n.slice(0, f.length) === f) { n = n.slice(f.length); changed = true; break; }
        if (n.length > f.length && n.slice(-f.length) === f) { n = n.slice(0, -f.length); changed = true; break; }
      }
    }
    return LEGAL_FORMS.indexOf(n) >= 0 ? "" : n;
  }

  function sameKey(s) { return coreName(s) || normName(s); }

  // 敬称と、屋号・氏名を並べるときの区切り(Python の HONORIFICS・_combined_hit と同じ。0.3.12)
  var HONORIFICS = ["御中", "さま", "様", "殿"];
  var SEPARATORS = /[()\[\]{}「」『』【】〔〕<>\/|\\]/g;
  function withoutHonorific(n) {
    for (var i = 0; i < HONORIFICS.length; i++) {
      var h = HONORIFICS[i];
      if (n.length > h.length && n.slice(-h.length) === h) return n.slice(0, -h.length);
    }
    return n;
  }
  function nameParts(name) {
    return withoutHonorific(normName(name)).split(SEPARATORS).filter(function (x) { return x; });
  }
  function combinedHit(name, pub, others) {
    var vals = (pub ? [["名称", pub]] : []).concat(others);
    if (!vals.length) return null;
    var keys = new Map();
    vals.forEach(function (lv) {
      var ks = [normName(lv[1]), coreName(lv[1])];
      ks.forEach(function (k, i) {
        if (!k || (i === 1 && k === ks[0])) return;
        var kk = k.replace(SEPARATORS, "");
        if (!keys.has(kk)) keys.set(kk, lv);
      });
    });
    var parts = nameParts(name), flat = parts.join("");
    var mine = withoutHonorific(normName(name));
    if (mine !== normName(name)) {
      var cand = [normName(mine), coreName(mine)];
      for (var c = 0; c < cand.length; c++) {
        var kc = cand[c] ? cand[c].replace(SEPARATORS, "") : "";
        if (kc && keys.has(kc)) { var lv = keys.get(kc); return "敬称(様・御中など)を除くと公表の" + lv[0] + "「" + lv[1] + "」と一致しました"; }
      }
    }
    var items = [];
    keys.forEach(function (v, k) { items.push([k, v]); });
    for (var a = 0; a < items.length; a++) {
      for (var b = 0; b < items.length; b++) {
        var A = items[a], B = items[b];
        if (A[1][0] !== B[1][0] && flat === A[0] + B[0]) {
          return "公表の" + A[1][0] + "「" + A[1][1] + "」と" + B[1][0] + "「" + B[1][1] + "」を並べた名前と一致しました";
        }
      }
    }
    if (!pub && parts.length >= 2) {
      for (var p = 0; p < parts.length; p++) {
        if (keys.has(parts[p])) {
          var hv = keys.get(parts[p]);
          return "公表の" + hv[0] + "「" + hv[1] + "」と一致しました(かっこの中・外のもう片方は公表データに氏名が無いため確かめていません)";
        }
      }
    }
    return null;
  }

  function get(rec, keys) {
    for (var i = 0; i < keys.length; i++) {
      var v = rec[keys[i]];
      if (v !== undefined && v !== null && v !== "") return v;
    }
    return "";
  }

  // "2026-11-01" などを "20261101" の数の文字にそろえる(比べるため)。正しくない日付は null
  var ERA = { "令和": 2018, "R": 2018, "平成": 1988, "H": 1988, "昭和": 1925, "S": 1925 };
  // 「2026-11-01」「2026年11月1日」「令和8年11月1日」「R8.11.1」などを "2026-11-01" にそろえる。読めない日付は null
  function toDate(s) {
    s = nfkc(s).trim().toUpperCase().replace("元年", "1年");
    var y, mo, d, m = /^([0-9]{4})(?:[-\/.]|年)?([0-9]{1,2})(?:[-\/.]|月)?([0-9]{1,2})日?$/.exec(s);
    if (m) { y = +m[1]; mo = +m[2]; d = +m[3]; }
    else {
      m = /^(令和|平成|昭和|R|H|S)\s*([0-9]{1,2})(?:[-\/.]|年)([0-9]{1,2})(?:[-\/.]|月)([0-9]{1,2})日?$/.exec(s);
      if (!m) return null;
      y = ERA[m[1]] + (+m[2]); mo = +m[3]; d = +m[4];
    }
    var t = new Date(Date.UTC(y, mo - 1, d));
    if (t.getUTCFullYear() !== y || t.getUTCMonth() !== mo - 1 || t.getUTCDate() !== d) return null;
    return y + "-" + (mo < 10 ? "0" : "") + mo + "-" + (d < 10 ? "0" : "") + d;
  }

  // Shift_JIS(ExcelのCSV)も読む。UTF-8 で読めなければ shift_jis で読み直す
  // UTF-16(Excel の「Unicode テキスト」で保存した一覧・タブ区切り。0.3.16)も読む。Python の decode_text と同じ決まり
  function utf16Kind(b) {
    if (b[0] === 0xff && b[1] === 0xfe) return "utf-16le";
    if (b[0] === 0xfe && b[1] === 0xff) return "utf-16be";
    // UTF-8・Shift_JIS の文字には 0 のバイトが無い。BOM なしでも、0 のバイトが片側に多く並べば UTF-16(Python と同じ)
    var n = Math.floor(Math.min(b.length, 200) / 2) * 2, odd = 0, even = 0;
    for (var i = 0; i < n; i++) { if (b[i] === 0) { if (i % 2) odd++; else even++; } }
    if (odd && odd >= 2 * even) return "utf-16le";  // 「一」U+4E00 のように下の桁が 0 の漢字もあるので、多い側で決める
    if (even && even >= 2 * odd) return "utf-16be";
    return null;
  }
  function decodeBytes(buf) {
    var b = buf instanceof Uint8Array ? buf : new Uint8Array(buf);
    var k = utf16Kind(b);
    if (k) {
      try { return new TextDecoder(k, { fatal: true }).decode(b).replace(/^\ufeff/, ""); } catch (e) { /* 下で読む */ }
    }
    buf = b;
    try { return new TextDecoder("utf-8", { fatal: true }).decode(buf).replace(/^\ufeff/, ""); }
    catch (e) { return new TextDecoder("shift_jis").decode(buf); }
  }

  function today() {
    var t = new Date();
    return toDate(t.getFullYear() + "-" + (t.getMonth() + 1) + "-" + t.getDate());
  }

  // CSV(RFC 4180 の引用符つきも)を行の配列に
  function parseCsv(text) {
    return parseCsvRaw(text).filter(function (r) { return !(r.length === 1 && r[0].trim() === ""); });
  }

  // 空の行も残す(行の番号を数えるため)
  function parseCsvRaw(text, delim) {
    delim = delim || ",";
    text = String(text).replace(/^﻿/, "");
    var rows = [], row = [], f = "", q = false;
    for (var i = 0; i < text.length; i++) {
      var c = text.charAt(i);
      if (q) {
        if (c === '"') { if (text.charAt(i + 1) === '"') { f += '"'; i++; } else q = false; }
        else f += c;
      } else if (c === '"') q = true;
      else if (c === delim) { row.push(f); f = ""; }
      else if (c === "\n" || c === "\r") {
        if (c === "\r" && text.charAt(i + 1) === "\n") i++;
        row.push(f); rows.push(row); row = []; f = "";
      } else f += c;
    }
    if (f !== "" || row.length) { row.push(f); rows.push(row); }
    return rows;
  }

  function csvDicts(text) {
    var rows = parseCsv(text);
    if (!rows.length) return { heads: [], items: [] };
    var heads = rows[0].map(function (h) { return h.trim(); });
    var items = rows.slice(1).map(function (r, i) {
      var o = {};
      heads.forEach(function (h, j) { o[h] = (r[j] || "").trim(); });
      // 見出しより列が多い行(名前に引用符なしのカンマ など)。余った列は使わない
      var extra = r.slice(heads.length).some(function (v) { return String(v).trim() !== ""; });
      if (extra) Object.defineProperty(o, "__extraLine", { value: i + 2, enumerable: false });
      return o;
    });
    return { heads: heads, items: items };
  }

  function record(raw) {
    var num = normalizeRegno(get(raw, NUM_KEYS))[0];
    if (!num) return null;
    var r = { number: num };
    Object.keys(KEYMAP).forEach(function (k) { r[k] = String(get(raw, KEYMAP[k])).trim(); });
    return r;
  }

  // 公表サイトのダウンロードの CSV(全件・差分)は見出しの行が無く、1行24列。並びは invoicewatch/watch.py の DOWNLOAD_COLUMNS と同じ
  var DOWNLOAD_COLUMNS = ["sequenceNumber", "registratedNumber", "process", "correct", "kind", "country", "latest",
    "registrationDate", "updateDate", "disposalDate", "expireDate",
    "address", "addressPrefectureCode", "addressCityCode",
    "addressRequest", "addressRequestPrefectureCode", "addressRequestCityCode",
    "kana", "name", "addressInside", "addressInsidePrefectureCode", "addressInsideCityCode",
    "tradeName", "popularName_previousName"];
  var DL_ROW = /^\s*\d+\s*,\s*"?T\d{13}/;

  function downloadRows(text) {
    var out = [];
    parseCsv(text).forEach(function (cols, i) {
      if (!cols.some(function (c) { return String(c).trim() !== ""; })) return;
      if (cols.length !== DOWNLOAD_COLUMNS.length)
        throw new Error("ダウンロードの CSV の " + (i + 1) + "行目が " + cols.length + "列です(24列のはず)。国税庁のファイルの形が変わった可能性があります");
      var o = {};
      DOWNLOAD_COLUMNS.forEach(function (k, j) { o[k] = cols[j]; });
      out.push(o);
    });
    return out;
  }

  function loadPublicRecords(data) {
    var rows = null;
    if (typeof data === "string") {
      var t = data.replace(/^\ufeff/, "").trim();
      if (t.charAt(0) === "[" || t.charAt(0) === "{") data = JSON.parse(t);
      else if (DL_ROW.test(t)) rows = downloadRows(t);
      else {
        var c = csvDicts(t);
        var ok = c.heads.some(function (h) { return NUM_KEYS.indexOf(h) >= 0; });
        if (!ok) throw new Error("公表データの CSV の形が分かりません(1行目に「登録番号」の見出しも、ダウンロードの CSV の形もありません)");
        rows = c.items;
      }
    }
    if (rows === null) {
      if (Array.isArray(data)) rows = data;
      else if (data && typeof data === "object") rows = data.announcement || data.announcements || data.records || [];
      else throw new Error("公表データの形が分かりません");
    }
    var out = {};
    rows.forEach(function (raw) {
      if (!raw || typeof raw !== "object") return;
      var r = record(raw);
      if (r) (out[r.number] = out[r.number] || []).push(r);
    });
    // 1件も読めないのに「問題なし」と出さない(Python の本体と同じ)
    if (!Object.keys(out).length) throw new Error("公表データから登録番号を1件も読めませんでした。ファイルの中身と形を確かめてください");
    return out;
  }

  // 全件の上に差分を重ねる(古い順に渡す)。同じ番号の記録は履歴として全部残す(Python の merge_records と同じ)
  function mergeRecords() {
    var out = {};
    Array.prototype.forEach.call(arguments, function (part) {
      Object.keys(part || {}).forEach(function (num) { out[num] = (out[num] || []).concat(part[num]); });
    });
    return out;
  }

  function countRecords(records) {
    var nums = Object.keys(records);
    return { numbers: nums.length, records: nums.reduce(function (a, k) { return a + records[k].length; }, 0) };
  }

  // ZIP(公表サイトの全件・差分)の中の CSV を全部読む。署名(.asc)は読まない。
  // 通信しない。展開はブラウザ・node に入っている DecompressionStream("deflate-raw") を使う
  function u16(b, o) { return b[o] | (b[o + 1] << 8); }
  function u32(b, o) { return (b[o] | (b[o + 1] << 8) | (b[o + 2] << 16) | (b[o + 3] << 24)) >>> 0; }

  function inflateRaw(bytes) {
    if (typeof DecompressionStream === "undefined")
      return Promise.reject(new Error("このブラウザは ZIP を開けません(DecompressionStream がありません)。ZIP を展開して CSV を入れてください"));
    var ds = new DecompressionStream("deflate-raw");
    var w = ds.writable.getWriter();
    w.write(bytes); w.close();
    return new Response(ds.readable).arrayBuffer().then(function (ab) { return new Uint8Array(ab); });
  }

  function readDownloadZip(buf) {
    var b = buf instanceof Uint8Array ? buf : new Uint8Array(buf);
    var eocd = -1;
    for (var i = b.length - 22; i >= Math.max(0, b.length - 22 - 65535); i--) {
      if (u32(b, i) === 0x06054b50) { eocd = i; break; }
    }
    if (eocd < 0) return Promise.reject(new Error("ZIP として読めません(終わりの印がありません)"));
    var n = u16(b, eocd + 10), off = u32(b, eocd + 16), entries = [];
    var dec = new TextDecoder("utf-8");
    for (var k = 0; k < n; k++) {
      if (u32(b, off) !== 0x02014b50) return Promise.reject(new Error("ZIP として読めません(目次が壊れています)"));
      var method = u16(b, off + 10), csize = u32(b, off + 20), nlen = u16(b, off + 28),
        xlen = u16(b, off + 30), clen = u16(b, off + 32), loc = u32(b, off + 42);
      var name = dec.decode(b.subarray(off + 46, off + 46 + nlen));
      entries.push({ name: name, method: method, csize: csize, loc: loc });
      off += 46 + nlen + xlen + clen;
    }
    var csvs = entries.filter(function (e) { return /\.csv$/i.test(e.name); })
      .sort(function (a, c) { return a.name < c.name ? -1 : a.name > c.name ? 1 : 0; });
    if (!csvs.length) return Promise.reject(new Error("ZIP の中に CSV がありません(CSV 形式のファイルを選んでください)"));
    return Promise.all(csvs.map(function (e) {
      if (u32(b, e.loc) !== 0x04034b50) return Promise.reject(new Error("ZIP として読めません(" + e.name + ")"));
      var start = e.loc + 30 + u16(b, e.loc + 26) + u16(b, e.loc + 28);
      var data = b.subarray(start, start + e.csize);
      if (e.method === 0) return Promise.resolve(data);
      if (e.method === 8) return inflateRaw(data);
      return Promise.reject(new Error("ZIP の圧縮の方式(" + e.method + ")に対応していません"));
    })).then(function (parts) {
      var texts = parts.map(function (p) { return new TextDecoder("utf-8").decode(p).replace(/^\ufeff/, "").replace(/\n+$/, ""); });
      return texts.join("\n") + "\n";
    });
  }

  // ---- Excel のまま(.xlsx)の取引先の一覧(0.3.14)。Python の read_xlsx_rows と同じ答え。通信しない ----
  var XLSX_DATE_IDS = {};
  [[14, 22], [27, 36], [50, 58]].forEach(function (r) { for (var i = r[0]; i <= r[1]; i++) XLSX_DATE_IDS[i] = true; });
  var XLSX_OLD_NOTE = "古い Excel の形(.xls)か、パスワードのかかった Excel のファイルは読めません。" +
    "Excel で「名前を付けて保存」→「Excel ブック(.xlsx)」か「CSV UTF-8」で保存し直してください";
  function xmlUnescape(s) {
    return String(s || "").replace(/&(#x[0-9a-fA-F]+|#[0-9]+|lt|gt|amp|quot|apos);/g, function (m, e) {
      if (e[0] === "#") return String.fromCodePoint(e[1] === "x" ? parseInt(e.slice(2), 16) : parseInt(e.slice(1), 10));
      return { lt: "<", gt: ">", amp: "&", quot: "\"", apos: "'" }[e];
    });
  }
  function ooxmlText(s) { return String(s || "").replace(/_x([0-9A-Fa-f]{4})_/g, function (m, h) { return String.fromCharCode(parseInt(h, 16)); }); }
  function xmlAttrs(s) {
    var o = {}, re = /([\w:.-]+)\s*=\s*("([^"]*)"|'([^']*)')/g, m;
    while ((m = re.exec(s || ""))) { var k = m[1].replace(/^.*:/, ""); o[k] = xmlUnescape(m[3] !== undefined ? m[3] : m[4]); }
    return o;
  }
  // <t> の文字を全部つなぐ。ふりがな(rPh)は除く
  function siText(inner) {
    var s = String(inner || "").replace(/<(?:\w+:)?rPh\b[\s\S]*?<\/(?:\w+:)?rPh>/g, "").replace(/<(?:\w+:)?phoneticPr\b[^>]*\/>/g, "");
    var out = "", re = /<(?:\w+:)?t(?:\s[^>]*)?(?:\/>|>([\s\S]*?)<\/(?:\w+:)?t>)/g, m;
    while ((m = re.exec(s))) out += xmlUnescape(m[1] || "");
    return ooxmlText(out);
  }
  function dateFormat(code) {
    var c = String(code || "").replace(/"[^"]*"|\[[^\]]*\]|\\./g, "").toLowerCase();
    if (/[ydeg]/.test(c)) return true;
    return c.indexOf("m") >= 0 && c.indexOf("h") < 0 && c.indexOf("s") < 0;
  }
  function colIndex(ref) {
    var m = /^([A-Za-z]+)/.exec(ref || "");
    if (!m) return null;
    var n = 0;
    m[1].toUpperCase().split("").forEach(function (ch) { n = n * 26 + (ch.charCodeAt(0) - 64); });
    return n - 1;
  }
  // 数値の升を文字に(Python の _number_text と同じ)。整数は指数を使わず全部の桁
  function numberText(v, asDate, base) {
    var s = String(v || "").trim();
    var m = /^([+-]?)(\d*)(?:\.(\d*))?(?:[eE]([+-]?\d+))?$/.exec(s);
    if (!s || !m || (m[2] === "" && (m[3] || "") === "")) return v || "";
    var digits = (m[2] || "") + (m[3] || ""), point = (m[2] || "").length + (m[4] ? parseInt(m[4], 10) : 0);
    digits = digits.replace(/^0+/, function (z) { point -= z.length; return ""; });
    if (!digits) return "0";
    var neg = m[1] === "-";
    if (asDate && !neg) {
      var n = Number(s);
      if (n > 0 && n < 2958466) {
        var t = new Date(Date.UTC(base[0], base[1] - 1, base[2]) + Math.floor(n) * 86400000);
        return t.getUTCFullYear() + "-" + String(t.getUTCMonth() + 1).padStart(2, "0") + "-" + String(t.getUTCDate()).padStart(2, "0");
      }
    }
    var intPart, frac;
    if (point <= 0) { intPart = "0"; frac = new Array(-point + 1).join("0") + digits; }
    else if (point >= digits.length) { intPart = digits + new Array(point - digits.length + 1).join("0"); frac = ""; }
    else { intPart = digits.slice(0, point); frac = digits.slice(point); }
    frac = frac.replace(/0+$/, "");
    return (neg ? "-" : "") + intPart + (frac ? "." + frac : "");
  }
  function zipEntries(b) {
    var eocd = -1;
    for (var i = b.length - 22; i >= Math.max(0, b.length - 22 - 65535); i--) {
      if (u32(b, i) === 0x06054b50) { eocd = i; break; }
    }
    if (eocd < 0) throw new Error("ZIP として読めません(終わりの印がありません)");
    var n = u16(b, eocd + 10), off = u32(b, eocd + 16), entries = [];
    var dec = new TextDecoder("utf-8");
    for (var k = 0; k < n; k++) {
      if (u32(b, off) !== 0x02014b50) throw new Error("ZIP として読めません(目次が壊れています)");
      var method = u16(b, off + 10), csize = u32(b, off + 20), usize = u32(b, off + 24), nlen = u16(b, off + 28),
        xlen = u16(b, off + 30), clen = u16(b, off + 32), loc = u32(b, off + 42);
      var name = dec.decode(b.subarray(off + 46, off + 46 + nlen));
      entries.push({ name: name, method: method, csize: csize, usize: usize, loc: loc });
      off += 46 + nlen + xlen + clen;
    }
    return entries;
  }
  function zipRead(b, e) {
    if (u32(b, e.loc) !== 0x04034b50) return Promise.reject(new Error("ZIP として読めません(" + e.name + ")"));
    var start = e.loc + 30 + u16(b, e.loc + 26) + u16(b, e.loc + 28);
    var data = b.subarray(start, start + e.csize);
    if (e.method === 0) return Promise.resolve(data);
    if (e.method === 8) return inflateRaw(data);
    return Promise.reject(new Error("ZIP の圧縮の方式(" + e.method + ")に対応していません"));
  }
  var XLSX_MAX = 50 * 1024 * 1024;
  function readXlsxRows(buf) {
    var b = buf instanceof Uint8Array ? buf : new Uint8Array(buf);
    if (b[0] === 0xd0 && b[1] === 0xcf && b[2] === 0x11 && b[3] === 0xe0) return Promise.reject(new Error(XLSX_OLD_NOTE));
    var entries;
    try { entries = zipEntries(b); } catch (e) { return Promise.reject(new Error("Excel のファイル(.xlsx)として読めません(壊れているか、別の形のファイルです)")); }
    var byName = {};
    entries.forEach(function (e) { byName[e.name] = e; });
    function text(n) {
      var e = byName[n];
      if (!e) return Promise.resolve(null);
      if (e.usize > XLSX_MAX) return Promise.reject(new Error("Excel のファイルの中身が大きすぎます(" + n + ")。CSV で保存し直してください"));
      return zipRead(b, e).then(function (d) { return new TextDecoder("utf-8").decode(d); });
    }
    if (!byName["xl/workbook.xml"]) return Promise.reject(new Error("Excel のファイル(.xlsx)として読めません(xl/workbook.xml がありません)"));
    return Promise.all([text("xl/workbook.xml"), text("xl/_rels/workbook.xml.rels"), text("xl/sharedStrings.xml"), text("xl/styles.xml")]).then(function (t) {
      var wb = t[0], base = [1899, 12, 30], m;
      var wp = /<(?:\w+:)?workbookPr\b([^>]*)>/.exec(wb);
      if (wp) { var a = xmlAttrs(wp[1]); if (a.date1904 === "1" || a.date1904 === "true") base = [1904, 1, 1]; }
      var sheets = [], re = /<(?:\w+:)?sheet\b([^>]*?)\/?>/g;
      while ((m = re.exec(wb))) sheets.push(xmlAttrs(m[1]));
      var visible = sheets.filter(function (s) { return s.state !== "hidden" && s.state !== "veryHidden"; });
      if (!visible.length) throw new Error("Excel のファイルにシートがありません");
      var first = visible[0], target = null;
      if (t[1]) {
        var rr = /<(?:\w+:)?Relationship\b([^>]*?)\/?>/g;
        while ((m = rr.exec(t[1]))) {
          var ra = xmlAttrs(m[1]);
          if (ra.Id === first.id) {
            var tg = ra.Target || "";
            if (tg[0] === "/") target = tg.slice(1);
            else {
              var parts = ("xl/" + tg).split("/"), outp = [];
              parts.forEach(function (p) { if (p === "..") outp.pop(); else if (p && p !== ".") outp.push(p); });
              target = outp.join("/");
            }
          }
        }
      }
      if (!target || !byName[target]) {
        target = "xl/worksheets/sheet1.xml";
        if (!byName[target]) throw new Error("Excel のファイルの最初のシートが見つかりません");
      }
      var shared = [];
      if (t[2]) {
        var sr = /<(?:\w+:)?si\b[^>]*?(?:\/>|>([\s\S]*?)<\/(?:\w+:)?si>)/g;
        while ((m = sr.exec(t[2]))) shared.push(siText(m[1] || ""));
      }
      var dateStyles = [];
      if (t[3]) {
        var custom = {}, nr = /<(?:\w+:)?numFmt\b([^>]*?)\/?>/g;
        while ((m = nr.exec(t[3]))) { var na = xmlAttrs(m[1]); custom[na.numFmtId] = na.formatCode || ""; }
        var cx = /<(?:\w+:)?cellXfs\b[^>]*>([\s\S]*?)<\/(?:\w+:)?cellXfs>/.exec(t[3]);
        if (cx) {
          var xr = /<(?:\w+:)?xf\b([^>]*?)(?:\/>|>)/g;
          while ((m = xr.exec(cx[1]))) {
            var fid = xmlAttrs(m[1]).numFmtId || "0";
            dateStyles.push(/^\d+$/.test(fid) && !(fid in custom) ? !!XLSX_DATE_IDS[parseInt(fid, 10)] : dateFormat(custom[fid] || ""));
          }
        }
      }
      return text(target).then(function (ws) {
        var rows = {}, maxRow = -1, nxtRow = 0, rm;
        var rowRe = /<(?:\w+:)?row\b([^>]*?)(?:\/>|>([\s\S]*?)<\/(?:\w+:)?row>)/g;
        while ((rm = rowRe.exec(ws))) {
          var ra2 = xmlAttrs(rm[1]);
          var ri = /^\d+$/.test(ra2.r || "") ? parseInt(ra2.r, 10) - 1 : nxtRow;
          nxtRow = ri + 1;
          var cells = {}, maxCol = -1, nxtCol = 0, cm;
          var cRe = /<(?:\w+:)?c\b([^>]*?)(?:\/>|>([\s\S]*?)<\/(?:\w+:)?c>)/g;
          while ((cm = cRe.exec(rm[2] || ""))) {
            var ca = xmlAttrs(cm[1]), inner = cm[2] || "";
            var ci = colIndex(ca.r);
            if (ci === null) ci = nxtCol;
            nxtCol = ci + 1;
            var tp = ca.t || "n", val;
            var vm = /<(?:\w+:)?v\b[^>]*?(?:\/>|>([\s\S]*?)<\/(?:\w+:)?v>)/.exec(inner);
            var v = vm ? xmlUnescape(vm[1] || "") : null;
            if (tp === "inlineStr") {
              var im = /<(?:\w+:)?is\b[^>]*>([\s\S]*?)<\/(?:\w+:)?is>/.exec(inner);
              val = im ? siText(im[1]) : "";
            } else if (v === null) val = "";
            else if (tp === "s") { var si = /^\d+$/.test(v.trim()) ? parseInt(v, 10) : -1; val = si >= 0 && si < shared.length ? shared[si] : ""; }
            else if (tp === "b") val = v.trim() === "1" ? "TRUE" : "FALSE";
            else if (tp === "str" || tp === "e") val = ooxmlText(v);
            else {
              var st = /^\d+$/.test(ca.s || "0") ? parseInt(ca.s || "0", 10) : 0;
              val = numberText(v, st < dateStyles.length && dateStyles[st], base);
            }
            cells[ci] = val;
            if (ci > maxCol) maxCol = ci;
          }
          if (maxCol >= 0) {
            var line = [];
            for (var c = 0; c <= maxCol; c++) line.push(cells[c] !== undefined ? cells[c] : "");
            rows[ri] = line;
            if (ri > maxRow) maxRow = ri;
          }
        }
        var out = [];
        for (var r = 0; r <= maxRow; r++) out.push(rows[r] || []);
        return { rows: out, sheet: first.name || "", sheets: sheets.length };
      });
    });
  }
  function csvField(v) {
    v = String(v);
    return /[",\r\n]/.test(v) ? "\"" + v.replace(/"/g, "\"\"") + "\"" : v;
  }
  function rowsToCsv(rows) {
    return rows.map(function (r) { return r.length === 1 && r[0] === "" ? "\"\"" : r.map(csvField).join(","); }).join("\n") + (rows.length ? "\n" : "");
  }
  function isXlsx(b) { return b.length >= 4 && ((b[0] === 0x50 && b[1] === 0x4b) || (b[0] === 0xd0 && b[1] === 0xcf && b[2] === 0x11 && b[3] === 0xe0)); }
  // 取引先の一覧のファイル(バイト)。.xlsx なら最初のシートを CSV の文字にする。返り値 Promise<{text, sheet?, sheets?}>
  function partnersFileText(buf) {
    var b = buf instanceof Uint8Array ? buf : new Uint8Array(buf);
    if (!isXlsx(b)) return Promise.resolve({ text: decodeBytes(b) });
    return readXlsxRows(b).then(function (x) { return { text: rowsToCsv(x.rows), sheet: x.sheet, sheets: x.sheets }; });
  }
  // Python の read_partners_file と同じ形
  function readPartnersFile(buf) {
    return partnersFileText(buf).then(function (f) {
      var info = readPartnersCsv(f.text);
      if (f.sheet !== undefined) { info.sheet = f.sheet; info.sheets = f.sheets; }
      return info;
    });
  }

  // ファイルの中身(バイト)から公表データを読む。ZIP なら中の CSV、そうでなければ文字にして loadPublicRecords
  function loadPublicRecordsBytes(buf) {
    var b = buf instanceof Uint8Array ? buf : new Uint8Array(buf);
    if (b[0] === 0x50 && b[1] === 0x4b) return readDownloadZip(b).then(loadPublicRecords);
    try { return Promise.resolve(loadPublicRecords(decodeBytes(b))); } catch (e) { return Promise.reject(e); }
  }

  // ---- 全件データ(数百万行)を画面でも読めるように(0.3.21・Python の partner_numbers・load_public_file と同じ答え) ----
  // 取引先の一覧で照らす番号(登録番号を整えた番号と、法人番号の列から作る T+法人番号)
  function partnerNumbers(partners) {
    var keep = {};
    (partners || []).forEach(function (p) {
      var n = normalizeRegno(p.registration_number)[0];
      if (n) keep[n] = true;
      var c = corporateNumber(p.corporate_number)[0];
      if (c) keep["T" + c] = true;
    });
    return keep;
  }

  // 見出しの無いダウンロード CSV を1行ずつ受け取り、keep の番号の行だけを記録にする。列の数が違う行があれば止める
  function rowScanner(keep, out, stats, where) {
    var pending = "", line = 0;
    function one(text) {
      line++;
      var cols = parseCsvRaw(text)[0] || [];
      if (!cols.length || !cols.some(function (c) { return String(c).trim() !== ""; })) return;
      if (cols.length !== DOWNLOAD_COLUMNS.length)
        throw new Error("ダウンロードの CSV " + (where || "") + "の " + line + "行目が " + cols.length + "列です(24列のはず)。国税庁のファイルの形が変わった可能性があります");
      stats.rows++;
      var n = String(cols[1]).trim();
      if (!/^T\d{13}$/.test(n)) n = normalizeRegno(n)[0];
      if (n && keep[n]) {
        var o = {};
        DOWNLOAD_COLUMNS.forEach(function (k, j) { o[k] = cols[j]; });
        var r = record(o);
        if (r) { (out[r.number] = out[r.number] || []).push(r); stats.kept++; }
      }
    }
    function quotesOpen(s) { var q = 0; for (var i = 0; i < s.length; i++) if (s.charCodeAt(i) === 34) q++; return q % 2 === 1; }
    var cur = null;  // 引用符の中に改行がある行(住所など)は、引用符が閉じるまで次の行とつなぐ
    function piece(p) {
      cur = cur === null ? p : cur + "\n" + p;
      if (quotesOpen(cur)) return;
      var t = cur.replace(/\r$/, ""); cur = null;
      one(t);
    }
    return {
      push: function (chunk) {
        var parts = (pending + chunk).split("\n");
        pending = parts.pop();
        parts.forEach(piece);
      },
      end: function () {
        if (pending !== "") piece(pending);
        pending = "";
        if (cur !== null) { var t = cur; cur = null; one(t.replace(/\r$/, "")); }
      }
    };
  }

  function asBlob(x) {
    if (typeof Blob !== "undefined" && x instanceof Blob) return x;
    return new Blob([x instanceof Uint8Array ? x : new Uint8Array(x)]);
  }
  function blobBytes(blob, from, to) { return blob.slice(from, to).arrayBuffer().then(function (ab) { return new Uint8Array(ab); }); }

  // ZIP の目次だけを読む(ファイル全体をメモリに載せない)
  function blobZipEntries(blob) {
    var tail = Math.max(0, blob.size - 22 - 65535);
    return blobBytes(blob, tail, blob.size).then(function (b) {
      var eocd = -1;
      for (var i = b.length - 22; i >= 0; i--) { if (u32(b, i) === 0x06054b50) { eocd = i; break; } }
      if (eocd < 0) throw new Error("ZIP として読めません(終わりの印がありません)");
      var n = u16(b, eocd + 10), size = u32(b, eocd + 12), off = u32(b, eocd + 16);
      if (off === 0xffffffff || size === 0xffffffff) throw new Error("この ZIP の形(ZIP64)には対応していません。展開して CSV を入れてください");
      return blobBytes(blob, off, off + size).then(function (c) {
        var entries = [], p = 0, dec = new TextDecoder("utf-8");
        for (var k = 0; k < n; k++) {
          if (u32(c, p) !== 0x02014b50) throw new Error("ZIP として読めません(目次が壊れています)");
          var nlen = u16(c, p + 28), xlen = u16(c, p + 30), clen = u16(c, p + 32);
          entries.push({ name: dec.decode(c.subarray(p + 46, p + 46 + nlen)), method: u16(c, p + 10), csize: u32(c, p + 20), loc: u32(c, p + 42) });
          p += 46 + nlen + xlen + clen;
        }
        return entries;
      });
    });
  }
  // ZIP の中の1つのファイルを、文字の流れ(ReadableStream)で開く
  function blobEntryText(blob, e) {
    return blobBytes(blob, e.loc, e.loc + 30).then(function (h) {
      if (u32(h, 0) !== 0x04034b50) throw new Error("ZIP として読めません(" + e.name + ")");
      var start = e.loc + 30 + u16(h, 26) + u16(h, 28);
      var s = blob.slice(start, start + e.csize).stream();
      if (e.method === 8) {
        if (typeof DecompressionStream === "undefined") throw new Error("このブラウザは ZIP を開けません(DecompressionStream がありません)。ZIP を展開して CSV を入れてください");
        s = s.pipeThrough(new DecompressionStream("deflate-raw"));
      } else if (e.method !== 0) throw new Error("ZIP の圧縮の方式(" + e.method + ")に対応していません");
      return s.pipeThrough(new TextDecoderStream("utf-8"));
    });
  }
  function scanStream(stream, scanner, onChunk) {
    var rd = stream.getReader();
    function step() {
      return rd.read().then(function (x) {
        if (x.done) { scanner.end(); return; }
        scanner.push(x.value);
        if (onChunk) onChunk(x.value.length);
        return step();
      });
    }
    return step();
  }
  function keepOnly(recs, keep, stats) {
    var out = {};
    Object.keys(recs).forEach(function (n) {
      stats.rows += recs[n].length;
      if (keep[n]) { out[n] = recs[n]; stats.kept += recs[n].length; }
    });
    return out;
  }
  var NONE_READ = "公表データから登録番号を1件も読めませんでした。ファイルの中身と形を確かめてください";

  // 公表データのファイル(ZIP・CSV・JSON。File・Blob・バイト)を読む。keep を渡すと、その番号の記録だけを残す。
  // ダウンロードの ZIP・CSV は少しずつ展開して1行ずつ読むので、全件データでも端末のメモリをほとんど使わない。
  // stats に {rows: 読んだ行, kept: 残した記録} を足していく。取引先の番号が1件も無くても、データが読めていれば空(止めない)
  function loadPublicFile(file, keep, stats, onProgress) {
    stats = stats || {};
    if (stats.rows == null) stats.rows = 0;
    if (stats.kept == null) stats.kept = 0;
    var blob = asBlob(file);
    if (!keep) return blob.arrayBuffer().then(loadPublicRecordsBytes).then(function (r) {
      Object.keys(r).forEach(function (n) { stats.rows += r[n].length; stats.kept += r[n].length; });
      return r;
    });
    var out = {}, before = stats.rows, done = 0;
    function prog(n) { done += n; if (onProgress) onProgress(stats.rows, done); }
    function full() { return blob.arrayBuffer().then(loadPublicRecordsBytes).then(function (r) { return keepOnly(r, keep, stats); }); }
    return blobBytes(blob, 0, Math.min(blob.size, 4096)).then(function (head) {
      if (head[0] === 0x50 && head[1] === 0x4b) {
        return blobZipEntries(blob).then(function (entries) {
          var csvs = entries.filter(function (e) { return /\.csv$/i.test(e.name); })
            .sort(function (a, c) { return a.name < c.name ? -1 : a.name > c.name ? 1 : 0; });
          if (!csvs.length) throw new Error("ZIP の中に CSV がありません(CSV 形式のファイルを選んでください)");
          // 最初の CSV の頭を見て、ダウンロードの形でなければ(見出しつき CSV など)前の読み方で読んでから絞る
          return blobEntryText(blob, csvs[0]).then(function (s) {
            var rd = s.getReader();
            return rd.read().then(function (x) {
              rd.cancel().catch(function () {});
              var t = x.done ? "" : String(x.value).replace(/^﻿/, "");
              if (!DL_ROW.test(t)) return full();
              var chain = Promise.resolve();
              csvs.forEach(function (e) {
                chain = chain.then(function () {
                  return blobEntryText(blob, e).then(function (st) { return scanStream(st, rowScanner(keep, out, stats, "(" + e.name + ")"), prog); });
                });
              });
              return chain.then(function () {
                if (stats.rows === before) throw new Error(NONE_READ);
                return out;
              });
            });
          });
        });
      }
      var t = new TextDecoder("utf-8").decode(head).replace(/^﻿/, "");
      if (utf16Kind(head) || !DL_ROW.test(t.trim())) return full();
      return scanStream(blob.stream().pipeThrough(new TextDecoderStream("utf-8")), rowScanner(keep, out, stats, ""), prog).then(function () {
        if (stats.rows === before) throw new Error(NONE_READ);
        return out;
      });
    });
  }

  function pick(records) {
    var best = null;
    records.forEach(function (r) {
      var k = [r.latest === "1" ? 1 : 0, toDate(r.updateDate) || "0000-00-00"];
      // 同じなら後から重ねた記録(Python の _pick と同じ。0.3.18)
      if (!best || k[0] > best.k[0] || (k[0] === best.k[0] && k[1] >= best.k[1])) best = { r: r, k: k };
    });
    return best.r;
  }

  // 日付が無くて決められないときは「登録中」にせず no_date(要確認)
  function statusOn(rec, on) {
    if (rec.process === "99") return "deleted";
    var reg = toDate(rec.registrationDate), dis = toDate(rec.disposalDate), exp = toDate(rec.expireDate);
    if ((rec.process === "04" && !dis) || (rec.process === "03" && !exp)) return "no_date";
    if (dis && dis <= on) return "revoked";
    if (exp && exp <= on) return "expired";
    if (!reg) return "no_date";
    if (reg > on) return "not_yet";
    return "registered";
  }

  // 取引日があり履歴が複数なら、その日に登録中だった期間の記録を優先する(再登録した事業者)
  // 登録の期間ごとに1つの記録にまとめる(Python の _periods と同じ。0.3.18)。同じ登録年月日の記録は同じ期間の古い版・新しい版なので最新だけ
  function periods(records) {
    var groups = {}, order = [];
    records.forEach(function (r, i) {
      var k = toDate(r.registrationDate) || ("\0" + i);
      if (!groups[k]) { groups[k] = []; order.push(k); }
      groups[k].push(r);
    });
    return order.map(function (k) { return pick(groups[k]); });
  }

  function choose(records, day, byDate) {
    if (byDate && records.length > 1) records = periods(records);
    if (byDate && records.length > 1) {
      var hits = records.filter(function (r) { return statusOn(r, day) === "registered"; });
      if (hits.length) return pick(hits);
      // どの期間にも入らない日は、その日より前に始まった一番新しい期間(取消・失効した前の登録)で判定する
      var best = null;
      records.forEach(function (r) {
        var reg = toDate(r.registrationDate);
        if (reg && reg <= day && (!best || reg > best.reg)) best = { r: r, reg: reg };
      });
      if (best) return best.r;
    }
    return pick(records);
  }

  // 取引先の一覧の見出し(0.3.4・Python の read_partners_csv と同じ決まり)。決まった名前の列が無ければ、
  // 会計ソフトや Excel の書き出しによくある言葉(得意先名・インボイス登録番号 など)を含む列を使う
  var P_EXACT = { name: ["名前", "取引先名", "取引先", "name"], number: ["登録番号", "registration_number", "number", "T番号"], date: ["取引日", "date"],
    corp: ["法人番号", "corporate_number"], amount: ["金額", "amount"] };
  var P_WORDS = { name: ["正式名称", "取引先名", "得意先名", "仕入先名", "支払先名", "会社名", "事業者名", "名称", "氏名", "屋号",
    "取引先", "得意先", "仕入先", "支払先", "名前"], number: ["登録番号", "インボイス", "適格", "T番号"], date: ["取引日", "取引年月日"],
    corp: ["法人番号"], amount: ["金額", "支払額", "仕入額", "請求額", "取引額"] };
  var P_SKIP = { name: ["カナ", "かな", "フリガナ", "ふりがな", "ヨミ", "よみ", "読み", "担当", "部署", "略称", "コード", "番号", "住所",
    "メール", "電話", "日"], number: ["日", "有無", "状態", "区分", "確認", "名", "法人番号"], date: [],
    corp: ["有無", "確認", "日", "区分"], amount: ["税額", "消費税", "率", "区分", "番号", "日", "単価"] };
  var HEADER_SCAN = 10;

  function partnerColumns(row) {
    var heads = row.map(function (h) { return String(h || "").normalize("NFKC").trim().replace(/^\ufeff/, ""); });
    var cols = {}, used = {};
    ["number", "name", "date", "corp", "amount"].forEach(function (role) {
      var idx = -1;
      P_EXACT[role].some(function (k) { var j = heads.indexOf(k); if (j >= 0 && !used[j]) { idx = j; return true; } return false; });
      if (idx < 0) {
        P_WORDS[role].some(function (w) {
          for (var i = 0; i < heads.length; i++) {
            var h = heads[i];
            if (!used[i] && h.indexOf(w) >= 0 && !P_SKIP[role].some(function (x) { return h.indexOf(x) >= 0; })) { idx = i; return true; }
          }
          return false;
        });
      }
      if (idx >= 0) { cols[role] = idx; used[idx] = true; }
    });
    return { cols: cols, heads: heads };
  }

  // 区切り文字 delim で読み、見出しの行(10行目まで)を探す(Python の _find_header と同じ)
  function findHeader(text, delim) {
    var rows = parseCsvRaw(text, delim);
    var filled = [];
    rows.forEach(function (r, i) { if (r.some(function (v) { return String(v).trim() !== ""; })) filled.push(i); });
    for (var j = 0; j < Math.min(filled.length, HEADER_SCAN); j++) {
      var c = partnerColumns(rows[filled[j]]);
      // 登録番号の列が無くても、法人番号の列と名前の列があれば見出し(0.3.15)
      if (c.cols.number !== undefined || (c.cols.corp !== undefined && c.cols.name !== undefined)) return { rows: rows, filled: filled, hi: filled[j], pc: c };
    }
    return { rows: rows, filled: filled, hi: -1, pc: null };
  }

  function readPartnersCsv(text) {
    text = String(text).replace(/^\ufeff/, "");
    var delim = ",", f = findHeader(text, ",");
    if (f.hi < 0 && text.indexOf("\t") >= 0) {
      // タブ区切り(Excel の「Unicode テキスト」「テキスト(タブ区切り)」・会計ソフトの TSV の書き出し。0.3.16)
      var t = findHeader(text, "\t");
      var cFirst = f.filled.length ? f.rows[f.filled[0]] : [], tFirst = t.filled.length ? t.rows[t.filled[0]] : [];
      if (t.hi >= 0 || (cFirst.length <= 1 && tFirst.length > 1)) { delim = "\t"; f = t; }
    }
    var rows = f.rows, filled = f.filled, hi = f.hi, pc = f.pc;
    if (!filled.length) return { partners: [], columns: {}, header_line: null };
    if (hi < 0) {
      hi = filled[0];
      pc = partnerColumns(rows[hi]);
      if (pc.cols.name === undefined) {
        var shown = pc.heads.filter(function (h) { return h; }).join("、") || "(空)";
        throw new Error("取引先の CSV に名前と登録番号の列が見つかりません(見出し: " + shown + ")。" +
          "1行目を「名前,登録番号,取引日」にするか、列の名前に「登録番号」を含めてください");
      }
    }
    var cols = pc.cols, out = [];
    rows.forEach(function (r, n) {
      if (n <= hi) return;
      var v = {};
      Object.keys(cols).forEach(function (role) { v[role] = String(r[cols[role]] || "").trim(); });
      var nm = v.name || "", no = v.number || "", dy = v.date || "";
      if (!(nm || no)) return;
      var p = { name: nm, registration_number: no, date: dy };
      if (v.corp) p.corporate_number = v.corp;
      if (cols.amount !== undefined) p.amount = v.amount || "";
      var extra = r.slice(pc.heads.length).some(function (x) { return String(x).trim() !== ""; });
      if (extra) p.notes = [(n + 1) + "行目は見出しより列が多いので、余った列は使っていません" + (delim === "\t" ? "" : "(名前にカンマがあるなら \"\" で囲んでください)")];
      out.push(p);
    });
    var columns = {};
    Object.keys(cols).forEach(function (role) { columns[role] = pc.heads[cols[role]]; });
    var info = { partners: out, columns: columns, header_line: hi + 1 };
    if (delim === "\t") info.delimiter = "tab";
    return info;
  }

  var ROLE_JA = { name: "名前", number: "登録番号", date: "取引日", corp: "法人番号", amount: "金額" };
  function describeColumns(info) {
    var cols = info.columns || {};
    var std = Object.keys(cols).every(function (r) { return cols[r] === ROLE_JA[r]; }) && (info.header_line === 1 || info.header_line === null) &&
      cols.corp === undefined;  // 法人番号の列を使うときは必ず知らせる(0.3.15)
    var many = (info.sheets || 0) > 1;  // Excel にシートが2つ以上あれば、どのシートを読んだかは必ず知らせる(0.3.14)
    var tab = info.delimiter === "tab";  // タブ区切りで読んだことは必ず知らせる(0.3.16)
    if (std && !many && !tab) return "";
    var src = info.sheet !== undefined ? "取引先の Excel のシート「" + info.sheet + "」" : (tab ? "取引先のタブ区切りの一覧" : "取引先の CSV");
    if (many) src += "(シート " + info.sheets + "つのうち最初のシート)";
    if (std) return src + " を読みました";
    var used = ["name", "number", "date", "corp", "amount"].filter(function (r) { return cols[r] !== undefined; })
      .map(function (r) { return ROLE_JA[r] + "=" + cols[r]; }).join("・");
    var s = src + " は " + info.header_line + "行目を見出しとして、" + used + " の列を使いました";
    if (cols.number === undefined && cols.corp !== undefined) s += "(登録番号の列が無いので、法人の取引先は法人番号から作った T+法人番号 で確かめます)";
    else if (cols.number === undefined) s += "(登録番号の列が無いので、全部の取引先が「番号の形が正しくない」になります)";
    else if (cols.corp !== undefined) s += "(登録番号の欄が空の行は法人番号から作った T+法人番号 で確かめ、法人番号と違う登録番号には印を付けます)";
    return s;
  }

  function loadPartnersCsv(text) { return readPartnersCsv(text).partners; }

  var KIND_JA = { "1": "個人", "2": "法人" };

  // 経過措置(0.3.7)。Python の版と同じ区切り(国税庁のお知らせ 令和8年9月・インボイスQ&A 問113-3)
  var TRANSITIONAL = [["2023-10-01", "2026-09-30", 80], ["2026-10-01", "2028-09-30", 70],
    ["2028-10-01", "2030-09-30", 50], ["2030-10-01", "2031-09-30", 30]];
  var TRANSITIONAL_END = "2031-09-30";
  var NO_INVOICE = { revoked: 1, expired: 1, not_yet: 1 };

  function transitionalRate(day) {
    if (day < TRANSITIONAL[0][0]) return null;
    for (var i = 0; i < TRANSITIONAL.length; i++) {
      var t = TRANSITIONAL[i];
      if (t[0] <= day && day <= t[1]) return { rate: t[2], from: t[0], to: t[1] };
    }
    return { rate: 0, from: "", to: "" };
  }

  function transitionalNote(dr) {
    if (dr.rate) return "この取引日が課税仕入れの日(商品は引渡し・役務は完了の日。請求書の日付や支払日ではない)なら、" +
      "登録のない相手からの仕入れの控除は経過措置で " + dr.rate + "%(" + dr.from + "〜" + dr.to + "。" +
      "帳簿への記載などの条件あり・国税庁 インボイスQ&A 問113-3)";
    return "この取引日が課税仕入れの日なら、経過措置は " + TRANSITIONAL_END + " で終わっており、" +
      "登録のない相手からの仕入れは控除できません(国税庁のお知らせ)";
  }

  var NO_NUMBER_NOTE = "登録番号の欄が空です。登録のない相手(免税事業者・一人親方など)として扱いました。" +
    "登録している相手なら、請求書の登録番号を一覧に入れてください";
  function blank(v) { return v == null || String(v).trim() === ""; }

  // 法人番号の列(0.3.15・Python の corporate_number と同じ)。法人の登録番号は「T+法人番号」
  function corporateNumber(value) {
    if (blank(value)) return [null, ""];
    var nr = normalizeRegno(value);
    if (!nr[0] || nr[1].some(function (x) { return x.indexOf("法人番号の検査用数字と合いません") === 0; })) {
      return [null, "法人番号「" + value + "」は13桁の数字でないか、検査用数字が合いません。使っていません"];
    }
    return [nr[0].slice(1), ""];
  }
  function corpNote(corp, num) {
    return "登録番号の欄が空なので、法人番号 " + corp + " から作った " + num + " で確かめました(法人の登録番号は T+法人番号)。" +
      "一覧の登録番号の欄にこの番号を入れてください";
  }

  // これから登録が終わる取引先(Python の _upcoming_end・ending_note と同じ。0.3.9)
  function upcomingEnd(rec, on) {
    var best = null;
    [[toDate(rec.disposalDate), "revoked"], [toDate(rec.expireDate), "expired"]].forEach(function (e) {
      if (e[0] && e[0] > on && (!best || e[0] < best[0] || (e[0] === best[0] && e[1] < best[1]))) best = e;
    });
    return best;
  }
  function endingNote(day, kind) {
    var s = "公表データでは " + day + " に" + (STATUS_JA[kind] || kind) + "になります。この日以後の取引は登録のない相手からの仕入れとして扱い、" +
      "その日以後の請求書の登録番号を確かめてください";
    var dr = transitionalRate(day);
    if (dr && dr.rate) s += "(この日の経過措置は " + dr.rate + "%)";
    else if (dr) s += "(この日は経過措置の後で、控除できません)";
    return s;
  }
  function endsOf(r, on) {
    if (Object.prototype.hasOwnProperty.call(r, "ends_on")) return r.ends_on || "";
    if (r.status !== "registered") return "";
    var ds = [r.disposal_date, r.expire_date].filter(function (d) { return d && String(d) > String(on || ""); }).sort();
    return ds.length ? ds[0] : "";
  }

  // 取引先の名前を公表の名称・屋号・通称と比べる(Python の _match_name と同じ。0.3.10)
  var NO_NAME_NOTE = "公表データに名称がありません(個人事業者はダウンロードデータで氏名が空)。名称は目で確かめてください";
  function matchName(item) {
    var name = item.name, pub = item.public_name;
    var others = [["屋号", item.trade_name], ["通称・旧姓", item.popular_name]].filter(function (x) { return x[1]; });
    if (!name) {
      if (!pub && !others.length) item.notes.push(NO_NAME_NOTE);
      return;
    }
    var mine = normName(name);
    if (pub && normName(pub) === mine) { item.name_match = true; return; }
    var hit = null;
    for (var i = 0; i < others.length; i++) if (normName(others[i][1]) === mine) { hit = others[i]; break; }
    if (hit) { item.name_match = true; item.notes.push("公表の" + hit[0] + "「" + hit[1] + "」と一致しました"); return; }
    // 法人の種類の書き方だけが違うなら同じ相手(Python と同じ。0.3.11)
    var core = coreName(name), cands = (pub ? [["名称", pub]] : []).concat(others);
    hit = null;
    for (var j = 0; j < cands.length; j++) if (core && coreName(cands[j][1]) === core) { hit = cands[j]; break; }
    if (hit) {
      item.name_match = true;
      item.notes.push("公表の" + hit[0] + "「" + hit[1] + "」と、法人の種類(株式会社など)の書き方だけが違います。同じ相手として扱いました");
      return;
    }
    // 敬称つき・屋号と氏名を並べた名前(Python と同じ。0.3.12)
    var comb = combinedHit(name, pub, others);
    if (comb) { item.name_match = true; item.notes.push(comb); return; }
    var shown = others.map(function (x) { return "・" + x[0] + "「" + x[1] + "」"; }).join("");
    if (pub) {
      item.name_match = false;
      item.notes.push("公表の名称は「" + pub + "」" + shown + "です。取引先の名前と違います(番号の取り違えか名称の変更)");
    } else if (others.length) {
      item.notes.push("公表データに氏名はありませんが、" + shown.slice(1) + "が載っています。取引先の名前と違うので、" +
        "番号の取り違えでないか一度だけ目で確かめてください(一覧に氏名で入れているなら問題ありません)");
    } else {
      item.notes.push(NO_NAME_NOTE);
    }
  }

  // 期間の確かめ(Python の parse_period・period_gaps・gap_note と同じ。0.3.18)
  var INVOICE_START = "2023-10-01";
  function dayAfter(iso) {
    var t = new Date(Date.UTC(+iso.slice(0, 4), +iso.slice(5, 7) - 1, +iso.slice(8, 10)) + 86400000);
    var mo = t.getUTCMonth() + 1, d = t.getUTCDate();
    return t.getUTCFullYear() + "-" + (mo < 10 ? "0" : "") + mo + "-" + (d < 10 ? "0" : "") + d;
  }
  function parsePeriod(text) {
    var t = nfkc(text == null ? "" : String(text)).trim(), a, b;
    if (/^20[0-9]{2}$/.test(t)) { a = t + "-01-01"; b = t + "-12-31"; }
    else {
      var m = /^\s*(\S+?)\s*(?::|〜|~|～|\.\.)\s*(\S+)\s*$/.exec(t);
      a = m ? toDate(m[1]) : null; b = m ? toDate(m[2]) : null;
      if (!a || !b) throw new Error("期間「" + text + "」が読めません。2026 か 2026-01-01:2026-12-31 の形で書いてください");
    }
    if (a > b) throw new Error("期間「" + text + "」の始めが終わりより後です");
    var start = a < INVOICE_START ? INVOICE_START : a;
    if (start > b) throw new Error("期間「" + text + "」はインボイス制度(2023-10-01〜)の前です");
    return [start, b];
  }
  function periodGaps(recs, start, end) {
    var endNext = dayAfter(end), cutSet = {};
    cutSet[start] = 1; cutSet[endNext] = 1;
    function add(d) { if (d && d > start && d <= end) cutSet[d] = 1; }
    recs.forEach(function (r) { add(toDate(r.registrationDate)); add(toDate(r.disposalDate)); add(toDate(r.expireDate)); });
    TRANSITIONAL.forEach(function (t) { add(t[0]); });
    add(dayAfter(TRANSITIONAL_END));
    var cuts = Object.keys(cutSet).sort(), segs = [];
    for (var i = 0; i + 1 < cuts.length; i++) {
      var st = statusOn(choose(recs, cuts[i], true), cuts[i]);
      if (st === "no_date" || st === "deleted") return null;
      segs.push([cuts[i], dayBefore(cuts[i + 1]), st]);
    }
    var gaps = [];
    segs.forEach(function (sg) {
      if (sg[2] === "registered") return;
      var tr = transitionalRate(sg[0]), rate = tr ? tr.rate : null, g = gaps[gaps.length - 1];
      if (g && g.status === sg[2] && dayAfter(g.until) === sg[0]) {
        g.until = sg[1];
        var last = g.rates[g.rates.length - 1];
        if (last.rate === rate) last.until = sg[1];
        else g.rates.push({ from: sg[0], until: sg[1], rate: rate });
      } else {
        gaps.push({ from: sg[0], until: sg[1], status: sg[2], rates: [{ from: sg[0], until: sg[1], rate: rate }] });
      }
    });
    gaps.forEach(function (g) { g.status_ja = STATUS_JA[g.status]; });
    return gaps;
  }
  function gapNote(g) {
    var rates = g.rates.map(function (x) {
      return x.rate ? x.from + "〜" + x.until + " は" + x.rate + "%" : x.from + "〜" + x.until + " は経過措置の後で控除できない";
    }).join("・");
    return g.from + "〜" + g.until + " は登録がありません(" + g.status_ja + ")。この間に課税仕入れをした請求書は登録のない相手からのものです" +
      "(控除は経過措置で " + rates + "。国税庁 インボイスQ&A 問113-3)";
  }

  // 期間の確かめの欄(Python の format_text の「■ 期間 …」の段と同じ文。0.3.19 画面の欄)。期間を指定していなければ空の配列
  function who(name, number, kind) {
    return ((name || "(名前なし)") + (kind === "個人" ? "(個人事業者)" : "") + " " + (number || "")).replace(/\s+$/, "");
  }
  function periodLines(res) {
    var per = res && res.period;
    if (!per) return [];
    var gapped = res.results.filter(function (r) { return r.gaps; });
    var out = ["■ 期間 " + per.from + "〜" + per.until + " に登録の無い日があった取引先: " + gapped.length + "件" +
      (gapped.length ? "" : "(全員 期間中ずっと登録中か、登録番号なし)")];
    gapped.forEach(function (r) {
      out.push("  - " + who(r.name, r.number, r.kind) + ": " + r.gaps.map(function (g) { return g.from + "〜" + g.until + "(" + g.status_ja + ")"; }).join("、"));
    });
    if (gapped.length) out.push("  この間に課税仕入れをした請求書は、登録のない相手からのものです(割合は下の要確認の欄)");
    return out;
  }

  // 取引の金額(0.3.23・Python の parse_amount・amount_summary・amount_lines と同じ)。登録の無い日の取引の金額を
  // 経過措置の割合ごとに合計する。金額は一覧の値をそのまま足す(税込・税抜は一覧のとおり。税額は計算しない)
  function parseAmount(value) {
    var t = String(value == null ? "" : value).normalize("NFKC").trim();
    if (!t) return [null, false];
    var neg = t.charAt(0) === "△" || t.charAt(0) === "▲";
    if (neg) t = t.slice(1);
    t = t.replace(/[,\s円¥\\]/g, "");
    if (!/^-?\d+(?:\.0+)?$/.test(t)) return [null, true];
    var n = parseInt(t.split(".")[0], 10);
    return [neg ? -n : n, false];
  }
  function amountSummary(results) {
    var buckets = {}, noDate = { count: 0, total: 0 }, bad = 0;
    results.forEach(function (r) {
      if (!("amount" in r)) return;
      if (r.amount_unreadable) { bad++; return; }
      if (r.amount === null) return;
      if (r.deduction_rate !== null && r.deduction_rate !== undefined) {
        var dr = transitionalRate(toDate(r.date));
        var k = (dr.from || "9999") + "\u0000" + ("000" + dr.rate).slice(-3);
        var b = buckets[k] || (buckets[k] = { rate: dr.rate, from: dr.from, to: dr.to, count: 0, total: 0 });
        b.count++; b.total += r.amount;
      } else if ((r.status === "no_number" || NO_INVOICE[r.status]) && !toDate(r.date)) {
        noDate.count++; noDate.total += r.amount;
      }
    });
    return { rates: Object.keys(buckets).sort().map(function (k) { return buckets[k]; }), no_date: noDate, unreadable: bad };
  }
  function yen(n) { return String(n).replace(/\B(?=(\d{3})+(?!\d))/g, ",") + "円"; }
  function amountLines(res) {
    var am = res && res.amounts;
    if (!am) return [];
    var rates = am.rates || [], nd = am.no_date || {}, bad = am.unreadable || 0;
    var n = rates.reduce(function (a, b) { return a + b.count; }, 0) + (nd.count || 0);
    var out = ["", "■ 登録の無い相手との取引の金額(一覧の金額の列): " + n + "件" + (n ? "" : "(登録の無い日の取引はありません)")];
    rates.forEach(function (b) {
      var label = b.rate ? "経過措置 " + b.rate + "%(" + b.from + "〜" + b.to + ")" : "経過措置の後(控除できない)";
      out.push("  - " + label + ": " + b.count + "件 " + yen(b.total));
    });
    if (nd.count) out.push("  - 取引日が無く割合を決められない: " + nd.count + "件 " + yen(nd.total) + "(取引日の列を入れると割合ごとに分けます)");
    if (bad) out.push("  - 金額が読めない行: " + bad + "件(合計に入れていません。金額の欄を数字にしてください)");
    if (n) {
      out.push("  金額は一覧の値をそのまま足しました(税込・税抜は一覧のとおり)。割合は取引日を課税仕入れの日として出しています。");
      out.push("  控除できる税額は、税率ごとに会計ソフトか税理士に確かめてください(国税庁 インボイスQ&A 問113-3)");
    }
    return out;
  }

  // 公表サイトの差分データのファイル名か(Python の is_diff_name と同じ。diff_20261112.zip・見本の「…_差分_…」)
  var DIFF_NAME = /(?:^|[^a-z])diff_(20[0-9]{6})|差分/i;
  var FILE_DAY = /(^|[^0-9])(20[0-9]{2})(0[1-9]|1[0-2])(0[1-9]|[12][0-9]|3[01])(?![0-9])/g;
  function isDiffName(name) { return DIFF_NAME.test(String(name == null ? "" : name).split(/[\\/]/).pop()); }
  function dateInName(name) {
    var found = [], m, t = String(name == null ? "" : name);
    FILE_DAY.lastIndex = 0;
    while ((m = FILE_DAY.exec(t))) {
      var d = toDate(m[2] + "-" + m[3] + "-" + m[4]);
      if (d) found.push(d);
      FILE_DAY.lastIndex = m.index + m[1].length + 8;
    }
    return found.length ? found.sort().pop() : null;
  }
  // 差分のファイル名の日付から、差分の期間 {from, until, files}(Python の diff_span と同じ)
  function diffSpan(names) {
    var days = names.map(dateInName).filter(function (d) { return d; }).sort();
    return { from: days.length ? days[0] : "", until: days.length ? days[days.length - 1] : "", files: names.length };
  }
  // 選んだファイルが全部 差分なら、差分だけで見る(Python の __main__ の自動と同じ。前回と比べる・期間の確かめの時は見ない)
  function autoDiffOnly(names, withPrevOrPeriod) {
    if (withPrevOrPeriod || !names || !names.length) return null;
    return names.every(isDiffName) ? diffSpan(names) : null;
  }
  // 「■ 差分だけで見ました」の段(Python の format_text と同じ文)。差分だけでなければ空の配列
  function diffOnlyLines(res) {
    var d = res && res.diff_only;
    if (!d) return [];
    var rows = res.results;
    var span = d.from && d.from !== d.until ? d.from + "〜" + d.until + " の" : (d.from ? d.from + " の" : "");
    var seen = rows.filter(function (r) { return r.number && [NOT_IN_DIFF, "bad_number", "no_number"].indexOf(r.status) < 0; });
    var dlist = rows.filter(function (r) { return r.status === NOT_IN_DIFF; });
    var out = ["■ 差分だけで見ました(全件データなし): " + span + "差分 " + (d.files || 0) + "つ",
      "■ この期間の差分に出てきた取引先: " + seen.length + "件" + (seen.length ? "" : "(この期間に変わった取引先はありません)")];
    seen.forEach(function (r) {
      var since = r.status === "revoked" ? r.disposal_date : (r.status === "expired" ? r.expire_date : "");
      var extra = [since ? since + " から" : "", r.public_name ? "公表の名称 " + r.public_name : "",
        r.ends_on ? r.ends_on + " に" + (STATUS_JA_END[r.ends_as] || "登録が終わる") : "",
        r.update_date ? "更新 " + r.update_date : ""].filter(function (x) { return x; }).join("・");
      out.push("  - " + who(r.name, r.number, r.kind) + ": " + r.status_ja + (extra ? "(" + extra + ")" : ""));
    });
    out.push("  差分に出てこない取引先 " + dlist.length + "件は、この期間に変更がありません(登録しているか自体は、全件データか公表サイトで)");
    out.push("  毎日見張るなら、全件データを1回取って --state で前回と比べてください(下の「次」)");
    return out;
  }

  function checkPartners(partners, records, on, limit, period, diffOnly) {
    if (diffOnly && period) throw new Error("期間の確かめ(--period)は全件データが要ります。差分だけでは登録の無かった日を決められません");
    on = toDate(on) || today();
    if (typeof period === "string") period = parsePeriod(period);
    var results = [], skipped = 0;
    partners.forEach(function (p, i) {
      if (limit != null && i >= limit) { skipped++; return; }
      var nr = normalizeRegno(p.registration_number), num = nr[0];
      var item = { name: p.name || "", input: p.registration_number || "", number: num, date: p.date || "",
        notes: (p.notes || []).concat(nr[1]),
        status: null, public_name: "", name_match: null, registration_date: "", disposal_date: "", expire_date: "", update_date: "", kind: "", deduction_rate: null, trade_name: "", popular_name: "" };
      var cn = corporateNumber(p.corporate_number), corp = cn[0];
      if (cn[1]) item.notes.push(cn[1]);
      var fromCorp = !!(blank(p.registration_number) && corp && records["T" + corp]);
      if (fromCorp) {
        num = item.number = "T" + corp;
        item.number_from_corporate = true;
        item.notes = item.notes.filter(function (n) { return n !== "登録番号がありません"; }).concat([corpNote(corp, num)]);
      }
      if (blank(p.registration_number) && !fromCorp) {
        // 登録番号の欄が空 = 登録のない相手として持っている取引先(Python の check_partners と同じ。0.3.8)
        item.status = "no_number";
        item.notes = item.notes.filter(function (n) { return n !== "登録番号がありません"; }).concat([NO_NUMBER_NOTE]);
        if (corp && diffOnly) {
          item.notes.push("法人番号 " + corp + " から作った T" + corp + " は渡した差分に出てきません(登録の有無は全件データで確かめてください)");
        } else if (corp) {
          item.corp_checked = true;
          item.notes.push("法人番号 " + corp + " から作った T" + corp + " は公表データにありません(登録のない法人の可能性が高い)");
        }
        var nd = toDate(p.date);
        if (nd) {
          item.notes.push("取引日 " + nd + " の時点で判定");
          var ndr = transitionalRate(nd);
          if (ndr) { item.deduction_rate = ndr.rate; item.notes.push(transitionalNote(ndr)); }
        } else if (String(p.date || "").trim()) {
          item.date_unreadable = true;
          item.notes.push("取引日「" + p.date + "」が読めません。取引日を直すと、その日の経過措置の割合を出します");
        }
      } else if (!num) {
        item.status = "bad_number";
        if (isExcelDamaged(p.registration_number)) item.excel_damaged = true;
      }
      else if (!records[num] && diffOnly) { item.status = NOT_IN_DIFF; item.notes.push(NOT_IN_DIFF_NOTE); }
      else if (!records[num]) item.status = "not_found";
      else {
        var pd = toDate(p.date), day = pd || on;
        var rec = choose(records[num], day, !!pd);
        item.status = statusOn(rec, day);
        if (item.status === "not_yet" && records[num].length === 1) {
          item.notes.push("このデータには今の登録期間しかありません。前に登録していた期間(再登録)の取引かどうかは、履歴つきのデータで確かめてください");
        } else if (item.status === "no_date") {
          item.notes.push("公表データの記録に登録日(取消・失効なら その日付)が無く、判定できません。公表サイトで確かめてください");
        }
        if (pd) {
          item.notes.push("取引日 " + day + " の時点で判定");
          var dr = NO_INVOICE[item.status] ? transitionalRate(pd) : null;
          if (dr) { item.deduction_rate = dr.rate; item.notes.push(transitionalNote(dr)); }
        } else if (String(p.date || "").trim()) {
          item.date_unreadable = true;
          item.notes.push("取引日「" + p.date + "」が読めません。" + on + " の時点で仮に判定したので、取引日を直して確かめてください");
        }
        // 人格区分(1=個人・2=法人)。個人事業者の登録番号は法人番号ではないので、法人番号の検査用数字の注意は出さない
        item.kind = KIND_JA[rec.kind || ""] || "";
        if (item.kind === "個人") item.notes = item.notes.filter(function (n) { return n.indexOf("法人番号の検査用数字と合いません") !== 0; });
        item.public_name = rec.name || "";
        item.registration_date = rec.registrationDate || "";
        item.disposal_date = rec.disposalDate || "";
        item.expire_date = rec.expireDate || "";
        // 確かめた証拠: 判定に使った公表の記録の更新年月日
        item.update_date = rec.updateDate || "";
        if (item.status === "registered") {
          var ends = upcomingEnd(rec, on);
          if (ends) { item.ends_on = ends[0]; item.ends_as = ends[1]; item.notes.push(endingNote(ends[0], ends[1])); }
        }
        item.trade_name = rec.tradeName || "";
        item.popular_name = rec.popularName || "";
        matchName(item);
        if (period) {
          var gaps = periodGaps(records[num], period[0], period[1]);
          if (gaps === null) {
            item.period_unknown = true;
            item.notes.push("期間 " + period[0] + "〜" + period[1] + " の登録の有無は、公表データの日付が無く決められません");
          } else if (gaps.length) {
            item.gaps = gaps;
            gaps.forEach(function (g) { item.notes.push(gapNote(g)); });
          }
        }
      }
      // 登録番号と法人番号が両方ある法人の行で、2つが違う(0.3.15)。個人事業者の登録番号は法人番号ではないので見ない
      if (corp && item.number && !fromCorp && item.number.slice(1) !== corp && item.kind !== "個人") {
        item.corp_mismatch = corp;
        item.notes.push("登録番号 " + item.number + " が法人番号 " + corp + " と違います(法人の登録番号は T+法人番号 の T" + corp + ")。" +
          "どちらかの写し間違いの恐れがあります");
      }
      if ("amount" in p) {
        var pa = parseAmount(p.amount);
        item.amount = pa[0];
        if (pa[1]) { item.amount_unreadable = true; item.notes.push("金額「" + p.amount + "」が読めないので、金額の合計に入れていません"); }
      }
      item.status_ja = item.status === NOT_IN_DIFF ? NOT_IN_DIFF_JA : STATUS_JA[item.status];
      results.push(item);
    });
    markSameNumber(results);
    results.forEach(function (item) {
      item.alert = !!ALERT[item.status] || item.name_match === false || !!item.date_unreadable ||
        !!(item.same_number_as && item.same_number_as.length) || !!item.corp_mismatch ||
        (!!item.number_from_corporate && item.status === "registered") || !!item.gaps || !!item.period_unknown;
    });
    var summary = {};
    Object.keys(STATUS_JA).forEach(function (s) {
      summary[s] = results.filter(function (r) { return r.status === s; }).length;
    });
    var out = { on: on, results: results, skipped: skipped, summary: summary,
      alerts: results.filter(function (r) { return r.alert; }).length };
    if (diffOnly) {
      out.diff_only = typeof diffOnly === "object" ? { from: diffOnly.from || "", until: diffOnly.until || "", files: diffOnly.files || 0 } : { from: "", until: "", files: 0 };
      summary[NOT_IN_DIFF] = results.filter(function (r) { return r.status === NOT_IN_DIFF; }).length;
    }
    if (partners.some(function (p) { return "amount" in p; })) out.amounts = amountSummary(results);
    if (period) out.period = { from: period[0], until: period[1], gaps: results.filter(function (r) { return r.gaps; }).length };
    return out;
  }

  // 公表の日付の訂正(Python の _date_changes と同じ。0.3.17)。状態が同じでも登録日・取消日・失効日が動いた日に1行で届ける。
  // どちらかが空の日付は比べない。登録中の取消・失効の予定は ending で届ける
  var DATE_FIELDS = [["registration_date", "登録年月日"], ["disposal_date", "取消年月日"], ["expire_date", "失効年月日"]];
  function dayBefore(iso) {
    var t = new Date(Date.UTC(+iso.slice(0, 4), +iso.slice(5, 7) - 1, +iso.slice(8, 10)) - 86400000);
    var mo = t.getUTCMonth() + 1, d = t.getUTCDate();
    return t.getUTCFullYear() + "-" + (mo < 10 ? "0" : "") + mo + "-" + (d < 10 ? "0" : "") + d;
  }
  function dateChanges(o, r) {
    var out = [];
    DATE_FIELDS.forEach(function (f) {
      if (f[0] !== "registration_date" && r.status === "registered") return;
      var a = o[f[0]] ? toDate(String(o[f[0]])) : null, b = r[f[0]] ? toDate(String(r[f[0]])) : null;
      if (!a || !b || a === b) return;
      var lo = a < b ? a : b, hi = a < b ? b : a;
      out.push({ kind: "date", name: r.name, number: r.number, field: f[1], before: a, now: b, from: lo, until: dayBefore(hi) });
    });
    return out;
  }

  function diffResults(prev, cur) {
    function rowsOf(res) { return (res && res.results) || res || []; }
    // 同じ名前・番号で取引日だけ違う行を別々に比べる。取引日を持たない古い版の結果と比べるときは、取引日を見ない
    var oldRows = rowsOf(prev || { results: [] });
    var prevOn = (prev && !Array.isArray(prev) && prev.on) || "";
    var useDate = oldRows.every(function (r) { return Object.prototype.hasOwnProperty.call(r, "date"); });
    function index(rows) {
      var m = {};
      rows.forEach(function (r) { m[(r.number || r.input) + "\u0000" + r.name + (useDate ? "\u0000" + (r.date || "") : "")] = r; });
      return m;
    }
    var a = index(oldRows), b = index(rowsOf(cur)), changes = [];
    // 鍵が合わなかった行どうしで、登録番号が同じで名前の書き方だけ違う・取引日だけ動いた行は同じ取引先として比べる
    // (Python の diff_results と同じ。会計ソフトの「取引年月日」が毎月変わっても「外れた」「追加」と届かない。0.3.5)
    // 名前を公表の名称・屋号・通称で確かめられた行は、同じ番号なら氏名→屋号に書き直しても同じ取引先(0.3.12)
    function samePartner(r) {
      if (!r.number) return null;
      return r.number + "\u0000" + (r.name_match === true ? "\u0000confirmed" : sameKey(r.name));
    }
    function byDate(m) { return function (x, y) { var p = String(m[x].date || ""), q = String(m[y].date || ""); return p < q ? -1 : (p > q ? 1 : 0); }; }
    var spare = {}, paired = {}, used = {};
    Object.keys(a).filter(function (k) { return !b[k]; }).sort(byDate(a)).forEach(function (k) {
      var sp = samePartner(a[k]);
      if (sp) (spare[sp] = spare[sp] || []).push(k);
    });
    Object.keys(b).filter(function (k) { return !a[k]; }).sort(byDate(b)).forEach(function (k) {
      var sp = samePartner(b[k]);
      if (sp && spare[sp] && spare[sp].length) { paired[k] = spare[sp].shift(); used[paired[k]] = true; }
    });
    // 登録番号の欄が空だった取引先に番号を入れた(消した)日は、名前が同じなら同じ取引先として状態の変化で届ける(0.3.8)
    var left = {};
    Object.keys(a).filter(function (k) { return !b[k] && !used[k]; }).sort(byDate(a)).forEach(function (k) {
      var nm = normName(a[k].name);
      if (nm) (left[nm] = left[nm] || []).push(k);
    });
    Object.keys(b).filter(function (k) { return !a[k] && !paired[k]; }).sort(byDate(b)).forEach(function (k) {
      var nm = normName(b[k].name);
      if (!nm || !left[nm]) return;
      for (var i = 0; i < left[nm].length; i++) {
        var x = left[nm][i];
        if (!(a[x].number && b[k].number)) { paired[k] = x; used[x] = true; left[nm].splice(i, 1); return; }
      }
    });
    // 0.3.7 までの結果では欄が空の行は bad_number だった。版を上げた日に全部の行が届かないよう同じ状態として比べる
    function statusOf(r) { return r.status === "bad_number" && blank(r.input) && !r.number ? "no_number" : r.status; }
    Object.keys(b).forEach(function (k) {
      var r = b[k], o = a[k] || (paired[k] ? a[paired[k]] : null);
      if (!o) { changes.push({ kind: "new", name: r.name, number: r.number, now: r.status_ja }); return; }
      if (statusOf(o) !== statusOf(r)) {
        var c = { kind: "status", name: r.name, number: r.number, before: STATUS_JA[statusOf(o)] || o.status, now: r.status_ja };
        // 取消・失効になったときは、その日付も一緒に届ける(Python の diff_results と同じ。0.3.1)
        var since = r.status === "revoked" ? r.disposal_date : (r.status === "expired" ? r.expire_date : "");
        if (since) c.since = since;
        changes.push(c);
      } else if (r.status === "registered" && statusOf(o) === "registered" && endsOf(o, prevOn) !== (r.ends_on || "")) {
        // 登録中のまま、取消・失効の予定の日が載った(消えた・変わった)日に1行で届ける(0.3.9)
        var e = { kind: "ending", name: r.name, number: r.number, before: endsOf(o, prevOn), now: r.ends_on || "" };
        if (r.ends_as) e.as = STATUS_JA[r.ends_as] || r.ends_as;
        changes.push(e);
      }
      if (statusOf(o) === statusOf(r)) dateChanges(o, r).forEach(function (c) { changes.push(c); });
      // 今回の名称が空なのは「載っていない」(個人事業者の氏名はダウンロードデータに無い)。名称の変更とは言わない
      if (o.public_name && r.public_name && o.public_name !== r.public_name) changes.push({ kind: "name", name: r.name, number: r.number, before: o.public_name, now: r.public_name });
      // 屋号・通称の変更(0.3.10)。0.3.9 までの結果には欄が無いので、版を上げた日に「変わった」と言わない
      ["trade_name", "popular_name"].forEach(function (key) {
        if (o[key] && r[key] && normName(o[key]) !== normName(r[key])) changes.push({ kind: key, name: r.name, number: r.number, before: o[key], now: r[key] });
      });
    });
    Object.keys(a).forEach(function (k) {
      if (!b[k] && !used[k]) { var o = a[k]; changes.push({ kind: "removed", name: o.name, number: o.number, before: STATUS_JA[o.status] || o.status }); }
    });
    return changes;
  }

  // 結果を CSV に(Excel で開けるよう BOM は呼び出し側でつける)
  function resultsToCsv(res) {
    // 先頭が = + - @ タブ 改行 のセルは、Excel が式として動かさないよう ' を付けて引用符で囲む(CSVインジェクション対策)
    function cell(v) {
      v = v == null ? "" : String(v);
      if (/^[=+\-@\t\r\n]/.test(v)) return '"\'' + v.replace(/"/g, '""') + '"';
      return /[",\r\n]/.test(v) ? '"' + v.replace(/"/g, '""') + '"' : v;
    }
    var head = ["名前", "登録番号", "状態", "公表の名称", "名称の一致", "登録年月日", "取消年月日", "失効年月日", "公表の更新年月日", "要確認", "メモ"];
    var lines = [head.join(",")];
    res.results.forEach(function (r) {
      lines.push([r.name, r.number || r.input, r.status_ja, r.public_name,
        r.name_match === null ? "" : (r.name_match ? "一致" : "違う"),
        r.registration_date, r.disposal_date, r.expire_date, r.update_date, r.alert ? "要確認" : "", r.notes.join(" / ")].map(cell).join(","));
    });
    // 公表サイトの利用規約: 使うときは出典と、編集・加工したことを書く。書き出した CSV を人に渡しても出典が残るよう最後の行に入れる
    lines.push("");
    lines.push(cell(ATTRIBUTION_DOWNLOAD));
    return lines.join("\r\n") + "\r\n";
  }

  // 前回から変わった取引先だけを CSV に(0.3.22)。Python の changes_to_csv と1文字まで同じ(BOM は呼び出し側でつける)。
  // 画面の利用者も「変わった所だけ」をメールに添える・共有フォルダに置く・会計の担当に渡すことができる
  var CHANGES_CSV_HEAD = ["名前", "登録番号", "区分", "変わったこと", "前回", "今回", "取消・失効の日", "確かめること"];
  var KIND_CHANGE_JA = { date: "公表の日付", status: "状態", name: "公表の名称", "new": "一覧に追加", removed: "一覧から外れた",
    ending: "これから登録が終わる", trade_name: "公表の屋号", popular_name: "公表の通称・旧姓" };
  function changesToCsv(res, changes, attribution) {
    // Python の csv.writer(QUOTE_MINIMAL)と _csv_cell と同じ: 式に見える頭に ' を付け、, " 改行 を含むセルだけ引用符で囲む
    function cell(v) {
      v = v == null ? "" : String(v);
      if (/^[=+\-@\t\r\n]/.test(v)) v = "'" + v;
      return /[",\r\n]/.test(v) ? '"' + v.replace(/"/g, '""') + '"' : v;
    }
    function key(v) { return v == null ? "\u0001" : "s" + v; }
    var kinds = {};
    ((res && res.results) || []).forEach(function (r) { kinds[key(r.number || r.input) + "\u0000" + key(r.name)] = r.kind || ""; });
    var list = changes || (res && res.changes) || [];
    var lines = [CHANGES_CSV_HEAD.join(",")];
    list.forEach(function (c) {
      var kind = kinds[key(c.number) + "\u0000" + key(c.name)] || "";
      var todo = "";
      if (c.kind === "status" && c.since) todo = c.since + " 以後の取引の請求書(登録番号・控除の扱い)を確かめる";
      else if (c.kind === "ending" && c.now) todo = c.now + " 以後の取引の請求書(登録番号・控除の扱い)を確かめる";
      else if (c.kind === "date") todo = c.from + " から " + c.until + " までの取引の請求書(登録番号・控除の扱い)を確かめる";
      else if (c.kind === "name") todo = "番号の取り違えか名称の変更かを取引先に確かめる";
      else if (c.kind === "trade_name" || c.kind === "popular_name") todo = "屋号・通称の変更か番号の取り違えかを確かめ、必要なら一覧の名前も直す";
      var what = Object.prototype.hasOwnProperty.call(KIND_CHANGE_JA, c.kind) ? KIND_CHANGE_JA[c.kind] : c.kind;
      if (c.kind === "date") what = "公表の" + c.field;
      var end = c.since || (c.kind === "ending" ? (c.now == null ? "" : c.now) : "");
      if (c.kind === "date" && (c.field === "取消年月日" || c.field === "失効年月日")) end = c.now == null ? "" : c.now;
      lines.push([c.name, c.number, kind, what, c.before, c.now, end, todo].map(cell).join(","));
    });
    var f = (res && res.freshness) || {};
    if (f.stale) {
      // 変わった取引先が0件でも「変化なし」と読まれないよう、古いことを CSV の中にも書く(Python と同じ)
      lines.push("");
      lines.push(cell("注意: 公表データが古いままです(一番新しい更新 " + f.data_as_of + "・" + f.age_days + "日前)。差分の取得が止まっていないか確かめてください"));
    }
    // 公表サイトの利用規約: 出典と、加工したことを書く。CSV を人に渡しても残るよう最後の行に入れる
    lines.push("");
    lines.push(cell(attribution || ATTRIBUTION_DOWNLOAD));
    return lines.join("\r\n") + "\r\n";
  }

  // これから登録が終わる日をカレンダーに(Python の ending_to_ics と1文字まで同じ。0.3.24)
  var ICS_ALARM_DAYS = 7;
  function icsEscape(v) {
    return String(v == null ? "" : v).replace(/\\/g, "\\\\").replace(/;/g, "\\;").replace(/,/g, "\\,")
      .replace(/\r\n/g, "\\n").replace(/\n/g, "\\n").replace(/\r/g, "\\n");
  }
  function icsFold(line) {
    var out = [], cur = "", size = 0;
    Array.from(line).forEach(function (ch) {
      var c = ch.codePointAt(0), n = c < 0x80 ? 1 : (c < 0x800 ? 2 : (c < 0x10000 ? 3 : 4));
      if (size + n > 75) { out.push(cur); cur = " "; size = 1; }
      cur += ch; size += n;
    });
    out.push(cur);
    return out.join("\r\n");
  }
  function ymd(iso) { return String(iso).replace(/-/g, ""); }
  function nextDay(iso) {
    var d = new Date(iso + "T00:00:00Z"); d.setUTCDate(d.getUTCDate() + 1);
    return d.toISOString().slice(0, 10);
  }
  function endingToIcs(res, attribution) {
    var seen = {}, ev = [];
    ((res && res.results) || []).forEach(function (r) {
      if (!r.ends_on || r.status !== "registered") return;
      var k = String(r.number) + "\u0000" + r.ends_on;
      if (seen[k]) return;
      seen[k] = true; ev.push(r);
    });
    function cmp(a, b) { return a < b ? -1 : (a > b ? 1 : 0); }
    ev.sort(function (a, b) { return cmp(a.ends_on, b.ends_on) || cmp(a.number || "", b.number || "") || cmp(a.name || "", b.name || ""); });
    var stamp = ymd(res.on || "") + "T000000Z";
    var lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//japan-ai-tools//invoice-watch//JA", "CALSCALE:GREGORIAN",
      "METHOD:PUBLISH", "X-WR-CALNAME:" + icsEscape("取引先のインボイス登録が終わる日")];
    ev.forEach(function (r) {
      var what = STATUS_JA[r.ends_as] || "登録が終わる";
      var label = r.kind === "個人" ? "(個人事業者)" : "";
      var name = r.name || "(名前なし)";
      var desc = [name + label + " " + r.number, endingNote(r.ends_on, r.ends_as),
        "判定の日 " + res.on + "・判定に使った公表の記録の更新年月日 " + (r.update_date || "(なし)"),
        "取引先インボイス見張り(invoice-watch)が作った予定です。国税庁の公式の物ではなく、税務の助言でもありません",
        attribution || ATTRIBUTION_DOWNLOAD].join("\n");
      lines.push("BEGIN:VEVENT", "UID:invoice-watch-" + r.number + "-" + ymd(r.ends_on) + ".invoice-watch.japan-ai-tools.github.io", "DTSTAMP:" + stamp,
        "DTSTART;VALUE=DATE:" + ymd(r.ends_on), "DTEND;VALUE=DATE:" + ymd(nextDay(r.ends_on)),
        "SUMMARY:" + icsEscape("インボイスの登録が終わる日(" + what + "): " + name + label + " " + r.number),
        "DESCRIPTION:" + icsEscape(desc), "TRANSP:TRANSPARENT",
        "BEGIN:VALARM", "ACTION:DISPLAY", "TRIGGER:-P" + ICS_ALARM_DAYS + "D",
        "DESCRIPTION:" + icsEscape(ICS_ALARM_DAYS + "日後にインボイスの登録が終わります(" + what + "): " + name + label),
        "END:VALARM", "END:VEVENT");
    });
    lines.push("END:VCALENDAR");
    return lines.map(function (x) { return icsFold(x) + "\r\n"; }).join("");
  }
  function endingCount(res) {
    var seen = {};
    ((res && res.results) || []).forEach(function (r) { if (r.ends_on && r.status === "registered") seen[String(r.number) + "\u0000" + r.ends_on] = true; });
    return Object.keys(seen).length;
  }

  // 画面の「1月の朝の見本」(0.3.26)。examples/demo/ の4つのファイルと1文字まで同じ(テストで比べる)。架空の取引先・架空の番号
  var DEMO_FILES = {
    "取引先.csv": "名前,登録番号,取引日\n見本商事株式会社,T9234567890123,\n株式会社見本工業,T9111111111111,\n山田見本(内装),T2000000000001,\n佐藤見本(電気工事),T3000000000002,\n",
    "公表データ_全件_20261110.csv": "1,T9234567890123,01,0,2,1,1,2023-10-01,2023-10-01,,,東京都千代田区見本町1-1,13,101,,,,,見本商事株式会社,,,,,\n2,T9111111111111,01,0,2,1,1,2023-10-01,2023-10-01,,,東京都千代田区見本町1-1,13,101,,,,,株式会社見本工業,,,,,\n3,T2000000000001,01,0,1,1,1,2023-10-01,2023-10-01,,,,,,,,,,,,,,,\n4,T3000000000002,01,0,1,1,1,2024-01-01,2024-01-01,,,,,,,,,,,,,,,\n",
    "公表データ_差分_20261112.csv": "1,T9111111111111,02,0,2,1,1,2023-10-01,2026-11-11,,,東京都千代田区見本町1-1,13,101,,,,,株式会社見本テック,,,,,\n2,T3000000000002,04,0,1,1,1,2024-01-01,2026-11-11,2026-11-11,,,,,,,,,,,,,,\n3,T2000000000001,03,0,1,1,1,2023-10-01,2026-11-11,,2027-01-01,,,,,,,,,,,,,\n",
    "公表データ_差分_20270105.csv": "1,T5000000000004,03,0,1,1,1,2023-10-01,2027-01-04,,2027-01-01,,,,,,,,,,,,,\n2,T6000000000005,03,0,1,1,1,2024-04-01,2027-01-04,,2027-01-01,,,,,,,,,,,,,\n"
  };
  // Python の --demo 1月 と同じ2日分: 11/10 の全件+11/12 の差分で 11/12 に記録した結果(前回)と、1/5 の差分を重ねて 2027-01-05 に動かす材料
  function januaryDemo() {
    var f = DEMO_FILES, names = ["公表データ_全件_20261110.csv", "公表データ_差分_20261112.csv", "公表データ_差分_20270105.csv"];
    var partners = loadPartnersCsv(f["取引先.csv"]);
    var nov = mergeRecords(loadPublicRecords(f[names[0]]), loadPublicRecords(f[names[1]]));
    return {
      partnersText: f["取引先.csv"],
      recordsText: names.map(function (n) { return f[n]; }).join(""),   // 古い順に重ねた公表データ(全件の上に差分2つ)
      names: names, on: "2027-01-05", prevOn: "2026-11-12",
      prev: checkPartners(partners, nov, "2026-11-12", FREE_LIMIT, null)
    };
  }


  // 一覧だけの点検(0.3.28・Python の precheck_partners・format_precheck と同じ)。公表データを入れる前に、
  // 照らす前に直す所(番号の形・Excel で崩れた番号・法人の名前なのに検査用数字が合わない番号・同じ番号が別の名前・
  // 登録番号と法人番号の食い違い・読めない取引日)と照らす番号の数を出す。登録の有無は判定しない。件数の上限なし(照らさないので)
  var PRECHECK_FIX = ["bad_number", "excel_damaged", "corp_digit", "same_number", "corp_mismatch", "date_unreadable"];
  var PRECHECK_NOTE = "公表データが無いので、登録の有無はまだ判定していません";
  var DOWNLOAD_PAGE = "https://www.invoice-kohyo.nta.go.jp/download/index.html";
  var CHECK_DIGIT_NOTE = "法人番号の検査用数字と合いません";
  function looksCorporate(name) {
    var n = normName(name).toLowerCase();
    return LEGAL_FORMS.some(function (f) {
      return n !== f && (n.slice(0, f.length) === f || (n.length >= f.length && n.slice(-f.length) === f));
    });
  }
  function precheckPartners(partners, on) {
    var res = checkPartners(partners, {}, on, null, null), rows = res.results;
    var fix = [], nonum = [], corp = [], digit = [], ok = 0;
    rows.forEach(function (r, i) {
      var p = partners[i], reasons = [];
      if (r.status === "bad_number") reasons.push(r.excel_damaged ? "excel_damaged" : "bad_number");
      var digitBad = r.status === "not_found" && r.notes.some(function (n) { return n.indexOf(CHECK_DIGIT_NOTE) === 0; });
      if (digitBad && looksCorporate(r.name)) reasons.push("corp_digit");
      if (r.same_number_as && r.same_number_as.length) reasons.push("same_number");
      if (r.corp_mismatch) reasons.push("corp_mismatch");
      var notes = r.notes.filter(function (n) { return !(n.indexOf("法人番号 ") === 0 && n.indexOf("公表データにありません") >= 0); });
      // 0.3.28: 番号のある行の取引日は照らす時にしか読まなかった。点検でも読めない取引日を出す(Python と同じ)
      if (!r.date_unreadable && (r.status === "not_found" || r.status === "bad_number") && String(p.date || "").trim() && !toDate(p.date)) {
        r.date_unreadable = true;
        notes.push("取引日「" + p.date + "」が読めません。取引日を直すと、照らす時にその日の時点で判定します");
      }
      if (r.date_unreadable) reasons.push("date_unreadable");
      var row = { name: r.name, input: r.input, number: r.number, notes: notes, reasons: reasons };
      if (r.status === "no_number" && r.corp_checked) {
        var c = corporateNumber(p.corporate_number)[0];
        row.number = "T" + c;
        row.notes = notes.filter(function (n) { return n !== NO_NUMBER_NOTE; }).concat([
          "登録番号の欄が空なので、法人番号 " + c + " から作った T" + c + " で照らします(法人の登録番号は T+法人番号)"]);
        corp.push(row);
      } else if (r.status === "no_number") {
        row.deduction_rate = r.deduction_rate;
        row.date = r.date || "";
        nonum.push(row);
      }
      if (reasons.length) fix.push(row);
      else if (digitBad) digit.push(row);
      else if (r.status === "not_found") ok++;
    });
    return { on: res.on, precheck: true, total: rows.length, lookup: Object.keys(partnerNumbers(partners)).length,
      ok: ok, from_corporate: corp, no_number: nonum, fix: fix, check_digit: digit,
      note: PRECHECK_NOTE, download_page: DOWNLOAD_PAGE };
  }
  var FIX_JA = { bad_number: "番号の形", excel_damaged: "Excel で崩れた番号", same_number: "同じ番号が別の名前",
    corp_mismatch: "登録番号と法人番号の食い違い", corp_digit: "法人の番号なのに検査用数字が合わない", date_unreadable: "取引日が読めない" };
  // 画面の文。「■ 次」の前までは Python の format_precheck と1文字まで同じ(テストで比べる)。次の手順だけ画面の言葉にする
  function precheckLines(pre) {
    var fix = pre.fix, nonum = pre.no_number, corp = pre.from_corporate, digit = pre.check_digit;
    var nm = function (r) { return r.name || "(名前なし)"; };
    var out = ["取引先インボイス見張り 一覧の点検(公表データなし・通信しない) — 取引先 " + pre.total + "件",
      "  " + pre.note + "。公表データと照らす登録番号: " + pre.lookup + "件" + (corp.length ? "(うち法人番号から作る番号 " + corp.length + "件)" : "")];
    out.push("");
    out.push("■ 照らす前に直す所: " + fix.length + "件" + (fix.length ? "" : "(ありません)"));
    fix.forEach(function (r) {
      var what = r.reasons.map(function (x) { return FIX_JA[x]; }).join("・"), detail;
      if (r.reasons.length === 1 && r.reasons[0] === "corp_digit") detail = "法人の登録番号は T+法人番号 で、検査用数字が必ず合います。請求書の番号と見比べてください";
      else detail = r.notes.filter(function (n) { return !/^(先頭の T|取引日 |法人番号の検査用数字)/.test(n); })[0] || "";
      out.push(("  - " + nm(r) + " " + (r.input || "")).replace(/\s+$/, "") + ": " + what + (detail ? "。" + detail : ""));
    });
    if (digit.length) {
      out.push("");
      out.push("■ 法人番号の検査用数字と合わない番号: " + digit.length + "件(個人事業者の番号ならふつうです。法人なら写し間違いの恐れ)");
      digit.forEach(function (r) { out.push("  - " + nm(r) + " " + r.number); });
      out.push("  公表データと照らすと、個人事業者か・登録があるかが分かります");
    }
    if (corp.length) {
      out.push("");
      out.push("■ 登録番号の欄が空で、法人番号から照らす取引先: " + corp.length + "件");
      corp.forEach(function (r) { out.push("  - " + nm(r) + ": " + r.number + " で照らします"); });
    }
    if (nonum.length) {
      out.push("");
      out.push("■ 登録番号なし(登録のない相手として扱う・一人親方など): " + nonum.length + "件");
      nonum.forEach(function (r) {
        var rate = r.deduction_rate, tail = "";
        if (rate != null) tail = rate ? ": 取引日 " + r.date + " の経過措置 " + rate + "%" : ": 取引日 " + r.date + " は経過措置の後(控除できない)";
        out.push("  - " + nm(r) + tail);
      });
      out.push("  誤りではありません。登録している相手なら、請求書の登録番号を一覧に入れてください");
    }
    out.push("");
    out.push("■ 形の問題なし: " + pre.ok + "件");
    out.push("");
    out.push("■ 次: 公表データを入れて照らす(取消・失効・名称の食い違い・前回から変わった取引先が分かります)");
    out.push("  1. 国税庁の公表サイトのダウンロード " + pre.download_page + " から、全件データ(CSV の ZIP)を取る");
    out.push("  2. 上の「2. 国税庁の公表データ」でその ZIP を選び(毎日の差分も一緒に選べます)、もう一度「確かめる」を押す");
    out.push("国税庁の公式の道具ではなく、税務の助言でもありません");
    return out;
  }

  var api = { decodeBytes: decodeBytes, toDate: toDate, ATTRIBUTION_API: ATTRIBUTION_API, ATTRIBUTION_DOWNLOAD: ATTRIBUTION_DOWNLOAD, FREE_LIMIT: FREE_LIMIT,
    STATUS_JA: STATUS_JA, normalizeRegno: normalizeRegno, isExcelDamaged: isExcelDamaged, loadPublicRecords: loadPublicRecords,
    loadPartnersCsv: loadPartnersCsv, readPartnersCsv: readPartnersCsv, describeColumns: describeColumns, checkPartners: checkPartners, isDiffName: isDiffName, diffSpan: diffSpan, autoDiffOnly: autoDiffOnly, diffOnlyLines: diffOnlyLines, NOT_IN_DIFF_JA: NOT_IN_DIFF_JA, parsePeriod: parsePeriod, periodGaps: periodGaps, periodLines: periodLines, parseAmount: parseAmount, amountLines: amountLines, diffResults: diffResults,
    resultsToCsv: resultsToCsv, changesToCsv: changesToCsv, endingToIcs: endingToIcs, endingCount: endingCount, CHANGES_CSV_HEAD: CHANGES_CSV_HEAD, parseCsv: parseCsv, mergeRecords: mergeRecords, countRecords: countRecords,
    readDownloadZip: readDownloadZip, readXlsxRows: readXlsxRows, partnersFileText: partnersFileText, readPartnersFile: readPartnersFile, januaryDemo: januaryDemo, DEMO_FILES: DEMO_FILES, loadPublicRecordsBytes: loadPublicRecordsBytes, partnerNumbers: partnerNumbers, precheckPartners: precheckPartners, precheckLines: precheckLines, looksCorporate: looksCorporate, loadPublicFile: loadPublicFile, DOWNLOAD_COLUMNS: DOWNLOAD_COLUMNS };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.InvoiceWatch = api;
})(typeof window !== "undefined" ? window : this);
