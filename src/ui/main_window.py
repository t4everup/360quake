"""
Main window for the Quake Query tool.
"""
import os
import sys
import re
import json
import time
import base64
import concurrent.futures
import threading
from urllib.parse import urlsplit
from collections import Counter, defaultdict
from typing import Dict, Any, Optional, List, Tuple

import requests

from PySide6.QtWidgets import (QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
                           QLabel, QLineEdit, QPushButton,
                           QComboBox, QSpinBox, QMessageBox, QFileDialog,
                           QInputDialog, QTabWidget, QTableWidget, QTableWidgetItem,
                           QCheckBox, QFrame, QMenu, QDialog, QToolTip,
                           QSizePolicy, QProgressBar, QGridLayout, QApplication,
                           QTreeWidget, QTreeWidgetItem, QHeaderView, QSplitter,
                           QScrollArea)
from PySide6.QtCore import Qt, QThread, Signal, QTimer, QByteArray
from PySide6.QtGui import QFont, QAction, QColor, QBrush, QIcon, QPixmap, QFontMetrics, QCursor

# 屏蔽libpng警告
os.environ['QT_LOGGING_RULES'] = '*.debug=false;qt.qpa.*=false'

from ..core.query_manager import QueryManager
from ..core.export_manager import ExportManager
from ..config.settings import settings
from ..utils.logger import logger
from .theme import get_theme, build_qss, Theme

# 表格字段中文表头（贴近 Quake 官网结果表）
FIELD_LABELS = {
    'ip': 'IP',
    'port': '端口',
    'domain': '域名',
    'hostname': '主机名',
    'service.http.title': '标题',
    'service.name': '服务',
    'service.http.host': 'Host',
    'location.country_cn': '国家',
    'location.province_cn': '省份',
    'location.city_cn': '城市',
    'time': '测绘时间',
    'org': '组织',
}

DEFAULT_EXPORT_FIELDS = [
    'ip', 'port', 'domain', 'service.http.title', 'service.name',
    'location.country_cn', 'location.province_cn', 'location.city_cn', 'time'
]

# 网页接口最多允许查询前 10000 条数据
MAX_EXPORT_RESULTS = 10000


class DepthLimitError(ValueError):
    """接口返回超出最大可见深度（如网页查询最多允许 10000 条）"""


def is_depth_limit_error(message: str) -> bool:
    text = str(message or '')
    lower = text.lower()
    return (
        ('10000' in text and any(w in text for w in ('最大', '允许', '超过', '上限', '深度')))
        or 'q2001' in lower
        or 'max_result_window' in lower
    )


# 左侧筛选栏分类定义（顺序与 Quake 官网左侧筛选栏对齐，新增 ICON 分类）
FACET_SPECS = [
    {'key': 'favicon', 'title': 'ICON', 'query_field': 'favicon', 'expanded': True},
    {'key': 'port', 'title': '端口', 'query_field': 'port', 'expanded': True},
    {'key': 'service_and_version', 'title': '服务协议', 'query_field': 'service', 'expanded': True},
    {'key': 'os', 'title': '操作系统', 'query_field': 'os', 'expanded': True},
    {'key': 'country', 'title': '国家', 'query_field': 'country', 'expanded': True},
    {'key': 'province', 'title': '省份', 'query_field': 'province', 'expanded': False},
    {'key': 'city', 'title': '城市', 'query_field': 'city', 'expanded': False},
    {'key': 'isp', 'title': '运营商', 'query_field': 'isp', 'expanded': False},
    {'key': 'asn', 'title': '自治域编号', 'query_field': 'asn', 'expanded': False},
    {'key': 'org', 'title': '自治域名称', 'query_field': 'org', 'expanded': False},
    {'key': 'server', 'title': '网站服务器', 'query_field': 'server', 'expanded': False},
    {'key': 'title', 'title': '网站标题', 'query_field': 'title', 'expanded': False},
    {'key': 'app_and_version', 'title': '应用', 'query_field': 'app', 'expanded': False},
    {'key': 'catalog', 'title': '类别', 'query_field': 'catalog', 'expanded': False},
    {'key': 'type', 'title': '类型', 'query_field': 'type', 'expanded': False},
    {'key': 'level', 'title': '层级', 'query_field': 'level', 'expanded': False},
    {'key': 'vendor', 'title': '厂商', 'query_field': 'vendor', 'expanded': False},
]

# 本地统计回退时各分类对应的查询字段
# 语法提示示例分组（对齐 Quake 官网 SearchSyntax，并补充逻辑组合用例）
SYNTAX_HINT_GROUPS = [
    {
        'title': '基础字段',
        'items': [
            ('搜 IP / 网段', 'ip:""', 'ip: "1.1.1.1" 或 ip: "1.1.1.0/24"'),
            ('搜端口', 'port:""', 'port: "443"'),
            ('搜域名', 'domain:""', 'domain: "example.com"'),
            ('搜服务', 'service:""', 'service: "http"'),
            ('搜端口响应', 'response:""', 'response: "login"'),
            ('搜产品 / 应用', 'app:""', 'app: "nginx"'),
            ('搜网站标题', 'title:""', 'title: "后台登录"'),
            ('搜网站服务器', 'server:""', 'server: "nginx"'),
            ('搜响应头', 'header:""', 'header: "Server: nginx"'),
            ('搜响应体', 'body:""', 'body: "password"'),
            ('搜传输协议', 'transport:""', 'transport: "tcp"'),
            ('搜网站图标', 'favicon:""', 'favicon: "-123456789"'),
        ],
    },
    {
        'title': '证书与组织',
        'items': [
            ('搜证书', 'cert:""', 'cert: "*.example.com"'),
            ('搜应用类型', 'type:""', 'type: "Web"'),
            ('搜应用层级', 'level:""', 'level: "A"'),
            ('搜应用类别', 'catalog:""', 'catalog: "Web"'),
            ('搜厂商', 'vendor:""', 'vendor: "F5"'),
            ('搜自治域号码', 'asn:""', 'asn: "4134"'),
            ('搜自治域归属组织', 'org:""', 'org: "Chinanet"'),
            ('搜运营商', 'isp:""', 'isp: "China Telecom"'),
            ('搜操作系统', 'os:""', 'os: "Linux"'),
            ('搜 ICP 备案号', 'icp:""', 'icp: "京ICP证030173号"'),
        ],
    },
    {
        'title': '地理位置',
        'items': [
            ('搜国家（中文）', 'country_cn:""', 'country_cn: "中国"'),
            ('搜国家（英文 / 代码）', 'country:""', 'country: "CN"'),
            ('搜省份（中文）', 'province_cn:""', 'province_cn: "北京"'),
            ('搜省份（英文）', 'province:""', 'province: "Beijing"'),
            ('搜城市（中文）', 'city_cn:""', 'city_cn: "上海"'),
            ('搜城市（英文）', 'city:""', 'city: "Shanghai"'),
        ],
    },
    {
        'title': '逻辑与组合',
        'items': [
            ('AND 组合条件', 'service: "http" AND country: "CN"', None),
            ('OR 组合条件', '(ip: "1.1.1.1" OR domain: "example.com") AND service: "http"', None),
            ('NOT 排除条件', 'port: "3389" AND NOT country: "CN"', None),
            ('括号控制优先级', '(port: "80" OR port: "443") AND service: "http"', None),
            ('C 段网段查询', 'ip: "1.1.1.0/24" AND port: "443"', None),
            ('裸关键词（默认按域名）', 'example.com', None),
            ('按时间查询', 'time: "2026-12-01"', None),
            ('排除 HTTPS 端口', 'service: "http" AND NOT port: "443"', None),
        ],
    },
]

LOCAL_QUERY_FIELDS = {
    'favicon': 'favicon',
    'port': 'port',
    'service_and_version': 'service',
    'os': 'os',
    'country': 'country_cn',
    'province': 'province_cn',
    'city': 'city_cn',
    'isp': 'isp',
    'asn': 'asn',
    'org': 'org',
    'server': 'server',
    'title': 'title',
    'app_and_version': 'app',
    'catalog': 'catalog',
    'type': 'type',
    'level': 'level',
    'vendor': 'vendor',
}


def make_condition(field: str, value: str) -> str:
    """构造 Quake 查询条件，转义双引号与反斜杠"""
    escaped = str(value).replace('\\', '\\\\').replace('"', '\\"')
    return f'{field}: "{escaped}"'


def extract_favicon(item: Dict[str, Any]) -> Tuple[str, Optional[str], Optional[str]]:
    """提取结果中的 favicon hash、base64 数据与图片 URL"""
    service = item.get('service') if isinstance(item.get('service'), dict) else {}
    http = service.get('http') if isinstance(service.get('http'), dict) else {}
    favicon = http.get('favicon') if isinstance(http.get('favicon'), dict) else {}
    if not favicon:
        favicon = service.get('favicon') if isinstance(service.get('favicon'), dict) else {}
    if not favicon:
        favicon = item.get('favicon') if isinstance(item.get('favicon'), dict) else {}

    fav_hash = favicon.get('hash')
    if not fav_hash:
        return '', None, None

    data = favicon.get('data') if isinstance(favicon.get('data'), str) else None
    url = favicon.get('s3_url') or favicon.get('url')
    if isinstance(data, str) and data.strip().lower().startswith(('http://', 'https://')):
        url = url or data.strip()
        data = None
    if not isinstance(url, str) or not url.strip():
        url = None
    else:
        url = url.strip()
    if isinstance(data, str):
        data = data.strip() or None
    return str(fav_hash), data, url


def get_export_fields() -> List[str]:
    """读取导出/表格字段列表，缺失时回退默认字段"""
    fields = settings.get('export.fields', DEFAULT_EXPORT_FIELDS)
    if not isinstance(fields, list) or not fields:
        return list(DEFAULT_EXPORT_FIELDS)
    return list(fields)


def get_field_value(item: Dict[str, Any], field: str) -> Any:
    """按点分字段路径从结果项中取值"""
    value: Any = item
    for part in field.split('.'):
        if isinstance(value, dict):
            value = value.get(part, '')
        else:
            return ''
    return value


class StyledWidget(QFrame):
    """卡片式容器，样式由 theme.py 的全局 QSS 的 StyledWidget 选择器统一控制"""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFrameShape(QFrame.Shape.StyledPanel)


class FacetItemButton(QPushButton):
    """左侧筛选栏的一行选项：名称 + 数量（ICON 分类带 favicon 图片）"""
    def __init__(self, text: str, count: int, condition: str,
                 icon: Optional[QIcon] = None, indent: int = 0,
                 show_icon_slot: bool = False, parent=None):
        super().__init__(parent)
        self.condition = condition
        self.setObjectName("facetItemButton")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumHeight(28)
        self.setToolTip(f"{text}  ({count:,})")

        layout = QHBoxLayout(self)
        layout.setContentsMargins(6 + indent, 2, 6, 2)
        layout.setSpacing(6)

        self.icon_label: Optional[QLabel] = None
        if show_icon_slot or (icon is not None and not icon.isNull()):
            self.icon_label = QLabel()
            self.icon_label.setFixedSize(16, 16)
            if icon is not None and not icon.isNull():
                self.icon_label.setPixmap(icon.pixmap(16, 16))
            layout.addWidget(self.icon_label)

        label = QLabel()
        label.setObjectName("facetItemLabel")
        metrics = QFontMetrics(label.font())
        label.setText(metrics.elidedText(str(text), Qt.TextElideMode.ElideRight, 125))
        label.setToolTip(str(text))
        count_label = QLabel(f"{count:,}")
        count_label.setObjectName("facetCountLabel")
        count_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        count_label.setMinimumWidth(38)
        layout.addWidget(label, 1)
        layout.addWidget(count_label)

    def set_icon(self, icon: QIcon):
        """异步加载完成后更新 favicon 图片"""
        if icon is None or icon.isNull():
            return
        if self.icon_label is None:
            return
        self.icon_label.setPixmap(icon.pixmap(16, 16))


class FacetSection(QWidget):
    """左侧筛选栏的可折叠分类（端口 / 服务协议 / 操作系统 / 国家 / ICON 等）"""
    filterRequested = Signal(str)

    def __init__(self, title: str, items: List[Dict[str, Any]],
                 expanded: bool = False, parent=None, source_note: str = ''):
        super().__init__(parent)
        self.title = title
        self.expanded = False
        self.source_note = source_note

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 2)
        layout.setSpacing(0)

        self.header_button = QPushButton()
        self.header_button.setObjectName("facetHeader")
        self.header_button.setCursor(Qt.CursorShape.PointingHandCursor)
        if source_note:
            self.header_button.setToolTip(source_note)
        self.header_button.clicked.connect(self.toggle)
        layout.addWidget(self.header_button)

        self.body = QWidget()
        body_layout = QVBoxLayout(self.body)
        body_layout.setContentsMargins(0, 0, 0, 2)
        body_layout.setSpacing(1)

        self.item_buttons: List[Tuple[str, FacetItemButton]] = []
        for item in items:
            btn = FacetItemButton(
                item['key'], int(item.get('doc_count', 0)), item['condition'],
                icon=item.get('icon'), show_icon_slot=bool(item.get('icon_slot')),
            )
            btn.clicked.connect(lambda checked=False, c=item['condition']: self.filterRequested.emit(c))
            body_layout.addWidget(btn)
            self.item_buttons.append((str(item['key']), btn))

            for child in item.get('children', []) or []:
                child_btn = FacetItemButton(
                    child['key'], int(child.get('doc_count', 0)),
                    child['condition'], indent=16,
                )
                child_btn.clicked.connect(
                    lambda checked=False, c=child['condition']: self.filterRequested.emit(c)
                )
                body_layout.addWidget(child_btn)

        layout.addWidget(self.body)
        self.set_expanded(expanded)

    def set_expanded(self, expanded: bool):
        self.expanded = bool(expanded)
        self.body.setVisible(self.expanded)
        arrow = '▾ ' if self.expanded else '▸ '
        self.header_button.setText(arrow + self.title)

    def toggle(self, checked: bool = False):
        self.set_expanded(not self.expanded)


class AuthDialog(QDialog):
    """认证设置对话框：支持 Cookie 与 API Key（X-QuakeToken）"""
    def __init__(self, mode: str = 'cookie', cookie: str = '',
                 api_key: str = '', remember: bool = True,
                 proxy_enabled: bool = False, proxy_url: str = '', parent=None):
        super().__init__(parent)
        self.setWindowTitle("认证设置与网络代理")
        self.setMinimumWidth(620)
        self._setup_ui(mode, cookie, api_key, remember, proxy_enabled, proxy_url)

    def _setup_ui(self, mode: str, cookie: str, api_key: str, remember: bool,
                  proxy_enabled: bool, proxy_url: str):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)

        title = QLabel("认证设置")
        title.setObjectName("dialogTitle")
        layout.addWidget(title)

        desc = QLabel(
            "支持单独使用 Cookie、单独使用 API Key，或 API Key + Cookie 双通道；"
            "双通道时 API Key 查询结果用于表格，Cookie 只用于网页端 ICON 和左侧聚合。"
            "认证信息仅保存在本地 config.json。"
        )
        desc.setObjectName("mutedLabel")
        desc.setWordWrap(True)
        layout.addWidget(desc)

        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(10)
        grid.setColumnStretch(1, 1)

        mode_label = QLabel("认证方式:")
        mode_label.setObjectName("fieldLabel")
        self.mode_combo = QComboBox()
        self.mode_combo.addItems(["Cookie", "API Key"])
        self.mode_combo.setMinimumHeight(34)
        self.mode_combo.setCurrentIndex(1 if mode == 'api_key' else 0)
        self.mode_combo.currentIndexChanged.connect(self._on_mode_changed)
        grid.addWidget(mode_label, 0, 0)
        grid.addWidget(self.mode_combo, 0, 1)

        self.cookie_label = QLabel("Cookie:")
        self.cookie_label.setObjectName("fieldLabel")
        self.cookie_input = QLineEdit(cookie)
        self.cookie_input.setPlaceholderText("从浏览器请求头复制 Cookie 字段的值")
        self.cookie_input.setMinimumHeight(34)
        grid.addWidget(self.cookie_label, 1, 0)
        grid.addWidget(self.cookie_input, 1, 1)

        self.api_key_label = QLabel("API Key:")
        self.api_key_label.setObjectName("fieldLabel")
        self.api_key_input = QLineEdit(api_key)
        self.api_key_input.setPlaceholderText("在 Quake 个人中心 → API 管理获取")
        self.api_key_input.setEchoMode(QLineEdit.EchoMode.PasswordEchoOnEdit)
        self.api_key_input.setMinimumHeight(34)
        grid.addWidget(self.api_key_label, 2, 0)
        grid.addWidget(self.api_key_input, 2, 1)
        layout.addLayout(grid)

        self.proxy_checkbox = QCheckBox("启用 HTTP/HTTPS 代理")
        self.proxy_checkbox.setObjectName("accentText")
        self.proxy_checkbox.setChecked(proxy_enabled)
        layout.addWidget(self.proxy_checkbox)

        proxy_row = QHBoxLayout()
        proxy_label = QLabel("代理地址:")
        proxy_label.setObjectName("fieldLabel")
        self.proxy_input = QLineEdit(proxy_url)
        self.proxy_input.setPlaceholderText("例如 http://127.0.0.1:7890")
        self.proxy_input.setMinimumHeight(34)
        proxy_row.addWidget(proxy_label)
        proxy_row.addWidget(self.proxy_input, 1)
        layout.addLayout(proxy_row)

        proxy_hint = QLabel(
            "支持 HTTP 代理，例如 http://127.0.0.1:7890；"
            "如需账号密码，可填写 http://用户名:密码@主机:端口。"
        )
        proxy_hint.setObjectName("mutedLabel")
        proxy_hint.setWordWrap(True)
        layout.addWidget(proxy_hint)

        hint = QLabel(
            "API Key + Cookie 模式：主查询和导出使用 API Key；Cookie 仅请求网页端"
            " ICON、左侧分类和独立 IP 聚合，不替换 API Key 返回的结果。"
        )
        hint.setObjectName("hintLabel")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        self.remember_checkbox = QCheckBox("记住认证信息（包含 Cookie / API Key）")
        self.remember_checkbox.setObjectName("accentText")
        self.remember_checkbox.setChecked(remember)
        layout.addWidget(self.remember_checkbox)

        buttons = QHBoxLayout()
        buttons.addStretch()
        cancel_button = QPushButton("取消")
        cancel_button.setMinimumWidth(88)
        cancel_button.setMinimumHeight(32)
        cancel_button.clicked.connect(self.reject)
        save_button = QPushButton("保存")
        save_button.setObjectName("primaryButton")
        save_button.setMinimumWidth(88)
        save_button.setMinimumHeight(32)
        save_button.clicked.connect(self.accept)
        buttons.addWidget(cancel_button)
        buttons.addWidget(save_button)
        layout.addLayout(buttons)

        self._on_mode_changed(self.mode_combo.currentIndex())

    def _on_mode_changed(self, index: int):
        is_cookie = (index == 0)
        # API Key 模式也显示 Cookie，作为网页聚合的辅助认证
        self.cookie_label.setText("Cookie:" if is_cookie else "辅助 Cookie（可选）:")
        self.cookie_input.setVisible(True)
        self.cookie_label.setVisible(True)
        self.api_key_label.setVisible(not is_cookie)
        self.api_key_input.setVisible(not is_cookie)

    def get_values(self) -> Dict[str, Any]:
        return {
            'mode': 'api_key' if self.mode_combo.currentIndex() == 1 else 'cookie',
            'cookie': self.cookie_input.text().strip(),
            'api_key': self.api_key_input.text().strip(),
            'remember': self.remember_checkbox.isChecked(),
            'proxy_enabled': self.proxy_checkbox.isChecked(),
            'proxy_url': self.proxy_input.text().strip(),
        }


