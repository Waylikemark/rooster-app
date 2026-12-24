/* The page without reloading: saving forms, sheets, progress and messages.

   Forms go to the server with fetch. The answer is JSON (responses.py): a message for the
   bottom of the screen, or the news that a task runs in the background. After that the
   content of the page is fetched again and replaced, so that the user stays where they
   were. */
(function () {
  "use strict";
  var body = document.body;
  var urls = body.dataset;
  var toast = document.getElementById("toast");
  var timer = null;
  var poll = null;
  var hiddenSince = 0;
  var following = null; // the task whose end this page is waiting for
  var typing = false; // something was filled in that has not been saved

  function read(key) { try { return window.sessionStorage.getItem(key); } catch (error) { return null; } }
  function write(key, value) { try { window.sessionStorage.setItem(key, value); } catch (error) { /* private mode */ } }

  // --- Messages ------------------------------------------------------------------

  var ICONS = { running: "refresh", success: "check-circle", warning: "alert", error: "alert-circle" };

  function show(message) {
    window.clearTimeout(timer);
    toast.className = "toast " + message.status;
    toast.querySelector(".toast-icon").innerHTML = document.getElementById("icon-" + ICONS[message.status]).innerHTML;
    toast.querySelector(".toast-title").textContent = message.title;
    var detail = toast.querySelector(".toast-detail");
    detail.textContent = message.detail || "";
    detail.hidden = !message.detail;
    var actions = toast.querySelector(".toast-actions");
    actions.textContent = "";
    (message.actions || []).forEach(function (action) {
      var button = document.createElement("button");
      button.type = "button";
      button.textContent = action.label;
      button.addEventListener("click", function () { act(action.name); });
      actions.appendChild(button);
    });
    var bar = toast.querySelector(".toast-bar");
    bar.hidden = message.status !== "running";
    bar.firstElementChild.style.width = (message.percent || 0) + "%";
    bar.setAttribute("aria-valuenow", message.percent || 0);
    toast.querySelector(".toast-close").hidden = message.status === "running";
    toast.hidden = false;
    // As a popover it is drawn above an open sheet.
    if (toast.showPopover && !toast.matches(":popover-open")) toast.showPopover();
    if (message.status === "success") timer = window.setTimeout(hide, 3500);
  }

  function hide() {
    window.clearTimeout(timer);
    if (toast.hidePopover && toast.matches(":popover-open")) toast.hidePopover();
    toast.hidden = true;
  }

  // --- Talking to the server -------------------------------------------------------

  function send(url, data) {
    if (!data.has("csrf_token")) data.append("csrf_token", urls.csrf);
    return fetch(url, { method: "POST", body: data, headers: { "X-Requested-With": "fetch" } }).then(function (answer) {
      if (answer.redirected) { window.location.reload(); return new Promise(function () {}); } // signed out
      if (!answer.ok) throw new Error("page");
      return answer.json();
    });
  }

  function failed(error) {
    show({ status: "error", title: error.message === "page" ? urls.textPage : urls.textOffline });
  }

  function refresh() {
    return fetch(window.location.href, { headers: { "X-Requested-With": "refresh" } }).then(function (answer) {
      if (!answer.ok || answer.redirected) throw new Error("page");
      return answer.text();
    }).then(function (html) {
      var fresh = new DOMParser().parseFromString(html, "text/html").querySelector("main");
      if (!fresh) return;
      typing = false;
      var open = Array.prototype.map.call(document.querySelectorAll("main details[open][id]"), function (one) { return one.id; });
      document.querySelector("main").replaceWith(document.adoptNode(fresh));
      open.forEach(function (id) { var one = document.getElementById(id); if (one) one.open = true; });
    }).catch(function () { /* the old content is still right enough */ });
  }

  // --- Tasks in the background --------------------------------------------------------

  function follow(state) {
    window.clearTimeout(poll);
    if (state.status === "running") {
      following = state.id;
      write("task", state.id);
      document.documentElement.dataset.busy = "";
      show(state);
      poll = window.setTimeout(ask, 700);
      return;
    }
    delete document.documentElement.dataset.busy;
    if (state.status === "none") { hide(); return; }
    // A success of a while ago is old news; an error stays until it is closed.
    var mine = following === state.id || read("task") === String(state.id);
    if (state.status === "success" && !mine) return;
    following = null;
    write("task", "");
    show({ status: state.status, title: state.message, detail: state.detail || undefined, actions: state.actions });
    if (mine && !typing && !document.querySelector("dialog[open]")) refresh();
  }

  function ask() {
    fetch(urls.task, { cache: "no-store" }).then(function (answer) {
      if (!answer.ok || answer.redirected) throw new Error("page");
      return answer.json();
    }).then(follow).catch(function () { poll = window.setTimeout(ask, 3000); });
  }

  function act(name) {
    send(urls.task + "/" + name, new FormData()).then(function (answer) {
      if (!answer.ok) show({ status: "error", title: answer.message });
      else if (answer.task) ask();
      else { if (answer.message) show({ status: "success", title: answer.message }); else hide(); refresh(); }
    }).catch(failed);
  }

  toast.querySelector(".toast-close").addEventListener("click", function () {
    hide();
    send(urls.task + "/dismiss", new FormData()).catch(function () {});
  });

  // --- Forms ------------------------------------------------------------------------

  document.addEventListener("submit", function (event) {
    var form = event.target;
    if (form.method !== "post" || form.hasAttribute("data-plain")) return;
    event.preventDefault();
    if (form.dataset.sending) return;
    var button = event.submitter;
    var data = new FormData(form);
    if (button && button.name) data.append(button.name, button.value);
    form.dataset.sending = "1";
    if (button) button.disabled = true;
    var sheet = form.closest("dialog");
    var problem = form.querySelector(".form-error");
    if (problem) problem.hidden = true;
    send(button && button.hasAttribute("formaction") ? button.formAction : form.action, data).then(function (answer) {
      if (!answer.ok) {
        // In a sheet the message is next to the fields; the rest of the page is covered.
        if (sheet && problem) { problem.textContent = answer.message; problem.hidden = false; }
        else show({ status: "error", title: answer.message });
        return;
      }
      typing = false;
      if (sheet) sheet.close();
      if (answer.goto) { window.location.assign(answer.goto); return; }
      if (answer.task) { ask(); return refresh(); }
      if (answer.message) show({ status: "success", title: answer.message });
      return refresh();
    }).catch(failed).then(function () {
      delete form.dataset.sending;
      if (button) button.disabled = false;
    });
  });

  document.addEventListener("input", function (event) {
    if (!event.target.matches("[data-autosave]")) typing = true;
  });

  document.addEventListener("change", function (event) {
    var field = event.target;
    if (field.matches("[data-autosave]")) field.form.requestSubmit();
    // A field that only makes sense with one choice, such as the name of a new calendar.
    if (field.matches("[data-reveals]")) reveal(field.form);
  });

  function reveal(form) {
    form.querySelectorAll("[data-shown-for]").forEach(function (part) {
      var chosen = form.querySelector("select[name=" + part.dataset.field + "], input[name=" + part.dataset.field + "]:checked");
      part.hidden = !chosen || chosen.value !== part.dataset.shownFor;
      var input = part.querySelector("input");
      input.required = !part.hidden;
      if (!part.hidden) input.focus();
    });
  }

  // --- Title of an event: insert a field and show the result ----------------------------

  var preview = null;
  document.addEventListener("input", function (event) {
    var field = event.target;
    if (!field.matches("[data-preview]")) return;
    window.clearTimeout(preview);
    preview = window.setTimeout(function () {
      fetch(field.dataset.preview + "?title=" + encodeURIComponent(field.value)).then(function (answer) {
        return answer.json();
      }).then(function (answer) {
        var output = document.getElementById("preview");
        output.textContent = answer.text;
        output.classList.toggle("bad", !answer.ok);
      }).catch(function () {});
    }, 200);
  });

  // --- Dragging a sheet down ----------------------------------------------------------------

  function open(sheet) {
    if (!sheet.dataset.draggable) { sheet.dataset.draggable = "1"; draggable(sheet); }
    sheet.showModal();
  }

  // Every move that does not scroll the sheet is kept here. Otherwise the app of Home
  // Assistant sees it as pulling down the page, and refreshes.
  function draggable(sheet) {
    var start = null;
    var wide = window.matchMedia("(min-width: 870px)"); // in the middle: nothing to drag

    function place(distance) {
      sheet.style.transform = distance ? "translateY(" + distance + "px)" : "";
      sheet.style.setProperty("--shown", Math.max(0, 1 - distance / sheet.offsetHeight));
    }

    function settle(closing) {
      start = null;
      sheet.classList.add("settling");
      place(closing ? sheet.offsetHeight : 0);
      window.setTimeout(function () {
        if (closing) sheet.close();
        sheet.classList.remove("settling");
        place(0);
      }, 200);
    }

    sheet.addEventListener("touchstart", function (event) {
      if (sheet.classList.contains("settling")) return;
      if (event.touches.length > 1) { if (start && start.moved) settle(false); start = null; return; }
      start = { y: event.touches[0].clientY, at: event.timeStamp, moved: 0, scrolling: sheet.scrollTop > 0 };
    }, { passive: true });

    sheet.addEventListener("touchmove", function (event) {
      if (start && start.scrolling) return;
      if (start && !start.moved && event.touches[0].clientY < start.y && sheet.scrollHeight > sheet.clientHeight) {
        start.scrolling = true;
        return;
      }
      if (event.cancelable) event.preventDefault();
      if (!start || wide.matches) return;
      start.moved = Math.max(0, event.touches[0].clientY - start.y);
      place(start.moved);
    }, { passive: false });

    sheet.addEventListener("touchend", function (event) {
      if (!start || !start.moved) { start = null; return; }
      var speed = start.moved / Math.max(1, event.timeStamp - start.at); // pixels per millisecond
      settle(start.moved > sheet.offsetHeight / 3 || (start.moved > 30 && speed > 0.5));
    });
    sheet.addEventListener("touchcancel", function () { if (start && start.moved) settle(false); start = null; });
  }

  // --- Sheets, chart and other taps ---------------------------------------------------------

  function tip(point) {
    var chart = point.closest(".chart");
    chart.querySelectorAll(".point.on").forEach(function (one) { one.classList.remove("on"); });
    point.classList.add("on");
    var label = chart.querySelector(".chart-tip");
    label.textContent = point.getAttribute("aria-label");
    label.style.left = point.style.left;
    label.style.bottom = point.style.bottom;
    label.dataset.side = parseFloat(point.style.left) > 60 ? "left" : parseFloat(point.style.left) < 25 ? "right" : "";
    label.hidden = false;
    chart.classList.add("tipped");
  }

  document.addEventListener("click", function (event) {
    var opener = event.target.closest("[data-sheet]");
    if (opener) { open(document.getElementById(opener.dataset.sheet)); return; }
    if (event.target.closest("[data-close]")) { event.target.closest("dialog").close(); return; }
    // Beside the sheet: the dialog itself is only the edge, its content is in .sheet-body.
    if (event.target.nodeName === "DIALOG") { event.target.close(); return; }
    var chip = event.target.closest("[data-insert]");
    if (chip) {
      var field = document.getElementById(chip.dataset.into);
      field.setRangeText(chip.dataset.insert, field.selectionStart, field.selectionEnd, "end");
      field.dispatchEvent(new Event("input", { bubbles: true }));
      return;
    }
    var point = event.target.closest(".point");
    if (point) tip(point);
  });
  document.addEventListener("pointermove", function (event) {
    if (event.pointerType !== "mouse" || !event.target.closest) return;
    var plot = event.target.closest(".chart-plot");
    if (!plot) return;
    var box = plot.getBoundingClientRect();
    var at = (event.clientX - box.left) / box.width * 100;
    var nearest = null;
    plot.querySelectorAll(".point").forEach(function (point) {
      var away = Math.abs(parseFloat(point.style.left) - at);
      if (!nearest || away < nearest.away) nearest = { away: away, point: point };
    });
    if (nearest) tip(nearest.point);
  });

  // --- Scroll position ------------------------------------------------------------------------

  // On a phone .page scrolls instead of the document, and a browser only remembers the
  // position of the document.
  var pane = document.querySelector(".page");
  var spot = "scroll:" + window.location.href;
  var visit = window.performance.getEntriesByType("navigation")[0];
  if (visit && visit.type !== "navigate") pane.scrollTop = Number(read(spot)) || 0;
  window.addEventListener("pagehide", function () { write(spot, pane.scrollTop); });

  // --- Coming back ---------------------------------------------------------------------------

  document.addEventListener("visibilitychange", function () {
    if (document.hidden) { hiddenSince = Date.now(); return; }
    ask();
    if (hiddenSince && Date.now() - hiddenSince > 5 * 60 * 1000 && !typing && !document.querySelector("dialog[open]")) refresh();
  });

  follow(JSON.parse(document.getElementById("task-state").textContent));
  var flash = document.getElementById("flash");
  if (flash) show(JSON.parse(flash.textContent));
})();
