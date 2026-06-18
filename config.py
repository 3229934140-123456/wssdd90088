#!/usr/bin/env python3
# -*- coding: utf-8 -*-

OFFICIAL_KEYWORDS = [
    '官方微博', '官方微信', '官方公告', '官方声明', '官方通报', '官方回应',
    '通报', '声明', '公告', '回应', '说明', '情况说明', '新闻发布会',
    '官方', '政府', '市委', '市政府', '省委', '省政府', '国务院',
    '卫健委', '公安局', '工商局', '市场监管', '应急管理',
    '公司声明', '企业回应', '公众号'
]

MEDIA_KEYWORDS = [
    '人民日报', '新华社', '央视', '中新社', '光明日报', '环球时报',
    '澎湃新闻', '界面新闻', '财新', '第一财经', '21世纪经济报道',
    '新京报', '南方都市报', '南方周末', '中国青年报',
    '腾讯新闻', '网易新闻', '新浪新闻', '搜狐新闻', '凤凰网',
    '知乎', '抖音', '快手', 'B站',
    '微博热搜', '新闻', '评论', '报道', '记者', '媒体'
]

CUSTOMER_SERVICE_KEYWORDS = [
    '客服回复', '客服回应', '客服表示', '官方客服', '在线客服',
    '热线回应', '电话客服', '售后回应'
]

SOURCE_TYPE_OFFICIAL = 'official'
SOURCE_TYPE_MEDIA = 'media'
SOURCE_TYPE_CS = 'customer_service'
SOURCE_TYPE_SOCIAL = 'social'
SOURCE_TYPE_OTHER = 'other'

NODE_TYPES = {
    'first_post': '疑似首发',
    'first_media': '首次媒体报道',
    'first_official': '首次官方回应',
    'peak': '最高峰讨论'
}

SUPPORTED_FORMATS = ['.txt', '.md', '.json', '.yaml', '.yml']