class SyntaxExampleButton(QFrame):
    """语法提示中的一个示例卡片：点击后触发模板选择"""
    clicked = Signal()

    def __init__(self, desc: str, template: str, example: Optional[str] = None, parent=None):
        super().__init__(parent)
        self.template = template
        self.setObjectName("syntaxCard")
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        self.setToolTip(f"示例：{example}" if example else f"点击插入：{template}")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(6)

        desc_label = QLabel(desc)
        desc_label.setObjectName("syntaxDesc")
        layout.addWidget(desc_label)

        # 使用独立的背景框容器，避免 QLabel 样式 padding 导致文字被裁剪
        self.code_box = QFrame()
        self.code_box.setObjectName("syntaxCodeBox")
        self.code_box.setFrameShape(QFrame.Shape.NoFrame)
        self.code_box.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        code_layout = QVBoxLayout(self.code_box)
        code_layout.setContentsMargins(8, 5, 8, 5)
        code_layout.setSpacing(0)

        self.code_label = QLabel(template)
        self.code_label.setObjectName("syntaxCode")
        self.code_label.setWordWrap(True)
        self.code_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        code_layout.addWidget(self.code_label)
        layout.addWidget(self.code_box)

        if example:
            example_label = QLabel(f"示例：{example}")
            example_label.setObjectName("syntaxExample")
            example_label.setWordWrap(True)
            layout.addWidget(example_label)

    def mouseReleaseEvent(self, event):
        if (event.button() == Qt.MouseButton.LeftButton
                and self.rect().contains(event.position().toPoint())):
            self.clicked.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.clicked.emit()
            event.accept()
            return
        super().keyPressEvent(event)


class SyntaxHintDialog(QDialog):
    """语法提示弹窗：按分类展示常用查询语法与用例，点击示例直接插入"""
    exampleSelected = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("语法提示")
        self.setMinimumSize(800, 600)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)

        title = QLabel("语法提示")
        title.setObjectName("dialogTitle")
        layout.addWidget(title)

        subtitle = QLabel("点击任意示例即可插入查询输入框；AND / OR / NOT 逻辑运算符需大写。")
        subtitle.setObjectName("mutedLabel")
        subtitle.setWordWrap(True)
        layout.addWidget(subtitle)

        self.tabs = QTabWidget()
        self.tabs.setObjectName("syntaxTabs")
        self.tabs.setDocumentMode(True)

        for group in SYNTAX_HINT_GROUPS:
            page = QWidget()
            page_layout = QVBoxLayout(page)
            page_layout.setContentsMargins(0, 0, 0, 0)

            scroll = QScrollArea()
            scroll.setObjectName("syntaxScroll")
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QFrame.Shape.NoFrame)
            scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

            container = QWidget()
            container.setObjectName("syntaxCardContainer")
            grid = QGridLayout(container)
            grid.setContentsMargins(4, 6, 4, 6)
            grid.setHorizontalSpacing(10)
            grid.setVerticalSpacing(10)
            grid.setColumnStretch(0, 1)
            grid.setColumnStretch(1, 1)

            for idx, (desc, template, example) in enumerate(group['items']):
                btn = SyntaxExampleButton(desc, template, example)
                btn.clicked.connect(lambda tpl=template: self._select_example(tpl))
                grid.addWidget(btn, idx // 2, idx % 2)

            grid.setRowStretch(grid.rowCount(), 1)
            scroll.setWidget(container)
            page_layout.addWidget(scroll)
            self.tabs.addTab(page, group['title'])

        layout.addWidget(self.tabs, 1)

        note = QLabel(
            '提示：裸关键词默认按 domain 查询；字段值建议使用英文双引号包裹；'
            '支持 field: "value" 与 field="value" 两种写法。'
        )
        note.setObjectName("hintLabel")
        note.setWordWrap(True)
        layout.addWidget(note)

        buttons = QHBoxLayout()
        buttons.addStretch()
        close_button = QPushButton("关闭")
        close_button.setObjectName("primaryButton")
        close_button.setMinimumWidth(88)
        close_button.setMinimumHeight(32)
        close_button.clicked.connect(self.reject)
        buttons.addWidget(close_button)
        layout.addLayout(buttons)

    def _select_example(self, template: str):
        self.exampleSelected.emit(template)
        self.accept()


class QueryWorker(QThread):
    """Worker thread for executing queries"""
    finished = Signal(object)
    error = Signal(str)
    progress = Signal(int, int, str)
    status = Signal(str)

    def __init__(self, query_manager, query: str, size: int, max_workers: int = 5,
                 start_offset: int = 0, fetch_aggregations: bool = True):
        super().__init__()
        self.query_manager = query_manager
        self.query = query
        self.size = size
        self.start_offset = start_offset
        self.fetch_aggregations = fetch_aggregations
        self.total_pages = (size + 99) // 100
        self.current_results = []
        self.max_workers = max_workers
        self._lock = threading.Lock()
        self._cache = {}

    def _fetch_page(self, page: int) -> Dict:
        """获取单个分块的数据（page 为本页内部的第几个 100 条分块）"""
        chunk_offset = (page - 1) * 100
        start = self.start_offset + chunk_offset
        size = min(100, self.size - chunk_offset)

        # 设置进度回调
        def progress_callback(current, total):
            return not self.isInterruptionRequested()

        self.query_manager.progress_callback = progress_callback

        # 执行查询（传入 start，确保并发分页获取的是不同页数据）。
        # 让异常传回 run()，否则一个分块失败会被静默当成空结果，界面仍显示
        # “查询完成”，导致用户误以为没有匹配数据。
        return self.query_manager.execute_query(self.query, size=size, start=start)

    def run(self):
        try:
            self.status.emit("正在初始化查询...")
            all_results = {'data': [], 'meta': {}}
            # 并发请求完成顺序不等于 start 偏移顺序，必须按分块页码重排后
            # 再交给第一页/分页缓存，否则第一页可能先显示后续分块的数据。
            page_results: Dict[int, List[Dict[str, Any]]] = {}
            page_meta: Dict[int, Dict[str, Any]] = {}

            # 计算实际需要的页数
            pages_needed = min(self.total_pages, (self.size + 99) // 100)

            first_error = None
            # 使用线程池进行并发查询
            with concurrent.futures.ThreadPoolExecutor(max_workers=self.max_workers) as executor:
                # 提交所有页面的查询任务
                future_to_page = {
                    executor.submit(self._fetch_page, page): page
                    for page in range(1, pages_needed + 1)
                }

                # 收集结果
                for future in concurrent.futures.as_completed(future_to_page):
                    if self.isInterruptionRequested():
                        executor.shutdown(wait=False)
                        return

                    page = future_to_page[future]
                    try:
                        page_result = future.result()
                        if page_result and 'data' in page_result:
                            chunk_data = page_result.get('data', [])
                            if not isinstance(chunk_data, list):
                                chunk_data = []
                            with self._lock:
                                page_results[page] = chunk_data
                                self.current_results.extend(chunk_data)
                                current_count = sum(len(items) for items in page_results.values())
                                self.progress.emit(page, pages_needed, f"已获取 {current_count} 条结果")

                            # 先按页保存，循环结束后统一按 page 排序合并
                            if isinstance(page_result.get('meta'), dict):
                                page_meta[page] = page_result['meta']

                    except Exception as e:
                        logger.error(f"Error processing page {page}: {str(e)}")
                        if first_error is None:
                            first_error = e
                        continue

            if first_error is not None:
                if not self.isInterruptionRequested():
                    self.error.emit(str(first_error))
                return

            # ThreadPool 的完成顺序是随机的；按原始请求页码恢复结果顺序。
            ordered_data: List[Dict[str, Any]] = []
            for page in range(1, pages_needed + 1):
                ordered_data.extend(page_results.get(page, []))
            all_results['data'] = ordered_data[:self.size]
            # 元数据优先使用第一个分块，避免最后完成的分块覆盖总数信息。
            if page_meta:
                first_meta_page = min(page_meta)
                all_results['meta'] = dict(page_meta[first_meta_page])

            # 注意：左侧筛选栏聚合统计改为由独立的 AggregationWorker 异步加载，
            # 不再阻塞查询结果展示
            if not self.isInterruptionRequested():
                self.finished.emit(all_results)

        except Exception as e:
            if not self.isInterruptionRequested():
                self.error.emit(str(e))


class DataDetailView(QWidget):
    """结构化数据详情视图：可嵌入主界面右侧面板，也可放入弹窗。

    提供：
    - 摘要区：置顶展示域名/IP/端口/服务等关键字段
    - 树形区：递归呈现完整嵌套结构（dict/list 可展开折叠），叶子值按类型着色
    - 搜索框：按关键字过滤字段名或字段值
    - 复制能力：复制单个字段值与完整 JSON
    """
    SUMMARY_FIELDS = [
        ('ip', 'IP'),
        ('port', '端口'),
        ('domain', '域名'),
        ('service.name', '服务'),
        ('service.http.title', '标题'),
        ('location.country_cn', '国家'),
        ('location.province_cn', '省份'),
        ('location.city_cn', '城市'),
        ('time', '测绘时间'),
    ]
    SUMMARY_COLUMNS = 3

    def __init__(self, theme: Theme, parent=None):
        super().__init__(parent)
        self.theme = theme
        self.data: Optional[Dict[str, Any]] = None
        self._columns_sized = False
        self._setup_ui()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("搜索字段名或字段值...")
        self.search_input.setClearButtonEnabled(True)
        self.search_input.textChanged.connect(self._filter_tree)
        layout.addWidget(self.search_input)

        # 摘要区（可随数据/主题刷新）
        self.summary_card = StyledWidget()
        self.summary_grid = QGridLayout(self.summary_card)
        self.summary_grid.setContentsMargins(10, 8, 10, 8)
        self.summary_grid.setHorizontalSpacing(14)
        self.summary_grid.setVerticalSpacing(5)
        layout.addWidget(self.summary_card)

        self.tree = QTreeWidget()
        self.tree.setColumnCount(2)
        self.tree.setHeaderLabels(["字段", "值"])
        self.tree.setAlternatingRowColors(True)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._show_context_menu)
        header = self.tree.header()
        header.setMinimumSectionSize(70)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.tree, 1)

        button_layout = QHBoxLayout()
        button_layout.setSpacing(6)
        self.hint_label = QLabel()
        self.hint_label.setObjectName("statusLabel")

        expand_button = QPushButton("展开")
        expand_button.setToolTip("展开全部字段")
        expand_button.clicked.connect(self.tree.expandAll)
        collapse_button = QPushButton("折叠")
        collapse_button.setToolTip("折叠全部字段")
        collapse_button.clicked.connect(self.tree.collapseAll)
        copy_value_button = QPushButton("复制字段值")
        copy_value_button.clicked.connect(self._copy_current_value)

        button_layout.addWidget(expand_button)
        button_layout.addWidget(collapse_button)
        button_layout.addWidget(copy_value_button)
        button_layout.addWidget(self.hint_label)
        button_layout.addStretch()
        layout.addLayout(button_layout)

        self._refresh_summary()

    def set_data(self, data: Optional[Dict[str, Any]]):
        """设置当前展示的数据，重建摘要与树"""
        self.data = data
        self.search_input.blockSignals(True)
        self.search_input.clear()
        self.search_input.blockSignals(False)
        self.tree.clear()
        if data is not None:
            if isinstance(data, (dict, list)):
                self._populate(self.tree.invisibleRootItem(), data)
            self.tree.expandToDepth(1)
        self._refresh_summary()
        self._set_hint("")

    def update_theme(self, theme: Theme):
        """切换主题后重绘摘要与树节点颜色"""
        self.theme = theme
        keyword = self.search_input.text()
        self.tree.clear()
        if self.data is not None and isinstance(self.data, (dict, list)):
            self._populate(self.tree.invisibleRootItem(), self.data)
            self.tree.expandToDepth(1)
        if keyword:
            self._filter_tree(keyword)
        self._refresh_summary()

    def showEvent(self, event):
        """首次显示后设置字段列宽，避免表头列宽被布局重置"""
        super().showEvent(event)
        if not self._columns_sized:
            self._columns_sized = True
            self.tree.header().resizeSection(0, 190)

    def _refresh_summary(self):
        """重建关键字段摘要区"""
        while self.summary_grid.count():
            item = self.summary_grid.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

        if not isinstance(self.data, dict):
            empty_label = QLabel("无关键字段信息")
            empty_label.setObjectName("statusLabel")
            self.summary_grid.addWidget(empty_label, 0, 0)
            return

        shown = 0
        for path, label in self.SUMMARY_FIELDS:
            value = self._get_by_path(self.data, path)
            if value is None or value == '':
                continue
            row, col = divmod(shown, self.SUMMARY_COLUMNS)
            key_label = QLabel(label)
            key_label.setObjectName("summaryKey")
            value_label = QLabel(str(value))
            value_label.setObjectName("summaryValue")
            value_label.setWordWrap(True)
            value_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            self.summary_grid.addWidget(key_label, row, col * 2)
            self.summary_grid.addWidget(value_label, row, col * 2 + 1)
            shown += 1

        if shown == 0:
            empty_label = QLabel("无关键字段信息，请查看下方完整数据")
            empty_label.setObjectName("statusLabel")
            self.summary_grid.addWidget(empty_label, 0, 0)

    @staticmethod
    def _get_by_path(data: Any, path: str) -> Any:
        """按点分路径（如 location.city_cn）从嵌套字典取值，缺失返回 None"""
        current = data
        for part in path.split('.'):
            if isinstance(current, dict) and part in current:
                current = current[part]
            else:
                return None
        return current

    def _populate(self, parent: QTreeWidgetItem, data: Any):
        """递归将 dict/list 数据填充为树节点"""
        if isinstance(data, dict):
            for key, value in data.items():
                self._add_node(parent, str(key), value)
        elif isinstance(data, list):
            for index, value in enumerate(data):
                self._add_node(parent, f'[{index}]', value)

    def _add_node(self, parent: QTreeWidgetItem, key: str, value: Any) -> QTreeWidgetItem:
        """新增一个树节点：容器类型显示条目数量并可展开，叶子值按类型着色"""
        node = QTreeWidgetItem(parent, [key, ''])
        node.setToolTip(0, key)

        if isinstance(value, (dict, list)):
            count = len(value)
            unit = '个字段' if isinstance(value, dict) else '项'
            node.setText(1, f'{count} {unit}')
            node.setForeground(1, QBrush(QColor(self.theme.text_secondary)))
            font = node.font(0)
            font.setBold(True)
            node.setFont(0, font)
            self._populate(node, value)
        else:
            node.setText(1, self._format_value(value))
            node.setForeground(1, QBrush(QColor(self._value_color(value))))
            node.setToolTip(1, str(value))

        node.setData(0, Qt.ItemDataRole.UserRole, value)
        return node

    @staticmethod
    def _format_value(value: Any) -> str:
        """将 Python 值格式化为与 JSON 一致的展示文本"""
        if value is None:
            return 'null'
        if isinstance(value, bool):
            return 'true' if value else 'false'
        return str(value)

    def _value_color(self, value: Any) -> str:
        """按数据类型返回对应的主题前景色令牌"""
        if value is None:
            return self.theme.value_null
        if isinstance(value, bool):
            return self.theme.value_bool
        if isinstance(value, (int, float)):
            return self.theme.value_number
        return self.theme.value_string

    def _filter_tree(self, text: str):
        """搜索框变动时过滤树节点"""
        keyword = text.strip().lower()
        root = self.tree.invisibleRootItem()
        for i in range(root.childCount()):
            self._filter_item(root.child(i), keyword)

    def _filter_item(self, item: QTreeWidgetItem, keyword: str) -> bool:
        """递归过滤：自身命中或任一子节点命中即保留显示"""
        matched = keyword in item.text(0).lower() or keyword in item.text(1).lower()
        child_matched = False
        for i in range(item.childCount()):
            if self._filter_item(item.child(i), keyword):
                child_matched = True

        visible = (not keyword) or matched or child_matched
        item.setHidden(not visible)
        if keyword and visible and child_matched:
            item.setExpanded(True)
        return visible

    def _show_context_menu(self, position):
        """树节点右键菜单：复制字段值 / 复制完整 JSON"""
        item = self.tree.itemAt(position)
        if not item:
            return

        menu = QMenu(self)
        copy_value_action = menu.addAction("复制该字段值")
        copy_json_action = menu.addAction("复制完整 JSON")
        action = menu.exec(self.tree.mapToGlobal(position))

        if action == copy_value_action:
            self._copy_item_value(item)
        elif action == copy_json_action:
            self._copy_json()

    def _copy_current_value(self):
        """复制当前选中节点的字段值"""
        item = self.tree.currentItem()
        if item:
            self._copy_item_value(item)
        else:
            self._set_hint("请先选择一个字段")

    def _copy_item_value(self, item: QTreeWidgetItem):
        """复制指定节点的原始值：容器转为 JSON，叶子取原始值文本"""
        value = item.data(0, Qt.ItemDataRole.UserRole)
        text = json.dumps(value, ensure_ascii=False, indent=2) \
            if isinstance(value, (dict, list)) else self._format_value(value)
        QApplication.clipboard().setText(text)
        self._set_hint(f"已复制：{item.text(0)}")

    def _copy_json(self):
        """复制整条数据的格式化 JSON"""
        if self.data is None:
            return
        QApplication.clipboard().setText(json.dumps(self.data, ensure_ascii=False, indent=2))
        self._set_hint("已复制完整 JSON")

    def _set_hint(self, message: str):
        self.hint_label.setText(message)


class DataDetailDialog(QDialog):
    """数据详情弹窗：内嵌 DataDetailView 并增加关闭按钮"""
    def __init__(self, data: Dict[str, Any], theme: Theme, parent=None):
        super().__init__(parent)
        self.setWindowTitle("数据详情")
        self.setMinimumSize(840, 640)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)

        self.view = DataDetailView(theme, self)
        self.view.set_data(data)
        layout.addWidget(self.view, 1)

        buttons = QHBoxLayout()
        buttons.addStretch()
        close_button = QPushButton("关闭")
        close_button.setObjectName("primaryButton")
        close_button.setMinimumWidth(88)
        close_button.setMinimumHeight(32)
        close_button.clicked.connect(self.close)
        buttons.addWidget(close_button)
        layout.addLayout(buttons)


