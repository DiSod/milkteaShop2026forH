/* 点单页交互（会员点单页与收银台共用）
 *
 * 四块能力：
 *   1. 吸顶工具栏：实时搜索过滤饮品与分组、空结果提示、分类锚点标签高亮
 *   2. 二级菜单对话框：单选药丸（杯型/糖度/冰量）与加料多选；打开即默认按至少 1 杯
 *      实时预览「小计」，仅点「加入订单」才写入隐藏 qty 字段；取消关闭不改已选数量
 *   3. 底部悬浮栏：常驻显示「N 杯 · 合计 ¥X」，数量为 0 时禁用提交
 *   4. 购物车面板（底部弹出）：列出已选饮品的完整规格（杯型·糖度·冰量·加料名），
 *      可 −/+ 改数量、可点「改」回到该饮品的对话框、可清空
 */
(function () {
  "use strict";

  var MAX_QTY = 99;
  var searchInput = document.querySelector("[data-menu-search]");
  var tabs = Array.prototype.slice.call(document.querySelectorAll("[data-menu-tab]"));
  var groups = Array.prototype.slice.call(document.querySelectorAll("[data-menu-group]"));
  var searchEmpty = document.querySelector("[data-menu-empty]");

  function setActiveTab(groupId) {
    tabs.forEach(function (tab) {
      tab.classList.toggle("is-active", tab.getAttribute("data-menu-tab") === groupId);
    });
  }

  function applySearch() {
    var q = searchInput ? searchInput.value.trim().toLowerCase() : "";
    var visibleTotal = 0;
    var firstVisibleGroup = null;

    groups.forEach(function (group) {
      var items = Array.prototype.slice.call(group.querySelectorAll("[data-menu-item]"));
      var groupVisible = 0;
      items.forEach(function (item) {
        var text = (item.getAttribute("data-search-text") || item.textContent || "").toLowerCase();
        var match = !q || text.indexOf(q) !== -1;
        item.hidden = !match;
        if (match) groupVisible += 1;
      });
      group.hidden = groupVisible === 0;
      visibleTotal += groupVisible;
      if (groupVisible > 0 && !firstVisibleGroup) {
        firstVisibleGroup = group.getAttribute("data-menu-group");
      }
    });

    if (searchEmpty) {
      searchEmpty.hidden = visibleTotal > 0 || !q;
    }
    if (firstVisibleGroup) {
      var activeTab = document.querySelector("[data-menu-tab].is-active");
      var activeId = activeTab ? activeTab.getAttribute("data-menu-tab") : "";
      var activeGroup = activeId ? document.querySelector('[data-menu-group="' + activeId + '"]') : null;
      if (!activeGroup || activeGroup.hidden) {
        setActiveTab(firstVisibleGroup);
      }
    }
  }

  if (searchInput) {
    searchInput.addEventListener("input", applySearch);
    searchInput.addEventListener("search", applySearch);
    searchInput.addEventListener("keydown", function (e) {
      if (e.key === "Enter") e.preventDefault();
    });
  }

  tabs.forEach(function (tab) {
    tab.addEventListener("click", function () {
      var targetId = tab.getAttribute("data-menu-tab");
      if (searchInput && searchInput.value.trim()) {
        var targetGroup = document.querySelector('[data-menu-group="' + targetId + '"]');
        if (targetGroup && targetGroup.hidden) {
          searchInput.value = "";
          applySearch();
        }
      }
      setActiveTab(targetId);
    });
  });

  if (groups.length && tabs.length && "IntersectionObserver" in window) {
    var observer = new IntersectionObserver(
      function (entries) {
        entries.forEach(function (entry) {
          if (entry.isIntersecting && !entry.target.hidden) {
            setActiveTab(entry.target.getAttribute("data-menu-group"));
          }
        });
      },
      { rootMargin: "-96px 0px -65% 0px", threshold: 0 }
    );
    groups.forEach(function (g) { observer.observe(g); });
  }

  var modals = Array.prototype.slice.call(document.querySelectorAll("[data-drink-modal]"));
  var bar = document.querySelector("[data-cart-bar]");
  var countEl = document.querySelector("[data-cart-count]");
  var totalEl = document.querySelector("[data-cart-total]");
  var submitBtns = Array.prototype.slice.call(document.querySelectorAll("[data-cart-submit]"));
  var listEl = document.querySelector("[data-cart-list]");
  var emptyEl = document.querySelector("[data-cart-empty]");
  var clearBtn = document.querySelector("[data-cart-clear]");

  if (!modals.length) return;

  function money(n) {
    return "¥" + n.toFixed(2);
  }

  function qty(modal) {
    var field = modal.querySelector("[data-qty]");
    return field ? parseInt(field.value, 10) || 0 : 0;
  }

  function setQty(modal, n) {
    var field = modal.querySelector("[data-qty]");
    if (!field) return;
    n = Math.max(0, Math.min(MAX_QTY, n));
    field.value = String(n);
    setPreviewQty(modal, Math.max(1, n));
  }

  function previewQty(modal) {
    var raw = parseInt(modal.dataset.previewQty || "", 10);
    if (!isNaN(raw) && raw >= 1) return raw;
    return Math.max(1, qty(modal));
  }

  function setPreviewQty(modal, n) {
    n = Math.max(1, Math.min(MAX_QTY, n));
    modal.dataset.previewQty = String(n);
    var disp = modal.querySelector("[data-qty-display]");
    if (disp) disp.textContent = n + " 杯";
    var minus = modal.querySelector("[data-qty-minus]");
    if (minus) minus.disabled = n <= 1;
  }

  function chosenCup(modal) {
    var radio = modal.querySelector("[data-cup]:checked");
    if (radio) return radio;
    var sel = modal.querySelector("select[data-cup]");
    return sel ? (sel.options[sel.selectedIndex] || null) : null;
  }

  function cupPrice(modal) {
    var opt = chosenCup(modal);
    return opt ? parseFloat(opt.dataset.price || "0") : 0;
  }

  function cupLabel(modal) {
    var opt = chosenCup(modal);
    if (!opt) return "";
    if (opt.dataset.label) return opt.dataset.label.trim();
    return opt.textContent.split("·")[0].trim();
  }

  function sugarLabel(modal) {
    var opt = modal.querySelector("[data-sugar]:checked");
    if (!opt) return "";
    return (opt.dataset.label || opt.value || "").trim();
  }

  function iceLabel(modal) {
    var opt = modal.querySelector("[data-ice]:checked");
    if (!opt) return "";
    return (opt.dataset.label || opt.value || "").trim();
  }

  function toppingTotal(modal) {
    var sum = 0;
    modal.querySelectorAll("[data-topping]:checked").forEach(function (box) {
      sum += parseFloat(box.dataset.price || "0");
    });
    return sum;
  }

  function toppingNames(modal) {
    var names = [];
    modal.querySelectorAll("[data-topping]:checked").forEach(function (box) {
      var label = (box.dataset.label || "").trim();
      if (!label && box.nextElementSibling) {
        label = box.nextElementSibling.textContent.split("+")[0].trim();
      }
      if (label) names.push(label);
    });
    return names;
  }

  function unitPrice(modal) {
    return cupPrice(modal) + toppingTotal(modal);
  }

  function title(modal) {
    var el = modal.querySelector(".modal-title");
    return el ? el.textContent.trim() : "";
  }

  function refreshSubtotal(modal) {
    var out = modal.querySelector("[data-subtotal]");
    if (!out) return;
    var each = unitPrice(modal);
    var n = previewQty(modal);
    out.textContent = "小计 " + money(each * n) + "（" + money(each) + " × " + n + "）";
  }

  function refreshCard(modal) {
    var card = document.querySelector('[data-bs-target="#' + modal.id + '"]');
    if (!card) return;
    var picked = card.querySelector("[data-picked]");
    if (!picked) return;
    var n = qty(modal);
    if (n > 0) {
      picked.textContent = "已选 " + n + " 杯";
      picked.hidden = false;
      card.classList.add("is-picked");
    } else {
      picked.hidden = true;
      card.classList.remove("is-picked");
    }
  }

  function cartLine(modal) {
    var n = qty(modal);
    var label = title(modal);
    var parts = [cupLabel(modal), sugarLabel(modal), iceLabel(modal)].filter(Boolean);
    var tops = toppingNames(modal);
    if (tops.length) {
      parts.push("加料：" + tops.join("、"));
    }

    var row = document.createElement("div");
    row.className = "cart-line";

    var main = document.createElement("div");
    main.className = "cart-line-main";
    var name = document.createElement("span");
    name.className = "cart-line-name";
    name.textContent = label;
    var sub = document.createElement("span");
    sub.className = "cart-line-sub";
    sub.textContent = parts.join(" · ");
    main.appendChild(name);
    main.appendChild(sub);

    var right = document.createElement("div");
    right.className = "cart-line-right";
    var price = document.createElement("span");
    price.className = "cart-line-price";
    price.textContent = money(unitPrice(modal) * n);
    right.appendChild(price);

    var minusBtn = document.createElement("button");
    minusBtn.type = "button";
    minusBtn.className = "btn btn-sm btn-outline-secondary";
    minusBtn.textContent = "−";
    minusBtn.setAttribute("aria-label", "减少 " + label + " 的数量");
    minusBtn.addEventListener("click", function () {
      setQty(modal, qty(modal) - 1);
      refreshSubtotal(modal);
      renderCart();
    });
    right.appendChild(minusBtn);

    var qtyBadge = document.createElement("span");
    qtyBadge.className = "cart-line-qty";
    qtyBadge.textContent = String(n);
    right.appendChild(qtyBadge);

    var plusBtn = document.createElement("button");
    plusBtn.type = "button";
    plusBtn.className = "btn btn-sm btn-outline-secondary";
    plusBtn.textContent = "+";
    plusBtn.setAttribute("aria-label", "增加 " + label + " 的数量");
    plusBtn.addEventListener("click", function () {
      setQty(modal, qty(modal) + 1);
      refreshSubtotal(modal);
      renderCart();
    });
    right.appendChild(plusBtn);

    var edit = document.createElement("button");
    edit.type = "button";
    edit.className = "btn btn-sm btn-outline-primary";
    edit.textContent = "改";
    edit.setAttribute("aria-label", "修改 " + label + " 的规格");
    edit.addEventListener("click", function () {
      var sheet = document.getElementById("cartSheet");
      if (sheet && window.bootstrap && window.bootstrap.Offcanvas) {
        var inst = window.bootstrap.Offcanvas.getInstance(sheet);
        if (inst) inst.hide();
      }
      window.bootstrap.Modal.getOrCreateInstance(modal).show();
    });
    right.appendChild(edit);

    row.appendChild(main);
    row.appendChild(right);
    return row;
  }

  function renderCart() {
    var chosen = modals.filter(function (m) { return qty(m) > 0; });
    var cups = chosen.reduce(function (s, m) { return s + qty(m); }, 0);
    var total = chosen.reduce(function (s, m) { return s + unitPrice(m) * qty(m); }, 0);

    modals.forEach(refreshCard);

    if (countEl) countEl.textContent = cups + " 杯";
    if (totalEl) totalEl.textContent = money(total);
    submitBtns.forEach(function (b) { b.disabled = cups === 0; });
    if (bar) bar.hidden = cups === 0;
    document.body.classList.toggle("has-cart-bar", cups > 0);

    if (listEl) {
      listEl.innerHTML = "";
      chosen.forEach(function (modal) { listEl.appendChild(cartLine(modal)); });
    }
    if (emptyEl) emptyEl.hidden = chosen.length > 0;
  }

  function snapshotInputs(modal) {
    return Array.prototype.map.call(
      modal.querySelectorAll('input[type="radio"], input[type="checkbox"]'),
      function (el) { return { el: el, checked: el.checked }; }
    );
  }

  function restoreInputs(snapshot) {
    if (!snapshot) return;
    snapshot.forEach(function (item) {
      item.el.checked = item.checked;
    });
  }

  modals.forEach(function (modal) {
    var snapshot = null;
    var committed = false;

    setPreviewQty(modal, Math.max(1, qty(modal)));
    refreshSubtotal(modal);

    modal.addEventListener("show.bs.modal", function () {
      committed = false;
      snapshot = snapshotInputs(modal);
      setPreviewQty(modal, Math.max(1, qty(modal)));
      refreshSubtotal(modal);
    });

    modal.addEventListener("change", function () {
      refreshSubtotal(modal);
    });

    modal.addEventListener("hidden.bs.modal", function () {
      if (!committed && snapshot) {
        restoreInputs(snapshot);
        setPreviewQty(modal, Math.max(1, qty(modal)));
        refreshSubtotal(modal);
      }
      snapshot = null;
      committed = false;
      refreshCard(modal);
      renderCart();
    });

    var minus = modal.querySelector("[data-qty-minus]");
    if (minus) {
      minus.addEventListener("click", function () {
        setPreviewQty(modal, previewQty(modal) - 1);
        refreshSubtotal(modal);
      });
    }

    var plus = modal.querySelector("[data-qty-plus]");
    if (plus) {
      plus.addEventListener("click", function () {
        setPreviewQty(modal, previewQty(modal) + 1);
        refreshSubtotal(modal);
      });
    }

    var add = modal.querySelector("[data-add]");
    if (add) {
      add.addEventListener("click", function () {
        committed = true;
        setQty(modal, previewQty(modal));
        refreshSubtotal(modal);
        if (window.bootstrap && window.bootstrap.Modal) {
          window.bootstrap.Modal.getOrCreateInstance(modal).hide();
        }
        renderCart();
      });
    }
  });

  if (clearBtn) {
    clearBtn.addEventListener("click", function () {
      modals.forEach(function (m) {
        setQty(m, 0);
        refreshSubtotal(m);
      });
      renderCart();
    });
  }

  if (bar) bar.hidden = true;          /* 有商品后由 renderCart 显示 */
  document.querySelectorAll("[data-page-submit]").forEach(function (el) {
    el.hidden = true;          /* 有悬浮栏就不再需要页面底部那颗按钮 */
  });

  renderCart();
})();
