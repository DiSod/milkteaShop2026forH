"use strict";

(function () {
  if (typeof Chart === "undefined") {
    return; // 没加载成功就保持表格，不报错
  }

  var dataEl = document.getElementById("manager-charts-data");
  if (!dataEl) {
    return;
  }

  var data;
  try {
    data = JSON.parse(dataEl.textContent || "");
  } catch (_err) {
    return;
  }

  if (!data || typeof data !== "object") {
    return;
  }

  var rootStyle = window.getComputedStyle(document.documentElement);
  function cssToken(name, fallback) {
    var value = rootStyle.getPropertyValue(name);
    value = value ? value.trim() : "";
    return value || fallback;
  }
  var primaryRgb = cssToken("--md-primary-rgb", "20, 107, 86");
  var tooltipRadius = parseInt(cssToken("--radius-md", "10px"), 10) || 10;
  var C = {
    primary: cssToken("--md-primary", "#146b56"),
    // trendChart 叠加暖琥珀折线，柱体透明度控制在 <= .32 以保证折线对比度 >= 3.0:1
    trendBar: "rgba(" + primaryRgb + ", .24)",
    trendBarHover: "rgba(" + primaryRgb + ", .32)",
    // topChart 无折线叠加，可使用更高对比度柱体填充
    topBar: "rgba(" + primaryRgb + ", .45)",
    topBarHover: "rgba(" + primaryRgb + ", .65)",
    amber: cssToken("--brand-amber", "#9e5814"),
    grid: cssToken("--md-outline-variant", "#d2e4dc"),
    inverseSurface: cssToken("--md-inverse-surface", "#3a4a44"),
    inverseOnSurface: cssToken("--md-inverse-on-surface", "#eaf3ef"),
    ink: cssToken("--md-on-surface", "#14201b"),
    muted: cssToken("--md-on-surface-variant", "#43564d"),
    surface: cssToken("--md-surface", "#fbfdfc"),
    gapTick: cssToken("--md-chart-gap-tick", "#52685e")
  };

  Chart.defaults.font.family = "'Roboto', 'PingFang SC', 'Hiragino Sans GB', 'Noto Sans SC', 'Microsoft YaHei', 'Segoe UI', sans-serif";
  Chart.defaults.font.size = 12;
  Chart.defaults.color = C.muted;

  var tooltipBase = {
    backgroundColor: C.inverseSurface,
    titleColor: C.inverseOnSurface,
    bodyColor: C.inverseOnSurface,
    borderColor: C.grid,
    borderWidth: 1,
    padding: 10,
    cornerRadius: tooltipRadius
  };

  var currencyFormatter = new Intl.NumberFormat("zh-CN", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2
  });
  var integerFormatter = new Intl.NumberFormat("zh-CN", {
    maximumFractionDigits: 0
  });

  function formatCurrency(value) {
    var num = Number(value);
    if (!Number.isFinite(num)) {
      return "¥0.00";
    }
    return "¥" + currencyFormatter.format(num);
  }

  function formatAxisCurrency(value) {
    var num = Number(value);
    if (!Number.isFinite(num)) {
      return "¥0";
    }
    if (Math.abs(num - Math.round(num)) < 1e-6) {
      return "¥" + integerFormatter.format(Math.round(num));
    }
    return formatCurrency(num);
  }

  function formatCount(value, unit) {
    var num = Number(value);
    if (!Number.isFinite(num)) {
      return unit ? "0 " + unit : "0";
    }
    var rounded = Math.round(num);
    if (rounded === 0) {
      rounded = 0;
    }
    var formatted = integerFormatter.format(rounded);
    return unit ? formatted + " " + unit : formatted;
  }

  function getHolderWidth(el) {
    if (el && el.clientWidth) {
      return el.clientWidth;
    }
    return window.innerWidth || 1024;
  }

  function isCompactChartWidth(el) {
    return getHolderWidth(el) < 480;
  }

  function getTopLabelMaxChars(el) {
    var width = getHolderWidth(el);
    if (width <= 380) {
      return 7;
    }
    if (width < 480) {
      return 10;
    }
    return 12;
  }

  function wrapTooltipTitle(text, maxChars) {
    var chars = Array.from(String(text == null ? "" : text));
    var limit = Math.max(1, Number(maxChars) || 15);
    if (chars.length <= limit) {
      return chars.join("");
    }
    var lines = [];
    for (var i = 0; i < chars.length; i += limit) {
      lines.push(chars.slice(i, i + limit).join(""));
    }
    return lines;
  }

  function truncateLabel(text, maxChars) {
    var chars = Array.from(String(text == null ? "" : text));
    if (chars.length <= maxChars) {
      return chars.join("");
    }
    return chars.slice(0, Math.max(1, maxChars - 1)).join("") + "…";
  }

  function formatTrendXLabel(rawLabel, compact) {
    var str = String(rawLabel == null ? "" : rawLabel);
    if (!compact || str.indexOf("~") < 0) {
      return str;
    }
    var parts = str.split("~");
    return (parts[0] || str) + "~…";
  }

  function calcTopChartHeight(itemCount) {
    var count = Math.max(0, Number(itemCount) || 0);
    return Math.max(260, count * 34 + 56);
  }

  var trendChart = null;
  var trendHolder = null;
  var trend = document.getElementById("trendChart");
  if (trend && data.trend && Array.isArray(data.trend.labels) && data.trend.labels.length) {
    trendHolder = trend.parentElement;
    var trendCompact = isCompactChartWidth(trendHolder);
    trendChart = new Chart(trend, {
      data: {
        labels: data.trend.labels,
        datasets: [
          {
            type: "bar",
            label: "实收（元）",
            data: data.trend.net,
            backgroundColor: C.trendBar,
            hoverBackgroundColor: C.trendBarHover,
            borderColor: C.primary,
            borderWidth: 1,
            borderRadius: 6,
            maxBarThickness: 34,
            yAxisID: "y"
          },
          {
            type: "line",
            label: "订单数",
            data: data.trend.orders,
            borderColor: C.amber,
            backgroundColor: C.amber,
            borderWidth: 2.25,
            tension: 0.35,
            spanGaps: false, // 缺口处不连线（数据里那些 None）
            pointRadius: 3.5,
            pointHoverRadius: 5,
            pointBackgroundColor: C.surface,
            pointBorderColor: C.amber,
            pointBorderWidth: 2,
            yAxisID: "y1"
          }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        interaction: { mode: "index", intersect: false },
        plugins: {
          legend: { position: "bottom", labels: { usePointStyle: true, boxWidth: 8 } },
          tooltip: Object.assign({}, tooltipBase, {
            filter: function (item) { // 占位标签（None）不弹提示
              return item.parsed.y !== null;
            },
            callbacks: {
              label: function (item) {
                if (item.dataset.yAxisID === "y") {
                  return "实收：" + formatCurrency(item.parsed.y);
                }
                return "订单数：" + formatCount(item.parsed.y, "单");
              }
            }
          })
        },
        scales: {
          y: {
            position: "left",
            beginAtZero: true,
            grid: { color: C.grid },
            title: { display: !trendCompact, text: "实收（元）" },
            ticks: {
              callback: function (value) {
                return formatAxisCurrency(value);
              }
            }
          },
          y1: {
            position: "right",
            beginAtZero: true,
            grid: { display: false },
            title: { display: !trendCompact, text: "订单数" },
            ticks: {
              precision: 0,
              callback: function (value) {
                return formatCount(value, "");
              }
            }
          },
          x: {
            grid: { display: false },
            ticks: {
              autoSkip: true,
              autoSkipPadding: 10,
              maxRotation: 30,
              minRotation: 0,
              callback: function (value) {
                var raw = this.getLabelForValue(value);
                return formatTrendXLabel(raw, isCompactChartWidth(trendHolder));
              },
              color: function (ctx) { // 断档占位标签用低权重但达标 AA 的语义色
                var idx = ctx && ctx.tick ? ctx.tick.value : -1;
                var raw = (idx >= 0 && idx < data.trend.labels.length)
                  ? String(data.trend.labels[idx] || "")
                  : String(ctx && ctx.tick ? (ctx.tick.label || "") : "");
                return raw.indexOf("~") >= 0 ? C.gapTick : C.muted;
              }
            }
          }
        }
      }
    });
  }

  var topChart = null;
  var topHolder = null;
  var top = document.getElementById("topChart");
  if (top && data.top && Array.isArray(data.top.labels) && data.top.labels.length) {
    topHolder = top.parentElement;
    if (topHolder) {
      topHolder.style.height = calcTopChartHeight(data.top.labels.length) + "px";
    }
    topChart = new Chart(top, {
      type: "bar",
      data: {
        labels: data.top.labels,
        datasets: [{
          label: "杯数",
          data: data.top.cups,
          backgroundColor: C.topBar,
          hoverBackgroundColor: C.topBarHover,
          borderColor: C.primary,
          borderWidth: 1,
          borderRadius: 6,
          categoryPercentage: 0.82,
          barPercentage: 0.9,
          maxBarThickness: 32
        }]
      },
      options: {
        indexAxis: "y",
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { display: false },
          tooltip: Object.assign({}, tooltipBase, {
            callbacks: {
              title: function (items) {
                if (!items || !items.length) {
                  return "";
                }
                var idx = items[0].dataIndex;
                var fullTitle = data.top.labels[idx] || items[0].label || "";
                return isCompactChartWidth(topHolder)
                  ? wrapTooltipTitle(fullTitle, 15)
                  : fullTitle;
              },
              label: function (item) {
                return "销量：" + formatCount(item.parsed.x, "杯");
              },
              afterLabel: function (item) {
                var amount = Array.isArray(data.top.amount) ? data.top.amount[item.dataIndex] : 0;
                return "销售额：" + formatCurrency(amount);
              }
            }
          })
        },
        scales: {
          x: {
            beginAtZero: true,
            grid: { color: C.grid },
            title: { display: true, text: "杯数" },
            ticks: {
              precision: 0,
              callback: function (value) {
                return formatCount(value, "");
              }
            }
          },
          y: {
            grid: { display: false },
            ticks: {
              autoSkip: false,
              callback: function (value) {
                var raw = this.getLabelForValue(value);
                return truncateLabel(raw, getTopLabelMaxChars(topHolder));
              }
            }
          }
        }
      }
    });
  }

  if (trendChart || topChart) {
    var resizeTimer = null;
    window.addEventListener("resize", function () {
      if (resizeTimer) {
        window.clearTimeout(resizeTimer);
      }
      resizeTimer = window.setTimeout(function () {
        if (trendChart && trendHolder) {
          var compact = isCompactChartWidth(trendHolder);
          trendChart.options.scales.y.title.display = !compact;
          trendChart.options.scales.y1.title.display = !compact;
          trendChart.update("none");
        }
        if (topChart && topHolder) {
          topChart.update("none");
        }
      }, 120);
    });
  }
})();
