#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import os
import sys
import io
import argparse
import json
from datetime import datetime
from typing import List

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8', errors='replace')

from parsers.material_parser import MaterialParser, MaterialItem
from analyzers.node_extractor import NodeExtractor, ExtractedNode
from analyzers.consistency_checker import ConsistencyChecker
from analyzers.meeting_agenda import MeetingAgendaGenerator


class SentimentReviewCLI:
    def __init__(self):
        self.parser: MaterialParser = None
        self.node_extractor: NodeExtractor = None
        self.consistency: ConsistencyChecker = None
        self.agenda_gen: MeetingAgendaGenerator = None
        self.event_id: str = None
        self.output_dir: str = None

    def parse_args(self):
        p = argparse.ArgumentParser(
            description='舆情事件复盘助手 - 快速整理案例初稿',
            formatter_class=argparse.RawDescriptionHelpFormatter,
            epilog='''
使用示例:
  %(prog)s -e CASE001 -k keywords.txt -m ./materials
  %(prog)s -e CASE001 -k keywords.txt -m ./materials --nodes --check --agenda
  %(prog)s -e CASE001 -k keywords.txt -m ./materials -a -o ./output
  %(prog)s -e CASE001 -k keywords.txt -m ./materials --interactive
            '''
        )
        p.add_argument('-e', '--event-id', required=True, help='事件编号，如 CASE20240101')
        p.add_argument('-k', '--keywords', required=True, help='关键词文件路径 (txt/yaml/json)')
        p.add_argument('-m', '--materials', required=True, help='材料目录路径')
        p.add_argument('-o', '--output', default='./output', help='输出目录 (默认: ./output)')
        p.add_argument('--nodes', action='store_true', help='执行关键节点抽取')
        p.add_argument('--check', action='store_true', help='执行口径变化检查')
        p.add_argument('--agenda', action='store_true', help='生成会议提纲')
        p.add_argument('-a', '--all', action='store_true', help='执行所有分析并输出')
        p.add_argument('--interactive', action='store_true', help='启用交互模式(节点人工确认)')
        p.add_argument('--format', choices=['text', 'json', 'markdown'], default='text', help='输出格式 (默认: text)')
        p.add_argument('--no-save', action='store_true', help='不保存文件到磁盘')
        return p.parse_args()

    def print_banner(self):
        print(r'''
   ____           _   _                      _     ____ _           _
  / ___|___ _ __ | |_(_)_ __ ___   ___ _ __ | |_  / ___| |__   ___ | |_
 | |   / _ \ '_ \| __| | '_ ` _ \ / _ \ '_ \| __|| |   | '_ \ / _ \| __|
 | |__|  __/ | | | |_| | | | | | |  __/ | | | |_ | |___| | | | (_) | |_
  \____\___|_| |_|\__|_|_| |_| |_|\___|_| |_|\__| \____|_| |_|\___/ \__|
                         舆情事件复盘助手  v1.0
''')
        print(f"  事件编号: {self.event_id}")
        print(f"  启动时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
        print("=" * 70)

    def step_parse_materials(self, materials_dir: str, keywords_file: str):
        print("\n[步骤 1/4] 解析材料文件...")
        self.parser = MaterialParser(materials_dir, keywords_file, self.event_id)
        items = self.parser.parse()

        if not items:
            print("  [错误] 未解析到任何材料，程序终止")
            sys.exit(1)

        print(f"\n  材料概览 (按发布时间排序前10条):")
        source_map = {
            'official': '官方', 'media': '媒体',
            'customer_service': '客服', 'social': '社交', 'other': '其他'
        }
        for idx, item in enumerate(items[:10], 1):
            pt = item.publish_time.strftime('%Y-%m-%d %H:%M') if item.publish_time else '????-??-?? ??:??'
            stype = source_map.get(item.source_type, item.source_type)
            kw_tag = f" [KWx{item.keyword_score}]" if item.keywords_hits else ""
            print(f"  {idx:>2}. [{pt}] [{stype}] {item.title[:50]}")
            print(f"      来源: {item.source[:40]} | 关键词命中: {','.join(item.keywords_hits[:3])}{kw_tag}")
        if len(items) > 10:
            print(f"      ... 其余 {len(items) - 10} 条省略")

        qr = self.parser.format_quality_report_text()
        print("\n" + qr)
        return items

    def step_extract_nodes(self, interactive: bool = False):
        print("\n[步骤 2/4] 抽取关键节点...")
        self.node_extractor = NodeExtractor(self.parser)
        nodes = self.node_extractor.extract_all()

        if interactive:
            self.node_extractor.interactive_workbench()
        else:
            node_order = ['first_post', 'first_media', 'first_official', 'peak']
            for idx, ntype in enumerate(node_order, 1):
                node = nodes.get(ntype)
                if not node or not node.item:
                    print(f"  [{idx}] {node.node_name if node else ntype}: 未找到")
                    continue
                pt = node.item.publish_time.strftime('%Y-%m-%d %H:%M') if node.item.publish_time else '未知'
                print(f"  [{idx}] {node.node_name} (置信度 {int(node.score*100)}%)")
                print(f"      时间: {pt}")
                print(f"      标题: {node.item.title[:55]}")
                print(f"      来源: {node.item.source}")
                print(f"      依据: {node.reason}")
        return nodes

    def step_check_consistency(self):
        print("\n[步骤 3/4] 检查口径变化...")
        self.consistency = ConsistencyChecker(self.parser)
        self.consistency.run_all()
        report = self.consistency.format_pretty()
        print(report)
        return self.consistency

    def step_generate_agenda(self):
        print("\n[步骤 4/4] 生成复盘会议提纲...")
        if not self.node_extractor:
            self.node_extractor = NodeExtractor(self.parser)
            self.node_extractor.extract_all()
        if not self.consistency:
            self.consistency = ConsistencyChecker(self.parser)
            self.consistency.run_all()

        self.agenda_gen = MeetingAgendaGenerator(self.parser, self.node_extractor, self.consistency)
        agenda = self.agenda_gen.generate_full_agenda()
        agenda_text = self.agenda_gen.format_agenda_text(agenda)
        print("\n" + agenda_text)
        return agenda, agenda_text

    def save_outputs(self, output_dir: str, fmt: str):
        if not os.path.exists(output_dir):
            os.makedirs(output_dir, exist_ok=True)
        base = f"{self.event_id}_{datetime.now().strftime('%Y%m%d_%H%M%S')}"

        results = {}
        if self.parser:
            results['materials'] = [item.to_dict() for item in self.parser.items]
            quality_report = self.parser.generate_quality_report()
            results['import_quality'] = quality_report
            qr_file = os.path.join(output_dir, f"{base}_导入质量报告.txt")
            with open(qr_file, 'w', encoding='utf-8') as f:
                f.write(self.parser.format_quality_report_text())
            print(f"\n[输出] 导入质量报告已保存: {qr_file}")

        if self.node_extractor:
            results['nodes'] = {k: v.to_dict() for k, v in self.node_extractor.nodes.items()}
            results['timeline'] = self.node_extractor.get_timeline_summary()
            for t in results['timeline']:
                if t['time']:
                    t['time'] = t['time'].strftime('%Y-%m-%d %H:%M:%S')
        if self.consistency:
            topic_dict = {}
            for topic, entries in self.consistency.topic_groups.items():
                safe_entries = []
                for e in entries:
                    entry_copy = dict(e)
                    if 'statement_ref' in entry_copy:
                        entry_copy['statement_ref'] = entry_copy['statement_ref'].to_dict()
                    safe_entries.append(entry_copy)
                topic_dict[topic] = safe_entries
            results['consistency'] = {
                'official_statements': [s.to_dict() for s in self.consistency.official_statements],
                'cs_statements': [s.to_dict() for s in self.consistency.cs_statements],
                'media_quotations': [s.to_dict() for s in self.consistency.media_quotations],
                'diffs': [d.to_dict() for d in self.consistency.diffs],
                'topic_groups': topic_dict
            }
        if self.agenda_gen:
            agenda = self.agenda_gen.generate_full_agenda()
            results['agenda'] = agenda
            agenda_text = self.agenda_gen.format_agenda_text(agenda)
            agenda_file = os.path.join(output_dir, f"{base}_会议提纲.txt")
            with open(agenda_file, 'w', encoding='utf-8') as f:
                f.write(agenda_text)
            print(f"[输出] 会议提纲已保存: {agenda_file}")

        if fmt == 'json':
            json_file = os.path.join(output_dir, f"{base}_分析结果.json")
            with open(json_file, 'w', encoding='utf-8') as f:
                json.dump(results, f, ensure_ascii=False, indent=2, default=str)
            print(f"[输出] 结构化结果已保存: {json_file}")

        elif fmt == 'markdown':
            md_file = os.path.join(output_dir, f"{base}_复盘报告.md")
            with open(md_file, 'w', encoding='utf-8') as f:
                f.write(self._to_markdown(results))
            print(f"[输出] Markdown报告已保存: {md_file}")

        if self.consistency:
            consistency_report = self.consistency.format_pretty()
            cs_file = os.path.join(output_dir, f"{base}_口径检查.txt")
            with open(cs_file, 'w', encoding='utf-8') as f:
                f.write(consistency_report)
            print(f"[输出] 口径检查报告已保存: {cs_file}")

        return results

    def _to_markdown(self, results: dict) -> str:
        lines = [f"# 舆情复盘报告 - {self.event_id}\n"]
        lines.append(f"_生成时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}_\n")

        if 'agenda' in results:
            ov = results['agenda']['propagation_overview']
            lines.append("## 一、传播概况\n")
            lines.append(f"- **时间跨度**: {ov['timespan']['start']} → {ov['timespan']['end']} (约 {ov['timespan']['duration_days']} 天)")
            lines.append(f"- **材料总数**: {ov['total_materials']} 条")
            lines.append(f"- **响应速度**: 首发→首次官方回应约 {ov.get('response_delay_hours', 'N/A')} 小时")
            lines.append("\n### 每日材料量\n")
            lines.append("| 日期 | 数量 |")
            lines.append("|------|------|")
            for day, cnt in sorted(ov['by_day'].items()):
                lines.append(f"| {day} | {cnt} |")

            lines.append("\n## 二、关键节点\n")
            lines.append("| 序号 | 节点类型 | 时间 | 来源 | 标题 |")
            lines.append("|------|----------|------|------|------|")
            for idx, n in enumerate(results['agenda']['key_nodes'], 1):
                lines.append(f"| {idx} | {n['name']} | {n['time']} | {n['source']} | {n['title'][:40]} |")

            lines.append("\n## 三、风险点\n")
            for idx, r in enumerate(results['agenda']['risks'], 1):
                lines.append(f"### {idx}. [{r['level']}级] {r['category']}\n")
                lines.append(f"> {r['description']}\n")

            lines.append("\n## 四、回应建议\n")
            for idx, sg in enumerate(results['agenda']['suggestions'], 1):
                lines.append(f"### {idx}. 针对「{sg['for_risk']}」\n")
                for item in sg['items']:
                    lines.append(f"- {item}")
                lines.append("")

            lines.append("\n## 五、待核实清单\n")
            for item in results['agenda']['checklist']:
                lines.append(f"- {item}")

        if 'consistency' in results and results['consistency']['diffs']:
            lines.append("\n## 六、表述差异\n")
            lines.append("| 序号 | 严重度 | 维度 | A表述 | B表述 |")
            lines.append("|------|--------|------|-------|-------|")
            for idx, d in enumerate(results['consistency']['diffs'], 1):
                lines.append(f"| {idx} | {d['severity']} | {d['dimension']} | {d['statement_a'][:40]} | {d['statement_b'][:40]} |")

        return '\n'.join(lines)

    def run(self):
        args = self.parse_args()
        self.event_id = args.event_id
        self.output_dir = args.output

        run_nodes = args.nodes or args.all
        run_check = args.check or args.all
        run_agenda = args.agenda or args.all

        if not (run_nodes or run_check or run_agenda):
            run_nodes = run_check = run_agenda = True

        self.print_banner()
        self.step_parse_materials(args.materials, args.keywords)

        if run_nodes:
            self.step_extract_nodes(interactive=args.interactive)
        if run_check:
            self.step_check_consistency()
        if run_agenda:
            self.step_generate_agenda()

        if not args.no_save:
            self.save_outputs(args.output, args.format)

        print("\n" + "=" * 70)
        print(f"  [完成] 事件 {self.event_id} 复盘分析已完成")
        if not args.no_save:
            print(f"  输出目录: {os.path.abspath(args.output)}")
        print("=" * 70)


def main():
    cli = SentimentReviewCLI()
    cli.run()


if __name__ == '__main__':
    main()
