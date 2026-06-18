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

    def _format_item_row(self, idx: int, item: MaterialItem, mark: str = ' ') -> str:
        pt = item.publish_time.strftime('%Y-%m-%d %H:%M') if item.publish_time else '????-??-?? ??:??'
        stype_map = {'official': '官方', 'media': '媒体', 'customer_service': '客服', 'social': '社交', 'other': '其他'}
        stype = stype_map.get(item.source_type, item.source_type)
        title = item.title[:50] + ('...' if len(item.title) > 50 else '')
        source = item.source[:25] + ('...' if len(item.source) > 25 else '')
        return f"  {mark}{idx:>3}. [{pt}] [{stype:<4}] {title:<52} | {source}"

    def _print_overview(self):
        node_order = ['first_post', 'first_media', 'first_official', 'peak']
        print("\n" + "=" * 70)
        print("  关键节点工作台 - 总览")
        print("=" * 70)
        print(f"  {'编号':<4} {'节点类型':<12} {'状态':<6} {'置信度':<8} {'时间':<18} {'标题/来源'}")
        print("  " + "-" * 68)
        for i, ntype in enumerate(node_order, 1):
            node = self.nodes.get(ntype)
            if not node:
                continue
            status_icon = '✅' if node.confirmed and node.item else ('❌' if not node.confirmed else '⚠')
            score = f"{int(node.score * 100)}%"
            if node.item and node.item.publish_time:
                pt = node.item.publish_time.strftime('%Y-%m-%d %H:%M')
            else:
                pt = '—'
            title = (node.item.title[:38] + '...') if node.item and len(node.item.title) > 38 else (node.item.title if node.item else '(无匹配)')
            src = f" / {node.item.source[:20]}" if node.item else ''
            print(f"  [{i}]  {node.node_name:<10} {status_icon}   {score:<7} {pt:<18} {title}{src}")
        print("  " + "-" * 68)
        print("  命令说明: [1-4] 进入节点详情 | [a] 全部确认 | [l] 列出全量材料 | [q] 完成并退出")
        print("=" * 70)

    def _print_node_detail(self, node: ExtractedNode, nid: int):
        stype_map = {'official': '官方', 'media': '媒体', 'customer_service': '客服', 'social': '社交', 'other': '其他'}
        print(f"\n{'=' * 70}")
        print(f"  [{nid}] {node.node_name} 详情")
        print(f"{'=' * 70}")
        if node.confirmed and node.item:
            stype = stype_map.get(node.item.source_type, node.item.source_type)
            pt = node.item.publish_time.strftime('%Y-%m-%d %H:%M') if node.item.publish_time else '未知'
            print(f"  当前已选:")
            print(f"    时间:     {pt}")
            print(f"    标题:     {node.item.title}")
            print(f"    来源:     {node.item.source}  [{stype}]")
            print(f"    文件:     {node.item.filename}")
            print(f"    关键词:   {', '.join(node.item.keywords_hits[:8]) or '(无)'}")
            print(f"    置信度:   {int(node.score * 100)}%")
            print(f"    判定依据: {node.reason}")
        elif not node.item:
            print("  ⚠  当前无匹配材料")
        else:
            print("  ❌ 当前节点已剔除")
        print()

        if node.candidates:
            print(f"  候选材料 ({len(node.candidates)} 条):")
            for ci, cand in enumerate(node.candidates, 1):
                stype = stype_map.get(cand.source_type, cand.source_type)
                pt = cand.publish_time.strftime('%m-%d %H:%M') if cand.publish_time else '?'
                title = cand.title[:50] + ('...' if len(cand.title) > 50 else '')
                print(f"    c{ci:>2}. [{pt}] [{stype}] {title}")
                print(f"         来源: {cand.source[:40]}")
        else:
            print("  (无候选材料)")
        print()
        print("  可用操作:")
        print("    [回车] 返回总览")
        print("    [cN] 用候选第N条替换当前（如 c1, c2）")
        print("    [m]  从全部材料中手动指定")
        print("    [x]  剔除该节点（标记为无此节点）")
        print("    [r]  重置为系统自动抽取的结果")

    def _select_manual(self, node: ExtractedNode):
        print(f"\n  -> 从全部 {len(self.items)} 条材料中手动指定:")
        print("     输入关键词过滤（回车显示全部，q 取消）: ", end='')
        try:
            kw = input().strip().lower()
        except EOFError:
            return
        if kw == 'q':
            return
        filtered = []
        if kw:
            for it in self.items:
                if kw in it.title.lower() or kw in it.source.lower() or kw in it.content[:2000].lower():
                    filtered.append(it)
            print(f"     匹配到 {len(filtered)} 条:")
        else:
            filtered = self.items
            print(f"     共 {len(filtered)} 条（最多显示30条）:")

        show_items = filtered[:30]
        for i, it in enumerate(show_items, 1):
            print(self._format_item_row(i, it))

        print("\n     输入序号指定（回车取消）: ", end='')
        try:
            choice = input().strip()
        except EOFError:
            return
        if choice.isdigit():
            n = int(choice) - 1
            if 0 <= n < len(show_items):
                selected = show_items[n]
                if node.item:
                    node.candidates.insert(0, node.item)
                node.item = selected
                node.score = 1.0
                node.confirmed = True
                node.reason = f'人工指定: {selected.source} - {selected.title[:30]}'
                print(f"     -> 已设置为: {selected.title[:50]}")

    def interactive_workbench(self):
        if not self.nodes:
            self.extract_all()
        node_order = ['first_post', 'first_media', 'first_official', 'peak']

        while True:
            self._print_overview()
            try:
                choice = input("  输入命令 > ").strip().lower()
            except EOFError:
                choice = 'q'

            if choice in ('q', 'quit', 'exit', ''):
                print("  -> 节点工作台完成")
                break
            if choice in ('a', 'all'):
                for ntype in node_order:
                    node = self.nodes.get(ntype)
                    if node and node.item:
                        node.confirmed = True
                print("  -> 已确认所有节点")
                break
            if choice in ('l', 'list'):
                print(f"\n  全量材料列表（共 {len(self.items)} 条）:")
                for i, it in enumerate(self.items, 1):
                    print(self._format_item_row(i, it))
                continue
            if choice.isdigit() and 1 <= int(choice) <= 4:
                nid = int(choice)
                ntype = node_order[nid - 1]
                node = self.nodes.get(ntype)
                if not node:
                    continue

                while True:
                    self._print_node_detail(node, nid)
                    try:
                        sub = input("  输入子命令 > ").strip().lower()
                    except EOFError:
                        sub = ''

                    if sub in ('', 'back', 'q'):
                        break
                    if sub.startswith('c') and sub[1:].isdigit():
                        cn = int(sub[1:]) - 1
                        if 0 <= cn < len(node.candidates):
                            old = node.item
                            node.item = node.candidates[cn]
                            node.candidates[cn] = old
                            node.confirmed = True
                            print(f"  -> 已用候选[{cn+1}]替换")
                        continue
                    if sub == 'm':
                        self._select_manual(node)
                        continue
                    if sub == 'x':
                        node.confirmed = False
                        print(f"  -> 已剔除该节点")
                        break
                    if sub == 'r':
                        extract_map = {
                            'first_post': self.extract_first_post,
                            'first_media': self.extract_first_media,
                            'first_official': self.extract_first_official,
                            'peak': self.extract_peak
                        }
                        if ntype in extract_map:
                            extract_map[ntype]()
                            print(f"  -> 已重置为系统自动抽取结果")
                        continue

        for ntype in node_order:
            node = self.nodes.get(ntype)
            if node and node.item and not hasattr(node, 'confirmed'):
                node.confirmed = True

        return self.nodes