class FaviconWorker(QThread):
    """后台下载 favicon 图片（当接口只返回 s3_url 而没有 base64 时）"""
    iconLoaded = Signal(str, bytes)

    def __init__(self, tasks: List[Tuple[str, str]], parent=None):
        super().__init__(parent)
        self.tasks = tasks

    def run(self):
        session = requests.Session()
        session.trust_env = False
        QueryManager._configure_proxy(session)
        try:
            for fav_hash, url in self.tasks:
                if self.isInterruptionRequested():
                    break
                try:
                    resp = session.get(url, timeout=5)
                    if resp.status_code == 200 and resp.content:
                        self.iconLoaded.emit(fav_hash, resp.content)
                except Exception as e:
                    logger.debug(f"Favicon image load failed ({fav_hash}): {e}")
        finally:
            session.close()


class AggregationWorker(QThread):
    """异步加载左侧筛选栏聚合统计，避免阻塞查询结果展示"""
    finished = Signal(object)

    def __init__(self, query_manager, query: str, expected_total: Optional[int] = None,
                 parent=None):
        super().__init__(parent)
        self.query_manager = query_manager
        self.query = query
        self.expected_total = expected_total

    def run(self):
        """并行请求分类、ICON 和独立 IP，分类结果到达后立即发送。"""
        import concurrent.futures

        def fetch_facets():
            try:
                values = self.query_manager.fetch_aggregations(
                    self.query, QueryManager.DEFAULT_AGGREGATION_FIELDS, 5
                )
                return (
                    values,
                    getattr(self.query_manager, 'last_aggregation_status', 'success'),
                    getattr(self.query_manager, 'last_aggregation_message', ''),
                )
            except Exception as e:
                logger.warning(f"Failed to fetch aggregations: {e}")
                return {}, 'error', str(e)

        def fetch_favicons():
            try:
                try:
                    return self.query_manager.fetch_favicon_aggregation(
                        self.query, 30, expected_total=self.expected_total
                    )
                except TypeError:
                    # 兼容外部/旧版 QueryManager 实现
                    return self.query_manager.fetch_favicon_aggregation(self.query, 30)
            except Exception as e:
                logger.warning(f"Failed to fetch favicon aggregation: {e}")
                return []

        def fetch_unique():
            try:
                if hasattr(self.query_manager, 'fetch_unique_ip'):
                    return self.query_manager.fetch_unique_ip(self.query)
            except Exception as e:
                logger.warning(f"Failed to fetch unique IP count: {e}")
            return None

        # 三类请求互不依赖，Cookie 模式下可以与网页端加载速度接近。
        with concurrent.futures.ThreadPoolExecutor(max_workers=3) as executor:
            facet_future = executor.submit(fetch_facets)
            favicon_future = executor.submit(fetch_favicons)
            unique_future = executor.submit(fetch_unique)

            facet_result = facet_future.result()
            if isinstance(facet_result, tuple) and len(facet_result) >= 3:
                aggregations, aggregation_status, aggregation_message = facet_result[:3]
            else:
                aggregations = facet_result if isinstance(facet_result, dict) else {}
                aggregation_status = 'success' if aggregations else 'empty'
                aggregation_message = ''
            # 先展示 Cookie 全量分类，ICON/独立 IP 继续后台完成
            try:
                self.finished.emit(aggregations)
            except Exception:
                pass

            favicons = favicon_future.result()
            unique_ip = unique_future.result()

        self.finished.emit(({}, favicons, unique_ip, aggregation_status, aggregation_message))


class BalanceWorker(QThread):
    """异步查询 API Key 用户信息 / 剩余额度"""
    finished = Signal(bool, object)

    def __init__(self, api_key: str, parent=None):
        super().__init__(parent)
        self.api_key = api_key

    def run(self):
        try:
            manager = QueryManager(api_key=self.api_key)
            data = manager.fetch_user_info()
            self.finished.emit(True, data)
        except Exception as e:
            logger.warning(f"Failed to fetch API key balance: {e}")
            self.finished.emit(False, str(e))


class CookieValidationWorker(QThread):
    """后台验证网页 Cookie，避免认证设置和程序启动被网络请求阻塞。"""
    finished = Signal(bool, str, str)

    def __init__(self, cookies: Dict[str, str], cookie_value: str, parent=None):
        super().__init__(parent)
        self.cookies = dict(cookies or {})
        self.cookie_value = cookie_value

    def run(self):
        try:
            manager = QueryManager(cookies=self.cookies)
            ok, message = manager.validate_cookie()
            self.finished.emit(bool(ok), str(message), self.cookie_value)
        except Exception as e:
            logger.warning(f"Failed to validate Cookie: {e}")
            self.finished.emit(False, "Cookie 验证失败，请检查网络连接", self.cookie_value)


