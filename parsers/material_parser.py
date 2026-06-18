#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import os
import re
import json
import yaml
from datetime import datetime
from typing import List, Optional
from dataclasses import dataclass, field, asdict

from config import SUPPORTED_FORMATS
from utils.helpers import (
    parse_datetime, extract_date_from_content, classify_source,
    extract_title, extract_summary, extract_keywords_hits,
    count_keyword_frequency, generate_id
)


@dataclass
class MaterialItem:
    id: str
    filename: str
    filepath: str
    title: str
    summary: str
    content: str
    source: str
    source_type: str
    publish_time: Optional[datetime]
    keywords_hits: List[str] = field(default_factory=list)
    keyword_score: int = 0
    engagement: int = 0

    def to_dict(self) -> dict:
        d = asdict(self)
        if self.publish_time:
            d['publish_time'] = self.publish_time.strftime('%Y-%m-%d %H:%M:%S')
        return d


class MaterialParser:
    def __init__(self, materials_dir: str, keywords_file: str = None, event_id: str = None):
        self.materials_dir = materials_dir
        self.keywords_file = keywords_file
        self.event_id = event_id or 'EVENT-' + datetime.now().strftime('%Y%m%d')
        self.keywords = self._load_keywords()
        self.items: List[MaterialItem] = []
        self.default_year = self._detect_default_year()
        self.quality_issues: List[dict] = []
        self._raw_front_matters: dict = {}

    def _load_keywords(self) -> List[str]:
        if not self.keywords_file or not os.path.exists(self.keywords_file):
            return []
        ext = os.path.splitext(self.keywords_file)[1].lower()
        try:
            with open(self.keywords_file, 'r', encoding='utf-8') as f:
                content = f.read()
            if ext in ['.json']:
                data = json.loads(content)
                if isinstance(data, list):
                    return [str(k).strip() for k in data if str(k).strip()]
                elif isinstance(data, dict) and 'keywords' in data:
                    return [str(k).strip() for k in data['keywords'] if str(k).strip()]
            elif ext in ['.yaml', '.yml']:
                data = yaml.safe_load(content)
                if isinstance(data, list):
                    return [str(k).strip() for k in data if str(k).strip()]
                elif isinstance(data, dict) and 'keywords' in data:
                    return [str(k).strip() for k in data['keywords'] if str(k).strip()]
            lines = [l.strip() for l in content.split('\n') if l.strip()]
            result = []
            for line in lines:
                line = line.strip()
                if line.startswith('#') or line.startswith('-'):
                    line = line.lstrip('#-').strip()
                if line and len(line) >= 2:
                    result.append(line)
            return result
        except Exception as e:
            print(f"[警告] 读取关键词文件失败: {e}")
            return []

    def _detect_default_year(self) -> int:
        if not os.path.exists(self.materials_dir):
            return datetime.now().year
        files = self._list_files()
        for fp in files[:50]:
            try:
                with open(fp, 'r', encoding='utf-8', errors='ignore') as f:
                    content = f.read(2000)
                dt = extract_date_from_content(content)
                if dt:
                    return dt.year
            except Exception:
                continue
        return datetime.now().year

    def _list_files(self) -> List[str]:
        files = []
        if not os.path.exists(self.materials_dir):
            return files
        for root, _, filenames in os.walk(self.materials_dir):
            for fn in filenames:
                ext = os.path.splitext(fn)[1].lower()
                if ext in SUPPORTED_FORMATS:
                    files.append(os.path.join(root, fn))
        files.sort()
        return files

    def _parse_front_matter(self, raw: str):
        fm = {}
        body = raw
        raw_clean = raw.replace('\r\n', '\n')
        if raw_clean.startswith('\ufeff'):
            raw_clean = raw_clean[1:]
        raw_clean = raw_clean.lstrip()
        has_separator = False
        end = -1

        if raw_clean.startswith('---'):
            has_separator = True
            end = raw_clean.find('\n---', 3)
            if end < 0:
                end = raw_clean.find('\n...', 3)

        if has_separator and end > 0:
            fm_text = raw_clean[3:end].strip()
            try:
                parsed = yaml.safe_load(fm_text)
                if isinstance(parsed, dict):
                    fm = parsed
            except Exception:
                pass
            if not fm:
                for line in fm_text.split('\n'):
                    if ':' in line:
                        k, v = line.split(':', 1)
                        k = k.strip()
                        v = v.strip().strip('"').strip("'")
                        if k:
                            fm[k] = v
            sep_end = raw_clean.find('\n', end + 1)
            if sep_end > 0:
                body = raw_clean[sep_end + 1:].lstrip('\n')
            else:
                body = ''
        else:
            lines = raw_clean.split('\n')
            fm_lines = []
            body_start = 0
            for i, line in enumerate(lines[:25]):
                stripped = line.strip()
                if not stripped:
                    if fm_lines:
                        body_start = i + 1
                        break
                    continue
                if re.match(r'^[a-zA-Z_\u4e00-\u9fff][a-zA-Z0-9_\u4e00-\u9fff]*\s*[:：]', stripped):
                    fm_lines.append(stripped)
                else:
                    if fm_lines:
                        body_start = i
                        break
            if fm_lines:
                for line in fm_lines:
                    m = re.match(r'^([a-zA-Z_\u4e00-\u9fff][a-zA-Z0-9_\u4e00-\u9fff]*)\s*[:：]\s*(.*)', line)
                    if m:
                        k = m.group(1).strip()
                        v = m.group(2).strip().strip('"').strip("'")
                        if k:
                            fm[k] = v
                body = '\n'.join(lines[body_start:])
        return fm, body

    def _parse_file(self, filepath: str) -> Optional[MaterialItem]:
        filename = os.path.basename(filepath)
        ext = os.path.splitext(filename)[1].lower()
        rel_path = os.path.relpath(filepath, self.materials_dir) if self.materials_dir in filepath else filename
        issues = []

        try:
            with open(filepath, 'r', encoding='utf-8', errors='ignore') as f:
                raw = f.read()
        except Exception as e:
            issues.append(f'读取失败: {e}')
            self.quality_issues.append({
                'file': rel_path, 'filename': filename,
                'issues': issues, 'level': 'error'
            })
            return None

        data = {}
        front_matter = {}
        body_content = raw

        if ext in ['.md', '.txt']:
            front_matter, body_content = self._parse_front_matter(raw)

        self._raw_front_matters[filename] = front_matter

        if ext == '.json':
            try:
                data = json.loads(raw)
            except Exception:
                data = {'content': raw}
                issues.append('JSON解析失败，按纯文本处理')
        elif ext in ['.yaml', '.yml']:
            try:
                data = yaml.safe_load(raw) or {}
                if not isinstance(data, dict):
                    data = {'content': str(data)}
            except Exception:
                data = {'content': raw}
                issues.append('YAML解析失败，按纯文本处理')
        else:
            data = {'content': body_content}
            data.update(front_matter)

        content = str(data.get('content', data.get('body', data.get('text', body_content))))

        has_explicit_title = 'title' in data or 'title' in front_matter
        title_raw = str(data.get('title', extract_title(content, filename))).strip()
        title = re.sub(r'^title[:：]\s*', '', title_raw)
        if not title or len(title) < 3:
            issues.append('缺标题（仅文件名兜底）')
        elif not has_explicit_title:
            issues.append('缺显式title字段（自动从内容推断）')

        summary = str(data.get('summary', data.get('abstract', extract_summary(content))))

        has_explicit_source = 'source' in data or 'from' in data or 'publisher' in data or 'source' in front_matter
        source_raw = str(data.get('source', data.get('from', data.get('publisher', self._extract_source_from_filename(filename, content))))).strip()
        source = re.sub(r'^source[:：]\s*', '', source_raw)
        if not source or source == '未知来源' or len(source) < 2:
            issues.append('缺来源')
        elif not has_explicit_source:
            issues.append('缺显式source字段（从文件名推断）')

        publish_time_str = data.get('publish_time', data.get('time', data.get('date', data.get('timestamp', ''))))
        has_explicit_time = bool(publish_time_str)

        publish_time = None
        time_source = '未识别'
        if publish_time_str:
            publish_time = parse_datetime(str(publish_time_str), self.default_year)
            if publish_time:
                time_source = 'front_matter'
        if not publish_time:
            publish_time = extract_date_from_content(content, self.default_year)
            if publish_time:
                time_source = '正文推断'
                issues.append('时间从正文推断，建议补充publish_time字段')
        if not publish_time:
            publish_time = self._extract_time_from_filename(filename)
            if publish_time:
                time_source = '文件名推断'
                issues.append('时间从文件名推断，精度可能不足')

        if not publish_time:
            issues.append('时间无法识别，将排在时间线末尾')
            time_source = '无法识别'

        if publish_time:
            now = datetime.now()
            if publish_time.year < 2000 or publish_time > now:
                issues.append(f'时间异常: {publish_time.strftime("%Y-%m-%d")}，请核对')

        source_type = classify_source(source, title, content)

        keywords_hits = extract_keywords_hits(content, self.keywords) + extract_keywords_hits(title, self.keywords)
        keywords_hits = list(dict.fromkeys(keywords_hits))
        keyword_score = count_keyword_frequency(content, self.keywords) + count_keyword_frequency(title, self.keywords) * 2

        if not keywords_hits:
            issues.append('未命中任何关键词，可能与事件关联度低')

        engagement = int(data.get('views', data.get('read', data.get('engagement', data.get('likes', 0)))) or 0)

        item = MaterialItem(
            id=generate_id(filepath, title, publish_time.isoformat() if publish_time else ''),
            filename=filename,
            filepath=filepath,
            title=title[:150],
            summary=summary[:500],
            content=content,
            source=source[:80],
            source_type=source_type,
            publish_time=publish_time,
            keywords_hits=keywords_hits,
            keyword_score=keyword_score,
            engagement=engagement
        )

        level = 'error' if any(k in ''.join(issues) for k in ['无法识别', '读取失败']) else ('warning' if issues else 'ok')
        if issues or level != 'ok':
            self.quality_issues.append({
                'file': rel_path,
                'filename': filename,
                'filepath': filepath,
                'title': title[:60],
                'source': source[:40],
                'publish_time': publish_time.strftime('%Y-%m-%d %H:%M') if publish_time else '未知',
                'time_source': time_source,
                'source_type': source_type,
                'keyword_score': keyword_score,
                'issues': issues,
                'level': level
            })

        return item

    def _extract_source_from_filename(self, filename: str, content: str) -> str:
        name = os.path.splitext(filename)[0]
        parts = name.replace('_', '-').replace(' ', '-').split('-')
        for p in parts:
            if p and len(p) >= 2 and not re.match(r'^\d{4}|\d{1,2}$', p):
                return p
        return '未知来源'

    def _extract_time_from_filename(self, filename: str) -> Optional[datetime]:
        return parse_datetime(filename, self.default_year)

    def parse(self) -> List[MaterialItem]:
        files = self._list_files()
        print(f"[信息] 发现 {len(files)} 个材料文件，关键词 {len(self.keywords)} 个")
        for fp in files:
            item = self._parse_file(fp)
            if item:
                self.items.append(item)
        self.items.sort(key=lambda x: (x.publish_time or datetime.max))
        print(f"[信息] 成功解析 {len(self.items)} 条材料")
        return self.items

    def get_sorted_by_time(self) -> List[MaterialItem]:
        return sorted(self.items, key=lambda x: (x.publish_time or datetime.max))

    def get_sorted_by_engagement(self) -> List[MaterialItem]:
        return sorted(self.items, key=lambda x: (x.engagement + x.keyword_score * 100), reverse=True)

    def generate_quality_report(self) -> dict:
        total = len(self._list_files())
        parsed = len(self.items)
        errors = [q for q in self.quality_issues if q['level'] == 'error']
        warnings = [q for q in self.quality_issues if q['level'] == 'warning']
        ok_count = parsed - len(errors) - len(warnings)

        missing_title = [q for q in self.quality_issues if any('缺标题' in i or '缺显式title' in i for i in q['issues'])]
        missing_source = [q for q in self.quality_issues if any('缺来源' in i or '缺显式source' in i for i in q['issues'])]
        missing_time = [q for q in self.quality_issues if any('时间无法识别' in i for i in q['issues'])]
        inferred_time = [q for q in self.quality_issues if any('正文推断' in i or '文件名推断' in i for i in q['issues'])]
        abnormal_time = [q for q in self.quality_issues if any('时间异常' in i for i in q['issues'])]
        no_keyword = [q for q in self.quality_issues if any('未命中任何关键词' in i for i in q['issues'])]

        return {
            'summary': {
                'total_files': total,
                'parsed_ok': parsed,
                'error_count': len(errors),
                'warning_count': len(warnings),
                'clean_count': max(ok_count, 0),
                'quality_score': round(max(parsed - len(errors) - len(warnings) * 0.5, 0) / max(parsed, 1) * 100, 1)
            },
            'breakdown': {
                'missing_title_or_inferred': missing_title,
                'missing_source_or_inferred': missing_source,
                'missing_time': missing_time,
                'inferred_time': inferred_time,
                'abnormal_time': abnormal_time,
                'no_keyword_hit': no_keyword
            },
            'all_issues': self.quality_issues
        }

    def format_quality_report_text(self) -> str:
        report = self.generate_quality_report()
        s = report['summary']
        lines = []
        lines.append("=" * 70)
        lines.append(f"  材料导入质量报告  (得分: {s['quality_score']}/100)")
        lines.append("=" * 70)
        lines.append(f"  总文件数: {s['total_files']}    成功解析: {s['parsed_ok']}")
        lines.append(f"  完美质量: {s['clean_count']}    警告: {s['warning_count']}    错误: {s['error_count']}")
        lines.append("-" * 70)

        b = report['breakdown']
        sections = [
            ('[T] 缺标题或自动推断', b['missing_title_or_inferred']),
            ('[S] 缺来源或自动推断', b['missing_source_or_inferred']),
            ('[t] 时间无法识别', b['missing_time']),
            ('[~] 时间由正文/文件名推断', b['inferred_time']),
            ('[!] 时间异常(超出合理范围)', b['abnormal_time']),
            ('[K] 未命中任何关键词', b['no_keyword_hit'])
        ]
        any_issue = False
        for label, items in sections:
            if items:
                any_issue = True
                lines.append(f"\n  {label} ({len(items)} 条):")
                for q in items[:30]:
                    tag = 'E' if q['level'] == 'error' else 'W'
                    lines.append(f"    [{tag}] {q['file']}")
                    for issue in q['issues'][:3]:
                        lines.append(f"        - {issue}")
                    lines.append(f"        -> 标题:{q['title'][:40]} | 来源:{q['source'][:30]} | 时间:{q['publish_time']}({q['time_source']})")
        if not any_issue:
            lines.append("\n  ✅ 所有材料字段完整，无需人工补齐")

        if len(report['all_issues']) > 30:
            lines.append(f"\n  ... 其余 {len(report['all_issues']) - 30} 条问题已省略，可查看结构化JSON报告")
        lines.append("\n" + "=" * 70)
        return '\n'.join(lines)

