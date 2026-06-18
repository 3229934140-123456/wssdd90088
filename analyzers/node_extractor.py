#!/usr/bin/env python3
# -*- coding: utf-8 -*-

from typing import List, Dict, Optional, Tuple
from datetime import datetime
from collections import defaultdict

from config import (
    SOURCE_TYPE_OFFICIAL, SOURCE_TYPE_MEDIA, SOURCE_TYPE_CS,
    SOURCE_TYPE_SOCIAL, NODE_TYPES
)
from parsers.material_parser import MaterialItem, MaterialParser


class ExtractedNode:
    def __init__(self, node_type: str, item: MaterialItem, score: float = 0.0,
                 reason: str = '', candidates: List[MaterialItem] = None):
        self.node_type = node_type
        self.node_name = NODE_TYPES.get(node_type, node_type)
        self.item = item
        self.score = score
        self.reason = reason
        self.candidates = candidates or []
        self.confirmed = True

    def to_dict(self) -> dict:
        return {
            'node_type': self.node_type,
            'node_name': self.node_name,
            'score': self.score,
            'reason': self.reason,
            'confirmed': self.confirmed,
            'item': self.item.to_dict() if self.item else None,
            'candidates_count': len(self.candidates)
        }


class NodeExtractor:
    def __init__(self, parser: MaterialParser):
        self.parser = parser
        self.items = parser.get_sorted_by_time()
        self.nodes: Dict[str, ExtractedNode] = {}
        self.engagement_by_day = self._aggregate_engagement_by_day()

    def _aggregate_engagement_by_day(self) -> Dict[str, int]:
        agg = defaultdict(int)
        for item in self.items:
            if item.publish_time:
                day = item.publish_time.strftime('%Y-%m-%d')
                score = item.engagement + item.keyword_score * 50
                if score == 0:
                    score = 10
                agg[day] += score
        return dict(agg)

    def _find_peak_day(self) -> Optional[str]:
        if not self.engagement_by_day:
            return None
        return max(self.engagement_by_day.keys(), key=lambda k: self.engagement_by_day[k])

    def extract_first_post(self) -> ExtractedNode:
        candidates = []
        for item in self.items:
            if item.publish_time:
                candidates.append(item)
                if len(candidates) >= 5:
                    break
        if not candidates:
            return ExtractedNode('first_post', None, 0, '无可用材料')
        best = candidates[0]
        reason_parts = [f'最早发布于 {best.publish_time.strftime("%Y-%m-%d %H:%M") if best.publish_time else "未知时间"}']
        if best.keywords_hits:
            reason_parts.append(f'命中关键词: {",".join(best.keywords_hits[:3])}')
        score = 0.8 if best.keywords_hits else 0.5
        node = ExtractedNode('first_post', best, score, '; '.join(reason_parts), candidates[1:])
        self.nodes['first_post'] = node
        return node

    def extract_first_media(self) -> ExtractedNode:
        media_items = [i for i in self.items if i.source_type == SOURCE_TYPE_MEDIA]
        if not media_items:
            media_items = [i for i in self.items if i.source_type in (SOURCE_TYPE_MEDIA, SOURCE_TYPE_SOCIAL)]
        if not media_items:
            return ExtractedNode('first_media', None, 0, '未找到媒体类材料')
        candidates = media_items[:5] if len(media_items) >= 5 else media_items
        best = candidates[0]
        reason_parts = [f'最早媒体报道于 {best.publish_time.strftime("%Y-%m-%d %H:%M") if best.publish_time else "未知时间"}',
                        f'来源: {best.source}']
        if best.keywords_hits:
            reason_parts.append(f'命中关键词: {",".join(best.keywords_hits[:3])}')
        score = 0.85 if best.source_type == SOURCE_TYPE_MEDIA else 0.6
        if best.keywords_hits:
            score += 0.1
        node = ExtractedNode('first_media', best, min(score, 1.0), '; '.join(reason_parts), candidates[1:])
        self.nodes['first_media'] = node
        return node

    def extract_first_official(self) -> ExtractedNode:
        official_items = [i for i in self.items if i.source_type in (SOURCE_TYPE_OFFICIAL, SOURCE_TYPE_CS)]
        if not official_items:
            return ExtractedNode('first_official', None, 0, '未找到官方回应类材料')
        candidates = official_items[:5] if len(official_items) >= 5 else official_items
        best = candidates[0]
        is_official = best.source_type == SOURCE_TYPE_OFFICIAL
        reason_parts = []
        if best.publish_time:
            first_post = self.nodes.get('first_post')
            if first_post and first_post.item and first_post.item.publish_time:
                diff_hours = (best.publish_time - first_post.item.publish_time).total_seconds() / 3600
                if diff_hours >= 0:
                    reason_parts.append(f'距首发约 {diff_hours:.1f} 小时')
            reason_parts.append(f'发布于 {best.publish_time.strftime("%Y-%m-%d %H:%M")}')
        reason_parts.append(f'类型: {"官方通报" if is_official else "客服回复"}, 来源: {best.source}')
        score = 0.9 if is_official else 0.7
        if best.keywords_hits:
            score += 0.05
        node = ExtractedNode('first_official', best, min(score, 1.0), '; '.join(reason_parts), candidates[1:])
        self.nodes['first_official'] = node
        return node

    def extract_peak(self) -> ExtractedNode:
        peak_day = self._find_peak_day()
        if not peak_day:
            return ExtractedNode('peak', None, 0, '无法确定高峰日')
        peak_items = [i for i in self.items if i.publish_time and i.publish_time.strftime('%Y-%m-%d') == peak_day]
        if not peak_items:
            return ExtractedNode('peak', None, 0, f'高峰日 {peak_day} 无匹配材料')
        peak_items_sorted = sorted(peak_items, key=lambda x: x.engagement + x.keyword_score * 100, reverse=True)
        best = peak_items_sorted[0]
        candidates = peak_items_sorted[1:6] if len(peak_items_sorted) > 1 else []
        day_score = self.engagement_by_day[peak_day]
        reason_parts = [f'高峰讨论日 {peak_day}, 热度指数约 {day_score}']
        if best.publish_time:
            reason_parts.append(f'代表材料时间: {best.publish_time.strftime("%H:%M")}')
        reason_parts.append(f'来源: {best.source}')
        if best.keywords_hits:
            reason_parts.append(f'关键词: {",".join(best.keywords_hits[:3])}')
        total = sum(self.engagement_by_day.values()) or 1
        proportion = day_score / total
        score = min(0.6 + proportion * 0.4, 1.0)
        node = ExtractedNode('peak', best, score, '; '.join(reason_parts), candidates)
        self.nodes['peak'] = node
        return node

    def extract_all(self) -> Dict[str, ExtractedNode]:
        self.extract_first_post()
        self.extract_first_media()
        self.extract_first_official()
        self.extract_peak()
        return self.nodes

    def get_timeline_summary(self) -> List[Dict]:
        timeline = []
        for node_type, node in self.nodes.items():
            if node.item and node.item.publish_time:
                timeline.append({
                    'time': node.item.publish_time,
                    'node_type': node_type,
                    'node_name': node.node_name,
                    'title': node.item.title,
                    'source': node.item.source
                })
        timeline.sort(key=lambda x: x['time'])
        return timeline

    def interactive_confirm(self):
        if not self.nodes:
            self.extract_all()
        print("\n" + "=" * 70)
        print("  关键节点抽取 - 请逐一确认或剔除")
        print("=" * 70)
        node_order = ['first_post', 'first_media', 'first_official', 'peak']
        for idx, ntype in enumerate(node_order, 1):
            node = self.nodes.get(ntype)
            if not node:
                continue
            print(f"\n[{idx}] {node.node_name}")
            print(f"    置信度: {int(node.score * 100)}%")
            print(f"    依据: {node.reason}")
            if node.item:
                pt = node.item.publish_time.strftime('%Y-%m-%d %H:%M') if node.item.publish_time else '未知'
                print(f"    时间: {pt}")
                print(f"    标题: {node.item.title[:60]}")
                print(f"    来源: {node.item.source}")
            if node.candidates:
                print(f"    其他候选 ({len(node.candidates)}个):")
                for ci, cand in enumerate(node.candidates, 1):
                    pt = cand.publish_time.strftime('%m-%d %H:%M') if cand.publish_time else '?'
                    print(f"      [{ci}] {pt} | {cand.title[:50]} | {cand.source}")
            prompt = f"    操作: [回车确认] [n编号] 切换候选 [x] 剔除  > "
            try:
                choice = input(prompt).strip().lower()
            except EOFError:
                choice = ''
            if choice == 'x':
                node.confirmed = False
                print(f"    -> 已剔除")
            elif choice.startswith('n') and choice[1:].isdigit():
                n = int(choice[1:]) - 1
                if 0 <= n < len(node.candidates):
                    old = node.item
                    node.item = node.candidates[n]
                    node.candidates[n] = old
                    print(f"    -> 已切换为候选[{n+1}]")
            else:
                node.confirmed = True
                print(f"    -> 已确认")
        return self.nodes
