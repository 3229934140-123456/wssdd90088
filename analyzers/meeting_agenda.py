#!/usr/bin/env python3
# -*- coding: utf-8 -*-

from typing import List, Dict
from datetime import datetime, timedelta
from collections import defaultdict, Counter

from config import SOURCE_TYPE_OFFICIAL, SOURCE_TYPE_MEDIA, SOURCE_TYPE_CS, SOURCE_TYPE_SOCIAL
from parsers.material_parser import MaterialParser, MaterialItem
from analyzers.node_extractor import NodeExtractor, ExtractedNode
from analyzers.consistency_checker import ConsistencyChecker, DiffItem, Statement


RISK_PATTERNS = [
    ('数据不透明', ['未公布', '未披露', '未说明', '拒绝透露', '不予置评', '无数据', '不详']),
    ('回应滞后', ['沉默', '未回应', '迟迟', '拖延', '数小时后', '数天后']),
    ('口径不一', ['前后矛盾', '说法不一', '改口', '打脸', '不一致', '矛盾']),
    ('次生舆情', ['反转', '再次发酵', '升级版', '连锁反应', '牵连', '波及']),
    ('情绪激化', ['愤怒', '不满', '质疑', '抗议', '抵制', '谴责', '声讨']),
    ('官方失焦', ['避重就轻', '答非所问', '推卸', '甩锅', '狡辩', '官话']),
]

SUGGESTION_TEMPLATES = {
    '回应滞后': [
        '复盘黄金响应窗口（首发后2小时内）机制，明确分级响应触发条件',
        '建立周末/夜间应急响应梯队，确保非工作时段有人值守',
        '预备声明模板库，针对常见危机类型提前草拟通稿框架'
    ],
    '口径不一': [
        '建立对外口径统一审核机制，所有声明需经法务/公关双签',
        '梳理客服、市场、法务等多部门对外话术，制作统一FAQ',
        '对前期不当表述主动发补充说明，避免被动应对二次发酵'
    ],
    '数据不透明': [
        '对公众关注的核心数据（伤亡、损失、进度）建立定期更新机制',
        '如数据暂不完整，可先说明「正在核实，将于X时前公布」',
        '用可视化方式呈现关键数据，降低公众理解门槛'
    ],
    '次生舆情': [
        '建立关键词监测扩展库，追踪事件关联主体的衍生讨论',
        '对关联方主动沟通，协调立场，避免被连带卷入',
        '重点关注高粉KOL和自媒体，必要时主动沟通提供事实'
    ],
    '情绪激化': [
        '回应首段体现共情，避免冰冷的事实陈述开头',
        '设置沟通渠道（热线、邮箱、专人对接），释放情绪出口',
        '考虑第三方权威背书，增强信息可信度'
    ],
    '官方失焦': [
        '回应需直击核心关切，避免官话套话',
        '开篇即亮结论，关键信息前置，忌铺垫过长',
        '对未调查清楚的问题诚实说明「正在核实」，不强行解释'
    ]
}


