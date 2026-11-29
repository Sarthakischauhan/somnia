/* Somnia demo shim.
 * Every page here is the real dashboard's server-rendered output (with its RSC payload), so it
 * hydrates and runs as the real client. This script stands in for the server on a static host:
 *  - navigation the router would fetch from the server goes to the saved page instead,
 *  - memory filters run in the browser over the real rows,
 *  - forms that would change data show their effect here and say they aren't saved. */
(function () {
  var BASE = "/app";
  var VARIANTS = {
    "/app/conflicts?status=resolved": "/app/conflicts/resolved/",
    "/app/project?repo=acme%2Fapi": "/app/project/acme-api/",
    "/app/project?repo=acme/api": "/app/project/acme-api/",
    "/app/project?repo=acme%2Fweb": "/app/project/acme-web/",
    "/app/project?repo=acme/web": "/app/project/acme-web/",
  };
  function target(u) {
    var url = new URL(u, location.href);
    url.searchParams.delete("_rsc");
    var key = url.pathname.replace(/\/$/, "") + (url.search || "");
    if (VARIANTS[key]) return VARIANTS[key];
    return url.pathname.replace(/\/?$/, "/");
  }

  // ---- memories: filter the real rows client-side
  function isMemories() { return /^\/app\/memories\/?$/.test(location.pathname); }
  function applyMemoryFilter(search) {
    var p = new URLSearchParams(search);
    var q = (p.get("q") || "").toLowerCase(), repo = p.get("repo"), branch = p.get("branch"),
        type = p.get("type"), scope = p.get("scope"),
        sup = p.get("include_superseded") === "true", arch = p.get("include_archived") === "true";
    var rows = document.querySelectorAll("tbody tr"), shown = 0;
    rows.forEach(function (tr) {
      var td = tr.querySelectorAll("td");
      if (td.length < 6) return;
      var status = td[5].textContent.trim();
      var ok = (!q || td[0].textContent.toLowerCase().indexOf(q) >= 0) &&
        (!type || td[1].textContent.trim() === type) &&
        (!scope || td[2].textContent.trim() === scope) &&
        (!repo || td[3].textContent.indexOf(repo) === 0) &&
        (!branch || td[3].textContent.indexOf(branch) >= 0) &&
        (status !== "superseded" || sup) && (status !== "archived" || arch);
      tr.style.display = ok ? "" : "none";
      if (ok) shown++;
    });
    var count = Array.prototype.find.call(document.querySelectorAll("p"), function (n) { return /matching memor/.test(n.textContent); });
    if (count) count.textContent = shown + " matching memor" + (shown === 1 ? "y" : "ies");
    var boxes = document.querySelectorAll('main input[type="checkbox"]');
    if (boxes[0]) boxes[0].checked = sup;
    if (boxes[1]) boxes[1].checked = arch;
    // reflect selects in their triggers
    [["Repo", repo], ["Branch", branch], ["Type", type], ["Scope", scope]].forEach(function (pair) {
      var label = Array.prototype.find.call(document.querySelectorAll("main label"), function (l) { return l.textContent.trim() === pair[0]; });
      var trig = label && label.parentElement.querySelector('[data-slot="select-value"]');
      if (trig) trig.textContent = pair[1] || "Any";
    });
  }

  function setMemorySearch(params) {
    var qs = params.toString();
    history.replaceState(history.state, "", "/app/memories/" + (qs ? "?" + qs : ""));
    applyMemoryFilter(qs);
  }
  // search box: handled here, so it always filters against the current state
  var typing;
  document.addEventListener("input", function (e) {
    if (!e.target || e.target.id !== "memory-search") return;
    e.stopImmediatePropagation();
    var v = e.target.value;
    clearTimeout(typing);
    typing = setTimeout(function () {
      var cur = new URLSearchParams(location.search);
      if (v.trim()) cur.set("q", v.trim()); else cur.delete("q");
      setMemorySearch(cur);
    }, 200);
  }, true);

  // dropdowns and checkboxes: read the control itself (the dashboard's own values never update here)
  var lastKey = null;
  document.addEventListener("pointerdown", function (e) {
    var trig = e.target.closest && e.target.closest('main [data-slot="select-trigger"]');
    if (!trig || !isMemories()) return;
    var label = trig.parentElement && trig.parentElement.querySelector("label");
    lastKey = label ? label.textContent.trim().toLowerCase() : null;
  }, true);
  document.addEventListener("click", function (e) {
    var opt = e.target.closest && e.target.closest('[role="option"]');
    if (!opt || !lastKey || !isMemories()) return;
    var v = opt.textContent.trim(), cur = new URLSearchParams(location.search);
    if (v === "Any") cur.delete(lastKey); else cur.set(lastKey, v);
    if (lastKey === "repo") cur.delete("branch");
    setTimeout(function () { setMemorySearch(cur); }, 0);
  }, true);
  document.addEventListener("change", function (e) {
    var box = e.target;
    if (!isMemories() || !box || box.type !== "checkbox") return;
    var boxes = Array.prototype.slice.call(document.querySelectorAll('main input[type="checkbox"]'));
    var key = ["include_superseded", "include_archived"][boxes.indexOf(box)];
    if (!key) return;
    var cur = new URLSearchParams(location.search);
    // React controls this box and may flip it back before we read it, so toggle from the URL state
    if (cur.get(key) === "true") cur.delete(key); else cur.set(key, "true");
    setTimeout(function () { setMemorySearch(cur); }, 0);
  }, true);

  // ---- toast
  function toast(msg) {
    var t = document.getElementById("demo-toast");
    if (!t) {
      t = document.createElement("div"); t.id = "demo-toast";
      t.setAttribute("role", "status");
      t.style.cssText = "position:fixed;right:16px;bottom:16px;z-index:9999;max-width:340px;padding:10px 14px;border-radius:10px;font:500 13px/1.4 var(--font-geist-sans),system-ui;background:var(--foreground);color:var(--background);box-shadow:0 8px 24px rgba(0,0,0,.25);transition:opacity .2s,transform .2s;opacity:0;transform:translateY(6px)";
      document.body.appendChild(t);
    }
    t.textContent = msg; t.style.opacity = "1"; t.style.transform = "none";
    clearTimeout(t._h); t._h = setTimeout(function () { t.style.opacity = "0"; t.style.transform = "translateY(6px)"; }, 4000);
  }

  // ---- router + server actions → static stand-ins
  var realFetch = window.fetch.bind(window);
  window.fetch = function (input, init) {
    var url = typeof input === "string" ? input : input instanceof URL ? input.href : (input && input.url) || String(input || "");
    var h = new Headers((init && init.headers) || (input && input.headers) || {});
    if (h.get("next-action")) return new Promise(function () {}); // never reaches here: forms are caught below
    if (h.get("rsc") || /[?&]_rsc=/.test(url)) {
      if (h.get("next-router-prefetch")) return Promise.reject(new TypeError("demo: no prefetch"));
      var u = new URL(url, location.href);
      if (u.pathname.replace(/\/$/, "") === "/app/memories" && isMemories()) {
        // Filters are applied by the control handlers below; the dashboard's own request is ignored.
        return new Promise(function () {});
      }
      location.assign(target(url));
      return new Promise(function () {});
    }
    return realFetch(input, init);
  };

  // forms that would change data: show the effect, don't post
  document.addEventListener("submit", function (e) {
    var f = e.target;
    if (!f || f.method !== "post") return;
    e.preventDefault(); e.stopImmediatePropagation();
    var label = (e.submitter && e.submitter.textContent.trim()) || "";
    var card = f.closest('[data-slot="card"]');
    if (/^Keep (existing|new|both)/.test(label) && card) {
      card.style.transition = "opacity .35s, transform .35s"; card.style.opacity = "0"; card.style.transform = "translateY(-6px)";
      setTimeout(function () { card.style.display = "none"; }, 360);
      toast(label + " · resolved. Demo only: nothing is saved.");
    } else if (/run/i.test(label) && /dream/i.test(location.pathname)) {
      toast("Dream queued. The worker picks it up on its next poll. Demo only.");
    } else if (/sign out/i.test(label)) {
      toast("This is a demo workspace, so there's no account to sign out of.");
    } else {
      toast((label || "Saved") + ". Demo only: nothing is saved.");
    }
  }, true);

  // initial state
  document.addEventListener("DOMContentLoaded", function () {
    if (isMemories()) {
      applyMemoryFilter(location.search);
      // React may re-render the table after hydration (dates differ by time zone); keep the filter applied.
      var busy = false;
      new MutationObserver(function () {
        if (busy) return; busy = true;
        requestAnimationFrame(function () { applyMemoryFilter(location.search); busy = false; });
      }).observe(document.body, { childList: true, subtree: true, characterData: true });
    }
    // links with query strings go to their saved pages
    document.querySelectorAll('a[href^="/app/"][href*="?"]').forEach(function (a) {
      var t = target(a.getAttribute("href")); if (t) a.setAttribute("href", t);
    });
  });
  try { if (!localStorage.getItem("theme")) localStorage.setItem("theme", "dark"); } catch (e) {}
})();
