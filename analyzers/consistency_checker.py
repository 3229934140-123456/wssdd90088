#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import re
from typing import List, Dict, Tuple
from dataclasses import dataclass
from collections import defaultdict

from config import (
    SOURCE_TYPE_OFFICIAL, SOURCE_TYPE_MEDIA, SOURCE_TYPE_CS, SOURCE_TYPE_SOCIAL
)
from parsers.material_parser import MaterialItem, MaterialParser
from utils.helpers import split_sentences, text_similarity


NUMERIC_PATTERN = re.compile(r'\d+[\.\d]*%?|\d+(?:万|亿|千|百|十)?')
ENTITY_PATTERNS = [
    (re.compile(r'(?:死亡|遇难|去世|身故)[：:\s]*(\d+[\.\d]*%?人?|\d+(?:万|亿|千|百|十)?)'), '死亡数'),
    (re.compile(r'(?:受伤|伤者|伤情)[：:\s]*(\d+[\.\d]*%?人?|\d+(?:万|亿|千|百|十)?)'), '受伤数'),
    (re.compile(r'(?:疑似|确诊|病例|患者)[：:\s]*(\d+[\.\d]*%?人?|\d+(?:万|亿|千|百|十)?)'), '病例数'),
    (re.compile(r'(?:隔离|管控)[：:\s]*(\d+[\.\d]*%?人?|\d+(?:万|亿|千|百|十)?)'), '隔离数'),
    (re.compile(r'(?:经济损失|损失金额|赔偿)[：:\s]*(\d+[\.\d]*%?(?:元|万|亿)?)'), '损失金额'),
    (re.compile(r'(?:责任|原因|归咎)[：:\s]*([^。；;\n]{4,30})'), '责任归因'),
    (re.compile(r'(?:涉事|事故原因)[：:\s]*([^。；;\n]{4,30})'), '涉事原因'),
    (re.compile(r'(?:已采取|正在开展|处理措施)[：:\s]*([^。；;\n]{6,40})'), '处理措施'),
]

NEGATION_WORDS = ['不存在', '没有', '未发现', '并非', '不实', '谣言', '否认', '绝非', '尚未', '无']
AFFIRMATION_WORDS = ['确认', '属实', '确实', '已经', '正是', '承认', '存在', '发现', '属实']


@dataclass
class Statement:
    item_id: str
    source: str
    source_type: str
    publish_time: str
    title: str
    content: str
    key_claims: List[str]
    numbers: Dict[str, str]
    stance: str
    quoted_in: List[str]

    def to_dict(self) -> dict:
        return {
            'item_id': self.item_id,
            'source': self.source,
            'source_type': self.source_type,
            'publish_time': self.publish_time,
            'title': self.title,
            'content': self.content,
            'key_claims': self.key_claims,
            'numbers': self.numbers,
            'stance': self.stance,
            'quoted_in': self.quoted_in
        }


@dataclass
class DiffItem:
    dimension: str
    statement_a: str
    statement_b: str
    source_a: str
    source_b: str
    severity: str
    description: str

    def to_dict(self) -> dict:
        return self.__dict__