class MeetingAgendaGenerator:
    def __init__(self, parser: MaterialParser,
                 node_extractor: NodeExtractor,
                 consistency_checker: ConsistencyChecker):
        self.parser = parser
        self.node_extractor = node_extractor
        self.consistency = consistency_checker
        self.items = parser.get_sorted_by_time()
        self.event_id = parser.event_id
        self.keywords = parser.keywords

    def generate_propagation_overview(self) -> Dict:
        total = len(self.items)
        by_type = defaultdict(int)
        by_day = defaultdict(int)
        sources = Counter()
        kw_counter = Counter()

        for item in self.items:
            by_type[item.source_type] += 1
            if item.publish_time:
                by_day[item.publish_time.strftime('%Y-%m-%d')] += 1
            sources[item.source] += 1
            for kw in item.keywords_hits:
                kw_counter[kw] += 1

        start_time = None
        end_time = None
        for item in self.items:
            if item.publish_time:
                if start_time is None or item.publish_time < start_time:
                    start_time = item.publish_time
                if end_time is None or item.publish_time > end_time:
                    end_time = item.publish_time

        duration_days = 0
        if start_time and end_time:
            duration_days = (end_time - start_time).total_seconds() / 86400

        first_official = self.node_extractor.nodes.get('first_official')
        first_post = self.node_extractor.nodes.get('first_post')
        response_delay_hours = None
        if first_official and first_post and first_official.item and first_post.item:
            if first_official.item.publish_time and first_post.item.publish_time:
                response_delay_hours = (first_official.item.publish_time - first_post.item.publish_time).total_seconds() / 3600

        return {
            'event_id': self.event_id,
            'total_materials': total,
            'timespan': {
                'start': start_time.strftime('%Y-%m-%d %H:%M') if start_time else '未知',
                'end': end_time.strftime('%Y-%m-%d %H:%M') if end_time else '未知',
                'duration_days': round(duration_days, 1)
            },
            'by_type': dict(by_type),
            'by_day': dict(sorted(by_day.items())),
            'top_sources': sources.most_common(5),
            'top_keywords': kw_counter.most_common(10),
            'response_delay_hours': round(response_delay_hours, 1) if response_delay_hours else None
        }

    def identify_risks(self) -> List[Dict]:
        risks = []

        high_diffs = [d for d in self.consistency.diffs if d.severity == '高']
        if high_diffs:
            risks.append({
                'level': '高',
                'category': '口径不一',
                'description': f'发现 {len(high_diffs)} 处高风险表述差异，包括: ' +
                               '、'.join(d.dimension for d in high_diffs[:3]),
                'evidence': [d.to_dict() for d in high_diffs[:5]]
            })
        elif self.consistency.diffs:
            risks.append({
                'level': '中',
                'category': '口径不一',
                'description': f'发现 {len(self.consistency.diffs)} 处表述差异，需警惕',
                'evidence': [d.to_dict() for d in self.consistency.diffs[:3]]
            })

        overview = self.generate_propagation_overview()
        delay = overview.get('response_delay_hours')
        if delay is not None:
            if delay > 24:
                risks.append({
                    'level': '高',
                    'category': '回应滞后',
                    'description': f'距首发约 {delay:.0f} 小时才有首次官方回应，远超黄金窗口',
                    'evidence': []
                })
            elif delay > 6:
                risks.append({
                    'level': '中',
                    'category': '回应滞后',
                    'description': f'首次官方回应距首发约 {delay:.0f} 小时，建议压缩至4小时内',
                    'evidence': []
                })

        for item in self.items:
            content = item.content
            for risk_name, patterns in RISK_PATTERNS:
                if risk_name in [r['category'] for r in risks]:
                    continue
                hits = [p for p in patterns if p in content]
                if len(hits) >= 2:
                    risks.append({
                        'level': '中',
                        'category': risk_name,
                        'description': f'材料中多次出现{hits[0]}、{hits[1]}等表述，疑似{risk_name}',
                        'evidence': [{'source': item.source, 'hit': hits[:3]}]
                    })
                    break

        peak = self.node_extractor.nodes.get('peak')
        if peak and peak.item and peak.item.publish_time:
            overview2 = self.generate_propagation_overview()
            end = overview2['timespan']['end']
            if end != '未知':
                try:
                    peak_dt = peak.item.publish_time
                    end_dt = datetime.strptime(end, '%Y-%m-%d %H:%M')
                    tail_days = (end_dt - peak_dt).total_seconds() / 86400
                    if tail_days > 7:
                        risks.append({
                            'level': '中',
                            'category': '长尾效应',
                            'description': f'高峰后持续讨论 {tail_days:.0f} 天，存在长尾传播风险',
                            'evidence': []
                        })
                except Exception:
                    pass

        risks.sort(key=lambda r: {'高': 0, '中': 1, '低': 2}.get(r['level'], 3))
        return risks

    def generate_suggestions(self, risks: List[Dict]) -> List[Dict]:
        suggestions = []
        seen_cats = set()
        for risk in risks:
            cat = risk['category']
            if cat in seen_cats:
                continue
            seen_cats.add(cat)
            templates = SUGGESTION_TEMPLATES.get(cat, [])
            if templates:
                suggestions.append({
                    'for_risk': cat,
                    'level': risk['level'],
                    'items': templates[:3]
                })

        if not any(s['for_risk'] == '基础建议' for s in suggestions):
            suggestions.append({
                'for_risk': '基础建议',
                'level': '通用',
                'items': [
                    '梳理全事件时间线，标注关键节点与我方动作对应关系',
                    '统计传播渠道分布，识别重点平台与KOL名单',
                    '归档所有对外沟通材料，作为后续话术基准'
                ]
            })
        return suggestions

    def generate_checklist(self, risks: List[Dict]) -> List[str]:
        checklist = []

        checklist.append('□ 首发信息源是否已核实？原始内容是否可追溯？')
        checklist.append('□ 高峰传播的核心载体（文章/视频/帖子）是否已采集？')
        checklist.append('□ 所有对外声明、通报、客服回复是否已汇总归档？')

        if self.consistency.diffs:
            checklist.append('□ 表述差异处是否已逐一调查原因？是否需要补充说明？')
            for d in self.consistency.diffs[:3]:
                checklist.append(f'  - 待核实 [{d.severity}] {d.dimension}: {d.description}')

        overview = self.generate_propagation_overview()
        if overview['response_delay_hours'] is not None:
            checklist.append(f'□ 首次官方回应延迟 {overview["response_delay_hours"]:.0f} 小时的原因是否已查明？')

        risk_cats = [r['category'] for r in risks]
        if '数据不透明' in risk_cats:
            checklist.append('□ 公众关注的核心数据（伤亡/损失/进度）是否完整？缺失项是否有获取计划？')
        if '次生舆情' in risk_cats:
            checklist.append('□ 关联事件、关联主体是否已排查？是否需要提前沟通？')
        if '情绪激化' in risk_cats:
            checklist.append('□ 主要受害方/投诉方是否已对接？情绪是否得到安抚？')

        checklist.append('□ 关键信息点的佐证材料（截图、录屏、公证）是否已准备？')
        checklist.append('□ 后续可能被追问的问题清单是否已准备？是否需要模拟QA？')
        checklist.append('□ 复盘结论是否已同步法务、业务、管理层？是否形成决议？')

        return checklist

    def generate_full_agenda(self) -> Dict:
        overview = self.generate_propagation_overview()
        risks = self.identify_risks()
        suggestions = self.generate_suggestions(risks)
        checklist = self.generate_checklist(risks)

        nodes_summary = []
        for ntype, node in self.node_extractor.nodes.items():
            if node.confirmed and node.item:
                nodes_summary.append({
                    'type': ntype,
                    'name': node.node_name,
                    'time': node.item.publish_time.strftime('%Y-%m-%d %H:%M') if node.item.publish_time else '未知',
                    'title': node.item.title,
                    'source': node.item.source
                })

        return {
            'event_id': self.event_id,
            'generated_at': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
            'propagation_overview': overview,
            'key_nodes': nodes_summary,
            'risks': risks,
            'suggestions': suggestions,
            'checklist': checklist,
            'consistency_summary': {
                'official_count': len(self.consistency.official_statements),
                'cs_count': len(self.consistency.cs_statements),
                'media_count': len(self.consistency.media_quotations),
                'diff_count': len(self.consistency.diffs),
                'high_diff_count': len([d for d in self.consistency.diffs if d.severity == '高'])
            }
        }

    def format_agenda_text(self, agenda: Dict = None) -> str:
        if agenda is None:
            agenda = self.generate_full_agenda()

        lines = []
        lines.append("╔" + "═" * 68 + "╗")
        lines.append("║" + f"  舆情复盘会议提纲 - {agenda['event_id']}".ljust(68) + "║")
        lines.append("║" + f"  生成时间: {agenda['generated_at']}".ljust(68) + "║")
        lines.append("╚" + "═" * 68 + "╝")

        ov = agenda['propagation_overview']
        lines.append("\n┌─ 一、传播概况 ───────────────────────────────────────────────┐")
        lines.append(f"│  时间跨度: {ov['timespan']['start']} → {ov['timespan']['end']} (约 {ov['timespan']['duration_days']} 天)")
        lines.append(f"│  材料总数: {ov['total_materials']} 条")
        type_map = {'official': '官方', 'media': '媒体', 'customer_service': '客服', 'social': '社交', 'other': '其他'}
        type_strs = [f"{type_map.get(k, k)}:{v}" for k, v in ov['by_type'].items()]
        lines.append(f"│  类型分布: {' | '.join(type_strs)}")
        if ov['response_delay_hours'] is not None:
            delay_note = " (⚠ 超24h)" if ov['response_delay_hours'] > 24 else (" (超6h)" if ov['response_delay_hours'] > 6 else "")
            lines.append(f"│  响应速度: 首发→首次官方回应约 {ov['response_delay_hours']:.1f} 小时{delay_note}")
        if ov['top_keywords']:
            kw_str = ', '.join(f"{k}({v})" for k, v in ov['top_keywords'][:8])
            lines.append(f"│  高频关键词: {kw_str}")
        if ov['top_sources']:
            src_str = ', '.join(f"{k}({v})" for k, v in ov['top_sources'][:5])
            lines.append(f"│  主要来源: {src_str}")
        lines.append("│")
        lines.append("│  每日材料量:")
        for day, cnt in sorted(ov['by_day'].items()):
            bar = '█' * min(cnt, 40)
            lines.append(f"│    {day} │{bar.ljust(40)}│ {cnt}")

        lines.append("\n┌─ 二、关键节点 ───────────────────────────────────────────────┐")
        for idx, node in enumerate(agenda['key_nodes'], 1):
            lines.append(f"│  [{idx}] {node['name']}")
            lines.append(f"│      时间: {node['time']}")
            lines.append(f"│      标题: {node['title'][:55]}")
            lines.append(f"│      来源: {node['source']}")

        lines.append("\n┌─ 三、风险点 ─────────────────────────────────────────────────┐")
        if not agenda['risks']:
            lines.append("│  ✅ 暂未识别到显著风险项")
        else:
            for idx, r in enumerate(agenda['risks'], 1):
                lv_icon = '🔴' if r['level'] == '高' else ('🟡' if r['level'] == '中' else '🟢')
                lines.append(f"│  [{idx}] {lv_icon} [{r['level']}级] {r['category']}")
                lines.append(f"│      {r['description']}")

        lines.append("\n┌─ 四、回应建议 ───────────────────────────────────────────────┐")
        for idx, sg in enumerate(agenda['suggestions'], 1):
            lv_tag = '' if sg['level'] == '通用' else f" [{sg['level']}级对应]"
            lines.append(f"│  [{idx}] 针对「{sg['for_risk']}」{lv_tag}")
            for item in sg['items']:
                lines.append(f"│      ▸ {item}")

        lines.append("\n┌─ 五、待核实清单 ─────────────────────────────────────────────┐")
        for idx, item in enumerate(agenda['checklist'], 1):
            lines.append(f"│  {item}")

        cs = agenda['consistency_summary']
        lines.append("\n┌─ 附：口径检查摘要 ───────────────────────────────────────────┐")
        lines.append(f"│  官方通报 {cs['official_count']} 条 | 客服回应 {cs['cs_count']} 条")
        lines.append(f"│  媒体引用 {cs['media_count']} 条 | 差异点 {cs['diff_count']} 处 (高风险 {cs['high_diff_count']} 处)")
        lines.append("└──────────────────────────────────────────────────────────────┘")
        return '\n'.join(lines)
