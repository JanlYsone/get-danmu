"""监听模式的 Web 管理入口：查看文件状态并随时手动拉取弹幕"""

import json
import logging
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

log = logging.getLogger("get_danmu.web")

INDEX_HTML = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="theme-color" content="#0f172a">
<meta name="apple-mobile-web-app-capable" content="yes">
<title>夸克弹幕管理</title>
<style>
:root {
  --bg: #f1f5f9;
  --card: #ffffff;
  --text: #0f172a;
  --muted: #64748b;
  --line: #e2e8f0;
  --primary: #2563eb;
  --primary-dark: #1d4ed8;
  --radius: 16px;
  --shadow: 0 1px 2px rgba(15, 23, 42, .06), 0 8px 24px rgba(15, 23, 42, .06);
}
* { box-sizing: border-box; }
html { -webkit-text-size-adjust: 100%; }
body {
  margin: 0;
  background: var(--bg);
  color: var(--text);
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", sans-serif;
  font-size: 15px;
  line-height: 1.5;
  -webkit-tap-highlight-color: transparent;
}
button, input { font: inherit; }
button { cursor: pointer; }

.hero {
  background:
    radial-gradient(1100px 380px at 88% -20%, rgba(56, 189, 248, .30), transparent 60%),
    radial-gradient(700px 300px at 0% 110%, rgba(37, 99, 235, .25), transparent 60%),
    linear-gradient(135deg, #0f172a 0%, #1e293b 55%, #0c2a4d 100%);
  color: #f8fafc;
  padding: 28px 20px 26px;
}
.hero-inner { max-width: 980px; margin: 0 auto; }
.hero-top { display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; }
.hero h1 { margin: 0; font-size: 24px; font-weight: 700; letter-spacing: .5px; }
.hero-sub { margin: 6px 0 0; color: #94a3b8; font-size: 13px; word-break: break-all; }
.live-badge {
  display: inline-flex; align-items: center; gap: 6px; flex-shrink: 0;
  font-size: 12px; color: #cbd5e1; white-space: nowrap;
  background: rgba(255, 255, 255, .08); border: 1px solid rgba(255, 255, 255, .12);
  padding: 5px 10px; border-radius: 999px;
}
.live-badge .dot {
  width: 7px; height: 7px; border-radius: 50%; background: #34d399;
  animation: pulse 2s infinite;
}
.live-badge.busy .dot { background: #60a5fa; animation-duration: 1s; }
@keyframes pulse {
  0% { box-shadow: 0 0 0 0 rgba(52, 211, 153, .6); }
  70% { box-shadow: 0 0 0 7px rgba(52, 211, 153, 0); }
  100% { box-shadow: 0 0 0 0 rgba(52, 211, 153, 0); }
}
.stats { display: grid; grid-template-columns: repeat(4, 1fr); gap: 10px; margin-top: 22px; }
.stat {
  background: rgba(255, 255, 255, .07); border: 1px solid rgba(255, 255, 255, .1);
  border-radius: 14px; padding: 12px 14px; backdrop-filter: blur(6px);
}
.stat-num { font-size: 24px; font-weight: 700; line-height: 1.2; font-variant-numeric: tabular-nums; }
.stat-num.ok { color: #4ade80; }
.stat-num.warn { color: #fbbf24; }
.stat-num.bad { color: #f87171; }
.stat-label { margin-top: 2px; font-size: 12px; color: #94a3b8; }

.container { max-width: 980px; margin: 0 auto; padding: 18px 16px 36px; }
.toolbar {
  display: flex; align-items: center; gap: 10px; flex-wrap: wrap;
  background: var(--card); border: 1px solid var(--line);
  border-radius: 14px; padding: 10px; box-shadow: var(--shadow);
}
.search-wrap { position: relative; flex: 1; min-width: 200px; display: flex; align-items: center; }
.search-wrap svg { position: absolute; left: 12px; width: 18px; height: 18px; color: #94a3b8; pointer-events: none; }
.search-wrap input {
  width: 100%; height: 42px; padding: 0 12px 0 38px;
  border: 1px solid var(--line); border-radius: 10px; background: #f8fafc;
  outline: none; font-size: 16px; color: var(--text);
  -webkit-appearance: none; appearance: none;
}
.search-wrap input:focus { border-color: #93c5fd; background: #fff; box-shadow: 0 0 0 3px rgba(59, 130, 246, .15); }
.toolbar-actions { display: flex; gap: 8px; }
.btn {
  display: inline-flex; align-items: center; justify-content: center; gap: 6px;
  min-height: 42px; padding: 0 16px; border-radius: 10px;
  border: 1px solid transparent; font-size: 14px; font-weight: 600; white-space: nowrap;
  transition: background .15s, border-color .15s, transform .05s, opacity .15s;
}
.btn:active { transform: scale(.98); }
.btn:disabled { opacity: .6; cursor: not-allowed; }
.btn.primary { background: var(--primary); color: #fff; }
.btn.primary:hover:not(:disabled) { background: var(--primary-dark); }
.btn.ghost { background: #fff; border-color: var(--line); color: #334155; }
.btn.ghost:hover:not(:disabled) { background: #f8fafc; border-color: #cbd5e1; }
.btn.fetch { background: #eff6ff; color: #1d4ed8; border-color: #bfdbfe; min-width: 104px; }
.btn.fetch:hover:not(:disabled) { background: #dbeafe; }
.btn.fetch.running { background: #f1f5f9; color: #64748b; border-color: #e2e8f0; }

.filters { display: flex; gap: 8px; overflow-x: auto; padding: 14px 2px 2px; scrollbar-width: none; }
.filters::-webkit-scrollbar { display: none; }
.chip {
  flex-shrink: 0; height: 34px; padding: 0 14px; border-radius: 999px;
  border: 1px solid var(--line); background: #fff; color: #475569; font-size: 13px; font-weight: 600;
}
.chip.active { background: #0f172a; border-color: #0f172a; color: #fff; }

.banner {
  margin-top: 12px; padding: 10px 12px; border-radius: 10px;
  background: #eff6ff; color: #1e40af; border: 1px solid #dbeafe;
  font-size: 13px; word-break: break-word;
}
.banner.error { background: #fef2f2; color: #b91c1c; border-color: #fecaca; }

.list { display: flex; flex-direction: column; gap: 12px; margin-top: 12px; }
.card {
  background: var(--card); border: 1px solid var(--line);
  border-radius: var(--radius); padding: 16px 18px; box-shadow: var(--shadow);
}
.card-head { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.folder-tag {
  display: inline-block; max-width: 70%; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
  font-size: 12px; font-weight: 600; color: #475569; background: #f1f5f9; padding: 3px 9px; border-radius: 6px;
}
.pill {
  display: inline-flex; align-items: center; gap: 5px;
  font-size: 12px; font-weight: 700; padding: 3px 9px; border-radius: 999px;
}
.pill.done { background: #dcfce7; color: #166534; }
.pill.new { background: #fef3c7; color: #92400e; }
.pill.failed { background: #fee2e2; color: #991b1b; }
.pill.running { background: #dbeafe; color: #1d4ed8; }
.pill.unknown { background: #e2e8f0; color: #334155; }
.spinner {
  display: inline-block; width: 12px; height: 12px; border-radius: 50%;
  border: 2px solid currentColor; border-top-color: transparent; animation: spin .8s linear infinite;
}
@keyframes spin { to { transform: rotate(360deg); } }
.file-name { margin: 10px 0 0; font-size: 16px; font-weight: 650; line-height: 1.45; word-break: break-word; overflow-wrap: anywhere; }
.meta-grid {
  display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 10px 14px;
  margin-top: 12px; padding: 12px; background: #f8fafc;
  border: 1px solid #eef2f7; border-radius: 12px;
}
.meta { min-width: 0; }
.meta-label { display: block; font-size: 11px; color: #94a3b8; letter-spacing: .3px; }
.meta-value { display: block; margin-top: 2px; font-size: 14px; color: #1e293b; font-weight: 600; font-variant-numeric: tabular-nums; word-break: break-word; }
.meta-value.strong { color: #0f172a; }
.meta-value.muted { color: #64748b; font-weight: 500; }
.card-foot { display: flex; align-items: center; justify-content: space-between; gap: 12px; margin-top: 12px; flex-wrap: wrap; }
.foot-info { display: flex; flex-direction: column; gap: 3px; font-size: 12px; color: #64748b; min-width: 0; }
.foot-info a { color: #2563eb; text-decoration: none; font-weight: 600; width: fit-content; }
.foot-info a:hover { text-decoration: underline; }
.msg { margin-top: 10px; padding: 9px 11px; border-radius: 10px; font-size: 13px; line-height: 1.45; word-break: break-word; }
.msg.error { background: #fef2f2; color: #b91c1c; border: 1px solid #fecaca; }
.msg.info { background: #f1f5f9; color: #475569; border: 1px solid #e2e8f0; }
.task-msg {
  display: flex; align-items: flex-start; gap: 6px;
  margin-top: 10px; padding: 9px 11px; border-radius: 10px;
  font-size: 13px; line-height: 1.45; word-break: break-word;
}
.task-msg.ok { background: #f0fdf4; color: #166534; border: 1px solid #bbf7d0; }
.task-msg.err { background: #fef2f2; color: #b91c1c; border: 1px solid #fecaca; }
.empty { text-align: center; padding: 48px 16px; color: #64748b; font-size: 14px; }
.footer { max-width: 980px; margin: 0 auto; padding: 0 16px 28px; color: #94a3b8; font-size: 12px; text-align: center; }

.toast {
  position: fixed; left: 50%; bottom: calc(20px + env(safe-area-inset-bottom));
  transform: translate(-50%, 16px); z-index: 50;
  max-width: calc(100vw - 32px); width: max-content;
  background: #0f172a; color: #f8fafc; padding: 11px 16px; border-radius: 12px;
  font-size: 14px; text-align: center; word-break: break-word;
  box-shadow: 0 12px 32px rgba(15, 23, 42, .28);
  opacity: 0; pointer-events: none; transition: opacity .2s, transform .2s;
}
.toast.show { opacity: 1; transform: translate(-50%, 0); }
.toast.success { background: #166534; }
.toast.error { background: #991b1b; }

@media (max-width: 720px) {
  .meta-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
@media (max-width: 560px) {
  .hero { padding: 22px 16px 20px; }
  .hero-top { flex-direction: column; }
  .hero h1 { font-size: 21px; }
  .stats { gap: 8px; margin-top: 16px; }
  .stat { padding: 10px 8px; border-radius: 12px; }
  .stat-num { font-size: 20px; }
  .container { padding: 14px 12px 30px; }
  .search-wrap { flex-basis: 100%; }
  .toolbar-actions { width: 100%; }
  .toolbar-actions .btn { flex: 1; }
  .card { padding: 14px; border-radius: 14px; }
  .card-foot { flex-direction: column; align-items: stretch; }
  .btn.fetch { width: 100%; min-height: 46px; }
}
@media (prefers-reduced-motion: reduce) {
  * { animation-duration: .01ms !important; transition-duration: .01ms !important; }
}
</style>
</head>
<body>
<header class="hero">
  <div class="hero-inner">
    <div class="hero-top">
      <div>
        <h1>夸克弹幕管理</h1>
        <p class="hero-sub" id="rootPath">正在读取监听目录…</p>
      </div>
      <span class="live-badge" id="liveBadge"><span class="dot"></span><span id="liveText">自动同步中</span></span>
    </div>
    <div class="stats">
      <div class="stat"><div class="stat-num" id="statTotal">–</div><div class="stat-label">文件</div></div>
      <div class="stat"><div class="stat-num ok" id="statDone">–</div><div class="stat-label">已生成</div></div>
      <div class="stat"><div class="stat-num warn" id="statPending">–</div><div class="stat-label">待处理</div></div>
      <div class="stat"><div class="stat-num bad" id="statFailed">–</div><div class="stat-label">失败</div></div>
    </div>
  </div>
</header>

<main class="container">
  <section class="toolbar">
    <div class="search-wrap">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
        <circle cx="11" cy="11" r="7"></circle>
        <line x1="21" y1="21" x2="16.65" y2="16.65"></line>
      </svg>
      <input id="search" type="search" placeholder="搜索文件名或所属目录" autocomplete="off" autocapitalize="off" spellcheck="false">
    </div>
    <div class="toolbar-actions">
      <button class="btn ghost" id="refreshBtn" type="button">刷新列表</button>
      <button class="btn primary" id="scanBtn" type="button">扫描网盘</button>
    </div>
  </section>

  <div class="filters" id="filters">
    <button class="chip active" data-filter="all" type="button">全部</button>
    <button class="chip" data-filter="done" type="button">已生成</button>
    <button class="chip" data-filter="new" type="button">待处理</button>
    <button class="chip" data-filter="failed" type="button">失败</button>
  </div>

  <div class="banner" id="scanInfo" hidden></div>
  <div class="banner error" id="errorBanner" hidden></div>
  <div class="list" id="list"></div>
  <div class="empty" id="empty" hidden>正在加载…</div>
</main>

<footer class="footer">弹幕来源：腾讯视频 / 爱奇艺 / 优酷 / 芒果TV · 手动拉取仅在抓到的弹幕更多时覆盖原文件</footer>
<div class="toast" id="toast" role="status" aria-live="polite"></div>

<script>
(function () {
  'use strict';

  var PLATFORM_NAMES = { tencent: '腾讯视频', iqiyi: '爱奇艺', youku: '优酷', mgtv: '芒果TV' };
  var state = {
    files: [], tasks: {}, scanning: false, lastScan: null, rootPath: '',
    filter: 'all', query: '', timer: null, inFlight: false, loaded: false
  };

  function $(id) { return document.getElementById(id); }

  function h(tag, cls, text) {
    var node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined && text !== null) node.textContent = text;
    return node;
  }

  function formatNumber(n) {
    var v = Number(n) || 0;
    return v.toLocaleString('zh-CN');
  }

  function formatSize(bytes) {
    var v = Number(bytes) || 0;
    if (v <= 0) return '—';
    if (v < 1024) return v + ' B';
    if (v < 1024 * 1024) return (v / 1024).toFixed(1) + ' KB';
    return (v / 1024 / 1024).toFixed(2) + ' MB';
  }

  function pad2(n) { return n < 10 ? '0' + n : '' + n; }

  function formatTs(sec) {
    var v = Number(sec) || 0;
    if (!v) return '—';
    var d = new Date(v * 1000);
    return pad2(d.getMonth() + 1) + '-' + pad2(d.getDate()) + ' ' + pad2(d.getHours()) + ':' + pad2(d.getMinutes());
  }

  function formatRelative(sec) {
    var v = Number(sec) || 0;
    if (!v) return '';
    var diff = v - Math.floor(Date.now() / 1000);
    if (diff <= 0) return '即将刷新';
    var mins = Math.round(diff / 60);
    if (mins < 60) return '约 ' + Math.max(1, mins) + ' 分钟后';
    var hours = Math.round(mins / 60);
    if (hours < 48) return '约 ' + hours + ' 小时后';
    return '约 ' + Math.round(hours / 24) + ' 天后';
  }

  function platformName(key) {
    if (!key) return '—';
    return PLATFORM_NAMES[key] || key;
  }

  function isRunning(task) { return !!task && task.status === 'running'; }

  function stateLabel(key) {
    var map = { done: '已生成', 'new': '待处理', failed: '失败', running: '拉取中' };
    return map[key] || key || '未知';
  }

  function pillClass(key) {
    if (key === 'done' || key === 'new' || key === 'failed' || key === 'running') return key;
    return 'unknown';
  }

  var toastTimer = null;
  function toast(message, type) {
    var el = $('toast');
    el.textContent = message;
    el.className = 'toast show' + (type ? ' ' + type : '');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { el.className = 'toast'; }, 3400);
  }

  function scanInline(scan) {
    if (!scan) return '';
    if (scan.error) return '扫描失败：' + scan.error;
    var s = scan.stats || {};
    return '新增 ' + (s['new'] || 0) + ' · 成功 ' + (s.done || 0) + ' · 刷新 ' + (s.refreshed || 0) + ' · 失败 ' + (s.failed || 0);
  }

  function scanBannerText(scan) {
    if (!scan) return '';
    var head = '上次扫描 ' + formatTs(scan.time);
    if (scan.error) return head + ' 失败：' + scan.error;
    var s = scan.stats || {};
    var text = head + ' · 目录 ' + (s.dirs || 0) + ' · 新增 ' + (s['new'] || 0) + ' · 成功 ' + (s.done || 0) + ' · 刷新 ' + (s.refreshed || 0) + ' · 失败 ' + (s.failed || 0);
    if (s.refresh_failed) text += ' · 刷新失败 ' + s.refresh_failed;
    return text;
  }

  function computeStats(files) {
    var stats = { total: files.length, done: 0, pending: 0, failed: 0 };
    files.forEach(function (f) {
      if (f.state === 'done') stats.done += 1;
      else if (f.state === 'failed') stats.failed += 1;
      else if (f.state === 'new') stats.pending += 1;
    });
    return stats;
  }

  function metaItem(label, value, extraCls) {
    var wrap = h('div', 'meta');
    wrap.appendChild(h('span', 'meta-label', label));
    wrap.appendChild(h('span', 'meta-value' + (extraCls ? ' ' + extraCls : ''), value));
    return wrap;
  }

  function buildCard(record) {
    var task = state.tasks[record.fid];
    var running = isRunning(task);
    var dstate = running ? 'running' : (record.state || 'unknown');
    var card = h('article', 'card');

    var head = h('div', 'card-head');
    head.appendChild(h('span', 'folder-tag', record.parent_name || '未分类'));
    var pill = h('span', 'pill ' + pillClass(dstate));
    if (running) pill.appendChild(h('span', 'spinner'));
    pill.appendChild(document.createTextNode(stateLabel(dstate)));
    head.appendChild(pill);
    card.appendChild(head);

    card.appendChild(h('h2', 'file-name', record.name || record.fid));

    var metaGrid = h('div', 'meta-grid');
    metaGrid.appendChild(metaItem('弹幕数', record.danmu_count > 0 ? formatNumber(record.danmu_count) + ' 条' : '—', record.danmu_count > 0 ? 'strong' : 'muted'));
    metaGrid.appendChild(metaItem('XML 大小', record.xml_size > 0 ? formatSize(record.xml_size) : '—', record.xml_size > 0 ? '' : 'muted'));
    metaGrid.appendChild(metaItem('来源平台', platformName(record.platform), record.platform ? '' : 'muted'));

    var refreshText = '—';
    var refreshCls = 'muted';
    if (record.state === 'done') {
      if (record.next_refresh_at) {
        refreshText = formatTs(record.next_refresh_at) + '（' + formatRelative(record.next_refresh_at) + '）';
        refreshCls = '';
      } else {
        refreshText = '已停止';
        refreshCls = 'muted';
      }
    }
    metaGrid.appendChild(metaItem('下次自动刷新', refreshText, refreshCls));
    card.appendChild(metaGrid);

    var foot = h('div', 'card-foot');
    var footInfo = h('div', 'foot-info');
    var lastAt = record.last_refresh_at || record.processed_at || record.first_seen;
    footInfo.appendChild(h('span', '', record.state === 'done' ? '最近抓取 ' + formatTs(lastAt) : '收录于 ' + formatTs(record.first_seen)));
    var url = String(record.episode_url || '');
    if (url.indexOf('http://') === 0 || url.indexOf('https://') === 0) {
      var link = h('a', '', '打开剧集页 ↗');
      link.href = url;
      link.target = '_blank';
      link.rel = 'noopener noreferrer';
      footInfo.appendChild(link);
    } else if (record.xml_name) {
      footInfo.appendChild(h('span', '', '弹幕文件 ' + record.xml_name));
    }
    foot.appendChild(footInfo);

    var btnLabel = running ? '拉取中…' : (record.state === 'done' ? '重新拉取' : (record.state === 'failed' ? '重试拉取' : '立即拉取'));
    var btn = h('button', 'btn fetch' + (running ? ' running' : ''), btnLabel);
    btn.type = 'button';
    btn.disabled = running;
    btn.addEventListener('click', function () { triggerFetch(record.fid); });
    foot.appendChild(btn);
    card.appendChild(foot);

    if (record.state === 'failed' && record.message) {
      card.appendChild(h('div', 'msg error', '失败原因：' + record.message));
    } else if (record.state === 'new' && record.message) {
      card.appendChild(h('div', 'msg info', record.message));
    }

    if (task && task.status !== 'running') {
      var ok = task.status === 'done' && task.ok !== false;
      var msg = h('div', 'task-msg ' + (ok ? 'ok' : 'err'));
      msg.appendChild(h('span', '', ok ? '✓' : '✗'));
      msg.appendChild(h('span', '', task.message || (ok ? '已完成' : '失败')));
      card.appendChild(msg);
    }
    return card;
  }

  function renderStats() {
    var stats = computeStats(state.files);
    $('statTotal').textContent = formatNumber(stats.total);
    $('statDone').textContent = formatNumber(stats.done);
    $('statPending').textContent = formatNumber(stats.pending);
    $('statFailed').textContent = formatNumber(stats.failed);
    $('rootPath').textContent = state.rootPath ? '监听目录 ' + state.rootPath + ' · 夸克网盘自动同步' : '夸克网盘自动同步';
  }

  function renderLiveBadge() {
    var runningCount = 0;
    Object.keys(state.tasks).forEach(function (fid) {
      if (isRunning(state.tasks[fid])) runningCount += 1;
    });
    var active = state.scanning || runningCount > 0;
    var badge = $('liveBadge');
    badge.className = 'live-badge' + (active ? ' busy' : '');
    var text = '自动同步中';
    if (state.scanning && runningCount > 0) text = '扫描中 · 拉取 ' + runningCount + ' 项';
    else if (state.scanning) text = '正在扫描网盘…';
    else if (runningCount > 0) text = '正在拉取 ' + runningCount + ' 项…';
    $('liveText').textContent = text;

    var scanBtn = $('scanBtn');
    scanBtn.disabled = state.scanning;
    scanBtn.textContent = state.scanning ? '扫描中…' : '扫描网盘';
  }

  function renderScanInfo() {
    var banner = $('scanInfo');
    if (!state.lastScan) {
      banner.hidden = true;
      return;
    }
    banner.hidden = false;
    banner.textContent = scanBannerText(state.lastScan);
  }

  function renderList() {
    var list = $('list');
    var empty = $('empty');
    list.textContent = '';
    if (!state.loaded) {
      empty.hidden = false;
      empty.textContent = '正在加载…';
      return;
    }
    var query = state.query.trim().toLowerCase();
    var filtered = state.files.filter(function (f) {
      if (state.filter !== 'all' && f.state !== state.filter) return false;
      if (query) {
        var hay = ((f.name || '') + ' ' + (f.parent_name || '')).toLowerCase();
        if (hay.indexOf(query) === -1) return false;
      }
      return true;
    });
    if (!filtered.length) {
      empty.hidden = false;
      empty.textContent = state.files.length ? '没有匹配的文件，换个关键词或筛选条件试试' : '暂无文件，点击“扫描网盘”立即检查新增视频';
      return;
    }
    empty.hidden = true;
    filtered.forEach(function (record) { list.appendChild(buildCard(record)); });
  }

  function render() {
    renderStats();
    renderLiveBadge();
    renderScanInfo();
    renderList();
  }

  function applySnapshot(data) {
    var prevTasks = state.tasks || {};
    var nextTasks = data.tasks || {};
    Object.keys(nextTasks).forEach(function (fid) {
      var before = prevTasks[fid];
      var after = nextTasks[fid];
      if (before && before.status === 'running' && after && after.status !== 'running') {
        var ok = after.status === 'done' && after.ok !== false;
        toast(after.message || (ok ? '拉取完成' : '拉取失败'), ok ? 'success' : 'error');
      }
    });
    var wasScanning = state.scanning;
    state.files = data.files || [];
    state.tasks = nextTasks;
    state.scanning = !!data.scanning;
    state.lastScan = data.last_scan || null;
    state.rootPath = data.root_path || '';
    state.loaded = true;
    if (wasScanning && !state.scanning && state.lastScan) {
      if (state.lastScan.error) toast('扫描失败：' + state.lastScan.error, 'error');
      else toast('扫描完成：' + scanInline(state.lastScan), 'success');
    }
    render();
  }

  function schedulePoll() {
    clearTimeout(state.timer);
    var active = state.scanning || Object.keys(state.tasks || {}).some(function (fid) {
      return isRunning(state.tasks[fid]);
    });
    state.timer = setTimeout(loadFiles, active ? 1200 : 6000);
  }

  async function loadFiles() {
    if (state.inFlight) return;
    state.inFlight = true;
    try {
      var res = await fetch('/api/files', { cache: 'no-store' });
      if (!res.ok) throw new Error('HTTP ' + res.status);
      var data = await res.json();
      $('errorBanner').hidden = true;
      applySnapshot(data);
    } catch (err) {
      var banner = $('errorBanner');
      banner.textContent = '无法连接服务：' + (err && err.message ? err.message : '网络错误') + '，将自动重试';
      banner.hidden = false;
    } finally {
      state.inFlight = false;
      schedulePoll();
    }
  }

  async function triggerFetch(fid) {
    try {
      var res = await fetch('/api/fetch', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ fid: fid })
      });
      var data = await res.json().catch(function () { return {}; });
      if (!res.ok || !data.ok) {
        toast(data.error || '发起拉取失败', 'error');
        return;
      }
      var nextTasks = {};
      Object.keys(state.tasks).forEach(function (key) { nextTasks[key] = state.tasks[key]; });
      nextTasks[fid] = data.task;
      state.tasks = nextTasks;
      render();
      schedulePoll();
      if (data.task && data.task.status === 'running') toast('已开始拉取弹幕，完成后会提示…', 'info');
    } catch (err) {
      toast('网络错误：' + (err && err.message ? err.message : '请求失败'), 'error');
    }
  }

  async function triggerScan() {
    try {
      var res = await fetch('/api/scan', { method: 'POST' });
      var data = await res.json().catch(function () { return {}; });
      if (!res.ok || !data.ok) {
        toast(data.error || '发起扫描失败', 'error');
        return;
      }
      if (data.started === false) {
        toast('已有扫描正在运行…', 'info');
        return;
      }
      state.scanning = true;
      render();
      schedulePoll();
      toast('已开始扫描网盘…', 'info');
    } catch (err) {
      toast('网络错误：' + (err && err.message ? err.message : '请求失败'), 'error');
    }
  }

  function init() {
    $('search').addEventListener('input', function (e) {
      state.query = e.target.value || '';
      renderList();
    });
    $('refreshBtn').addEventListener('click', function () {
      toast('正在刷新列表…', 'info');
      loadFiles();
    });
    $('scanBtn').addEventListener('click', triggerScan);
    var chips = document.querySelectorAll('#filters .chip');
    chips.forEach(function (chip) {
      chip.addEventListener('click', function () {
        state.filter = chip.getAttribute('data-filter') || 'all';
        chips.forEach(function (c) { c.classList.toggle('active', c === chip); });
        renderList();
      });
    });
    document.addEventListener('visibilitychange', function () {
      if (!document.hidden) {
        clearTimeout(state.timer);
        loadFiles();
      }
    });
    loadFiles();
  }

  init();
})();
</script>
</body>
</html>
"""


class WatchWebServer:
    """在独立线程中提供 Web 管理页和手动拉取 API"""

    def __init__(self, pipeline, store, root_path="", host="0.0.0.0", port=9000):
        self.pipeline = pipeline
        self.store = store
        self.root_path = root_path
        self.host = host
        self.port = int(port)
        self.tasks = {}
        self.tasks_lock = threading.Lock()
        self.scanning = False
        self.last_scan = None
        self.started_at = int(time.time())
        self.httpd = None
        self.thread = None

    def start(self):
        web = self

        class Handler(_WebHandler):
            pass

        Handler.web = web
        self.httpd = ThreadingHTTPServer((self.host, self.port), Handler)
        self.httpd.daemon_threads = True
        self.thread = threading.Thread(target=self.httpd.serve_forever, name="danmu-web", daemon=True)
        self.thread.start()
        log.info("Web 管理入口已启动: http://%s:%d", self.host, self.port)
        return self

    def stop(self):
        if self.httpd:
            self.httpd.shutdown()
            self.httpd.server_close()

    # ---------------- 数据与任务 ----------------
    def snapshot(self):
        files = self.store.list_files(limit=500) if self.store else []
        stats = self.store.stats() if self.store else {}
        with self.tasks_lock:
            tasks = {fid: dict(task) for fid, task in self.tasks.items()}
            scanning = self.scanning
            last_scan = dict(self.last_scan) if self.last_scan else None
        return {
            "ok": True,
            "time": int(time.time()),
            "root_path": self.root_path,
            "started_at": self.started_at,
            "stats": stats,
            "files": files,
            "tasks": tasks,
            "scanning": scanning,
            "last_scan": last_scan,
        }

    def _prune_locked(self):
        now = int(time.time())
        stale = [
            fid for fid, task in self.tasks.items()
            if task.get("status") != "running"
            and now - int(task.get("finished_at") or now) > 3600
        ]
        for fid in stale:
            self.tasks.pop(fid, None)

    def start_fetch(self, fid):
        record = self.store.get(fid) if self.store else None
        if not record:
            return None, "未找到该文件记录"
        if record.get("state") == "removed":
            return None, "文件已不在监听目录"
        with self.tasks_lock:
            existing = self.tasks.get(fid)
            if existing and existing.get("status") == "running":
                return dict(existing), None
            self._prune_locked()
            task = {
                "fid": fid,
                "name": record.get("name") or fid,
                "status": "running",
                "ok": None,
                "message": "正在拉取弹幕…",
                "started_at": int(time.time()),
                "finished_at": None,
            }
            self.tasks[fid] = task
        threading.Thread(target=self._run_fetch, args=(fid,), name="danmu-fetch", daemon=True).start()
        return dict(task), None

    def _run_fetch(self, fid):
        ok = False
        message = ""
        try:
            result = self.pipeline.manual_fetch(fid)
            ok = bool(result.get("ok"))
            message = result.get("message") or ("完成" if ok else "拉取失败")
        except Exception as exc:
            log.exception("手动拉取异常: %s -> %s", fid, exc)
            message = "拉取异常：%s" % exc
        with self.tasks_lock:
            task = self.tasks.get(fid)
            if task:
                task.update(
                    status="done" if ok else "error", ok=ok,
                    message=message, finished_at=int(time.time()),
                )
        log.info("Web 手动拉取 %s: %s", fid, message)

    def start_scan(self):
        with self.tasks_lock:
            if self.scanning:
                return False
            self.scanning = True
        threading.Thread(target=self._run_scan, name="danmu-scan", daemon=True).start()
        return True

    def _run_scan(self):
        stats = {}
        error = None
        try:
            stats = self.pipeline.run_once()
        except Exception as exc:
            log.exception("手动扫描异常: %s", exc)
            error = str(exc)
        with self.tasks_lock:
            self.scanning = False
            self.last_scan = {"time": int(time.time()), "stats": stats, "error": error}


class _WebHandler(BaseHTTPRequestHandler):
    web = None
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        log.debug("web %s - %s", self.address_string(), fmt % args)

    def _send(self, status, body, content_type):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        if self.command != "HEAD":
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

    def _json(self, payload, status=200):
        self._send(status, json.dumps(payload, ensure_ascii=False), "application/json; charset=utf-8")

    def do_GET(self):
        path = urlparse(self.path).path
        if path in ("/", "/index.html"):
            self._send(200, INDEX_HTML, "text/html; charset=utf-8")
        elif path == "/api/files":
            self._json(self.web.snapshot())
        elif path == "/api/health":
            self._json({"ok": True, "time": int(time.time())})
        elif path == "/favicon.ico":
            self._send(204, b"", "image/x-icon")
        else:
            self._json({"ok": False, "error": "not found"}, 404)

    def do_HEAD(self):
        self.do_GET()

    def do_POST(self):
        path = urlparse(self.path).path
        if path == "/api/fetch":
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = 0
            if length > 65536:
                self._json({"ok": False, "error": "请求体过大"}, 413)
                return
            raw = self.rfile.read(length) if length > 0 else b"{}"
            try:
                payload = json.loads(raw.decode("utf-8") or "{}")
            except (ValueError, UnicodeDecodeError):
                self._json({"ok": False, "error": "请求格式错误"}, 400)
                return
            fid = str(payload.get("fid") or "").strip()
            if not fid:
                self._json({"ok": False, "error": "缺少 fid"}, 400)
                return
            task, error = self.web.start_fetch(fid)
            if error:
                status = 404 if "未找到" in error else 400
                self._json({"ok": False, "error": error}, status)
                return
            self._json({"ok": True, "task": task}, 202)
        elif path == "/api/scan":
            started = self.web.start_scan()
            self._json({"ok": True, "started": started})
        else:
            self._json({"ok": False, "error": "not found"}, 404)