class ConsistencyChecker:
    def __init__(self, parser: MaterialParser):
        self.parser = parser
        self.items = parser.get_sorted_by_time()
        self.official_statements: List[Statement] = []
        self.cs_statements: List[Statement] = []
        self.media_quotations: List[Statement] = []
        self.diffs: List[DiffItem] = []

    def _extract_key_claims(self, content: str) -> List[str]:
        claims = []
        sentences = split_sentences(content)
        for sent in sentences:
            if len(sent) < 8:
                continue
            if re.match(r'^#+\s+', sent):
                continue
            if sent.lower().startswith('title:') or sent.startswith('title：'):
                continue
            if sent.startswith('##') or sent.startswith('###'):
                continue
            if any(kw in sent for kw in ['通报', '声明', '回应', '说明', '经查', '调查', '确认', '表示', '称', '指出', '承诺', '郑重']):
                claims.append(sent[:80])
            elif any(p.search(sent) for p, _ in ENTITY_PATTERNS):
                claims.append(sent[:80])
            elif any(nw in sent for nw in NEGATION_WORDS + AFFIRMATION_WORDS):
                claims.append(sent[:80])
        result = []
        for c in claims:
            c_clean = re.sub(r'^title[:：]\s*', '', c)
            c_clean = re.sub(r'^#+\s*', '', c_clean)
            if c_clean and len(c_clean) >= 8 and c_clean not in result:
                result.append(c_clean)
        return list(dict.fromkeys(result))[:5]

    def _extract_numbers(self, content: str) -> Dict[str, str]:
        numbers = {}
        for pattern, label in ENTITY_PATTERNS:
            m = pattern.search(content)
            if m:
                numbers[label] = m.group(1).strip()
        return numbers

    def _detect_stance(self, content: str) -> str:
        text = content[:500]
        neg_count = sum(1 for w in NEGATION_WORDS if w in text)
        aff_count = sum(1 for w in AFFIRMATION_WORDS if w in text)
        if '正在调查' in text or '进一步核实' in text or '待查明' in text:
            return '中立调查中'
        if neg_count > aff_count + 1:
            return '否认/澄清'
        if aff_count > neg_count + 1:
            return '确认/承认'
        if neg_count > 0 and aff_count > 0:
            return '部分承认部分澄清'
        return '陈述事实'

    def _find_media_quotations(self, target_title: str, target_source: str) -> List[str]:
        quoted = []
        target_parts = set(re.findall(r'[\u4e00-\u9fff]{2,6}', target_title))
        for item in self.items:
            if item.source_type != SOURCE_TYPE_MEDIA:
                continue
            if item.id in [s.item_id for s in self.media_quotations]:
                continue
            hits = sum(1 for p in target_parts if p in item.content)
            if hits >= 2 or target_source in item.content:
                quoted.append(item.source + '(' + (item.publish_time.strftime('%m-%d') if item.publish_time else '?') + ')')
        return quoted[:3]

    def extract_statements(self):
        for item in self.items:
            pt = item.publish_time.strftime('%Y-%m-%d %H:%M') if item.publish_time else '未知时间'
            key_claims = self._extract_key_claims(item.content)
            numbers = self._extract_numbers(item.content)
            stance = self._detect_stance(item.content)
            quoted_in = self._find_media_quotations(item.title, item.source)

            stmt = Statement(
                item_id=item.id,
                source=item.source,
                source_type=item.source_type,
                publish_time=pt,
                title=item.title,
                content=item.summary or item.content[:200],
                key_claims=key_claims,
                numbers=numbers,
                stance=stance,
                quoted_in=quoted_in
            )

            if item.source_type == SOURCE_TYPE_OFFICIAL:
                self.official_statements.append(stmt)
            elif item.source_type == SOURCE_TYPE_CS:
                self.cs_statements.append(stmt)
            elif item.source_type == SOURCE_TYPE_MEDIA:
                self.media_quotations.append(stmt)

        return self.official_statements, self.cs_statements, self.media_quotations

    def _compare_numbers(self, a: Statement, b: Statement) -> List[DiffItem]:
        diffs = []
        important_keys = ['死亡数', '受伤数', '病例数', '隔离数', '损失金额']
        all_keys = set(a.numbers.keys()) & set(b.numbers.keys())
        important_compared = [k for k in all_keys if k in important_keys]
        for key in important_compared:
            va = a.numbers.get(key, '')
            vb = b.numbers.get(key, '')
            if va and vb and va != vb:
                severity = '高' if key in ['死亡数', '病例数'] else '中'
                diffs.append(DiffItem(
                    dimension=f'数据差异-{key}',
                    statement_a=va,
                    statement_b=vb,
                    source_a=f"{a.source}({a.publish_time})",
                    source_b=f"{b.source}({b.publish_time})",
                    severity=severity,
                    description=f'{key}从 {va} 变更为 {vb}'
                ))
        return diffs

    def _compare_claims(self, a: Statement, b: Statement) -> List[DiffItem]:
        diffs = []
        if not a.key_claims or not b.key_claims:
            return diffs
        contradictions_found = set()
        for ca in a.key_claims[:4]:
            ca_neg = any(nw in ca for nw in NEGATION_WORDS)
            ca_aff = any(aw in ca for aw in AFFIRMATION_WORDS)
            for cb in b.key_claims[:4]:
                key = (ca[:30], cb[:30])
                if key in contradictions_found:
                    continue
                cb_neg = any(nw in cb for nw in NEGATION_WORDS)
                cb_aff = any(aw in cb for aw in AFFIRMATION_WORDS)
                sim = text_similarity(ca, cb)
                if sim < 0.25 and ((ca_neg and cb_aff) or (ca_aff and cb_neg)):
                    has_common_topic = len(set(ca) & set(cb)) >= 4
                    if has_common_topic or (ca_aff and cb_neg and len(set(ca) & set(cb)) >= 2):
                        contradictions_found.add(key)
                        diffs.append(DiffItem(
                            dimension='表述立场变化',
                            statement_a=ca[:60],
                            statement_b=cb[:60],
                            source_a=f"{a.source}({a.publish_time})",
                            source_b=f"{b.source}({b.publish_time})",
                            severity='高',
                            description='前后对同一问题出现肯定/否定对立'
                        ))
        return diffs

    def _compare_stance(self, a: Statement, b: Statement) -> List[DiffItem]:
        if a.stance == b.stance:
            return []
        if '陈述事实' in [a.stance, b.stance]:
            return []
        stance_map = {
            '否认/澄清': 0,
            '中立调查中': 1,
            '部分承认部分澄清': 2,
            '确认/承认': 3
        }
        sa = stance_map.get(a.stance, 1)
        sb = stance_map.get(b.stance, 1)
        diff = abs(sa - sb)
        if diff == 0:
            return []
        severity = '高' if diff >= 2 else '中'
        return [DiffItem(
            dimension='整体立场变化',
            statement_a=a.stance,
            statement_b=b.stance,
            source_a=f"{a.source}({a.publish_time})",
            source_b=f"{b.source}({b.publish_time})",
            severity=severity,
            description=f'立场从「{a.stance}」变为「{b.stance}」'
        )]

    def check_diffs(self):
        self.diffs = []
        all_official = self.official_statements + self.cs_statements
        all_official.sort(key=lambda s: s.publish_time)

        if len(all_official) < 2:
            return self.diffs

        for i in range(len(all_official) - 1):
            a = all_official[i]
            for j in range(i + 1, len(all_official)):
                b = all_official[j]
                self.diffs.extend(self._compare_numbers(a, b))
                self.diffs.extend(self._compare_claims(a, b))
                self.diffs.extend(self._compare_stance(a, b))

        seen = set()
        unique_diffs = []
        for d in self.diffs:
            key = (d.dimension, d.statement_a[:25], d.statement_b[:25])
            if key not in seen:
                seen.add(key)
                unique_diffs.append(d)
        self.diffs = unique_diffs
        self.diffs.sort(key=lambda d: {'高': 0, '中': 1, '低': 2}.get(d.severity, 3))
        return self.diffs

    def run_all(self) -> Tuple[List[Statement], List[Statement], List[Statement], List[DiffItem]]:
        self.extract_statements()
        self.check_diffs()
        return self.official_statements, self.cs_statements, self.media_quotations, self.diffs

    def format_pretty(self) -> str:
        lines = []
        lines.append("=" * 70)
        lines.append("  口径变化检查报告")
        lines.append("=" * 70)

        sections = [
            ('【官方通报/声明】', self.official_statements),
            ('【客服回应】', self.cs_statements),
            ('【媒体报道引用】', self.media_quotations)
        ]

        for section_title, stmts in sections:
            lines.append("\n" + section_title)
            if not stmts:
                lines.append("  (无相关材料)")
                continue
            for idx, s in enumerate(stmts, 1):
                lines.append(f"\n  [{idx}] {s.publish_time} | {s.source} | 立场:{s.stance}")
                lines.append(f"      标题: {s.title[:60]}")
                if s.key_claims:
                    lines.append(f"      核心表述:")
                    for c in s.key_claims:
                        lines.append(f"        - {c}")
                if s.numbers:
                    num_str = ', '.join(f'{k}={v}' for k, v in s.numbers.items())
                    lines.append(f"      关键数据: {num_str}")
                if s.quoted_in:
                    lines.append(f"      被媒体引用: {', '.join(s.quoted_in)}")

        lines.append("\n" + "-" * 70)
        lines.append("  ⚠ 表述差异检查结果")
        lines.append("-" * 70)
        if not self.diffs:
            lines.append("  ✅ 未发现明显表述差异")
        else:
            high = [d for d in self.diffs if d.severity == '高']
            mid = [d for d in self.diffs if d.severity == '中']
            low = [d for d in self.diffs if d.severity == '低']
            lines.append(f"  共发现差异 {len(self.diffs)} 处 (高:{len(high)} 中:{len(mid)} 低:{len(low)})")
            for idx, d in enumerate(self.diffs, 1):
                sev_icon = '🔴' if d.severity == '高' else ('🟡' if d.severity == '中' else '🟢')
                lines.append(f"\n  [{idx}] {sev_icon} [{d.severity}级] {d.dimension}")
                lines.append(f"      {d.description}")
                lines.append(f"      A ({d.source_a}): {d.statement_a}")
                lines.append(f"      B ({d.source_b}): {d.statement_b}")

        return '\n'.join(lines)
