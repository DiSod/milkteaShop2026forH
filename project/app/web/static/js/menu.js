/* 点单页交互（可选增强：禁用 JS 时表单照常可提交）
 *
 * 三块能力：
 *   1. 二级菜单对话框：选杯型/数量/加料时实时算「小计」；点「加入订单」把数量
 *      置为 1（若还是 0）并关闭；关闭后卡片上显示「已选 N 杯」
 *   2. 底部悬浮栏：常驻显示「N 杯 · 合计 ¥X」，数量为 0 时禁用提交
 *   3. 购物车面板（底部弹出）：列出已选饮品，可 −/+ 改数量、可点「改」回到
 *      该饮品的对话框、可清空
 *
 * 全部状态都存在对话框里的原生表单控件上（qty select），脚本不另存一份，
 * 因此提交给服务端的始终是那套平行列表，_parse_items 一行不用改。
 */
(function () {
  "use strict";

  var modals = Array.prototype.slice.call(document.querySelectorAll("[data-drink-modal]"));
  var bar = document.querySelector("[data-cart-bar]");
  var countEl = document.querySelector("[data-cart-count]");
  var totalEl = document.querySelector("[data-cart-total]");
  var barCouponEl = document.querySelector("[data-cart-bar-coupon]");
  var barTotalLabelEl = document.querySelector("[data-cart-total-label]");
  var barSubtotalEl = document.querySelector("[data-cart-bar-subtotal]");
  var submitBtns = Array.prototype.slice.call(document.querySelectorAll("[data-cart-submit]"));
  var listEl = document.querySelector("[data-cart-list]");
  var emptyEl = document.querySelector("[data-cart-empty]");
  var clearBtn = document.querySelector("[data-cart-clear]");

  var couponCard = document.querySelector("[data-coupon-card]");
  var couponPicker = document.querySelector("[data-coupon-picker]");
  var couponSelect = document.getElementById("coupon_id");
  var couponSection = document.querySelector("[data-cart-coupon-section]");
  var couponSlot = document.querySelector("[data-cart-coupon-slot]");
  var couponStatusEl = document.querySelector("[data-cart-coupon-status]");
  var couponStatusTextEl = document.querySelector("[data-cart-coupon-status-text]");
  var couponClearBtn = document.querySelector("[data-cart-coupon-clear]");

  var summaryEl = document.querySelector("[data-cart-summary]");
  var subtotalEl = document.querySelector("[data-cart-subtotal]");
  var discountRowEl = document.querySelector("[data-cart-discount-row]");
  var discountEl = document.querySelector("[data-cart-discount]");
  var payableLabelEl = document.querySelector("[data-cart-payable-label]");
  var payableEl = document.querySelector("[data-cart-payable]");
  var form = (bar && bar.closest("form")) || (couponSelect && couponSelect.form) || null;
  var lastState = { cups: 0, couponIneligible: false };

  if (!modals.length) return;

  function money(n) {
    return "¥" + n.toFixed(2);
  }

  function toCents(val) {
    return Math.round((parseFloat(val) || 0) * 100);
  }

  function moneyCents(cents) {
    return "¥" + (cents / 100).toFixed(2);
  }

  function qty(modal) {
    var sel = modal.querySelector("[data-qty]");
    return sel ? parseInt(sel.value, 10) || 0 : 0;
  }

  function setQty(modal, n) {
    var sel = modal.querySelector("[data-qty]");
    if (!sel) return;
    var max = sel.options.length - 1;
    n = Math.max(0, Math.min(max, n));
    sel.value = String(n);
    sel.dispatchEvent(new Event("change", { bubbles: true }));
  }

  function chosenCup(modal) {
    var sel = modal.querySelector("[data-cup]");
    if (!sel) return null;
    return sel.options[sel.selectedIndex] || null;
  }

  function cupPrice(modal) {
    var opt = chosenCup(modal);
    return opt ? parseFloat(opt.dataset.price || "0") : 0;
  }

  function cupLabel(modal) {
    var opt = chosenCup(modal);
    if (!opt) return "";
    return opt.textContent.split("·")[0].trim();
  }

  function toppingTotal(modal) {
    var sum = 0;
    modal.querySelectorAll("[data-topping]:checked").forEach(function (box) {
      sum += parseFloat(box.dataset.price || "0");
    });
    return sum;
  }

  function toppingCount(modal) {
    return modal.querySelectorAll("[data-topping]:checked").length;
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
    var n = qty(modal);
    out.textContent = n > 0
      ? "小计 " + money(each * n) + "（" + money(each) + " × " + n + "）"
      : "请选择数量";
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
    var extra = toppingCount(modal);
    var label = title(modal);

    var row = document.createElement("div");
    row.className = "cart-line";

    var main = document.createElement("div");
    main.className = "cart-line-main";
    var name = document.createElement("span");
    name.className = "cart-line-name";
    name.textContent = label;
    var sub = document.createElement("span");
    sub.className = "cart-line-sub";
    sub.textContent = cupLabel(modal) + " · " + n + " 杯" + (extra ? " · 加料 " + extra + " 份" : "");
    main.appendChild(name);
    main.appendChild(sub);

    var right = document.createElement("div");
    right.className = "cart-line-right";
    var price = document.createElement("span");
    price.className = "cart-line-price";
    price.textContent = money(unitPrice(modal) * n);
    right.appendChild(price);

    [
      { text: "−", cls: "btn-outline-secondary", aria: "减少 " + label + " 的数量", step: -1 },
      { text: "+", cls: "btn-outline-secondary", aria: "增加 " + label + " 的数量", step: 1 }
    ].forEach(function (spec) {
      var b = document.createElement("button");
      b.type = "button";
      b.className = "btn btn-sm " + spec.cls;
      b.textContent = spec.text;
      b.setAttribute("aria-label", spec.aria);
      b.addEventListener("click", function () {
        setQty(modal, qty(modal) + spec.step);
        refreshSubtotal(modal);
        renderCart();
      });
      right.appendChild(b);
    });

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

  function mountCouponPicker() {
    if (!couponSelect || !couponSlot || !couponSection) return;
    Array.prototype.slice.call(couponSelect.options).forEach(function (opt) {
      if (opt.value && !opt.dataset.baseLabel) {
        opt.dataset.baseLabel = opt.textContent.trim();
      }
    });
    couponSelect.style.maxWidth = "";
    couponSlot.appendChild(couponPicker || couponSelect);
    couponSection.hidden = false;
    if (couponCard) couponCard.hidden = true;
    if (discountRowEl) discountRowEl.hidden = false;
    if (barTotalLabelEl) barTotalLabelEl.hidden = false;

    couponSelect.addEventListener("change", renderCart);
    if (couponClearBtn) {
      couponClearBtn.addEventListener("click", function () {
        couponSelect.value = "";
        renderCart();
      });
    }
  }

  function evaluateCoupons(subtotalCents, cups) {
    var result = {
      selected: null,
      ineligible: false,
      shortfallCents: 0,
      discountCents: 0,
      minCents: 0
    };
    if (!couponSelect) return result;

    Array.prototype.slice.call(couponSelect.options).forEach(function (opt) {
      if (!opt.value) return;
      var base = opt.dataset.baseLabel || opt.textContent.trim();
      var minCents = toCents(opt.dataset.minAmount);
      var gapCents = Math.max(0, minCents - subtotalCents);
      opt.textContent = gapCents > 0
        ? base + "（差 " + moneyCents(gapCents) + " 可用）"
        : base + "（可用）";
    });

    var selOpt = couponSelect.options[couponSelect.selectedIndex];
    if (!selOpt || !selOpt.value) return result;

    var selMinCents = toCents(selOpt.dataset.minAmount);
    var selDiscountCents = toCents(selOpt.dataset.discount);
    var shortfallCents = Math.max(0, selMinCents - subtotalCents);

    result.selected = selOpt;
    result.minCents = selMinCents;
    result.shortfallCents = shortfallCents;
    if (shortfallCents > 0) {
      result.ineligible = true;
      result.discountCents = 0;
    } else {
      result.discountCents = cups > 0 ? Math.min(selDiscountCents, subtotalCents) : 0;
    }
    return result;
  }

  function renderCart() {
    var chosen = modals.filter(function (m) { return qty(m) > 0; });
    var cups = chosen.reduce(function (s, m) { return s + qty(m); }, 0);
    var subtotalCents = chosen.reduce(function (s, m) {
      return s + toCents(unitPrice(m)) * qty(m);
    }, 0);

    modals.forEach(refreshCard);

    var couponState = evaluateCoupons(subtotalCents, cups);
    var payableCents = Math.max(0, subtotalCents - couponState.discountCents);
    var showBar = cups > 0 || !!couponState.selected;
    var canSubmit = cups > 0 && !couponState.ineligible;

    lastState.cups = cups;
    lastState.couponIneligible = couponState.ineligible;

    if (countEl) countEl.textContent = cups + " 杯";
    if (totalEl) totalEl.textContent = moneyCents(payableCents);
    if (barSubtotalEl) {
      barSubtotalEl.textContent = moneyCents(subtotalCents);
      barSubtotalEl.hidden = couponState.discountCents <= 0;
    }
    if (barCouponEl) {
      if (couponState.selected) {
        barCouponEl.hidden = false;
        if (couponState.ineligible) {
          barCouponEl.textContent = "差 " + moneyCents(couponState.shortfallCents) + " 用券";
          barCouponEl.className = "cart-bar-coupon is-ineligible";
        } else if (cups > 0) {
          barCouponEl.textContent = "已用券 -" + moneyCents(couponState.discountCents);
          barCouponEl.className = "cart-bar-coupon is-applied";
        } else {
          barCouponEl.textContent = "已选券 · " + (couponState.selected.dataset.name || "优惠券");
          barCouponEl.className = "cart-bar-coupon is-applied";
        }
      } else {
        barCouponEl.hidden = true;
      }
    }

    submitBtns.forEach(function (b) { b.disabled = !canSubmit; });
    if (bar) {
      bar.hidden = !showBar;
      bar.classList.toggle("is-empty", cups === 0 && !couponState.selected);
    }
    document.body.classList.toggle("has-cart-bar", showBar);

    if (listEl) {
      listEl.innerHTML = "";
      chosen.forEach(function (modal) { listEl.appendChild(cartLine(modal)); });
    }
    if (emptyEl) emptyEl.hidden = chosen.length > 0;

    if (couponStatusEl && couponStatusTextEl) {
      if (couponState.selected && couponState.ineligible) {
        couponStatusEl.hidden = false;
        couponStatusEl.className = "cart-coupon-status is-ineligible";
        couponStatusTextEl.textContent =
          "还差 " + moneyCents(couponState.shortfallCents) +
          " 才达到该券门槛（满 " + moneyCents(couponState.minCents) + " 可用），请继续加购或取消用券";
        if (couponClearBtn) couponClearBtn.hidden = false;
      } else if (couponState.selected && cups > 0) {
        couponStatusEl.hidden = false;
        couponStatusEl.className = "cart-coupon-status is-applied";
        couponStatusTextEl.textContent =
          "已选「" + (couponState.selected.dataset.name || "优惠券") +
          "」，预计抵扣 " + moneyCents(couponState.discountCents);
        if (couponClearBtn) couponClearBtn.hidden = true;
      } else if (couponState.selected) {
        couponStatusEl.hidden = false;
        couponStatusEl.className = "cart-coupon-status is-applied";
        couponStatusTextEl.textContent =
          "已选「" + (couponState.selected.dataset.name || "优惠券") + "」，加入饮品后即可抵扣";
        if (couponClearBtn) couponClearBtn.hidden = false;
      } else {
        couponStatusEl.hidden = true;
      }
    }

    if (summaryEl) {
      summaryEl.hidden = !showBar;
      if (subtotalEl) subtotalEl.textContent = moneyCents(subtotalCents);
      if (discountEl) {
        discountEl.textContent = couponState.discountCents > 0
          ? ("-" + moneyCents(couponState.discountCents))
          : "¥0.00";
      }
      if (payableLabelEl) payableLabelEl.textContent = couponSelect ? "预计实付" : "合计";
      if (payableEl) payableEl.textContent = moneyCents(payableCents);
    }
  }

  modals.forEach(function (modal) {
    modal.addEventListener("change", function () {
      refreshSubtotal(modal);
      renderCart();
    });
    modal.addEventListener("hidden.bs.modal", function () {
      refreshCard(modal);
      renderCart();
    });

    var add = modal.querySelector("[data-add]");
    if (add) {
      add.addEventListener("click", function () {
        if (qty(modal) === 0) setQty(modal, 1);
        refreshSubtotal(modal);
        if (window.bootstrap && window.bootstrap.Modal) {
          window.bootstrap.Modal.getOrCreateInstance(modal).hide();
        }
        renderCart();
      });
    }

    refreshSubtotal(modal);
  });

  if (clearBtn) {
    clearBtn.addEventListener("click", function () {
      modals.forEach(function (m) {
        var sel = m.querySelector("[data-qty]");
        if (sel) {
          sel.value = "0";
          sel.dispatchEvent(new Event("change", { bubbles: true }));
        }
        refreshSubtotal(m);
      });
      renderCart();
    });
  }

  if (form) {
    form.addEventListener("submit", function (e) {
      if (lastState.cups === 0 || lastState.couponIneligible) {
        e.preventDefault();
        if (lastState.couponIneligible) {
          var sheet = document.getElementById("cartSheet");
          if (sheet && window.bootstrap && window.bootstrap.Offcanvas) {
            window.bootstrap.Offcanvas.getOrCreateInstance(sheet).show();
          }
        }
      }
    });
  }

  mountCouponPicker();

  if (bar) bar.hidden = true;          /* 有商品或预选券后由 renderCart 显示 */
  document.querySelectorAll("[data-page-submit]").forEach(function (el) {
    el.hidden = true;          /* 有悬浮栏就不再需要页面底部那颗按钮 */
  });

  renderCart();
})();
