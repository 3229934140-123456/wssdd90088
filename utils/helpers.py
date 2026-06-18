#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import re
from datetime import datetime
from dateutil import parser as date_parser
from typing import Optional, Tuple
import hashlib

from config import (
    OFFICIAL_KEYWORDS, MEDIA_KEYWORDS, CUSTOMER_SERVICE_KEYWORDS,
    SOCIAL_MEDIA_GENERIC,
    SOURCE_TYPE_OFFICIAL, SOURCE_TYPE_MEDIA, SOURCE_TYPE_CS,
    SOURCE_TYPE_SOCIAL, SOURCE_TYPE_OTHER
)

CS_KEYWORDS_SORTED = sorted(CUSTOMER_SERVICE_KEYWORDS, key=len, reverse=True)
OFFICIAL_KEYWORDS_SORTED = sorted(OFFICIAL_KEYWORDS, key=len, reverse=True)
MEDIA_KEYWORDS_SORTED = sorted(MEDIA_KEYWORDS, key=len, reverse=True)

DATE_PATTERNS = [
    r'(\d{4}[-/年]\d{1,2}[-/月]\d{1,2}[日\s]*\d{0,2}[:：]?\d{0,2}[:：]?\d{0,2})',
    r'(\d{1,2}[-/月]\d{1,2}[日\s]*\d{0,2}[:：]?\d{0,2})',
    r'(\d{4}年\d{1,2}月\d{1,2}日)',
    r'(\d{4}\.\d{1,2}\.\d{1,2})',
]


def parse_datetime(text: str, default_year: int = None) -> Optional[datetime]:
    if not text:
        return None
    text = text.strip()
    for pattern in DATE_PATTERNS:
        match = re.search(pattern, text)
        if match:
            date_str = match.group(1)
            try:
                dt = date_parser.parse(date_str, fuzzy=True)
                if default_year and dt.year == datetime.now().year and not re.search(r'\d{4}', date_str):
                    dt = dt.replace(year=default_year)
                return dt
            except (ValueError, OverflowError):
                continue
    return None


def extract_date_from_content(content: str, default_year: int = None) -> Optional[datetime]:
    lines = content.split('\n')[:20]
    for line in lines:
        dt = parse_datetime(line, default_year)
        if dt:
            return dt
    return None


def classify_source(source: str, title: str = '', content: str = '') -> str:
    source_only = source.strip()

    for kw in CS_KEYWORDS_SORTED:
        if kw in source_only:
            return SOURCE_TYPE_CS

    for kw in OFFICIAL_KEYWORDS_SORTED:
        if kw in source_only:
            return SOURCE_TYPE_OFFICIAL

    for kw in MEDIA_KEYWORDS_SORTED:
        if kw in source_only:
            return SOURCE_TYPE_MEDIA

    for s in SOCIAL_MEDIA_GENERIC:
        if s in source.lower():
            is_official_social = any(okw in source_only for okw in ['官方', '公司', '企业', '集团', '政务', '认证'])
            if is_official_social:
                return SOURCE_TYPE_OFFICIAL
            return SOURCE_TYPE_SOCIAL

    combined = f"{title} {content[:300]}"

    for kw in CS_KEYWORDS_SORTED:
        if kw in combined:
            return SOURCE_TYPE_CS

    for kw in OFFICIAL_KEYWORDS_SORTED:
        if kw in combined:
            return SOURCE_TYPE_OFFICIAL

    for kw in MEDIA_KEYWORDS_SORTED:
        if kw in combined:
            return SOURCE_TYPE_MEDIA

    return SOURCE_TYPE_OTHER


def extract_title(content: str, filename: str) -> str:
    lines = content.strip().split('\n')
    for line in lines[:10]:
        line = line.strip()
        if line and len(line) > 4 and not line.startswith('#') and not re.match(r'^\d{4}[-/年]', line):
            return line[:100]
    return filename.replace('.md', '').replace('.txt', '').replace('.json', '').replace('.yaml', '').replace('.yml', '')


def extract_summary(content: str, max_len: int = 200) -> str:
    lines = [l.strip() for l in content.split('\n') if l.strip()]
    meaningful_lines = []
    for line in lines:
        if len(line) < 6:
            continue
        if re.match(r'^#{1,6}\s+', line):
            continue
        if re.match(r'^\d{4}[-/年]', line):
            continue
        meaningful_lines.append(line)
        if len(''.join(meaningful_lines)) >= max_len:
            break
    summary = ' '.join(meaningful_lines)[:max_len]
    return summary if summary else content[:max_len]


def extract_keywords_hits(content: str, keywords: list) -> list:
    hits = []
    if not keywords:
        return hits
    content_lower = content.lower()
    for kw in keywords:
        if kw.lower() in content_lower:
            hits.append(kw)
    return hits


def count_keyword_frequency(content: str, keywords: list) -> int:
    if not keywords:
        return 0
    content_lower = content.lower()
    count = 0
    for kw in keywords:
        count += content_lower.count(kw.lower())
    return count


def generate_id(*parts: str) -> str:
    raw = '|'.join(parts)
    return hashlib.md5(raw.encode('utf-8')).hexdigest()[:10]


def split_sentences(text: str) -> list:
    text = text.strip()
    if not text:
        return []
    sentences = re.split(r'[。！？!?\n；;]+', text)
    return [s.strip() for s in sentences if s.strip()]


def text_similarity(text1: str, text2: str) -> float:
    s1 = set(text1)
    s2 = set(text2)
    if not s1 or not s2:
        return 0.0
    intersection = len(s1 & s2)
    union = len(s1 | s2)
    return intersection / union if union > 0 else 0.0
