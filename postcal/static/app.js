// 字数カウンタ（空白・改行を除いた文字数。brand の字数基準と同じ数え方）
function bindCounter(ta, out) {
  if (!ta || !out) return;
  var update = function () { out.textContent = ta.value.replace(/\s/g, "").length; };
  ta.addEventListener("input", update);
  update();
}
document.querySelectorAll("textarea[data-counter]").forEach(function (ta) {
  bindCounter(ta, document.getElementById(ta.dataset.counter));
});

// 続きの投稿（スレッド）: カード 1 枚 = 1 投稿。追加・削除のたびに「n 本目」を振り直す
(function () {
  var box = document.getElementById("thread-items");
  if (!box) return;
  var total = document.getElementById("thread-total");
  var tpl = document.getElementById("thread-item-tpl");
  var addBtn = document.getElementById("thread-add");

  function renumber() {
    var items = box.querySelectorAll(".thread-item");
    items.forEach(function (it, i) { it.querySelector(".thread-no").textContent = (i + 2) + " 本目"; });
    if (total) total.textContent = items.length ? "全 " + (items.length + 1) + " 本" : "";
  }
  function setup(item) {
    var ta = item.querySelector("textarea");
    bindCounter(ta, item.querySelector(".count"));
    var rm = item.querySelector(".thread-remove");
    if (rm) rm.addEventListener("click", function () {
      if (ta.value.trim() && !confirm("この投稿を削除しますか？")) return;
      item.remove();
      renumber();
    });
  }
  box.querySelectorAll(".thread-item").forEach(setup);
  renumber();
  if (addBtn && tpl) addBtn.addEventListener("click", function () {
    var item = tpl.content.firstElementChild.cloneNode(true);
    box.appendChild(item);
    setup(item);
    renumber();
    item.querySelector("textarea").focus();
  });
})();

// メディア選択時の簡易チェック（サーバー側でも検証する）
var fileInput = document.querySelector('input[type=file][name=media]');
if (fileInput) {
  fileInput.addEventListener("change", function () {
    var imgs = 0, vids = 0, gifs = 0, msgs = [];
    Array.from(fileInput.files).forEach(function (f) {
      var ext = (f.name.split(".").pop() || "").toLowerCase();
      if (ext === "mp4" || ext === "mov") { vids++; if (f.size > 512 * 1024 * 1024) msgs.push(f.name + ": 512MB 超"); }
      else if (["png", "jpg", "jpeg", "gif"].indexOf(ext) >= 0) { imgs++; if (ext === "gif") gifs++; var lim = ext === "gif" ? 15 : 5; if (f.size > lim * 1024 * 1024) msgs.push(f.name + ": " + lim + "MB 超"); }
      else msgs.push(f.name + ": 非対応の形式");
    });
    if (vids > 1) msgs.push("動画は 1 本まで");
    if (vids && imgs) msgs.push("画像と動画は混在不可");
    if (gifs && imgs + vids > 1) msgs.push("GIF は 1 枚だけで付けてください（ほかと一緒には付けられません）");
    var max = Number(fileInput.dataset.maxImages) || 20;
    if (imgs > max) msgs.push("画像は " + max + " 枚まで");
    if (msgs.length) { alert(msgs.join("\n")); fileInput.value = ""; }
  });
}

// 予約の削除: ネタシート由来の予約は、ネタをボツにするかをダイアログで聞いてから送信する
(function () {
  var form = document.getElementById("delete-form");
  var dlg = document.getElementById("scrap-dialog");
  if (!form || !dlg) return;
  if (typeof dlg.showModal !== "function") {      // <dialog> の無い古いブラウザは confirm 2 回で代用
    form.addEventListener("submit", function (e) {
      if (!confirm("この予約を削除しますか？")) { e.preventDefault(); return; }
      form.elements["scrap_neta"].value = confirm("このネタをボツにしますか？（キャンセル＝ボツにせず削除）") ? "1" : "0";
    });
    return;
  }
  var chosen = false;
  form.addEventListener("submit", function (e) {
    if (chosen) return;
    e.preventDefault();
    dlg.showModal();
  });
  dlg.querySelectorAll("button[data-scrap]").forEach(function (b) {
    b.addEventListener("click", function () {
      form.elements["scrap_neta"].value = b.dataset.scrap;
      chosen = true;
      dlg.querySelectorAll("button").forEach(function (x) { x.disabled = true; });
      b.textContent = b.dataset.scrap === "1" ? "ボツにして削除中…" : "削除中…";
      form.submit();
    });
  });
  dlg.querySelector("button[data-cancel]").addEventListener("click", function () { dlg.close(); });
})();

// routine の起動（ネタ入力あり）: ボタンでダイアログを開き、送信したら二重送信を止める
document.querySelectorAll("button[data-routine-open]").forEach(function (btn) {
  var dlg = document.getElementById(btn.dataset.routineOpen);
  if (!dlg) return;
  var form = dlg.querySelector("form");
  btn.addEventListener("click", function () {
    if (typeof dlg.showModal === "function") dlg.showModal(); else dlg.setAttribute("open", "");
    dlg.querySelector("textarea").focus();
  });
  dlg.querySelector("button[data-cancel]").addEventListener("click", function () {
    if (typeof dlg.close === "function") dlg.close(); else dlg.removeAttribute("open");
  });
  form.addEventListener("submit", function () {
    var b = form.querySelector("button[type=submit]");
    setTimeout(function () { b.disabled = true; b.textContent = "起動中…"; }, 0);
  });
});
