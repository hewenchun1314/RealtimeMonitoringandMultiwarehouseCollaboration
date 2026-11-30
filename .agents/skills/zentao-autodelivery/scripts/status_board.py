"""Publish a local, read-only snapshot of the delivery queue."""

import json
import os
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from html import escape
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urlencode

from ledger import Ledger, STAGE_NAMES, workflow_stages
from route_evidence import delivery_summary
from route_execution import read_history


ACTIVE_STATES = ('reserved', 'bound', 'running', 'closing')
QUEUE_STATES = ('queued', 'dispatch_uncertain')
SECTIONS = (
    ('执行中', ACTIVE_STATES, 'active'),
    ('排队中', QUEUE_STATES, 'queued'),
    ('已收尾', ('completed',), 'complete'),
)
STATES = {
    'reserved': '已领取', 'bound': '待启动', 'running': '执行中', 'closing': '收尾中',
    'queued': '排队中', 'dispatch_uncertain': '待核对原会话创建回执', 'completed': '已收尾',
}
COLUMNS = (
    ('禅道工单', 25), ('状态', 10), ('当前步骤', 12),
    ('范围与交付', 33), ('拆分任务', 12), ('待回写', 8),
)
STATUS_TONES = {'已交付': 'done', '待验证': 'pending', '待补材料': 'pending', '阻断': 'blocked'}


def local_time(value):
    if not value:
        return '—'
    return datetime.fromisoformat(value).astimezone().strftime('%Y-%m-%d %H:%M:%S %z')


def task_progress(tasks):
    if not tasks:
        return '—'
    delivered = sum(task['desired'] == 'closed' for task in tasks)
    details = []
    for task in tasks:
        side = '前端' if task['side'] == 'frontend' else '后端'
        description = json.loads(task['definition']).get('description', '')
        fields = [task['task_key'], side, description, task['reason'] or '待交付']
        details.append('<li>' + ' · '.join(escape(str(part)) for part in fields if part) + '</li>')
    return (f'<details><summary>已交付 {delivered}/{len(tasks)}</summary>'
            f'<ul>{"".join(details)}</ul></details>')


def stage_progress(item, label, position, counts):
    position = escape(position)
    if item['state'] not in ACTIVE_STATES:
        return position
    if counts is None:
        return f'<div class="stage-progress">{position}<small>等待确定执行路线</small></div>'
    passed, total = counts
    return (f'<div class="stage-progress">{position}'
            f'<progress aria-label="{escape(label, quote=True)} 已通过步骤" value="{passed}" max="{total}"></progress>'
            f'<small>已通过 {passed} / {total} 步</small></div>')


def table_row(item, base_url, delivery='', tasks=(), stage_counts=None):
    item = dict(item)
    kind = item['kind']
    url = f'{base_url}/index.php?' + urlencode({'m': kind, 'f': 'view', f'{kind}ID': item['item_id']})
    item_type = 'Bug' if kind == 'bug' else '需求'
    label = f'{item_type} #{item["item_id"]} {item["title"] or ""}'.rstrip()
    status = item['conclusion'] or STATES[item['state']]
    if item['state'] == 'queued' and item.get('dispatch_state') == 'runtime_blocked':
        status = '待核验无人值守权限'
    if item['state'] == 'queued' and item.get('intake_retry'):
        status = item['intake_retry']
    waiting = '等待派单' if item['state'] in QUEUE_STATES else STATES.get(item['state'], '—')
    position = STAGE_NAMES.get(item['stage'], waiting)
    if item['retry_number'] is not None:
        position += f'（第 {item["retry_number"] + 1} 次尝试）'
        if item['phase'] and item['phase'] != 'verify':
            position += ' → ' + STAGE_NAMES.get(item['phase'], item['phase'])
    elif item['state'] == 'running' and item['stage']:
        position += '（等待执行）'
    pending = str(item['pending']) if item['pending'] else '—'
    if item.get('pending_reasons'):
        pending += '<br>' + '<br>'.join(escape(line) for line in item['pending_reasons'].splitlines())
    log = ''
    if item.get('marker') and item.get('request_id'):
        marker = escape(item['marker'], quote=True)
        log = f'<br><a href="items/{marker}/dispatch.log">派单日志</a>'
    tone = STATUS_TONES.get(status, 'neutral')
    cells = (
        f'<a href="{escape(url, quote=True)}">{escape(label)}</a>',
        f'<span class="status status--{tone}">{escape(status)}</span>{log}',
        stage_progress(item, label, position, stage_counts),
        escape(delivery) or '—', task_progress(tasks), pending,
    )
    return '<tr>' + ''.join(f'<td data-label="{label}">{cell}</td>'
                           for (label, _), cell in zip(COLUMNS, cells)) + '</tr>'


