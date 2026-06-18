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
        try:
            with open(filepath, 'r', encoding='utf-8', errors='ignore') as f:
                raw = f.read()
        except Exception as e:
            print(f"[警告] 读取文件失败 {filename}: {e}")
            return None

        data = {}
        front_matter = {}
        body_content = raw

        if ext in ['.md', '.txt']:
            front_matter, body_content = self._parse_front_matter(raw)

        if ext == '.json':
            try:
                data = json.loads(raw)
            except Exception:
                data = {'content': raw}
        elif ext in ['.yaml', '.yml']:
            try:
                data = yaml.safe_load(raw) or {}
                if not isinstance(data, dict):
                    data = {'content': str(data)}
            except Exception:
                data = {'content': raw}
        else:
            data = {'content': body_content}
            data.update(front_matter)

        content = str(data.get('content', data.get('body', data.get('text', body_content))))
        title = str(data.get('title', extract_title(content, filename))).strip()
        title = re.sub(r'^title[:：]\s*', '', title)
        summary = str(data.get('summary', data.get('abstract', extract_summary(content))))
        source = str(data.get('source', data.get('from', data.get('publisher', self._extract_source_from_filename(filename, content))))).strip()
        source = re.sub(r'^source[:：]\s*', '', source)
        publish_time_str = data.get('publish_time', data.get('time', data.get('date', data.get('timestamp', ''))))

        publish_time = None
        if publish_time_str:
            publish_time = parse_datetime(str(publish_time_str), self.default_year)
        if not publish_time:
            publish_time = extract_date_from_content(content, self.default_year)
        if not publish_time:
            publish_time = self._extract_time_from_filename(filename)

        source_type = classify_source(
            source, title, content
        )

        keywords_hits = extract_keywords_hits(content, self.keywords) + extract_keywords_hits(title, self.keywords)
        keywords_hits = list(dict.fromkeys(keywords_hits))
        keyword_score = count_keyword_frequency(content, self.keywords) + count_keyword_frequency(title, self.keywords) * 2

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

