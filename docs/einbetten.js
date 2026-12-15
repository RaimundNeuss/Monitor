/*
 * Köln-Monitor · Höhenanpassung für eingebettete Widgets
 *
 * Einmal auf der Seite einbinden, die das Widget per iFrame zeigt
 * (in We.Publish z. B. im selben HTML-/Embed-Block wie der iFrame).
 * Das Widget meldet seine Höhe; dieses Skript setzt sie am passenden iFrame.
 */
(function () {
  if (window.__koelnMonitor) return;
  window.__koelnMonitor = true;
  window.addEventListener("message", function (e) {
    var d = e.data;
    if (!d || d.typ !== "koeln-monitor:hoehe" || typeof d.hoehe !== "number") return;
    var frames = document.querySelectorAll("iframe[data-koeln-monitor]");
    for (var i = 0; i < frames.length; i++) {
      if (frames[i].contentWindow === e.source) {
        frames[i].style.height = Math.ceil(d.hoehe) + "px";
      }
    }
  });
})();