def publish_status(database, config):
    """Read one consistent SQLite snapshot and replace the HTML file atomically."""
    with closing(sqlite3.connect(database.as_uri() + '?mode=ro', uri=True, timeout=3)) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute('BEGIN')
        scope = (config['zentao']['base_url'].rstrip('/'), config['zentao']['project_name'])
        scan = conn.execute('SELECT project_id,observed_at FROM scans WHERE instance=? AND project_name=?',
                            scope).fetchone()
        rows = [] if scan is None else conn.execute('''
            SELECT w.*, r.reason AS intake_retry, a.retry_number, a.phase, d.state AS dispatch_state,
                   (SELECT group_concat(b.operation_id || ' ' || b.last_error, char(10)) FROM writebacks b
                    WHERE b.item_seq=w.seq AND b.state IN ('pending','leased','sending') AND b.last_error IS NOT NULL) AS pending_reasons,
                   (SELECT COUNT(*) FROM writebacks b WHERE b.item_seq=w.seq
                    AND b.state IN ('pending','leased','sending')) AS pending
            FROM work_items w
            LEFT JOIN intake_retries r ON r.item_seq=w.seq
            LEFT JOIN attempts a ON a.item_seq=w.seq AND a.outcome IS NULL
            LEFT JOIN dispatches d ON d.request_id=w.request_id
            WHERE w.instance=? AND w.project_id=? AND w.kind IN ('story', 'bug')
            ORDER BY w.priority IS NULL, w.priority, w.seq''', (scope[0], scan['project_id'])).fetchall()
        store = Ledger(conn, config, datetime.now(timezone.utc))
        summaries = {}
        stage_counts = {}
        for row in rows:
            if not row['config_snapshot']:
                continue
            snapshot = json.loads(row['config_snapshot'])
            routed = snapshot.get('workflow_version') == 2
            active = row['state'] in ACTIVE_STATES
            if not routed and not active:
                continue
            route, history = read_history(store, row)
            if routed:
                summaries[row['seq']] = delivery_summary(route, history)
            if active and (route or not routed):
                order = route['stages'] if route else workflow_stages(snapshot['development'])
                pending = () if row['state'] == 'closing' else (row['stage'], row['phase'])
                end = min((order.index(stage) for stage in pending if stage in order), default=len(order))
                passed = sum(history.get(stage, {}).get('outcome') == 'success' for stage in order[:end])
                stage_counts[row['seq']] = (passed, len(order))
        tasks = {}
        if scan:
            for task in conn.execute('''SELECT t.*, e.reason FROM split_tasks t
                    JOIN work_items w ON w.seq=t.item_seq
                    LEFT JOIN task_evidence e USING(item_seq,task_key)
                    WHERE w.instance=? AND w.project_id=?
                    ORDER BY t.item_seq,t.task_key''', (scope[0], scan['project_id'])):
                tasks.setdefault(task['item_seq'], []).append(dict(task))
    colgroup = ''.join(f'<col style="width:{width}%">' for _, width in COLUMNS)
    column_titles = ''.join(f'<th scope="col">{label}</th>' for label, _ in COLUMNS)
    metrics = []
    sections = []
    groups = [(title, tone, [item for item in rows if item['state'] in states])
              for title, states, tone in SECTIONS]
    total = sum(len(selected) for _, _, selected in groups)
    for title, group, selected in groups:
        count = len(selected)
        tone = ' metric--complete' if group == 'complete' else ''
        metrics.append(f'<dl class="metric{tone}"><dt>{title}</dt><dd>{len(selected)}</dd></dl>')
        if selected:
            content = ''.join(table_row(row, scope[0], summaries.get(row['seq'], ''), tasks.get(row['seq'], []),
                                        stage_counts.get(row['seq'])) for row in selected)
            details = (
                f'<div class="grid-scroll" role="region" aria-label="{title}工单表格" tabindex="0">'
                f'<table><colgroup>{colgroup}</colgroup><thead><tr>{column_titles}</tr></thead>'
                f'<tbody>{content}</tbody></table></div>'
            )
        else:
            details = f'<p class="empty">暂无{title}的工单</p>'
        sections.append(
            f'<section class="items items--{group}"><div class="section-head">'
            f'<h2>{title} <span>{count}</span></h2>'
            f'<div class="section-progress"><small>占看板工单 {count} / {total}</small>'
            f'<progress aria-label="{title}工单占比" value="{count}" max="{max(1, total)}"></progress>'
            f'</div></div>{details}</section>'
        )
    title = escape(config['zentao']['project_name'])
    last_scan = local_time(scan['observed_at'] if scan else None)
    enabled = '已开启' if config['monitor']['enabled'] else '已关闭'
    history_path = database.parent.parent / 'zentao-delivery' / 'status.html'
    history_link = ''
    if database.parent.name == 'zentao-delivery-v2' and history_path.is_file():
        history_link = '<a class="board-link" href="../zentao-delivery/status.html">查看历史看板</a>'
    stylesheet = Path(__file__).with_name('status_board.css').read_text(encoding='utf-8')
    html = f'''<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="refresh" content="30"><title>{title} · 工单进度</title>
<style>{stylesheet}</style></head><body><main>
<header class="masthead"><div><p class="project">{title}</p><h1>工单进度</h1>
<p class="meta"><span>接单{enabled}</span><span>最近一次完整扫描 {last_scan}</span></p></div>{history_link}</header>
<div class="metrics" aria-label="工单汇总">{"".join(metrics)}</div>
{"".join(sections)}
</main></body></html>
'''
    destination = database.parent / 'status.html'
    with NamedTemporaryFile(mode='w', encoding='utf-8', dir=destination.parent, delete=False) as tmp:
        temporary = Path(tmp.name)
        tmp.write(html)
    try:
        os.replace(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)
    return destination


if __name__ == '__main__':
    from workflow import CONFIG_PATH, DATABASE_PATH
    config = json.loads(CONFIG_PATH.read_text(encoding='utf-8-sig'))
    print(publish_status(DATABASE_PATH, config))