class ExportAllWorker(QThread):
    """后台导出结果：并发分页拉取 + 流式写入文件，避免一次性占用大量内存。

    - 已缓存页直接复用，不重复请求
    - 未缓存部分按每批最多 100 条并发拉取（默认 4 并发），按原始顺序写入
    - 按格式逐批写入文件（JSON / CSV / URL），无需把全部数据堆在内存里
    """
    finished = Signal(int)
    error = Signal(str)
    progress = Signal(int, int, str)

    def __init__(self, query_manager, query: str, total: int, page_size: int,
                 cached_pages: Dict[int, Dict[str, Any]],
                 file_path: str, format_type: str, export_manager,
                 max_workers: int = 4, parent=None):
        super().__init__(parent)
        self.query_manager = query_manager
        self.query = query
        self.total = max(0, int(total))
        self.page_size = max(1, int(page_size))
        self.cached_pages = cached_pages or {}
        self.file_path = file_path
        self.format_type = format_type
        self.export_manager = export_manager
        self.max_workers = max(1, int(max_workers))
        self.written = 0
        self.depth_limited = False
        self.failed_chunks = 0
        self.failed_reasons: List[str] = []

    def _fetch_chunk(self, start: int, size: int):
        """拉取一批数据（最多 100 条），失败时重试；返回 (ok, data)"""
        last_error = None
        for attempt in range(3):
            if self.isInterruptionRequested():
                return False, []
            try:
                result = self.query_manager.execute_query(self.query, size=size, start=start)
                if not isinstance(result, dict):
                    return False, []
                data = result.get('data', [])
                return True, (data if isinstance(data, list) else [])
            except Exception as e:
                last_error = e
                message = str(e)
                if is_depth_limit_error(message):
                    raise DepthLimitError(message)
                # 频控/临时错误：稍后重试
                time.sleep(1.5 * (attempt + 1))
        logger.error(f"Export chunk failed (start={start}, size={size}): {last_error}")
        return False, []

    def run(self):
        writer = None
        executor = None
        try:
            total_pages = max(1, (self.total + self.page_size - 1) // self.page_size)

            # 构建有序任务列表：('items', data) 或 ('fetch', start, size)
            tasks = []
            for page_idx in range(total_pages):
                page_start = page_idx * self.page_size
                page_end = min(self.total, page_start + self.page_size)
                cached = self.cached_pages.get(page_idx)
                if isinstance(cached, dict) and isinstance(cached.get('data'), list):
                    tasks.append(('items', cached.get('data') or []))
                    continue
                pos = page_start
                while pos < page_end:
                    if pos >= MAX_EXPORT_RESULTS:
                        self.depth_limited = True
                        break
                    chunk_size = min(100, min(page_end, MAX_EXPORT_RESULTS) - pos)
                    if chunk_size <= 0:
                        break
                    tasks.append(('fetch', pos, chunk_size))
                    pos += chunk_size

            writer = self.export_manager.create_stream_writer(self.format_type, self.file_path)

            fetch_tasks = [t for t in tasks if t[0] == 'fetch']
            fetch_iter = None
            if fetch_tasks:
                import concurrent.futures
                executor = concurrent.futures.ThreadPoolExecutor(
                    max_workers=min(self.max_workers, max(1, len(fetch_tasks)))
                )
                fetch_iter = executor.map(
                    lambda t: self._fetch_chunk(t[1], t[2]), fetch_tasks
                )

            last_emit_time = 0.0
            for task in tasks:
                if self.isInterruptionRequested():
                    raise RuntimeError("导出已取消")
                if task[0] == 'items':
                    batch = task[1]
                    position = None
                else:
                    batch = None
                    position = task[1]

                fetch_ok = True
                if task[0] == 'fetch':
                    try:
                        fetch_ok, batch = next(fetch_iter)
                    except StopIteration:
                        fetch_ok, batch = True, []
                    except DepthLimitError as e:
                        logger.info(f"Export reached API depth limit, finishing early: {e}")
                        self.depth_limited = True
                        break

                if not fetch_ok:
                    # 单批失败不中止整体：继续写入其余已获取的分批，最后保留已导出数据
                    self.failed_chunks += 1
                    if len(self.failed_reasons) < 3:
                        self.failed_reasons.append(f"start={task[1]}")
                    continue

                if batch:
                    # 只写入需要的数量，避免多写
                    remaining = self.total - self.written
                    if remaining <= 0:
                        break
                    if len(batch) > remaining:
                        batch = batch[:remaining]
                    writer.write_items(batch)
                    self.written += len(batch)

                now = time.time()
                if now - last_emit_time >= 0.08 or task is tasks[-1]:
                    last_emit_time = now
                    if position is not None:
                        cur_page = min(total_pages, position // self.page_size + 1)
                    else:
                        cur_page = min(total_pages, max(1, (self.written + self.page_size - 1) // self.page_size))
                    self.progress.emit(
                        cur_page, total_pages,
                        f"正在导出：已写入 {self.written:,}/{self.total:,} 条"
                    )

                if task[0] == 'fetch' and fetch_ok and len(batch or []) < task[2]:
                    # 接口返回不足说明已到末尾，停止后续拉取
                    break

            if executor is not None:
                executor.shutdown(wait=True, cancel_futures=True)
                executor = None
            writer.finish()
            if self.failed_chunks > 0:
                detail = '、'.join(self.failed_reasons)
                self.error.emit(
                    f"有 {self.failed_chunks} 批数据获取失败（{detail}），"
                    f"已保存 {self.written} 条已导出结果"
                )
                return
            self.finished.emit(self.written)

        except Exception as e:
            if executor is not None:
                try:
                    # 等待尚未结束的 HTTP 请求退出，避免 QThread 已结束而
                    # ThreadPool 的后台线程仍在继续写入/消耗 API 配额。
                    executor.shutdown(wait=True, cancel_futures=True)
                except Exception:
                    pass
            if writer is not None:
                # 保留已写入的部分文件，避免浪费已消耗积分
                writer.finish_partial()
            message = "导出已取消" if self.isInterruptionRequested() else str(e)
            logger.error(f"Export all failed: {message}")
            self.error.emit(message)


class ScrollExportWorker(QThread):
    """使用 v3 滚动接口（pagination_id）导出超过 10000 条的数据，流式写入文件"""
    finished = Signal(int)
    error = Signal(str)
    progress = Signal(int, int, str)

    def __init__(self, query_manager, query: str, total: int,
                 file_path: str, format_type: str, export_manager, parent=None):
        super().__init__(parent)
        self.query_manager = query_manager
        self.query = query
        self.total = max(0, int(total))
        self.file_path = file_path
        self.format_type = format_type
        self.export_manager = export_manager
        self.written = 0
        self.depth_limited = False
        self.batch_size = 100

    def run(self):
        writer = None
        try:
            writer = self.export_manager.create_stream_writer(self.format_type, self.file_path)
            pagination_id = None
            total_pages = max(1, (self.total + self.batch_size - 1) // self.batch_size)
            page = 0
            last_emit = 0.0

            while self.written < self.total and not self.isInterruptionRequested():
                result = None
                last_error = None
                depth_stop = False
                for attempt in range(3):
                    if self.isInterruptionRequested():
                        break
                    try:
                        result = self.query_manager.execute_scroll_query(
                            self.query, size=self.batch_size, pagination_id=pagination_id
                        )
                        last_error = None
                        break
                    except Exception as e:
                        last_error = e
                        message = str(e)
                        if is_depth_limit_error(message):
                            self.depth_limited = True
                            depth_stop = True
                            break
                        time.sleep(1.5 * (attempt + 1))
                if depth_stop:
                    logger.info("Scroll export reached API depth limit, finishing early")
                    break
                if self.isInterruptionRequested():
                    raise RuntimeError("导出已取消")
                if last_error is not None:
                    raise ValueError(f"滚动导出失败：{last_error}")
                if not isinstance(result, dict):
                    break

                data = result.get('data', [])
                if not isinstance(data, list) or not data:
                    break
                meta = result.get('meta') if isinstance(result.get('meta'), dict) else {}
                pagination_id = (
                    meta.get('pagination_id') or meta.get('scroll_id')
                    or result.get('pagination_id') or result.get('scroll_id')
                )

                remaining = self.total - self.written
                batch = data if len(data) <= remaining else data[:remaining]
                writer.write_items(batch)
                self.written += len(batch)
                page += 1

                now = time.time()
                if now - last_emit >= 0.08 or self.written >= self.total or len(data) < self.batch_size:
                    last_emit = now
                    self.progress.emit(
                        min(page, total_pages), total_pages,
                        f"滚动导出中：已写入 {self.written:,}/{self.total:,} 条"
                    )

                if not pagination_id or len(data) < self.batch_size:
                    break

            if self.isInterruptionRequested():
                raise RuntimeError("导出已取消")
            writer.finish()
            self.finished.emit(self.written)

        except Exception as e:
            if writer is not None:
                # 保留已滚动获取并写入的数据
                writer.finish_partial()
            message = str(e)
            if isinstance(e, DepthLimitError):
                self.depth_limited = True
            logger.error(f"Scroll export failed: {message}")
            self.error.emit(message)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.query_manager = None
        self.export_manager = ExportManager()
        self.results = None
        self.query_worker = None
        self.balance_worker = None
        self._cookie_validation_worker = None
        self._cookie_validation_workers: List[CookieValidationWorker] = []
        # 被新查询替换但尚未退出的线程仍需保留引用，直到其 HTTP 请求结束。
        self._retired_workers: List[QThread] = []
        self._cookie_valid: Optional[bool] = None
        self._cookie_validation_message = ''
        self.export_worker = None
        self.aggregation_worker = None
        self._query_seq = 0
        self._last_server_agg: Dict[str, Any] = {}
        self._last_favicon_entries: List[Dict[str, Any]] = []
        self._unique_ip_count = 0
        self._unique_ip_partial = False
        self._unique_ip_pending = False
        self._last_query_elapsed = 0.0

        # favicon 图片缓存（按 hash 缓存 QIcon / 图片 URL）
        self._favicon_icon_cache: Dict[str, QIcon] = {}
        self._favicon_url_cache: Dict[str, str] = {}
        self._favicon_pending: set = set()
        self._favicon_worker: Optional[FaviconWorker] = None
        self._favicon_item_buttons: Dict[str, FacetItemButton] = {}
        self._query_start_time = None
        self._balance_data: Dict[str, Any] = {}
        self.facet_sections: Dict[str, FacetSection] = {}

        # 分页状态
        self._page_cache: Dict[int, Dict[str, Any]] = {}
        self._current_page_index = 0
        self._page_size = int(settings.get('query.default_size', 100))
        self._total_results = 0
        self._active_query = ''
        self._active_query_manager = None
        self._aggregation_query_manager = None
        self._aggregation_cookie_mode = False
        self._pending_page_index = 0
        self._pagination_busy = False

        # 认证状态（由认证设置对话框维护）
        self.auth_mode = 'cookie'
        self.cookie_value = ''
        self.api_key_value = ''
        self.remember_auth = True

        # 初始化主题：读取用户设置（浅色/深色/跟随系统）并应用全局 QSS
        self._init_theme()
        self.setup_ui()
        self.load_auth_settings()
        self.setup_table_styles()

    # ==================== 主题 ====================
    def _init_theme(self):
        """读取主题设置并应用，同时监听系统深浅色变化"""
        self.theme_mode = settings.get('ui.theme', 'system')  # system / light / dark
        self._apply_theme()
        try:
            QApplication.instance().styleHints().colorSchemeChanged.connect(
                lambda *_: self._apply_theme() if self.theme_mode == 'system' else None)
        except (AttributeError, RuntimeError):
            pass

    def _apply_theme(self):
        """按当前模式解析主题并应用全局样式表"""
        from PySide6.QtGui import QPalette
        mode = self.theme_mode
        if mode == 'system':
            base = QApplication.instance().palette().color(QPalette.ColorRole.Window)
            detected = None
            try:
                scheme = QApplication.instance().styleHints().colorScheme()
                if scheme == Qt.ColorScheme.Dark:
                    detected = 'dark'
                elif scheme == Qt.ColorScheme.Light:
                    detected = 'light'
            except Exception:
                detected = None
            if detected:
                mode = detected
            else:
                mode = 'dark' if base.lightness() < 128 else 'light'
        self.theme = get_theme(mode)
        self._dark_theme_active = (self.theme.name == 'dark')
        QApplication.instance().setStyleSheet(build_qss(self.theme))
        if self.isVisible():
            self._apply_windows_title_bar_theme(self._dark_theme_active)
        if hasattr(self, 'detail_view') and self.detail_view is not None:
            self.detail_view.update_theme(self.theme)
        if hasattr(self, 'table') and self.results:
            self._update_views()

    def _apply_windows_title_bar_theme(self, dark: bool):
        """Windows 10/11：让系统原生标题栏跟随应用深浅色主题"""
        if sys.platform != 'win32':
            return
        try:
            import ctypes
            hwnd = int(self.winId())
            if not hwnd:
                return
            value = ctypes.c_int(1 if dark else 0)
            for attr in (20, 19):  # DWMWA_USE_IMMERSIVE_DARK_MODE（Win10 2004+ / 旧版本）
                try:
                    result = ctypes.windll.dwmapi.DwmSetWindowAttribute(
                        ctypes.c_void_p(hwnd), ctypes.c_uint(attr),
                        ctypes.byref(value), ctypes.sizeof(value),
                    )
                except Exception:
                    result = -1
                if result == 0:
                    break
        except Exception as e:
            logger.debug(f"Failed to set Windows title bar theme: {e}")

    def showEvent(self, event):
        super().showEvent(event)
        self._apply_windows_title_bar_theme(getattr(self, '_dark_theme_active', False))
        self._apply_win32_native_icon()
        if not getattr(self, '_splitter_restored', False):
            self._splitter_restored = True
            self._restore_splitter_sizes()

    def _on_theme_changed(self, index: int):
        """主题下拉框切换：保存设置并立即生效"""
        self.theme_mode = ['system', 'light', 'dark'][index]
        settings.set('ui.theme', self.theme_mode)
        self._apply_theme()

    # ==================== 认证 ====================
    def _find_icon_path(self) -> Optional[str]:
        """查找可用的应用图标文件路径"""
        base_paths = []
        if getattr(sys, 'frozen', False) and hasattr(sys, '_MEIPASS'):
            base_paths.append(sys._MEIPASS)
        base_paths.append(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
        base_paths.append(os.getcwd())
        for base in base_paths:
            for rel in (('assets', 'icon.ico'), ('assets', 'icon.png')):
                icon_path = os.path.join(base, *rel)
                if os.path.exists(icon_path):
                    return icon_path
        return None

    def _apply_app_icon(self):
        """设置应用窗口图标（使用 Quake 官网 favicon）"""
        icon_path = self._find_icon_path()
        if not icon_path:
            logger.warning("App icon not found in resource paths")
            return
        icon = QIcon(icon_path)
        if icon.isNull():
            logger.warning(f"App icon failed to load: {icon_path}")
            return
        self._app_icon_path = icon_path
        self.setWindowIcon(icon)
        app = QApplication.instance()
        if app is not None:
            app.setWindowIcon(icon)
        logger.info(
            f"App icon loaded: {icon_path}, sizes={len(icon.availableSizes())}"
        )

    def _apply_win32_native_icon(self):
        """Windows：通过 Win32 API 直接给顶层窗口设置大/小图标，确保任务栏显示"""
        if sys.platform != 'win32':
            return
        icon_path = getattr(self, '_app_icon_path', None) or self._find_icon_path()
        if not icon_path:
            return
        try:
            import ctypes
            from ctypes import wintypes
            user32 = ctypes.WinDLL('user32', use_last_error=True)

            user32.LoadImageW.argtypes = [
                wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT,
                ctypes.c_int, ctypes.c_int, wintypes.UINT,
            ]
            user32.LoadImageW.restype = wintypes.HANDLE
            user32.SendMessageW.argtypes = [
                wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM,
            ]
            user32.SendMessageW.restype = ctypes.c_ssize_t

            hwnd = int(self.winId())
            if not hwnd:
                return
            IMAGE_ICON = 1
            LR_LOADFROMFILE = 0x10
            LR_DEFAULTSIZE = 0x40
            WM_SETICON = 0x0080
            ICON_SMALL, ICON_BIG = 0, 1

            hicon_big = user32.LoadImageW(None, icon_path, IMAGE_ICON, 32, 32, LR_LOADFROMFILE)
            if not hicon_big:
                hicon_big = user32.LoadImageW(
                    None, icon_path, IMAGE_ICON, 0, 0, LR_LOADFROMFILE | LR_DEFAULTSIZE
                )
            hicon_small = user32.LoadImageW(None, icon_path, IMAGE_ICON, 16, 16, LR_LOADFROMFILE)
            if not hicon_small:
                hicon_small = hicon_big

            if hicon_big:
                user32.SendMessageW(wintypes.HWND(hwnd), WM_SETICON, ICON_BIG, hicon_big)
            if hicon_small:
                user32.SendMessageW(wintypes.HWND(hwnd), WM_SETICON, ICON_SMALL, hicon_small)

            # 同时设置窗口类图标，覆盖任务栏/Alt-Tab 等场景
            try:
                if hasattr(user32, 'SetClassLongPtrW'):
                    user32.SetClassLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_void_p]
                    user32.SetClassLongPtrW.restype = ctypes.c_void_p
                    user32.SetClassLongPtrW(wintypes.HWND(hwnd), -14, hicon_big)
                    user32.SetClassLongPtrW(wintypes.HWND(hwnd), -34, hicon_small)
            except Exception:
                pass

            logger.info(
                f"Win32 native icon applied: hwnd={hwnd}, big={hicon_big}, small={hicon_small}"
            )
        except Exception as e:
            logger.warning(f"Failed to apply Win32 native icon: {e}")

    # ==================== 历史查询与页面配置 ====================
    @staticmethod
    def _get_query_history() -> List[str]:
        history = settings.get('query.history', [])
        if not isinstance(history, list):
            return []
        return [str(x) for x in history if str(x).strip()]

    def _add_query_history(self, query: str):
        """记录查询语句（最新在前、去重、最多 30 条）"""
        text = query.strip()
        if not text:
            return
        history = [q for q in self._get_query_history() if q != text]
        history.insert(0, text)
        history = history[:30]
        settings.set('query.history', history)

    def _show_history_menu(self):
        """显示历史查询菜单：点击填充到查询框"""
        history = self._get_query_history()
        menu = QMenu(self)
        if not history:
            empty = menu.addAction("暂无历史查询")
            empty.setEnabled(False)
        else:
            for query in history:
                display = query if len(query) <= 70 else query[:67] + '...'
                action = menu.addAction(display)
                # QAction 的 tooltip 在部分 Qt/Windows 主题下不会随 QMenu
                # 的 action 悬停显示，因此同时监听 hovered 信号，主动在
                # 鼠标位置显示完整查询语句。
                action.setToolTip(query)
                action.setStatusTip(query)
                action.hovered.connect(
                    lambda q=query, m=menu: QToolTip.showText(
                        QCursor.pos(), q, m
                    )
                )
                action.triggered.connect(
                    lambda checked=False, q=query: self._apply_history_query(q)
                )
            menu.aboutToHide.connect(QToolTip.hideText)
            menu.addSeparator()
            clear_action = menu.addAction("清空历史记录")
            clear_action.triggered.connect(self._clear_query_history)
        menu.exec(
            self.history_button.mapToGlobal(self.history_button.rect().bottomLeft())
        )

    def _apply_history_query(self, query: str):
        self.query_input.setText(query)
        self.query_input.setFocus()

    def _clear_query_history(self):
        settings.set('query.history', [])
        self.status_label.setText("历史查询已清空")

    def _on_format_changed(self, text: str):
        settings.set('query.default_format', text)

    def _on_table_section_moved(self, logical_index: int, old_visual_index: int,
                                new_visual_index: int):
        """表格列拖拽排序后持久化顺序（下次启动与导出顺序一致）"""
        header = self.table.horizontalHeader()
        count = header.count()
        fields = getattr(self, '_table_fields', get_export_fields())
        if count != len(fields):
            return
        visual_fields = []
        for visual in range(count):
            logical = header.logicalIndex(visual)
            if 0 <= logical < len(fields):
                visual_fields.append(fields[logical])
        if len(visual_fields) == len(fields) and visual_fields != fields:
            settings.set('export.fields', visual_fields)
            self.export_manager.export_fields = list(visual_fields)
            logger.info(f"Table column order saved: {visual_fields}")

    def _save_page_config(self):
        """关闭窗口时保存窗口大小、分栏宽度与格式/数量选择"""
        try:
            geo = bytes(self.saveGeometry().toBase64()).decode('ascii')
            settings.set('ui.window_geometry', geo, save=False)
        except Exception:
            pass
        try:
            settings.set('ui.splitter_sizes', list(self.splitter.sizes()), save=False)
        except Exception:
            pass
        try:
            settings.set('query.default_format', self.format_combo.currentText(), save=False)
            settings.set('query.default_size', int(self.size_input.value()), save=False)
        except Exception:
            pass
        settings.save_config()

    def _restore_geometry(self):
        """恢复上次关闭时的窗口位置与大小"""
        try:
            geo = settings.get('ui.window_geometry', '')
            if isinstance(geo, str) and geo:
                data = QByteArray.fromBase64(geo.encode('ascii'))
                if not data.isEmpty():
                    self.restoreGeometry(data)
        except Exception as e:
            logger.debug(f"Failed to restore window geometry: {e}")

    def _restore_splitter_sizes(self):
        sizes = settings.get('ui.splitter_sizes', [])
        if isinstance(sizes, list) and len(sizes) == 2:
            try:
                values = [int(sizes[0]), int(sizes[1])]
                if all(v > 0 for v in values):
                    self.splitter.setSizes(values)
            except (TypeError, ValueError):
                pass

    def _build_top_bar(self) -> QWidget:
        """顶部深色导航栏（对齐 Quake 官网）"""
        bar = QWidget()
        bar.setObjectName("topBar")
        bar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        bar.setFixedHeight(52)
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(20, 0, 16, 0)
        layout.setSpacing(12)

        logo = QLabel("QUAKE")
        logo.setObjectName("brandLogo")
        brand_sub = QLabel("360 网络空间测绘 · 查询工具")
        brand_sub.setObjectName("brandSub")
        layout.addWidget(logo)
        layout.addWidget(brand_sub)
        layout.addStretch()

        self.auth_button = QPushButton("认证设置")
        self.auth_button.setObjectName("topBarButton")
        self.auth_button.setMinimumHeight(30)
        self.auth_button.clicked.connect(self._open_auth_dialog)
        layout.addWidget(self.auth_button)

        self.balance_button = QPushButton("余额：--")
        self.balance_button.setObjectName("balanceButton")
        self.balance_button.setMinimumHeight(30)
        self.balance_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.balance_button.setToolTip("使用 API Key 认证后显示 Key 余额 / 剩余额度")
        self.balance_button.clicked.connect(self.refresh_key_balance)
        layout.addWidget(self.balance_button)

        theme_label = QLabel("主题")
        theme_label.setObjectName("topBarLabel")
        self.theme_combo = QComboBox()
        self.theme_combo.setObjectName("topBarCombo")
        self.theme_combo.addItems(["跟随系统", "浅色", "深色"])
        theme_keys = ['system', 'light', 'dark']
        self.theme_combo.setCurrentIndex(
            theme_keys.index(self.theme_mode) if self.theme_mode in theme_keys else 0
        )
        self.theme_combo.setFixedWidth(104)
        self.theme_combo.setMinimumHeight(30)
        self.theme_combo.currentIndexChanged.connect(self._on_theme_changed)
        layout.addWidget(theme_label)
        layout.addWidget(self.theme_combo)
        return bar

    def _open_auth_dialog(self):
        dialog = AuthDialog(
            mode=self.auth_mode,
            cookie=self.cookie_value,
            api_key=self.api_key_value,
            remember=self.remember_auth,
            proxy_enabled=bool(settings.get('network.proxy_enabled', False)),
            proxy_url=str(settings.get('network.proxy_url', '') or ''),
            parent=self,
        )
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.save_auth_settings(dialog.get_values())

    def load_auth_settings(self):
        """加载认证配置，并在程序启动时后台验证已保存的 Cookie。"""
        mode = settings.get('auth.mode', 'cookie')
        self.auth_mode = 'api_key' if mode == 'api_key' else 'cookie'
        self.remember_auth = bool(settings.get('auth.remember_auth', False))
        if self.remember_auth:
            self.cookie_value = settings.get('auth.cookie', '') or ''
            self.api_key_value = settings.get('auth.api_key', '') or ''
        else:
            self.cookie_value = ''
            self.api_key_value = ''
        self._cookie_valid = None
        self._cookie_validation_message = ''
        self._update_auth_button()
        if self.cookie_value:
            self._start_cookie_validation(show_dialog=False)

    def _start_cookie_validation(self, show_dialog: bool = False):
        """启动 Cookie 真实性验证；结果只应用到当前 Cookie。"""
        cookie_value = (self.cookie_value or '').strip()
        self._cookie_valid = None
        self._cookie_validation_message = '正在验证 Cookie...'
        self._update_auth_button()
        if not cookie_value:
            self._cookie_valid = None
            self._cookie_validation_message = ''
            self._update_auth_button()
            return
        try:
            cookies = self._parse_cookies(cookie_value)
        except Exception as e:
            self._cookie_valid = False
            self._cookie_validation_message = str(e)
            self._update_auth_button()
            if show_dialog:
                QMessageBox.warning(self, "Cookie 验证失败", str(e))
            return

        old_worker = self._cookie_validation_worker
        if old_worker is not None and old_worker.isRunning():
            old_worker.requestInterruption()
        worker = CookieValidationWorker(cookies, cookie_value, self)
        self._cookie_validation_worker = worker
        self._cookie_validation_workers.append(worker)
        worker.finished.connect(
            lambda ok, message, value, w=worker: self._on_cookie_validation_result(
                ok, message, value, show_dialog, w
            )
        )
        worker.start()

    def _on_cookie_validation_result(self, ok: bool, message: str,
                                     cookie_value: str, show_dialog: bool = False,
                                     worker=None):
        """处理 Cookie 验证结果，忽略旧配置对应的晚返回结果。"""
        if worker in self._cookie_validation_workers:
            self._cookie_validation_workers.remove(worker)
        if cookie_value != (self.cookie_value or '').strip():
            return
        self._cookie_valid = bool(ok)
        self._cookie_validation_message = message or (
            'Cookie 有效' if ok else 'Cookie 无效'
        )
        self._update_auth_button()
        logger.info(
            "Cookie validation succeeded" if ok else
            f"Cookie validation failed: {self._cookie_validation_message}"
        )
        if show_dialog:
            if ok:
                QMessageBox.information(self, "Cookie 验证成功", self._cookie_validation_message)
            else:
                QMessageBox.warning(self, "Cookie 验证失败", self._cookie_validation_message)

    def save_auth_settings(self, values: Dict[str, Any]):
        """Save authentication and proxy settings to config"""
        try:
            proxy_enabled = bool(values.get('proxy_enabled'))
            proxy_url = str(values.get('proxy_url') or '').strip()
            if proxy_enabled:
                parsed_proxy = urlsplit(proxy_url)
                if parsed_proxy.scheme not in ('http', 'https') or not parsed_proxy.hostname:
                    raise ValueError(
                        "代理地址格式无效，请填写 http://主机:端口 或 https://主机:端口"
                    )
                try:
                    _ = parsed_proxy.port
                except ValueError as e:
                    raise ValueError("代理端口无效") from e

            self.auth_mode = values.get('mode', 'cookie')
            self.cookie_value = values.get('cookie', '')
            self.api_key_value = values.get('api_key', '')
            self.remember_auth = bool(values.get('remember', False))

            settings.set('auth.mode', self.auth_mode, save=False)
            settings.set('auth.remember_auth', self.remember_auth, save=False)
            settings.set('network.proxy_enabled', proxy_enabled, save=False)
            settings.set('network.proxy_url', proxy_url, save=False)
            if self.remember_auth:
                settings.set('auth.cookie', self.cookie_value, save=False)
                settings.set('auth.api_key', self.api_key_value, save=False)
            else:
                settings.set('auth.cookie', '', save=False)
                settings.set('auth.api_key', '', save=False)
            settings.save_config()

            self._update_auth_button()
            if self.cookie_value:
                # 先保存配置，再异步验证；验证结果会单独弹窗提示。
                self._start_cookie_validation(show_dialog=True)
                self.status_label.setText("认证信息已保存，正在验证 Cookie...")
            else:
                self._cookie_valid = None
                self._cookie_validation_message = ''
                self._update_auth_button()
                QMessageBox.information(self, "成功", "认证信息已保存")
            logger.info("Authentication settings saved successfully")
        except Exception as e:
            logger.error(f"Failed to save authentication settings: {str(e)}")
            QMessageBox.critical(self, "错误", f"保存认证信息失败: {str(e)}")

    def _update_auth_button(self):
        if self.auth_mode == 'api_key':
            label = "API Key + Cookie" if self.cookie_value else "API Key"
            configured = bool(self.api_key_value)
        else:
            label = "Cookie"
            configured = bool(self.cookie_value)
        status = "已配置" if configured else "未配置"
        if self.cookie_value:
            if self._cookie_valid is True:
                status += " · Cookie有效"
            elif self._cookie_valid is False:
                status += " · Cookie失效"
            elif self._cookie_validation_message:
                status += " · 验证中"
        self.auth_button.setText(f"认证：{label} · {status}")
        if self._cookie_validation_message:
            self.auth_button.setToolTip(self._cookie_validation_message)
        else:
            self.auth_button.setToolTip("点击配置认证信息")
        self._update_balance_state()

    # ==================== API Key 余额 ====================
    @staticmethod
    def _format_credit(value: Any) -> str:
        try:
            if isinstance(value, float):
                if value.is_integer():
                    return f"{int(value):,}"
                return f"{value:,.2f}"
            return f"{int(value):,}"
        except (TypeError, ValueError):
            return str(value)

    @staticmethod
    def _pick_balance_values(data: Dict[str, Any]) -> Tuple[Optional[Any], Optional[Any]]:
        if not isinstance(data, dict):
            return None, None

        def pick(keys):
            for key in keys:
                if key in data and data[key] not in (None, ''):
                    return data[key]
            return None

        month = pick(['month_remaining_credit', 'month_credit', 'remaining_quota', 'credit', 'balance'])
        constant = pick(['constant_credit', 'persistent_credit', 'constant_balance'])
        return month, constant

    def _balance_tooltip(self, data: Dict[str, Any]) -> str:
        lines: List[str] = []
        if isinstance(data, dict):
            user = data.get('user') if isinstance(data.get('user'), dict) else {}
            name = user.get('username') or user.get('fullname') or data.get('username')
            email = user.get('email') or data.get('email')
            if name:
                lines.append(f"用户：{name}")
            if email:
                lines.append(f"邮箱：{email}")
            month, constant = self._pick_balance_values(data)
            if month is not None:
                lines.append(f"月度剩余额度：{self._format_credit(month)}")
            if constant is not None:
                lines.append(f"长效额度：{self._format_credit(constant)}")
            for key, value in data.items():
                if isinstance(value, (int, float)) and key not in (
                    'month_remaining_credit', 'constant_credit', 'persistent_credit'
                ):
                    lower = key.lower()
                    if any(w in lower for w in ('credit', 'quota', 'balance', 'point')):
                        lines.append(f"{key}：{self._format_credit(value)}")
            if data.get('baned'):
                lines.append("状态：账号受限")
        lines.append("点击刷新余额")
        return "\n".join(lines)

    def _update_balance_state(self):
        """根据当前认证方式刷新顶部余额按钮状态"""
        if not hasattr(self, 'balance_button'):
            return
        if self.auth_mode != 'api_key' or not self.api_key_value:
            self.balance_button.setText("余额：需 API Key")
            self.balance_button.setToolTip("使用 API Key 认证后显示 Key 余额 / 剩余额度")
            self.balance_button.setEnabled(False)
        else:
            self.balance_button.setEnabled(True)
            self.refresh_key_balance()

    def refresh_key_balance(self):
        """点击余额按钮或认证/查询完成后刷新 Key 余额"""
        if self.auth_mode != 'api_key' or not self.api_key_value:
            self.balance_button.setText("余额：需 API Key")
            self.balance_button.setToolTip("使用 API Key 认证后显示 Key 余额 / 剩余额度")
            self.balance_button.setEnabled(False)
            return

        api_key = self.api_key_value
        if (self.balance_worker is not None and self.balance_worker.isRunning()
                and getattr(self.balance_worker, 'api_key', None) == api_key):
            return

        self.balance_button.setEnabled(True)
        self.balance_button.setText("余额：查询中...")
        self.balance_button.setToolTip("正在通过 /api/v3/user/info 查询 Key 余额")

        self.balance_worker = BalanceWorker(api_key, self)
        self.balance_worker.finished.connect(
            lambda ok, payload, key=api_key: self._on_balance_result(ok, payload, key)
        )
        self.balance_worker.start()

    def _on_balance_result(self, ok: bool, payload: Any, api_key: str):
        # 认证方式或 Key 已变更时忽略旧请求结果
        if self.auth_mode != 'api_key' or api_key != self.api_key_value:
            return
        self.balance_button.setEnabled(True)
        if ok and isinstance(payload, dict):
            self._balance_data = payload
            month, constant = self._pick_balance_values(payload)
            parts = []
            if month is not None:
                parts.append(f"月度 {self._format_credit(month)}")
            if constant is not None:
                parts.append(f"长效 {self._format_credit(constant)}")
            if parts:
                self.balance_button.setText("余额：" + " · ".join(parts))
            else:
                self.balance_button.setText("余额：已连接")
            self.balance_button.setToolTip(self._balance_tooltip(payload))
        else:
            self.balance_button.setText("余额：获取失败")
            self.balance_button.setToolTip(f"余额查询失败：{payload}\n点击重试")

    # ==================== 界面构建 ====================
    def setup_ui(self):
        """Setup the user interface"""
        self.setWindowTitle("360 Quake 查询工具")
        self._apply_app_icon()
        self.setMinimumSize(1180, 780)
        self.resize(1400, 900)
        self._restore_geometry()

        font = QFont("Microsoft YaHei", 9)
        self.setFont(font)

        main_widget = QWidget()
        main_widget.setObjectName("mainContent")
        main_widget.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setCentralWidget(main_widget)
        root_layout = QVBoxLayout(main_widget)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        root_layout.addWidget(self._build_top_bar())

        content = QWidget()
        content.setObjectName("mainContent")
        content.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(16, 14, 16, 16)
        content_layout.setSpacing(12)
        content_layout.addWidget(self._build_query_panel())
        content_layout.addWidget(self._build_results_panel(), 1)
        root_layout.addWidget(content, 1)

        self.cancel_query = self._cancel_query

    def _build_query_panel(self) -> QWidget:
        """Quake 风格查询卡片：搜索栏 + 筛选选项 + 进度条"""
        card = StyledWidget()
        layout = QVBoxLayout(card)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)

        # 搜索栏：服务数据 | 查询输入框 | 查询按钮
        search_row = QHBoxLayout()
        search_row.setSpacing(8)

        prefix = QLabel("服务数据")
        prefix.setObjectName("searchPrefix")
        prefix.setFixedHeight(42)
        prefix.setMinimumWidth(92)
        prefix.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.query_input = QLineEdit()
        self.query_input.setObjectName("searchInput")
        self.query_input.setPlaceholderText(
            '输入查询语句，例如 domain: "example.com"、ip: "1.1.1.1"、service: "http" AND country: "CN"'
        )
        self.query_input.setMinimumHeight(42)
        self.query_input.returnPressed.connect(self.perform_query)

        self.history_button = QPushButton("历史查询")
        self.history_button.setObjectName("historyButton")
        self.history_button.setFixedHeight(42)
        self.history_button.setMinimumWidth(92)
        self.history_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.history_button.setToolTip("查看最近执行过的查询语句")
        self.history_button.clicked.connect(self._show_history_menu)

        self.syntax_button = QPushButton("语法提示")
        self.syntax_button.setObjectName("syntaxButton")
        self.syntax_button.setFixedHeight(42)
        self.syntax_button.setMinimumWidth(92)
        self.syntax_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.syntax_button.setToolTip("查看常用 Quake 查询语法与用例")
        self.syntax_button.clicked.connect(self._open_syntax_hint)

        self.query_button = QPushButton("查询")
        self.query_button.setObjectName("searchButton")
        self.query_button.setFixedHeight(42)
        self.query_button.setMinimumWidth(104)
        self.query_button.clicked.connect(self.perform_query)

        search_row.addWidget(prefix)
        search_row.addWidget(self.query_input, 1)
        search_row.addWidget(self.history_button)
        search_row.addWidget(self.syntax_button)
        search_row.addWidget(self.query_button)
        layout.addLayout(search_row)

        hint = QLabel(
            '支持 Quake 查询语法（field: "value"、AND / OR / NOT）；仅输入裸关键词时默认按 domain 查询。'
        )
        hint.setObjectName("hintLabel")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        # 筛选栏：结果数量 / 活跃时间 / 输出格式 / 最新数据 / 忽略缓存
        options_row = QHBoxLayout()
        options_row.setSpacing(8)

        size_label = QLabel("每页数量:")
        size_label.setObjectName("fieldLabel")
        self.size_input = QSpinBox()
        self.size_input.setRange(1, 100000)
        self.size_input.setValue(int(settings.get('query.default_size', 100)))
        self.size_input.setMinimumHeight(32)
        self.size_input.setFixedWidth(110)
        self.size_input.setToolTip("每页获取的结果条数；超过 100 会自动分块请求，翻页时每次请求该数量")

        time_label = QLabel("活跃时间:")
        time_label.setObjectName("fieldLabel")
        self.time_range_combo = QComboBox()
        self.time_range_combo.addItems(["全部", "月活（近30天）", "半年活（近180天）", "年活（近365天）"])
        self.time_range_combo.setMinimumHeight(32)
        self.time_range_combo.setMinimumWidth(150)
        self.time_range_combo.setToolTip(
            "按资产活跃/测绘时间筛选：月活=近30天，半年活=近180天，年活=近365天"
        )
        saved_range = settings.get('query.time_range', 'all')
        range_keys = ['all', 'month', 'half_year', 'year']
        self.time_range_combo.setCurrentIndex(
            range_keys.index(saved_range) if saved_range in range_keys else 0
        )

        format_label = QLabel("输出格式:")
        format_label.setObjectName("fieldLabel")
        self.format_combo = QComboBox()
        self.format_combo.addItems(["JSON", "CSV", "URL格式"])
        default_format = str(settings.get('query.default_format', 'CSV')).upper()
        format_index = {'JSON': 0, 'CSV': 1, 'URL格式': 2, 'URL': 2}.get(default_format, 1)
        self.format_combo.setCurrentIndex(format_index)
        self.format_combo.setMinimumHeight(32)
        self.format_combo.setFixedWidth(110)
        self.format_combo.currentTextChanged.connect(self._on_format_changed)

        self.latest_checkbox = QCheckBox("最新数据")
        self.latest_checkbox.setToolTip("对应接口 latest 参数，优先返回最新测绘数据")
        self.latest_checkbox.setChecked(bool(settings.get('query.latest', True)))

        self.ignore_cache_checkbox = QCheckBox("忽略缓存")
        self.ignore_cache_checkbox.setToolTip("对应接口 ignore_cache 参数，强制重新查询")
        self.ignore_cache_checkbox.setChecked(bool(settings.get('query.ignore_cache', False)))

        options_row.addWidget(size_label)
        options_row.addWidget(self.size_input)
        options_row.addSpacing(10)
        options_row.addWidget(time_label)
        options_row.addWidget(self.time_range_combo)
        options_row.addSpacing(10)
        options_row.addWidget(format_label)
        options_row.addWidget(self.format_combo)
        options_row.addSpacing(10)
        options_row.addWidget(self.latest_checkbox)
        options_row.addWidget(self.ignore_cache_checkbox)
        options_row.addStretch()
        layout.addLayout(options_row)

        # 细进度条 + 状态文本
        progress_row = QHBoxLayout()
        progress_row.setSpacing(10)
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 1)
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setFixedHeight(8)
        self.progress_bar.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        self.status_label = QLabel()
        self.status_label.setObjectName("statusLabel")
        self.status_label.setMinimumWidth(180)
        progress_row.addWidget(self.progress_bar, 1)
        progress_row.addWidget(self.status_label)
        layout.addLayout(progress_row)

        return card

    def _build_sidebar_panel(self) -> QWidget:
        """Quake 官网风格左侧筛选栏（ICON / 端口 / 服务协议 / 操作系统 / 国家等）"""
        card = StyledWidget()
        card.setFixedWidth(252)
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(12, 12, 8, 12)
        card_layout.setSpacing(8)

        header = QHBoxLayout()
        header.setSpacing(6)
        title = QLabel("筛选")
        title.setObjectName("sectionTitle")
        self.sidebar_toggle_button = QPushButton("展开全部")
        self.sidebar_toggle_button.setObjectName("sidebarAction")
        self.sidebar_toggle_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.sidebar_toggle_button.clicked.connect(self._toggle_all_facets)
        header.addWidget(title)
        header.addStretch()
        header.addWidget(self.sidebar_toggle_button)
        card_layout.addLayout(header)

        scroll = QScrollArea()
        scroll.setObjectName("sidebarScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        self.sidebar_content = QWidget()
        self.sidebar_content.setObjectName("sidebarContent")
        self.sidebar_content_layout = QVBoxLayout(self.sidebar_content)
        self.sidebar_content_layout.setContentsMargins(0, 0, 0, 0)
        self.sidebar_content_layout.setSpacing(2)
        self.sidebar_content_layout.setAlignment(Qt.AlignmentFlag.AlignTop)

        self._show_sidebar_message("执行查询后显示筛选统计")
        scroll.setWidget(self.sidebar_content)
        card_layout.addWidget(scroll, 1)
        return card

    def _open_syntax_hint(self):
        """打开语法提示弹窗，点击示例后插入查询输入框"""
        dialog = SyntaxHintDialog(self)
        dialog.exampleSelected.connect(self._insert_syntax_example)
        dialog.exec()

    def _insert_syntax_example(self, template: str):
        """把语法示例插入查询框；若已有查询则用 AND 追加（组合示例加括号）"""
        current = self.query_input.text().strip()
        base = self._format_query(current) if current else ''
        if not base:
            new_text = template
        elif any(op in template for op in (' AND ', ' OR ', ' NOT ', '(')):
            new_text = f"({base}) AND ({template})"
        else:
            new_text = f"{base} AND {template}"

        self.query_input.setText(new_text)
        self.query_input.setFocus()
        quote_idx = new_text.rfind('""')
        if quote_idx >= 0:
            self.query_input.setCursorPosition(quote_idx + 1)
        else:
            self.query_input.setCursorPosition(len(new_text))

    def _build_results_panel(self) -> QWidget:
        """Quake 风格结果区：左侧筛选栏 + 右侧结果统计/导出/表格/JSON/详情面板"""
        container = QWidget()
        container_layout = QHBoxLayout(container)
        container_layout.setContentsMargins(0, 0, 0, 0)
        container_layout.setSpacing(12)
        container_layout.addWidget(self._build_sidebar_panel())

        card = StyledWidget()
        layout = QVBoxLayout(card)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)

        header = QHBoxLayout()
        header.setSpacing(10)
        title = QLabel("查询结果")
        title.setObjectName("sectionTitle")
        self.summary_label = QLabel("暂无查询结果")
        self.summary_label.setObjectName("mutedLabel")
        self.export_button = QPushButton("导出结果")
        self.export_button.setObjectName("primaryButton")
        self.export_button.setMinimumHeight(32)
        self.export_button.setMinimumWidth(96)
        self.export_button.setEnabled(False)
        self.export_button.clicked.connect(self.export_results)
        header.addWidget(title)
        header.addWidget(self.summary_label)
        header.addStretch()
        header.addWidget(self.export_button)
        layout.addLayout(header)

        # 结果区：左侧结果表 + 右侧详情面板
        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setChildrenCollapsible(False)

        self.table = QTableWidget()
        self._table_fields = get_export_fields()
        fields = self._table_fields
        self.table.setColumnCount(len(fields))
        self.table.setHorizontalHeaderLabels([FIELD_LABELS.get(f, f) for f in fields])
        self.table.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.setSortingEnabled(True)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(40)

        header_view = self.table.horizontalHeader()
        header_view.setStretchLastSection(True)
        header_view.setSectionsClickable(True)
        header_view.setSectionsMovable(True)
        header_view.setHighlightSections(True)
        header_view.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        header_view.sectionMoved.connect(self._on_table_section_moved)

        self.table.cellClicked.connect(self._on_cell_clicked)
        self.table.cellDoubleClicked.connect(self._show_item_detail)
        self.table.itemSelectionChanged.connect(self._on_table_selection_changed)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._show_table_context_menu)

        detail_container = QWidget()
        detail_container.setObjectName("detailPanel")
        detail_container.setMinimumWidth(340)
        detail_layout = QVBoxLayout(detail_container)
        detail_layout.setContentsMargins(10, 8, 10, 8)
        detail_layout.setSpacing(6)

        self.detail_placeholder = QLabel("点击表格中的一行\n查看资产详情")
        self.detail_placeholder.setObjectName("placeholderLabel")
        self.detail_placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.detail_placeholder.setWordWrap(True)

        self.detail_view = DataDetailView(self.theme, detail_container)
        self.detail_view.setVisible(False)

        detail_layout.addWidget(self.detail_placeholder, 1)
        detail_layout.addWidget(self.detail_view, 1)

        self.splitter.addWidget(self.table)
        self.splitter.addWidget(detail_container)
        self.splitter.setStretchFactor(0, 1)
        self.splitter.setStretchFactor(1, 0)
        self.splitter.setSizes([820, 360])
        layout.addWidget(self.splitter, 1)

        # 分页栏（上一页 / 下一页；已访问页面使用本地缓存，不重复请求）
        footer = QHBoxLayout()
        footer.setSpacing(8)
        self.page_info_label = QLabel("暂无分页信息")
        self.page_info_label.setObjectName("mutedLabel")
        self.prev_page_button = QPushButton("上一页")
        self.prev_page_button.setObjectName("pageButton")
        self.prev_page_button.setMinimumHeight(30)
        self.prev_page_button.setMinimumWidth(76)
        self.prev_page_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.prev_page_button.setEnabled(False)
        self.prev_page_button.clicked.connect(self._go_prev_page)
        self.next_page_button = QPushButton("下一页")
        self.next_page_button.setObjectName("pageButton")
        self.next_page_button.setMinimumHeight(30)
        self.next_page_button.setMinimumWidth(76)
        self.next_page_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.next_page_button.setEnabled(False)
        self.next_page_button.clicked.connect(self._go_next_page)
        footer.addWidget(self.page_info_label)
        footer.addStretch()
        footer.addWidget(self.prev_page_button)
        footer.addWidget(self.next_page_button)
        layout.addLayout(footer)

        container_layout.addWidget(card, 1)
        return container

    # ==================== 左侧筛选栏 ====================
    def _clear_sidebar(self):
        while self.sidebar_content_layout.count():
            item = self.sidebar_content_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self.facet_sections = {}
        self._favicon_item_buttons = {}

    def _show_sidebar_message(self, text: str):
        self._clear_sidebar()
        self.sidebar_content_layout.addSpacing(18)
        label = QLabel(text)
        label.setObjectName("mutedLabel")
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        label.setWordWrap(True)
        self.sidebar_content_layout.addWidget(label)

    def _set_sidebar_loading(self):
        self._show_sidebar_message("正在加载筛选统计...")
        self.sidebar_toggle_button.setEnabled(False)

    def _toggle_all_facets(self, checked: bool = False):
        if not self.facet_sections:
            return
        any_collapsed = any(not sec.expanded for sec in self.facet_sections.values())
        expand = any_collapsed
        for sec in self.facet_sections.values():
            sec.set_expanded(expand)
        self.sidebar_toggle_button.setText("收起全部" if expand else "展开全部")

    @classmethod
    def _make_favicon_icon(cls, data_b64: Optional[str]) -> Optional[QIcon]:
        if not data_b64:
            return None
        text = data_b64.strip()
        if text.startswith('data:'):
            text = text.partition(',')[2].strip()
        raw = None
        try:
            raw = base64.b64decode(text, validate=False)
        except Exception:
            try:
                raw = base64.urlsafe_b64decode(text + '=' * (-len(text) % 4))
            except Exception:
                return None
        return cls._make_favicon_icon_from_bytes(raw)

    @staticmethod
    def _make_favicon_icon_from_bytes(raw: Optional[bytes]) -> Optional[QIcon]:
        if not raw:
            return None
        pixmap = QPixmap()
        if pixmap.loadFromData(raw) and not pixmap.isNull():
            return QIcon(pixmap)
        return None

    def _compute_local_aggregations(self, data: List[Dict[str, Any]]):
        """聚合接口不可用时，从当前结果本地统计左侧筛选栏数据"""
        counters: Dict[str, Counter] = defaultdict(Counter)
        service_versions: Dict[str, Counter] = defaultdict(Counter)
        app_versions: Dict[str, Counter] = defaultdict(Counter)
        favicon_icons: Dict[str, QIcon] = {}
        favicon_urls: Dict[str, str] = {}

        for item in data:
            if not isinstance(item, dict):
                continue
            service = item.get('service') if isinstance(item.get('service'), dict) else {}
            http = service.get('http') if isinstance(service.get('http'), dict) else {}
            location = item.get('location') if isinstance(item.get('location'), dict) else {}

            port = item.get('port')
            if port not in (None, ''):
                counters['port'][str(port)] += 1

            svc_name = service.get('name') or item.get('service_name')
            if svc_name:
                counters['service_and_version'][str(svc_name)] += 1
                if service.get('version'):
                    service_versions[str(svc_name)][str(service.get('version'))] += 1

            os_value = item.get('os') or service.get('os') or item.get('os_version')
            if os_value:
                counters['os'][str(os_value)] += 1

            country = location.get('country_cn')
            if country:
                counters['country'][str(country)] += 1
            province = location.get('province_cn')
            if province:
                counters['province'][str(province)] += 1
            city = location.get('city_cn')
            if city:
                counters['city'][str(city)] += 1

            for key, value in (
                ('isp', item.get('isp') or location.get('isp')),
                ('asn', item.get('asn')),
                ('org', item.get('org')),
                ('server', item.get('server') or http.get('server')),
                ('title', item.get('title') or http.get('title')),
            ):
                if value:
                    counters[key][str(value)] += 1

            app_val = item.get('app') or service.get('product')
            if app_val:
                app_name = app_val.get('name') if isinstance(app_val, dict) else app_val
                if app_name:
                    counters['app_and_version'][str(app_name)] += 1
                    if isinstance(app_val, dict) and app_val.get('version'):
                        app_versions[str(app_name)][str(app_val.get('version'))] += 1

            for key in ('catalog', 'type', 'level', 'vendor'):
                value = item.get(key)
                if value:
                    if isinstance(value, list):
                        for v in value:
                            counters[key][str(v)] += 1
                    else:
                        counters[key][str(value)] += 1

            fav_hash, fav_data, fav_url = extract_favicon(item)
            if fav_hash:
                counters['favicon'][fav_hash] += 1
                if fav_hash in self._favicon_icon_cache:
                    favicon_icons.setdefault(fav_hash, self._favicon_icon_cache[fav_hash])
                if fav_data and fav_hash not in favicon_icons:
                    icon = self._make_favicon_icon(fav_data)
                    if icon is not None:
                        favicon_icons[fav_hash] = icon
                        self._favicon_icon_cache[fav_hash] = icon
                if fav_url:
                    favicon_urls[fav_hash] = fav_url
                    self._favicon_url_cache[fav_hash] = fav_url

        # 补充使用缓存的图标 / URL
        for fav_hash in list(counters['favicon'].keys()):
            if fav_hash not in favicon_icons and fav_hash in self._favicon_icon_cache:
                favicon_icons[fav_hash] = self._favicon_icon_cache[fav_hash]
            if fav_hash not in favicon_urls and fav_hash in self._favicon_url_cache:
                favicon_urls[fav_hash] = self._favicon_url_cache[fav_hash]

        return counters, service_versions, app_versions, favicon_icons, favicon_urls

    @staticmethod
    def _aggregation_entries(raw: Any) -> List[Dict[str, Any]]:
        """把聚合接口的常见包装结构统一展开为 bucket 列表。"""
        if isinstance(raw, list):
            return [entry for entry in raw if isinstance(entry, dict)]
        if not isinstance(raw, dict):
            return []
        for wrapper in ('buckets', 'data', 'items', 'values', 'results'):
            nested = raw.get(wrapper)
            if isinstance(nested, list):
                return [entry for entry in nested if isinstance(entry, dict)]
        # 少数接口返回 {"分类名称": count} 形式的键值映射。
        return [
            {'key': name, 'doc_count': count}
            for name, count in raw.items()
            if isinstance(count, (int, float)) and not isinstance(count, bool)
        ]

    @staticmethod
    def _extract_server_items(server_agg: Dict[str, Any], spec: Dict[str, Any]) -> List[Dict[str, Any]]:
        """解析 /api/aggregations 返回的分类数据"""
        key = spec['key']
        if key == 'favicon':
            raw = server_agg.get('favicon') or []
        elif key == 'country':
            raw = (server_agg.get('country_extra') or server_agg.get('country_code')
                   or server_agg.get('country') or [])
        elif key == 'service_and_version':
            raw = server_agg.get('service_and_version') or server_agg.get('service') or []
        elif key == 'app_and_version':
            raw = server_agg.get('app_and_version') or server_agg.get('app') or []
        elif key == 'province':
            raw = (server_agg.get('province') or server_agg.get('province_of_china')
                   or server_agg.get('province_cn') or [])
        else:
            raw = server_agg.get(key) or []

        entries = MainWindow._aggregation_entries(raw)
        if not entries:
            return []

        query_field = spec['query_field']
        items: List[Dict[str, Any]] = []
        for entry in entries:
            val = entry.get('key', entry.get('name'))
            if val is None:
                candidate = entry.get('value')
                # value 可能是计数指标，不能把它当作分类名称。
                if not isinstance(candidate, (int, float)) or isinstance(candidate, bool):
                    val = candidate
            if val is None or str(val).strip() == '':
                continue
            val_str = str(val)
            count_val = entry.get('doc_count', entry.get('count'))
            if count_val is None and isinstance(entry.get('value'), (int, float)):
                count_val = entry.get('value')
            try:
                doc_count = int(count_val or 0)
            except (TypeError, ValueError):
                doc_count = 0
            item = {
                'key': val_str,
                'doc_count': doc_count,
                'condition': make_condition(query_field, val_str),
                'children': [],
            }
            if key == 'favicon':
                item['icon_slot'] = True
            versions = MainWindow._aggregation_entries(entry.get('version'))
            if versions and key in ('service_and_version', 'app_and_version'):
                child_field = 'version' if key == 'service_and_version' else 'app_version'
                parent_cond = item['condition']
                for ver in versions[:5]:
                    ver_key = ver.get('key', ver.get('name'))
                    if ver_key is None or str(ver_key).strip() == '':
                        continue
                    ver_count = ver.get('doc_count', ver.get('count', 0))
                    try:
                        ver_count = int(ver_count or 0)
                    except (TypeError, ValueError):
                        ver_count = 0
                    item['children'].append({
                        'key': str(ver_key),
                        'doc_count': ver_count,
                        'condition': f"({parent_cond}) AND ({make_condition(child_field, str(ver_key))})",
                    })
            items.append(item)
        items.sort(key=lambda x: x.get('doc_count', 0), reverse=True)
        return items[:5]

    @staticmethod
    def _build_local_items(counters, service_versions, app_versions, favicon_icons,
                           spec: Dict[str, Any]) -> List[Dict[str, Any]]:
        key = spec['key']
        counter = counters.get(key) or Counter()
        query_field = LOCAL_QUERY_FIELDS.get(key, spec['query_field'])
        items: List[Dict[str, Any]] = []
        limit = 30 if key == 'favicon' else 5
        for value, count in counter.most_common(limit):
            item = {
                'key': str(value),
                'doc_count': int(count),
                'condition': make_condition(query_field, str(value)),
                'children': [],
            }
            if key == 'favicon':
                item['icon'] = favicon_icons.get(str(value))
                item['icon_slot'] = True
            elif key == 'service_and_version':
                for ver, vcount in service_versions.get(str(value), Counter()).most_common(5):
                    parent_cond = make_condition('service', str(value))
                    item['children'].append({
                        'key': str(ver),
                        'doc_count': int(vcount),
                        'condition': f"({parent_cond}) AND ({make_condition('version', str(ver))})",
                    })
            elif key == 'app_and_version':
                for ver, vcount in app_versions.get(str(value), Counter()).most_common(5):
                    parent_cond = make_condition('app', str(value))
                    item['children'].append({
                        'key': str(ver),
                        'doc_count': int(vcount),
                        'condition': f"({parent_cond}) AND ({make_condition('app_version', str(ver))})",
                    })
            items.append(item)
        return items

    def _build_favicon_items_from_api(self, entries: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """解析 /api/query/icon/aggregation 返回的 favicon 列表（含图片）"""
        items: List[Dict[str, Any]] = []
        for entry in self._aggregation_entries(entries):
            raw_key = entry.get('key') or entry.get('hash') or entry.get('favicon')
            if raw_key is None or str(raw_key).strip() == '':
                continue
            fav_hash = str(raw_key).strip()
            data_b64 = entry.get('data') if isinstance(entry.get('data'), str) else None
            url = entry.get('s3_url') or entry.get('url')
            icon = self._favicon_icon_cache.get(fav_hash)
            if icon is None and data_b64:
                icon = self._make_favicon_icon(data_b64)
                if icon is not None:
                    self._favicon_icon_cache[fav_hash] = icon
            if isinstance(url, str) and url.strip():
                self._favicon_url_cache[fav_hash] = url.strip()
            count_val = entry.get('doc_count', entry.get('count'))
            if count_val is None and isinstance(entry.get('value'), (int, float)):
                count_val = entry.get('value')
            try:
                doc_count = int(count_val or 0)
            except (TypeError, ValueError):
                doc_count = 0
            items.append({
                'key': fav_hash,
                'doc_count': doc_count,
                'condition': make_condition('favicon', fav_hash),
                'children': [],
                'icon': icon,
                'icon_slot': True,
            })
        items.sort(key=lambda x: x.get('doc_count', 0), reverse=True)
        return items[:30]

    def _populate_sidebar(self, server_agg: Dict[str, Any], results_data: List[Dict[str, Any]],
                          favicon_items: Optional[List[Dict[str, Any]]] = None,
                          allow_local_fallback: bool = True):
        """使用聚合结果填充左侧筛选栏。

        双通道模式下 Cookie 是左侧唯一数据源，Cookie 聚合未返回的分类
        不用 API Key 当前页数据补齐，避免第一页先显示错误的临时统计。
        """
        self.sidebar_content.setUpdatesEnabled(False)
        try:
            self._clear_sidebar()
            server_agg = server_agg if isinstance(server_agg, dict) else {}
            favicon_api_items = self._build_favicon_items_from_api(favicon_items or [])
            local_cache = None

            def local_values():
                nonlocal local_cache
                if local_cache is None:
                    combined = []
                    try:
                        for cached_page in (self._page_cache or {}).values():
                            if isinstance(cached_page, dict):
                                combined.extend(cached_page.get('data', []) or [])
                    except Exception:
                        combined = []
                    if not combined:
                        combined = list(results_data or [])
                    local_cache = self._compute_local_aggregations(combined)
                return local_cache

            visible_count = 0
            for spec in FACET_SPECS:
                source_note = "数据来源：服务端聚合（全量查询结果）"
                if spec['key'] == 'favicon':
                    if favicon_api_items:
                        items = favicon_api_items
                    elif allow_local_fallback:
                        values = local_values()
                        items = self._build_local_items(*values[:4], spec)
                        source_note = "数据来源：当前已加载结果（服务端图标聚合不可用）"
                    else:
                        items = []
                else:
                    items = self._extract_server_items(server_agg, spec)
                    if not items and allow_local_fallback:
                        values = local_values()
                        items = self._build_local_items(*values[:4], spec)
                        source_note = "数据来源：当前已加载结果（服务端聚合不可用）"
                if not items:
                    continue
                section = FacetSection(
                    spec['title'], items, expanded=spec['expanded'],
                    parent=self.sidebar_content, source_note=source_note,
                )
                section.filterRequested.connect(self._on_facet_selected)
                self.sidebar_content_layout.addWidget(section)
                self.facet_sections[spec['key']] = section
                if spec['key'] == 'favicon':
                    self._favicon_item_buttons = {
                        key: btn for key, btn in section.item_buttons
                    }
                visible_count += 1

            if visible_count == 0:
                self._show_sidebar_message("暂无筛选项")
                self.sidebar_toggle_button.setEnabled(False)
                self.sidebar_toggle_button.setText("展开全部")
            else:
                self.sidebar_toggle_button.setEnabled(True)
                self.sidebar_toggle_button.setText("展开全部")
        finally:
            self.sidebar_content.setUpdatesEnabled(True)

        # 若只有 URL 没有 base64，后台下载 favicon 图片后回填
        self._schedule_favicon_icon_loads()

    def _schedule_favicon_icon_loads(self):
        """为缺少 base64 的 ICON 项后台下载 favicon 图片"""
        if not self._favicon_item_buttons:
            return
        if self._favicon_worker is not None and self._favicon_worker.isRunning():
            return

        tasks: List[Tuple[str, str]] = []
        for fav_hash, btn in self._favicon_item_buttons.items():
            if fav_hash in self._favicon_icon_cache:
                btn.set_icon(self._favicon_icon_cache[fav_hash])
                continue
            if fav_hash in self._favicon_pending:
                continue
            url = self._favicon_url_cache.get(fav_hash)
            if url:
                tasks.append((fav_hash, url))
        if not tasks:
            return

        for fav_hash, _ in tasks:
            self._favicon_pending.add(fav_hash)
        self._favicon_worker = FaviconWorker(tasks, self)
        self._favicon_worker.iconLoaded.connect(self._on_favicon_loaded)
        self._favicon_worker.finished.connect(
            lambda hs=[h for h, _ in tasks]: self._on_favicon_worker_finished(hs)
        )
        self._favicon_worker.start()

    def _on_favicon_loaded(self, fav_hash: str, raw: bytes):
        icon = self._make_favicon_icon_from_bytes(raw)
        if icon is None:
            return
        self._favicon_icon_cache[fav_hash] = icon
        btn = self._favicon_item_buttons.get(fav_hash)
        if btn is not None:
            btn.set_icon(icon)

    def _on_favicon_worker_finished(self, hashes: List[str]):
        for fav_hash in hashes:
            self._favicon_pending.discard(fav_hash)
        self._favicon_worker = None
        self._schedule_favicon_icon_loads()

    def _on_facet_selected(self, condition: str):
        """点击左侧筛选项：把条件追加到查询语句并立即重新查询（对齐官网交互）"""
        if not condition:
            return
        new_query = self._compose_filtered_query(self.query_input.text(), condition)
        self.query_input.setText(new_query)
        self.perform_query()

    def _compose_filtered_query(self, current_query: str, condition: str) -> str:
        current = (current_query or '').strip()
        base = self._format_query(current) if current else ''
        if not base:
            return condition
        if condition in base or condition in current:
            return base
        if ' AND ' in condition:
            return f"({base}) AND ({condition})"
        return f"({base}) AND {condition}"

    def setup_table_styles(self):
        """Setup table styles and dimensions"""
        self.table.verticalHeader().setDefaultSectionSize(40)
        self.table.horizontalHeader().setDefaultSectionSize(160)
        self.table.horizontalHeader().setMinimumSectionSize(80)

        column_widths = {
            'ip': 140,
            'port': 80,
            'domain': 240,
            'hostname': 200,
            'service.http.title': 240,
            'service.name': 120,
            'service.http.host': 180,
            'location.country_cn': 90,
            'location.province_cn': 100,
            'location.city_cn': 100,
            'time': 170,
            'org': 160,
        }
        for col, field in enumerate(getattr(self, '_table_fields', get_export_fields())):
            if field in column_widths:
                self.table.setColumnWidth(col, column_widths[field])

        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.setHorizontalScrollMode(QTableWidget.ScrollMode.ScrollPerPixel)
        self.table.setVerticalScrollMode(QTableWidget.ScrollMode.ScrollPerPixel)

    # ==================== 查询流程 ====================
    def perform_query(self):
        """Execute the query"""
        # 左侧筛选项可以在聚合线程仍运行时触发新查询；先让旧请求
        # 停止并通过查询序号丢弃晚返回结果，避免旧统计覆盖新查询。
        self._cancel_query()
        sidebar_loading = False
        try:
            auth_mode = self.auth_mode
            if auth_mode == 'cookie':
                if not self.cookie_value:
                    raise ValueError("请先在右上角「认证设置」中填写 Cookie，或切换到 API Key 认证")
                cookies = self._parse_cookies(self.cookie_value)
                api_key = None
            else:
                if not self.api_key_value:
                    raise ValueError("请先在右上角「认证设置」中填写 API Key")
                cookies = None
                api_key = self.api_key_value

            raw_query = self.query_input.text().strip()
            if not raw_query:
                raise ValueError("请输入查询语句")
            self._add_query_history(raw_query)

            time_ranges = ['all', 'month', 'half_year', 'year']
            time_range = time_ranges[self.time_range_combo.currentIndex()]
            latest = self.latest_checkbox.isChecked()
            ignore_cache = self.ignore_cache_checkbox.isChecked()
            settings.set('query.time_range', time_range, save=False)
            settings.set('query.latest', latest, save=False)
            settings.set('query.ignore_cache', ignore_cache, save=False)
            settings.save_config()

            # 重置界面状态
            self.progress_bar.setRange(0, 1)
            self.progress_bar.setValue(0)
            self.status_label.setText("")
            self.summary_label.setText("正在查询...")
            self.query_button.setEnabled(False)
            self.query_button.setText("查询中...")
            self.export_button.setEnabled(False)
            self._clear_detail()

            # 格式化查询字符串
            query = self._format_query(self.query_input.text().strip())
            logger.debug(f"Formatted query: {query}")

            # 创建查询管理器（支持 Cookie 或 API Key 认证）
            self.query_manager = QueryManager(
                cookies=cookies,
                api_key=api_key,
                time_range=time_range,
                latest=latest,
                ignore_cache=ignore_cache,
            )

            # 双通道模式：API Key 负责主查询和导出，Cookie 只负责网页端
            # ICON、左侧分类和独立 IP 聚合。两者使用完全相同的查询参数。
            aggregation_manager = self.query_manager
            if auth_mode == 'api_key' and self.cookie_value:
                try:
                    companion_cookies = self._parse_cookies(self.cookie_value)
                    aggregation_manager = QueryManager(
                        cookies=companion_cookies,
                        time_range=time_range,
                        latest=latest,
                        ignore_cache=ignore_cache,
                    )
                    logger.info(
                        "Using companion Cookie manager for ICON/facet aggregations; "
                        "API Key remains the primary result manager"
                    )
                except Exception as e:
                    logger.warning(f"Companion Cookie unavailable; using API Key aggregation fallback: {e}")

            size = self.size_input.value()
            self._page_size = size
            self._active_query = query
            self._active_query_manager = self.query_manager
            self._aggregation_query_manager = aggregation_manager
            self._aggregation_cookie_mode = (
                auth_mode == 'api_key'
                and aggregation_manager is not self.query_manager
            )
            self._last_server_agg = {}
            self._last_favicon_entries = []
            self._reset_pagination_state()
            self._query_seq += 1
            total_pages = (size + 99) // 100
            self.progress_bar.setRange(0, total_pages)
            self._query_start_time = time.time()

            max_workers = min(10, total_pages)  # 最大10个并发
            self._retain_worker_if_running(self.query_worker)
            self._cleanup_retired_workers()
            self.query_worker = QueryWorker(
                self.query_manager, query, size, max_workers,
                start_offset=0, fetch_aggregations=True,
            )
            self._set_sidebar_loading()
            sidebar_loading = True
            query_seq = self._query_seq
            self.query_worker.finished.connect(
                lambda results, s=query_seq: self.handle_query_results(results, s)
            )
            self.query_worker.error.connect(
                lambda message, s=query_seq: self.handle_query_error(message, s)
            )
            self.query_worker.progress.connect(self.update_progress)
            self.query_worker.status.connect(self.update_status)
            self._pagination_busy = True
            self.query_worker.start()

        except Exception as e:
            logger.error(f"Query setup failed: {str(e)}")
            self._pagination_busy = False
            if sidebar_loading:
                self._show_sidebar_message("执行查询后显示筛选统计")
            QMessageBox.critical(self, "错误", str(e))
            self.export_button.setEnabled(bool(self.results and self.results.get('data')))
            self.reset_query_button()

    def update_progress(self, current: int, total: int, status_msg: str):
        """Update progress display"""
        self.progress_bar.setRange(0, max(1, total))
        self.progress_bar.setValue(current)
        self.status_label.setText(status_msg)

    def update_status(self, status: str):
        """Update status message"""
        self.status_label.setText(status)

    def reset_query_button(self):
        """Reset query button state"""
        self.query_button.setEnabled(True)
        self.query_button.setText("查询")

    def handle_query_results(self, results, seq: Optional[int] = None):
        """Handle query results; ignore a worker belonging to an older query."""
        if seq is not None and seq != self._query_seq:
            logger.info(f"Ignoring stale query result (seq={seq}, current={self._query_seq})")
            return
        self.results = results if results else {'data': [], 'meta': {}}
        total = len(self.results.get('data', []))
        elapsed = (time.time() - self._query_start_time) if self._query_start_time else 0.0

        server_total = self._extract_total_results(self.results)
        self._total_results = server_total if server_total is not None else total
        self._current_page_index = 0
        self._page_cache = {0: self.results}
        self._last_query_elapsed = elapsed

        results_data = self.results.get('data', [])
        local_ips = set()
        for item in results_data:
            if isinstance(item, dict) and item.get('ip'):
                local_ips.add(str(item.get('ip')))
        self._unique_ip_count = len(local_ips)
        # 当前页未包含全部结果时，本地统计不完整，等待服务端聚合给出准确独立 IP
        self._unique_ip_partial = len(results_data) < self._total_results
        self._unique_ip_pending = self._unique_ip_partial
        self._update_views()
        # Cookie 双通道模式下，左侧必须等待 Cookie 全量聚合结果；
        # 不先展示第一页本地统计，避免用户把临时数据当成最终数据。
        if self._aggregation_cookie_mode:
            self._show_sidebar_message("正在通过 Cookie 加载全量筛选统计...")
        else:
            self._populate_sidebar({}, results_data)
        aggregation_manager = getattr(
            self, '_aggregation_query_manager', self._active_query_manager
        )
        self._start_aggregation_worker(
            self._query_seq, aggregation_manager, self._active_query, results_data
        )

        if total > 0:
            self.status_label.setText(
                f"查询完成，本页 {total} 条 / 共 {self._total_results} 条"
            )
            self.summary_label.setText(self._query_summary_text(elapsed, page_index=0))
            self.progress_bar.setRange(0, max(1, self.progress_bar.maximum()))
            self.progress_bar.setValue(self.progress_bar.maximum())
            self.export_button.setEnabled(True)
        else:
            self.status_label.setText("未找到匹配结果")
            self.summary_label.setText(self._query_summary_text(elapsed, page_index=None))
            self.export_button.setEnabled(False)

        self._pagination_busy = False
        self._update_pagination_controls()

        # 查询完成后刷新一下 API Key 余额（查询可能消耗额度）
        if self.auth_mode == 'api_key' and self.api_key_value:
            self.refresh_key_balance()

        self.reset_query_button()

    def _query_summary_text(self, elapsed: Optional[float] = None,
                            page_index: Optional[int] = None) -> str:
        """结果统计文本：共 X 条结果，含 Y 个独立IP，用时 Z 秒"""
        if elapsed is None:
            elapsed = getattr(self, '_last_query_elapsed', 0.0)
        total = getattr(self, '_total_results', 0) or 0
        unique = getattr(self, '_unique_ip_count', 0) or 0
        if self._unique_ip_pending:
            ip_part = "独立IP统计中"
        elif self._unique_ip_partial:
            ip_part = f"含 {unique:,} 个独立IP（已加载部分）"
        else:
            ip_part = f"含 {unique:,} 个独立IP"
        text = (
            f"共 {total:,} 条结果，{ip_part}，"
            f"用时 {elapsed:.3f} 秒"
        )
        if (page_index is not None and self._page_size > 0 and total > self._page_size):
            total_pages = max(1, (total + self._page_size - 1) // self._page_size)
            text += f" · 当前第 {page_index + 1}/{total_pages} 页"
        return text

    def _retain_worker_if_running(self, worker):
        """保留被替换的线程，避免仍在执行 HTTP 请求时失去引用。"""
        if worker is not None and worker.isRunning() and worker not in self._retired_workers:
            self._retired_workers.append(worker)

    def _cleanup_retired_workers(self):
        self._retired_workers = [
            worker for worker in self._retired_workers
            if worker is not None and worker.isRunning()
        ]

    def _start_aggregation_worker(self, seq: int, query_manager, query: str,
                                  results_data: List[Dict[str, Any]]):
        """在后台加载服务端聚合统计，不阻塞主结果渲染"""
        self._retain_worker_if_running(self.aggregation_worker)
        self._cleanup_retired_workers()
        if query_manager is None or not query or not hasattr(query_manager, 'fetch_aggregations'):
            self._unique_ip_pending = False
            if self.results and self._total_results > 0:
                self.summary_label.setText(self._query_summary_text(page_index=self._current_page_index))
            return
        self.aggregation_worker = AggregationWorker(
            query_manager, query, expected_total=self._total_results, parent=self
        )
        self.aggregation_worker.finished.connect(
            lambda agg, s=seq: self._handle_aggregation_results(s, agg)
        )
        self.aggregation_worker.start()

    def _handle_aggregation_results(self, seq: int, payload: Any):
        if seq != self._query_seq:
            return
        unique_ip = None
        aggregation_status = ''
        aggregation_message = ''
        final_stage = False
        if isinstance(payload, dict):
            aggregations = payload
            favicons = None
        elif isinstance(payload, tuple):
            final_stage = True
            if len(payload) >= 5:
                aggregations, favicons, unique_ip = payload[0], payload[1], payload[2]
                aggregation_status, aggregation_message = str(payload[3] or ''), str(payload[4] or '')
            elif len(payload) >= 3:
                aggregations, favicons, unique_ip = payload[0], payload[1], payload[2]
            elif len(payload) == 2:
                aggregations, favicons = payload
            else:
                aggregations, favicons = (payload[0] if payload else {}), []
        else:
            aggregations, favicons = {}, []
            final_stage = True

        if isinstance(aggregations, dict) and aggregations:
            self._last_server_agg = aggregations
        server_agg = self._last_server_agg if isinstance(self._last_server_agg, dict) else {}

        if favicons is not None:
            self._last_favicon_entries = favicons if isinstance(favicons, list) else []
        favicon_items = self._last_favicon_entries

        if final_stage:
            self._unique_ip_pending = False
            if unique_ip is not None:
                try:
                    self._unique_ip_count = int(unique_ip)
                    self._unique_ip_partial = False
                except (TypeError, ValueError):
                    pass
            exporting = bool(self.export_worker is not None and self.export_worker.isRunning())
            if self.results and self._total_results > 0 and not exporting and not self._pagination_busy:
                self.summary_label.setText(
                    self._query_summary_text(page_index=self._current_page_index)
                )

        fallback_data: List[Dict[str, Any]] = []
        page0 = self._page_cache.get(0) if isinstance(self._page_cache, dict) else None
        if isinstance(page0, dict):
            fallback_data = page0.get('data', []) or []
        elif self.results:
            fallback_data = self.results.get('data', []) or []

        if server_agg or favicon_items:
            self._populate_sidebar(
                server_agg,
                fallback_data,
                favicon_items=favicon_items,
                allow_local_fallback=not self._aggregation_cookie_mode,
            )
        elif final_stage and self._aggregation_cookie_mode:
            if aggregation_status == 'timeout':
                message = "Cookie 聚合请求超时，可能是网络或 Quake 接口响应较慢，请稍后重试"
            elif aggregation_status == 'auth':
                message = "Cookie 聚合接口拒绝访问，Cookie 可能已过期或权限不足"
            elif aggregation_status in ('network_error', 'http_error'):
                message = "Cookie 聚合网络请求失败，请检查网络、代理或 Quake 服务状态"
            elif aggregation_status == 'empty':
                message = "Cookie 聚合接口返回空数据，可能是该查询没有可展示的分类"
            else:
                message = "Cookie 聚合未返回数据，请检查 Cookie、网络或接口响应"
            if aggregation_message:
                logger.info(f"Sidebar aggregation status: {aggregation_status}: {aggregation_message}")
            self._show_sidebar_message(message)

    def handle_query_error(self, error_msg: str, seq: Optional[int] = None):
        """Handle query error; ignore an error from an older query worker."""
        if seq is not None and seq != self._query_seq:
            logger.info(f"Ignoring stale query error (seq={seq}, current={self._query_seq})")
            return
        self._query_seq += 1
        self._last_server_agg = {}
        self._last_favicon_entries = []
        self._pagination_busy = False
        self.status_label.setText(f"查询失败：{error_msg}")
        self.summary_label.setText("查询失败")
        self.progress_bar.setValue(0)
        self._show_sidebar_message("暂无筛选统计")
        self.export_button.setEnabled(bool(self.results and self.results.get('data')))
        self.reset_query_button()
        QMessageBox.critical(self, "查询失败", error_msg)

    def closeEvent(self, event):
        """关闭窗口前停止所有后台线程，避免 QThread 被提前销毁。"""
        self._save_page_config()
        self._cancel_query()
        workers = (
            self.query_worker,
            self.aggregation_worker,
            self.balance_worker,
            self._cookie_validation_worker,
            *self._cookie_validation_workers,
            *self._retired_workers,
            self.export_worker,
            self._favicon_worker,
        )
        for worker in workers:
            if worker is not None and worker.isRunning():
                worker.requestInterruption()
        for worker in workers:
            if worker is not None and worker.isRunning():
                # 网络请求均设置了超时；等待线程完整退出，避免 Qt 在
                # 窗口销毁后报告“QThread: Destroyed while thread is still running”。
                worker.wait()
        super().closeEvent(event)

    def _cancel_query(self):
        """取消正在进行的查询，并使已经发出的结果信号失效。"""
        query_running = bool(self.query_worker and self.query_worker.isRunning())
        aggregation_running = bool(
            self.aggregation_worker and self.aggregation_worker.isRunning()
        )
        favicon_running = bool(self._favicon_worker and self._favicon_worker.isRunning())
        if query_running or aggregation_running or favicon_running:
            # QThread 的中断请求不会撤回已经发出的 HTTP 请求；递增序号可
            # 防止这些请求稍后返回时覆盖当前界面。
            self._query_seq += 1
            if query_running:
                self.query_worker.requestInterruption()
            if aggregation_running:
                self.aggregation_worker.requestInterruption()
            if favicon_running:
                self._favicon_worker.requestInterruption()
            self.status_label.setText("查询已取消")
    # ==================== 结果显示 / 分页 ====================
    @staticmethod
    def _extract_total_results(results: Optional[Dict[str, Any]]) -> Optional[int]:
        """从接口响应中提取服务端总结果数"""
        if not isinstance(results, dict):
            return None
        meta = results.get('meta')
        if isinstance(meta, dict):
            pagination = meta.get('pagination')
            if isinstance(pagination, dict) and pagination.get('total') is not None:
                try:
                    return int(pagination.get('total'))
                except (TypeError, ValueError):
                    pass
        if results.get('total') is not None:
            try:
                return int(results.get('total'))
            except (TypeError, ValueError):
                pass
        return None

    def _reset_pagination_state(self):
        """新查询开始时重置分页状态与页面缓存"""
        self._page_cache = {}
        self._current_page_index = 0
        self._total_results = 0
        self._pending_page_index = 0
        if hasattr(self, 'page_info_label'):
            self.page_info_label.setText("暂无分页信息")
            self.prev_page_button.setEnabled(False)
            self.next_page_button.setEnabled(False)

    def _update_pagination_controls(self):
        """根据总结果数、当前页和每页数量刷新分页按钮状态"""
        if not hasattr(self, 'page_info_label'):
            return
        total = self._total_results
        page_size = self._page_size
        if total <= 0 or page_size <= 0:
            self.page_info_label.setText("暂无分页信息")
            self.prev_page_button.setEnabled(False)
            self.next_page_button.setEnabled(False)
            return

        total_pages = max(1, (total + page_size - 1) // page_size)
        current = min(self._current_page_index + 1, total_pages)
        self.page_info_label.setText(
            f"第 {current} / {total_pages} 页 · 共 {total:,} 条结果（每页 {page_size} 条）"
        )
        busy = self._pagination_busy
        self.prev_page_button.setEnabled(not busy and self._current_page_index > 0)
        self.next_page_button.setEnabled(
            not busy and (self._current_page_index + 1) * page_size < total
        )

    def _go_prev_page(self):
        self._goto_page(self._current_page_index - 1)

    def _go_next_page(self):
        self._goto_page(self._current_page_index + 1)

    def _goto_page(self, page_index: int):
        """跳转到指定页：优先使用本地缓存（不重复请求/扣积分），否则按偏移量请求。"""
        if self._page_size <= 0 or self._total_results <= 0:
            return
        total_pages = max(1, (self._total_results + self._page_size - 1) // self._page_size)
        if page_index < 0 or page_index >= total_pages:
            return
        if self.query_worker is not None and self.query_worker.isRunning():
            return
        if self._active_query_manager is None or not self._active_query:
            return

        # 已访问过的页直接读缓存，不发起网络请求
        if page_index in self._page_cache:
            self._display_page_results(page_index, self._page_cache[page_index])
            return

        self._pending_page_index = page_index
        self.prev_page_button.setEnabled(False)
        self.next_page_button.setEnabled(False)
        self.query_button.setEnabled(False)
        self.query_button.setText("加载中...")
        self.progress_bar.setRange(0, 1)
        self.progress_bar.setValue(0)
        self.status_label.setText(f"正在加载第 {page_index + 1} 页...")
        self.summary_label.setText(
            f"共 {self._total_results:,} 条结果 · 正在加载第 {page_index + 1} 页..."
        )
        self._query_start_time = time.time()
        self._clear_detail()

        start_offset = page_index * self._page_size
        chunks = max(1, (self._page_size + 99) // 100)
        worker = QueryWorker(
            self._active_query_manager, self._active_query, self._page_size,
            min(10, chunks), start_offset=start_offset, fetch_aggregations=False,
        )
        self._retain_worker_if_running(self.query_worker)
        self._cleanup_retired_workers()
        self.query_worker = worker
        self._pagination_busy = True
        page_seq = self._query_seq
        worker.finished.connect(
            lambda results, idx=page_index, s=page_seq: self._handle_page_results(s, idx, results)
        )
        worker.error.connect(
            lambda message, s=page_seq: self._handle_page_error(s, message)
        )
        worker.progress.connect(self.update_progress)
        worker.status.connect(self.update_status)
        worker.start()

    def _display_page_results(self, page_index: int, results: Dict[str, Any]):
        """展示指定页结果（不重复拉取左侧筛选统计）"""
        self._current_page_index = page_index
        self.results = results if results else {'data': [], 'meta': {}}
        data_count = len(self.results.get('data', []))
        total_pages = max(1, (self._total_results + self._page_size - 1) // self._page_size) \
            if self._page_size > 0 and self._total_results > 0 else 1

        self._update_views()
        self.summary_label.setText(self._query_summary_text(page_index=page_index))
        self.status_label.setText(
            f"第 {page_index + 1} 页加载完成，本页 {data_count} 条"
        )
        self.progress_bar.setRange(0, max(1, self.progress_bar.maximum()))
        self.progress_bar.setValue(self.progress_bar.maximum())
        self.export_button.setEnabled(data_count > 0)
        self._update_pagination_controls()

    def _handle_page_results(self, seq: int, page_index: int,
                             results: Dict[str, Any]):
        """翻页请求完成；忽略属于旧查询的晚返回结果。"""
        if seq != self._query_seq:
            logger.info(f"Ignoring stale page result (seq={seq}, current={self._query_seq})")
            return
        self._pagination_busy = False
        self._page_cache[page_index] = results
        server_total = self._extract_total_results(results)
        if server_total is not None:
            self._total_results = server_total
        self._display_page_results(page_index, results)
        self.reset_query_button()
        if self.auth_mode == 'api_key' and self.api_key_value:
            self.refresh_key_balance()

    def _handle_page_error(self, seq: int, error_msg: str):
        """翻页失败时保留当前页结果并恢复分页按钮。"""
        if seq != self._query_seq:
            logger.info(f"Ignoring stale page error (seq={seq}, current={self._query_seq})")
            return
        self._pagination_busy = False
        self.status_label.setText(f"翻页失败：{error_msg}")
        self.summary_label.setText(f"共 {self._total_results:,} 条结果 · 翻页失败")
        self.progress_bar.setValue(0)
        self.reset_query_button()
        self._update_pagination_controls()
        QMessageBox.critical(self, "翻页失败", error_msg)

    def _data_index_for_row(self, row: int) -> int:
        """将表格当前显示行映射回原始结果索引（兼容表格排序后行序变化）"""
        item = self.table.item(row, 0)
        if item is not None:
            stored = item.data(Qt.ItemDataRole.UserRole)
            if isinstance(stored, int):
                return stored
        return row

    def _clear_detail(self):
        """清空右侧详情面板，显示占位提示"""
        if not hasattr(self, 'detail_view'):
            return
        self.detail_view.setVisible(False)
        self.detail_view.set_data(None)
        self.detail_placeholder.setVisible(True)

    def _on_table_selection_changed(self):
        """选中表格行时更新右侧详情面板"""
        if not self.results or 'data' not in self.results:
            return
        selected = self.table.selectionModel().selectedRows()
        if not selected:
            self._clear_detail()
            return
        row = selected[0].row()
        data_index = self._data_index_for_row(row)
        data = self.results['data']
        if 0 <= data_index < len(data):
            self.detail_placeholder.setVisible(False)
            self.detail_view.setVisible(True)
            self.detail_view.set_data(data[data_index])

    def _show_item_detail(self, row, _col):
        """显示数据项详情弹窗"""
        if not self.results or 'data' not in self.results:
            return
        data_index = self._data_index_for_row(row)
        if data_index < 0 or data_index >= len(self.results['data']):
            return
        item_data = self.results['data'][data_index]
        DataDetailDialog(item_data, self.theme, self).exec()

    def _show_table_context_menu(self, position):
        """显示表格右键菜单"""
        if not self.results or not self.table.rowCount():
            return

        selected_indexes = self.table.selectedIndexes()
        if not selected_indexes:
            return

        row = selected_indexes[0].row()

        context_menu = QMenu(self)
        view_action = QAction("查看详情", self)
        copy_action = QAction("复制行数据", self)
        copy_cell_action = QAction("复制单元格", self)

        view_action.triggered.connect(lambda: self._show_item_detail(row, 0))
        copy_action.triggered.connect(lambda: self._copy_row_data(row))
        copy_cell_action.triggered.connect(
            lambda: self._copy_cell_data(selected_indexes[0].row(), selected_indexes[0].column())
        )

        context_menu.addAction(view_action)
        context_menu.addAction(copy_action)
        context_menu.addAction(copy_cell_action)
        context_menu.exec(self.table.mapToGlobal(position))

    def _copy_row_data(self, row):
        """复制行数据到剪贴板"""
        if not self.results or 'data' not in self.results:
            return
        data_index = self._data_index_for_row(row)
        if data_index < 0 or data_index >= len(self.results['data']):
            return
        row_data = self.results['data'][data_index]
        QApplication.clipboard().setText(json.dumps(row_data, ensure_ascii=False, indent=2))
        self.status_label.setText("行数据已复制到剪贴板")

    def _on_cell_clicked(self, row: int, col: int):
        """左键单击结果字段时立即复制到剪贴板并显示「已复制」"""
        item = self.table.item(row, col)
        if item is None:
            return
        text = item.text()
        if not text:
            return
        QApplication.clipboard().setText(text)
        self._show_copy_feedback(text)

    def _show_copy_feedback(self, text: str):
        short = text if len(text) <= 60 else text[:57] + '...'
        self.status_label.setText(f"已复制：{short}")
        self.status_label.setToolTip(text)
        QToolTip.showText(QCursor.pos(), "已复制", self.table)
        QTimer.singleShot(1200, QToolTip.hideText)

    def _copy_cell_data(self, row, col):
        """复制单元格数据到剪贴板"""
        item = self.table.item(row, col)
        if item:
            QApplication.clipboard().setText(item.text())
            self._show_copy_feedback(item.text())

    def _parse_cookies(self, cookie_str: str) -> Optional[Dict[str, str]]:
        """Parse cookie string into dictionary"""
        try:
            if not cookie_str:
                return None

            cookie_str = cookie_str.strip().replace('\n', '').replace('\r', '')
            cookies = {}
            for item in cookie_str.split(';'):
                item = item.strip()
                if '=' in item:
                    key, value = item.split('=', 1)
                    key = key.strip()
                    value = value.strip()
                    if key and value:
                        cookies[key] = value

            if not cookies:
                raise ValueError("无法解析Cookie")

            return cookies

        except Exception as e:
            logger.error(f"Cookie parsing failed: {str(e)}")
            raise ValueError(f"Cookie格式错误: {str(e)}")

    def _format_query(self, query: str) -> str:
        """Format query string to match Quake's syntax"""
        if re.search(r'\w+\s*[:=]', query) or re.search(r'\b(AND|OR|NOT)\b', query, re.IGNORECASE):
            return query

        # 仅裸关键词（如 example.com）默认按 domain 查询
        return f'domain: "{query.strip("\"\'")}"'

    def _update_views(self):
        """Update table view with query results（性能优化：批量填充、不做全表列宽测量、JSON 懒渲染）"""
        if not self.results:
            return

        data = self.results.get('data', [])
        fields = getattr(self, '_table_fields', get_export_fields())
        field_specs = [(field, field.split('.')) for field in fields]

        self._clear_detail()

        # 表格列与当前字段保持一致
        if self.table.columnCount() != len(fields):
            self.table.setColumnCount(len(fields))
            self.table.setHorizontalHeaderLabels([FIELD_LABELS.get(f, f) for f in fields])

        # 预先构造复用对象，减少循环内对象分配
        ip_brush = QBrush(QColor(self.theme.ip_text))
        domain_brush = QBrush(QColor(self.theme.domain_text))
        domain_font = QFont(self.table.font())
        domain_font.setBold(True)
        align = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter

        # 填充期间暂停排序/重绘/信号，避免逐行刷新与行索引错位
        self.table.blockSignals(True)
        self.table.setUpdatesEnabled(False)
        try:
            self.table.setSortingEnabled(False)
            self.table.clearContents()
            self.table.setRowCount(len(data))

            for row, item in enumerate(data):
                for col, (field, parts) in enumerate(field_specs):
                    value: Any = item
                    for part in parts:
                        if isinstance(value, dict):
                            value = value.get(part, '')
                        else:
                            value = ''
                            break

                    if value is None:
                        value = ''
                    elif isinstance(value, (dict, list)):
                        value = json.dumps(value, ensure_ascii=False)
                    elif not isinstance(value, str):
                        value = str(value)

                    table_item = QTableWidgetItem(value)
                    table_item.setData(Qt.ItemDataRole.UserRole, row)
                    table_item.setTextAlignment(align)
                    if field in ('domain', 'service.http.title') and value:
                        table_item.setToolTip(value)

                    if field in ('ip', 'port'):
                        table_item.setForeground(ip_brush)
                    elif field == 'domain':
                        table_item.setForeground(domain_brush)
                        table_item.setFont(domain_font)

                    self.table.setItem(row, col, table_item)
        finally:
            # 恢复排序与界面刷新（列宽已在 setup_table_styles 中预设，不再做全表 resizeColumnsToContents）
            self.table.setSortingEnabled(True)
            self.table.setUpdatesEnabled(True)
            self.table.blockSignals(False)

    # ==================== 导出 ====================
    def export_results(self):
        """点击导出按钮：弹出菜单选择当前页 / 自定义数量 / 全部"""
        if not self.results or not self.results.get('data'):
            QMessageBox.warning(self, "提示", "没有可导出的结果")
            return

        total = self._total_results or len(self.results.get('data', []))
        current_count = len(self.results.get('data', []))
        menu = QMenu(self)
        page_action = menu.addAction(f"导出当前页（{current_count} 条）")
        custom_action = menu.addAction("导出指定数量...")
        all_action = menu.addAction(f"导出全部（{total} 条）")
        chosen = menu.exec(
            self.export_button.mapToGlobal(self.export_button.rect().bottomLeft())
        )
        if chosen == page_action:
            self._export_current_page()
        elif chosen == custom_action:
            self._export_custom_quantity()
        elif chosen == all_action:
            self._export_all_results()

    def _ask_export_path(self, format_type: str) -> str:
        file_name = self.export_manager.generate_filename(format_type)
        if format_type == "JSON":
            title, file_filter = "导出JSON", "JSON Files (*.json)"
        elif format_type == "CSV":
            title, file_filter = "导出CSV", "CSV Files (*.csv)"
        else:
            title, file_filter = "导出URL", "Text Files (*.txt)"
        file_path, _ = QFileDialog.getSaveFileName(self, title, file_name, file_filter)
        return file_path

    def _write_export_data(self, items: List[Dict[str, Any]], file_path: str,
                           format_type: str, raw_result: Optional[Dict[str, Any]] = None):
        """按导出格式写入数据；JSON 可传入原始完整响应（当前页导出保留原结构）"""
        if format_type == "JSON":
            data_dict = raw_result if raw_result is not None else {
                "code": 0,
                "data": items,
                "message": "Success",
                "total": len(items),
                "timestamp": int(time.time()),
            }
            self.export_manager.export_json(data_dict, file_path)
        elif format_type == "CSV":
            self.export_manager.export_csv({"data": items}, file_path)
        else:
            self._export_url_items(items, file_path)

    def _export_current_page(self):
        try:
            if not self.results or not self.results.get('data'):
                raise ValueError("没有可导出的结果")
            format_type = self.format_combo.currentText()
            file_path = self._ask_export_path(format_type)
            if not file_path:
                return
            self._write_export_data(
                self.results.get('data', []), file_path, format_type, raw_result=self.results
            )
            QMessageBox.information(self, "成功", f"结果已导出到 {file_path}")
        except Exception as e:
            logger.error(f"Export failed: {str(e)}")
            QMessageBox.critical(self, "错误", str(e))

    def _cached_result_count(self, limit: Optional[int] = None) -> int:
        """统计当前分页缓存中已加载的结果条数（可按前 limit 条范围统计）"""
        total = self._total_results or (len(self.results.get('data', [])) if self.results else 0)
        if limit is not None:
            total = max(0, min(total, int(limit)))
        if total <= 0 or self._page_size <= 0:
            return 0
        pages = dict(self._page_cache)
        if self.results and self._current_page_index not in pages:
            pages[self._current_page_index] = self.results
        total_pages = max(1, (total + self._page_size - 1) // self._page_size)
        count = 0
        for idx in range(total_pages):
            page = pages.get(idx)
            if isinstance(page, dict):
                page_data = page.get('data', []) or []
                page_start = idx * self._page_size
                page_needed = min(self._page_size, total - page_start)
                if page_needed > 0:
                    count += min(len(page_data), page_needed)
        return min(count, total)

    def _collect_cached_items(self, total: int) -> List[Dict[str, Any]]:
        """当所有页都已缓存时，按页顺序合并全部结果"""
        pages = dict(self._page_cache)
        if self.results and self._current_page_index not in pages:
            pages[self._current_page_index] = self.results
        total_pages = max(1, (total + self._page_size - 1) // max(1, self._page_size))
        items: List[Dict[str, Any]] = []
        for idx in range(total_pages):
            page = pages.get(idx)
            if isinstance(page, dict):
                items.extend(page.get('data', []) or [])
        return items[:total]

    def _iter_cached_page_items(self, total: int):
        """按页顺序生成缓存中的数据，供流式导出使用（避免一次性构建大列表）"""
        pages = dict(self._page_cache)
        if self.results and self._current_page_index not in pages:
            pages[self._current_page_index] = self.results
        total_pages = max(1, (total + self._page_size - 1) // max(1, self._page_size))
        emitted = 0
        for idx in range(total_pages):
            if emitted >= total:
                break
            page = pages.get(idx)
            if not isinstance(page, dict):
                continue
            data = page.get('data', []) or []
            if not data:
                continue
            take = min(len(data), total - emitted)
            yield data[:take]
            emitted += take

    def _export_custom_quantity(self):
        """弹窗让用户输入要导出的结果数量（接口上限 10000 条）"""
        total_available = self._total_results or (len(self.results.get('data', [])) if self.results else 0)
        if total_available <= 0:
            QMessageBox.warning(self, "提示", "没有可导出的结果")
            return
        if self.auth_mode == 'api_key':
            max_selectable = min(total_available, 100000)
        else:
            max_selectable = min(total_available, MAX_EXPORT_RESULTS)
        current_count = len(self.results.get('data', []))
        default_value = min(max_selectable, max(1, current_count))
        tip = f"请输入要导出的结果数量（1 - {max_selectable:,}）：\n将按顺序导出前 N 条结果"
        if self.auth_mode != 'api_key' and total_available > MAX_EXPORT_RESULTS:
            tip += f"\n（Cookie 模式最多允许导出前 {MAX_EXPORT_RESULTS:,} 条；使用 API Key 可滚动导出更多）"
        quantity, ok = QInputDialog.getInt(
            self,
            "自定义导出数量",
            tip,
            default_value,
            1,
            max_selectable,
            1,
        )
        if not ok:
            return
        self._export_results_quantity(quantity)

    def _export_all_results(self):
        """导出全部结果"""
        total = self._total_results or (len(self.results.get('data', [])) if self.results else 0)
        if total <= 0:
            QMessageBox.warning(self, "提示", "没有可导出的结果")
            return
        self._export_results_quantity(total)

    def _export_results_quantity(self, target_total: int):
        """导出前 target_total 条结果：已缓存部分直接复用，缺失部分按需请求"""
        max_available = self._total_results or (len(self.results.get('data', [])) if self.results else 0)
        target_total = int(target_total)
        if target_total <= 0 or max_available <= 0:
            QMessageBox.warning(self, "提示", "没有可导出的结果")
            return
        if target_total > max_available:
            target_total = max_available

        use_scroll = target_total > MAX_EXPORT_RESULTS and self.auth_mode == 'api_key'
        if target_total > MAX_EXPORT_RESULTS and not use_scroll:
            target_total = MAX_EXPORT_RESULTS
            QMessageBox.information(
                self,
                "导出数量限制",
                f"Cookie 模式接口最多允许查询前 {MAX_EXPORT_RESULTS:,} 条数据，"
                f"已自动调整为导出前 {target_total:,} 条。\n"
                "如需导出更多，请切换到 API Key 认证（使用滚动接口分页）。",
            )

        cached_count = self._cached_result_count(target_total)
        missing = max(0, target_total - cached_count)
        if use_scroll:
            # 滚动导出从头按 pagination_id 拉取，不依赖本地分页缓存
            cached_count = 0
            missing = target_total
        full_total = self._total_results or max_available

        if missing > 0:
            if target_total < full_total:
                title = "自定义导出数量"
                desc = (
                    f"当前共 {full_total:,} 条结果，您选择导出前 {target_total:,} 条，"
                    f"其中已加载 {cached_count:,} 条。\n"
                )
            else:
                title = "导出全部结果"
                desc = f"当前共 {full_total:,} 条结果，已加载 {cached_count:,} 条。\n"
            reply = QMessageBox.question(
                self,
                title,
                desc + f"继续导出需要请求接口补全约 {missing:,} 条数据，"
                       f"可能额外消耗约 {missing:,} 积分（1 条 ≈ 1 积分，具体以官方计费为准）。"
                       + ("\n将使用 v3 滚动接口分页拉取全量数据。" if use_scroll else "")
                       + "\n是否继续？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return

        format_type = self.format_combo.currentText()
        file_path = self._ask_export_path(format_type)
        if not file_path:
            return

        # 超过 10000 条且使用 API Key：走 v3 滚动接口导出全量
        if use_scroll:
            if self._active_query_manager is None or not self._active_query:
                QMessageBox.critical(self, "导出失败", "缺少查询上下文，无法继续获取剩余数据")
                return
            self._start_scroll_export(file_path, format_type, target_total, full_total)
            return

        # 所需数据都已在缓存中：流式合并写出，不再请求接口，也不把全部数据堆进内存
        if missing == 0:
            writer = None
            try:
                writer = self.export_manager.create_stream_writer(format_type, file_path)
                for page_items in self._iter_cached_page_items(target_total):
                    writer.write_items(page_items)
                writer.finish()
                QMessageBox.information(
                    self, "成功", f"已导出 {writer.count} 条结果到 {file_path}"
                )
            except Exception as e:
                if writer is not None:
                    writer.abort()
                logger.error(f"Export failed: {str(e)}")
                QMessageBox.critical(self, "导出失败", str(e))
            return

        if self._active_query_manager is None or not self._active_query:
            QMessageBox.critical(self, "导出失败", "缺少查询上下文，无法继续获取剩余数据")
            return

        self._export_file_path = file_path
        self._export_format = format_type
        self._export_target_total = target_total
        self._pagination_busy = True
        self.export_button.setEnabled(False)
        self.query_button.setEnabled(False)
        self.query_button.setText("查询中...")
        self.prev_page_button.setEnabled(False)
        self.next_page_button.setEnabled(False)
        total_pages = max(1, (target_total + self._page_size - 1) // max(1, self._page_size))
        self.progress_bar.setRange(0, total_pages)
        self.progress_bar.setValue(0)
        self.status_label.setText(f"正在准备导出前 {target_total} 条结果...")
        self.summary_label.setText(f"共 {full_total:,} 条结果 · 正在获取导出数据...")
        self._query_start_time = time.time()

        cached_pages = dict(self._page_cache)
        if self.results and self._current_page_index not in cached_pages:
            cached_pages[self._current_page_index] = self.results
        self.export_worker = ExportAllWorker(
            self._active_query_manager, self._active_query,
            target_total, self._page_size, cached_pages,
            file_path, format_type, self.export_manager,
            max_workers=4, parent=self,
        )
        self.export_worker.progress.connect(self._handle_export_progress)
        self.export_worker.finished.connect(self._handle_export_all_results)
        self.export_worker.error.connect(self._handle_export_all_error)
        self.export_worker.start()

    def _start_scroll_export(self, file_path: str, format_type: str,
                             target_total: int, full_total: int):
        """启动滚动接口导出后台任务"""
        self._export_file_path = file_path
        self._export_format = format_type
        self._export_target_total = target_total
        self._pagination_busy = True
        self.export_button.setEnabled(False)
        self.query_button.setEnabled(False)
        self.query_button.setText("查询中...")
        self.prev_page_button.setEnabled(False)
        self.next_page_button.setEnabled(False)
        total_pages = max(1, (target_total + 99) // 100)
        self.progress_bar.setRange(0, total_pages)
        self.progress_bar.setValue(0)
        self.status_label.setText(f"正在准备滚动导出 {target_total} 条结果...")
        self.summary_label.setText(f"共 {full_total:,} 条结果 · 正在滚动获取导出数据...")
        self._query_start_time = time.time()

        self.export_worker = ScrollExportWorker(
            self._active_query_manager, self._active_query,
            target_total, file_path, format_type, self.export_manager,
            parent=self,
        )
        self.export_worker.progress.connect(self._handle_export_progress)
        self.export_worker.finished.connect(self._handle_export_all_results)
        self.export_worker.error.connect(self._handle_export_all_error)
        self.export_worker.start()

    def _restore_after_export(self):
        self._pagination_busy = False
        self.query_button.setEnabled(True)
        self.query_button.setText("查询")
        self.export_button.setEnabled(bool(self.results and self.results.get('data')))
        self._update_pagination_controls()

    def _handle_export_progress(self, current: int, total: int, status: str):
        self.progress_bar.setRange(0, max(1, total))
        self.progress_bar.setValue(current)
        self.status_label.setText(status)

    def _handle_export_all_results(self, written):
        try:
            written = int(written or 0)
            elapsed = (time.time() - self._query_start_time) if self._query_start_time else 0.0
            self.progress_bar.setRange(0, 1)
            self.progress_bar.setValue(1)
            full_total = self._total_results or self._export_target_total
            target_total = getattr(self, '_export_target_total', full_total)
            self.summary_label.setText(
                f"共 {full_total:,} 条结果 · 导出完成（{written:,} 条，耗时 {elapsed:.2f} 秒）"
            )
            self.status_label.setText(f"已导出 {written} 条结果")
            self._restore_after_export()
            if target_total > 0 and written < target_total:
                depth_limited = bool(getattr(self.export_worker, 'depth_limited', False))
                reason = (
                    f"接口最多允许查询前 {MAX_EXPORT_RESULTS:,} 条数据（已到可见深度）"
                    if depth_limited else "可能受接口可见深度或数据变化影响"
                )
                QMessageBox.warning(
                    self, "导出完成",
                    f"实际导出 {written} 条（目标 {target_total} 条），{reason}。\n"
                    f"文件：{self._export_file_path}",
                )
            else:
                QMessageBox.information(self, "成功", f"已导出 {written} 条结果到 {self._export_file_path}")
            if self.auth_mode == 'api_key' and self.api_key_value:
                self.refresh_key_balance()
        except Exception as e:
            logger.error(f"Finalize export failed: {str(e)}")
            self._restore_after_export()
            QMessageBox.critical(self, "导出失败", str(e))

    def _handle_export_all_error(self, error_msg: str):
        logger.error(f"Export all failed: {error_msg}")
        written = int(getattr(self.export_worker, 'written', 0) or 0)
        file_path = getattr(self, '_export_file_path', '')
        self.progress_bar.setRange(0, 1)
        if written > 0:
            self.progress_bar.setRange(0, 100)
            self.progress_bar.setValue(100)
        else:
            self.progress_bar.setValue(0)
        self.status_label.setText(f"导出中断：{error_msg}")
        if written > 0:
            self.summary_label.setText(
                f"共 {self._total_results:,} 条结果 · 导出中断（已保存 {written:,} 条）"
            )
        else:
            self.summary_label.setText(f"共 {self._total_results:,} 条结果 · 导出失败")
        self._restore_after_export()
        if written > 0:
            QMessageBox.warning(
                self, "导出中断",
                f"导出过程中发生错误：{error_msg}\n\n"
                f"已保留已导出的 {written:,} 条结果，未丢失已消耗积分对应的数据。\n"
                f"文件：{file_path}"
            )
            if self.auth_mode == 'api_key' and self.api_key_value:
                self.refresh_key_balance()
        else:
            QMessageBox.critical(self, "导出失败", f"导出结果失败：{error_msg}")

    def _export_url_items(self, items: List[Dict[str, Any]], file_path: str):
        """Export result items in protocol+IP+port format"""
        try:
            with open(file_path, 'w', encoding='utf-8') as f:
                for item in items:
                    ip = item.get('ip', '')
                    port = item.get('port', '')
                    service = item.get('service', {}) if isinstance(item.get('service'), dict) else {}
                    protocol = str(service.get('name', 'http')).lower()

                    if protocol in ['http/ssl', 'https']:
                        protocol = 'https'
                    elif protocol == 'http':
                        protocol = 'http'

                    if ip and port:
                        f.write(f"{protocol}://{ip}:{port}\n")

        except Exception as e:
            logger.error(f"URL format export failed: {str(e)}")
            raise ValueError(f"导出URL格式失败: {str(e)}")
