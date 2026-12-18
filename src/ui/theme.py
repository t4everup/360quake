"""
设计令牌与全局 QSS 主题生成器（对齐 https://quake.360.net/ 视觉风格）。

集中管理应用的全部视觉样式：
- Theme 数据类定义一套设计令牌（色板、语义化颜色），内置浅色/深色两套主题
- build_qss() 根据令牌生成覆盖全部组件的全局 QSS
- get_theme() 按用户设置解析主题（支持跟随系统）

视觉风格参考 Quake 官网：
- 品牌主色 #00AB7A（悬停 #1FC698，按压 #039972）
- 深色顶栏 #1C1E26
- 浅色背景 #F8F9FA / 卡片 #FFFFFF / 边框 #DFE1E6
- 深色背景 #14151C / 卡片 #1C1E26 / 边框 #3E4352
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class Theme:
    """一套主题的完整设计令牌（颜色均为十六进制字符串或 rgba 字符串）"""
    name: str            # 主题标识：light / dark
    window_bg: str       # 窗口底色
    card_bg: str         # 卡片背景
    card_border: str     # 卡片边框
    text_primary: str    # 主要文字 / 标题
    text_secondary: str  # 次要 / 辅助文字
    primary: str         # 品牌主色（Quake 绿）
    primary_hover: str   # 主色悬停态
    primary_pressed: str # 主色按压态
    on_primary: str      # 主色之上的文字色
    danger: str          # 危险色（删除 / 错误）
    danger_hover: str
    input_bg: str        # 输入控件背景
    input_border: str    # 输入控件边框
    header_bg: str       # 表头背景
    header_text: str     # 表头文字
    selection_bg: str    # 选中行背景
    selection_text: str  # 选中行文字
    alt_row_bg: str      # 表格交替行背景
    grid_line: str       # 表格分隔线
    mono_bg: str         # 等宽文本视图（JSON）背景
    ip_text: str         # 表格中 IP/端口 字段文字色
    domain_text: str     # 表格中域名字段文字色
    # 数据详情树：按值的数据类型区分的前景色
    value_string: str    # 字符串值
    value_number: str    # 数值
    value_bool: str      # 布尔值
    value_null: str      # 空值


# 浅色主题：对齐 Quake 官网浅色主题
LIGHT = Theme(
    name='light',
    window_bg='#F8F9FA', card_bg='#FFFFFF', card_border='#DFE1E6',
    text_primary='#242933', text_secondary='#525966',
    primary='#00AB7A', primary_hover='#1FC698', primary_pressed='#039972',
    on_primary='#FFFFFF',
    danger='#F56C6C', danger_hover='#E04B4B',
    input_bg='#FFFFFF', input_border='#DFE1E6',
    header_bg='#F1F4FB', header_text='#525966',
    selection_bg='#E6F7F0', selection_text='#00AB7A',
    alt_row_bg='#F9FAFD', grid_line='#EAEDF2', mono_bg='#F8F9FA',
    ip_text='#1668DC', domain_text='#00AB7A',
    value_string='#00875A', value_number='#0550AE',
    value_bool='#B31D28', value_null='#6A737D',
)

# 深色主题：对齐 Quake 官网深色主题
DARK = Theme(
    name='dark',
    window_bg='#14151C', card_bg='#1C1E26', card_border='#2C2F3B',
    text_primary='#F0F4FA', text_secondary='#9DA6B2',
    primary='#00AB7A', primary_hover='#1FC698', primary_pressed='#039972',
    on_primary='#FFFFFF',
    danger='#F56C6C', danger_hover='#FF7B7B',
    input_bg='#2C2F3B', input_border='#3E4352',
    header_bg='#242933', header_text='#9DA6B2',
    selection_bg='rgba(0, 171, 122, 0.20)', selection_text='#F0F4FA',
    alt_row_bg='#1A1C24', grid_line='#2C2F3B', mono_bg='#14151C',
    ip_text='#64B5F6', domain_text='#00AB7A',
    value_string='#7EE787', value_number='#79C0FF',
    value_bool='#FF7B72', value_null='#8B949E',
)

_THEMES = {'light': LIGHT, 'dark': DARK}


def get_theme(name: str) -> Theme:
    """按名称取主题，未知名称回退浅色"""
    return _THEMES.get(name, LIGHT)


def build_qss(t: Theme) -> str:
    """根据主题令牌生成全局样式表（在 QApplication 上一次设置，弹窗亦生效）"""
    return f"""
/* ===== 基础：窗口与卡片 ===== */
QMainWindow, QDialog {{
    background-color: {t.window_bg};
}}
QWidget#mainContent {{
    background-color: {t.window_bg};
}}
QScrollArea {{
    background: transparent;
    border: none;
}}
StyledWidget {{
    background-color: {t.card_bg};
    border: 1px solid {t.card_border};
    border-radius: 8px;
}}

/* ===== Quake 风格顶部导航栏 ===== */
QWidget#topBar {{
    background-color: #1C1E26;
    border-bottom: 1px solid #2C2F3B;
}}
QLabel#brandLogo {{
    color: #00AB7A;
    font-size: 21px;
    font-weight: 900;
    letter-spacing: 1px;
    background: transparent;
}}
QLabel#brandSub {{
    color: #C3CCD9;
    font-size: 13px;
    background: transparent;
}}
QLabel#topBarLabel {{
    color: #9DA6B2;
    font-size: 12px;
    background: transparent;
}}
QPushButton#topBarButton {{
    background-color: transparent;
    border: 1px solid #3E4352;
    border-radius: 4px;
    color: #C3CCD9;
    padding: 5px 14px;
    min-height: 24px;
}}
QPushButton#topBarButton:hover {{
    border-color: #00AB7A;
    color: #00AB7A;
}}
QPushButton#balanceButton {{
    background-color: rgba(0, 171, 122, 0.12);
    border: 1px solid #2C6E5A;
    border-radius: 4px;
    color: #00AB7A;
    padding: 5px 12px;
    min-height: 24px;
    font-weight: bold;
}}
QPushButton#balanceButton:hover {{
    border-color: #00AB7A;
    background-color: rgba(0, 171, 122, 0.20);
}}
QPushButton#balanceButton:disabled {{
    background-color: transparent;
    border: 1px solid #3E4352;
    color: #5A606B;
}}
QComboBox#topBarCombo {{
    background-color: #2C2F3B;
    border: 1px solid #3E4352;
    border-radius: 4px;
    color: #C3CCD9;
    padding: 5px 8px;
    min-height: 24px;
}}
QComboBox#topBarCombo:hover {{
    border-color: #00AB7A;
}}
QComboBox#topBarCombo QAbstractItemView {{
    background-color: #2C2F3B;
    color: #C3CCD9;
    border: 1px solid #3E4352;
    selection-background-color: rgba(0, 171, 122, 0.25);
    selection-color: #F0F4FA;
}}

/* ===== 文字 ===== */
QLabel {{
    background: transparent;
    color: {t.text_primary};
}}
QLabel#sectionTitle {{
    font-size: 15px;
    font-weight: bold;
    color: {t.text_primary};
}}
QLabel#fieldLabel {{
    font-size: 13px;
    font-weight: 500;
    color: {t.text_secondary};
}}
QLabel#statusLabel {{
    color: {t.text_secondary};
    font-size: 12px;
}}
QLabel#mutedLabel {{
    color: {t.text_secondary};
    font-size: 12px;
}}
QLabel#hintLabel {{
    color: {t.text_secondary};
    font-size: 12px;
}}
QLabel#placeholderLabel {{
    color: {t.text_secondary};
    font-size: 13px;
}}
QLabel#dialogTitle {{
    font-size: 16px;
    font-weight: bold;
    color: {t.text_primary};
}}
QLabel#summaryKey {{
    color: {t.text_secondary};
    font-size: 12px;
}}
QLabel#summaryValue {{
    color: {t.text_primary};
    font-weight: bold;
    font-size: 13px;
}}
QCheckBox {{
    color: {t.text_primary};
    background: transparent;
    spacing: 6px;
}}
QCheckBox#accentText {{
    color: {t.primary};
}}

/* ===== Quake 风格搜索栏 ===== */
QLabel#searchPrefix {{
    background-color: rgba(0, 171, 122, 0.10);
    border: 1px solid {t.primary};
    border-radius: 4px;
    color: {t.primary};
    font-size: 13px;
    font-weight: bold;
    padding: 0 12px;
}}
QLineEdit#searchInput {{
    background-color: {t.input_bg};
    border: 1px solid {t.input_border};
    border-radius: 4px;
    padding: 0 12px;
    color: {t.text_primary};
    font-size: 14px;
    selection-background-color: {t.selection_bg};
    selection-color: {t.selection_text};
}}
QLineEdit#searchInput:focus {{
    border: 1px solid {t.primary};
}}
QPushButton#searchButton {{
    background-color: {t.primary};
    border: none;
    border-radius: 4px;
    color: {t.on_primary};
    font-size: 14px;
    font-weight: bold;
    padding: 0 18px;
}}
QPushButton#searchButton:hover {{
    background-color: {t.primary_hover};
}}
QPushButton#searchButton:pressed {{
    background-color: {t.primary_pressed};
}}
QPushButton#searchButton:disabled {{
    background-color: {t.input_border};
    color: {t.text_secondary};
}}
QPushButton#syntaxButton, QPushButton#historyButton {{
    background-color: transparent;
    border: 1px solid {t.input_border};
    border-radius: 4px;
    color: {t.text_primary};
    font-size: 13px;
    padding: 0 12px;
}}
QPushButton#syntaxButton:hover, QPushButton#historyButton:hover {{
    border-color: {t.primary};
    color: {t.primary};
}}
QPushButton#syntaxButton:pressed, QPushButton#historyButton:pressed {{
    background-color: rgba(0, 171, 122, 0.10);
}}
QPushButton#pageButton {{
    background-color: transparent;
    border: 1px solid {t.input_border};
    border-radius: 4px;
    color: {t.text_primary};
    font-size: 12px;
    padding: 3px 12px;
}}
QPushButton#pageButton:hover {{
    border-color: {t.primary};
    color: {t.primary};
}}
QPushButton#pageButton:disabled {{
    color: {t.text_secondary};
    border-color: {t.input_border};
}}

/* ===== 语法提示弹窗 ===== */
QWidget#syntaxCardContainer {{
    background: transparent;
}}
QScrollArea#syntaxScroll {{
    background: transparent;
    border: none;
}}
QFrame#syntaxCard {{
    background-color: {t.card_bg};
    border: 1px solid {t.card_border};
    border-radius: 6px;
}}
QFrame#syntaxCard:hover,
QFrame#syntaxCard:focus {{
    border-color: {t.primary};
    background-color: rgba(0, 171, 122, 0.06);
}}
QFrame#syntaxCodeBox {{
    background-color: rgba(0, 171, 122, 0.08);
    border: none;
    border-radius: 4px;
}}
QLabel#syntaxDesc {{
    color: {t.text_primary};
    font-size: 13px;
    font-weight: bold;
    background: transparent;
}}
QLabel#syntaxCode {{
    color: {t.primary};
    font-family: Consolas, 'Courier New', monospace;
    font-size: 12px;
    background: transparent;
    padding: 0;
}}
QLabel#syntaxExample {{
    color: {t.text_secondary};
    font-size: 11px;
    background: transparent;
}}

/* ===== 输入控件 ===== */
QLineEdit, QSpinBox, QComboBox {{
    background-color: {t.input_bg};
    border: 1px solid {t.input_border};
    border-radius: 4px;
    padding: 6px 8px;
    color: {t.text_primary};
    selection-background-color: {t.selection_bg};
    selection-color: {t.selection_text};
}}
QLineEdit:focus, QSpinBox:focus, QComboBox:focus {{
    border: 1px solid {t.primary};
}}
QComboBox::drop-down {{
    border: none;
    width: 24px;
}}
QComboBox QAbstractItemView {{
    background-color: {t.card_bg};
    color: {t.text_primary};
    border: 1px solid {t.card_border};
    selection-background-color: {t.selection_bg};
    selection-color: {t.selection_text};
}}
QSpinBox::up-button, QSpinBox::down-button {{
    width: 18px;
}}

/* ===== 按钮：默认描边 / 主按钮 / 危险按钮 ===== */
QPushButton {{
    background: transparent;
    border: 1px solid {t.input_border};
    border-radius: 4px;
    padding: 6px 14px;
    color: {t.text_primary};
}}
QPushButton:hover {{
    border-color: {t.primary};
    color: {t.primary};
}}
QPushButton:pressed {{
    background-color: rgba(0, 171, 122, 0.10);
}}
QPushButton#primaryButton {{
    background-color: {t.primary};
    color: {t.on_primary};
    border: none;
    font-weight: bold;
}}
QPushButton#primaryButton:hover {{
    background-color: {t.primary_hover};
    color: {t.on_primary};
}}
QPushButton#primaryButton:pressed {{
    background-color: {t.primary_pressed};
}}
QPushButton#primaryButton:disabled {{
    background-color: {t.input_border};
    color: {t.text_secondary};
}}
QPushButton#dangerButton {{
    background-color: {t.danger};
    color: #FFFFFF;
    border: none;
}}
QPushButton#dangerButton:hover {{
    background-color: {t.danger_hover};
}}

/* ===== 进度条 ===== */
QProgressBar {{
    border: none;
    border-radius: 4px;
    background-color: {t.input_border};
    text-align: center;
    color: {t.text_primary};
}}
QProgressBar::chunk {{
    background-color: {t.primary};
    border-radius: 4px;
}}

/* ===== 选项卡 ===== */
QTabWidget::pane {{
    border: none;
    border-top: 1px solid {t.card_border};
    background: transparent;
}}
QTabBar {{
    background: transparent;
}}
QTabBar::tab {{
    background: transparent;
    color: {t.text_secondary};
    border: none;
    border-bottom: 2px solid transparent;
    padding: 8px 16px;
    margin-right: 4px;
    font-size: 13px;
}}
QTabBar::tab:hover {{
    color: {t.primary};
}}
QTabBar::tab:selected {{
    color: {t.primary};
    border-bottom: 2px solid {t.primary};
    font-weight: bold;
}}

/* ===== 表格 ===== */
QTableWidget {{
    background-color: {t.card_bg};
    alternate-background-color: {t.alt_row_bg};
    gridline-color: {t.grid_line};
    border: none;
    border-radius: 4px;
    color: {t.text_primary};
    selection-background-color: {t.selection_bg};
    selection-color: {t.selection_text};
    outline: none;
}}
QTableWidget::item {{
    padding: 6px 8px;
    border-bottom: 1px solid {t.grid_line};
}}
QTableWidget::item:selected {{
    background-color: {t.selection_bg};
    color: {t.selection_text};
}}
QTableWidget::item:hover {{
    background-color: rgba(0, 171, 122, 0.06);
}}
QHeaderView::section {{
    background-color: {t.header_bg};
    color: {t.header_text};
    font-weight: bold;
    border: none;
    border-bottom: 1px solid {t.card_border};
    border-right: 1px solid {t.grid_line};
    padding: 8px 8px;
}}
QHeaderView::section:hover {{
    color: {t.primary};
}}
QTableCornerButton::section {{
    background-color: {t.header_bg};
    border: none;
}}

/* ===== 树形视图（数据详情） ===== */
QTreeWidget {{
    background-color: {t.card_bg};
    alternate-background-color: {t.alt_row_bg};
    border: 1px solid {t.card_border};
    border-radius: 4px;
    color: {t.text_primary};
    selection-background-color: {t.selection_bg};
    selection-color: {t.selection_text};
    outline: none;
}}
QTreeWidget::item {{
    padding: 4px 2px;
    border-bottom: 1px solid {t.grid_line};
}}
QTreeWidget::item:selected {{
    background-color: {t.selection_bg};
    color: {t.selection_text};
}}

/* ===== 文本视图与列表 ===== */
QTextEdit, QPlainTextEdit {{
    background-color: {t.mono_bg};
    border: 1px solid {t.card_border};
    border-radius: 4px;
    color: {t.text_primary};
    font-family: Consolas, 'Courier New', monospace;
    font-size: 12px;
    padding: 10px;
    selection-background-color: {t.selection_bg};
    selection-color: {t.selection_text};
}}
QListWidget {{
    background-color: {t.card_bg};
    border: 1px solid {t.card_border};
    border-radius: 4px;
    color: {t.text_primary};
    font-size: 13px;
}}
QListWidget::item {{
    padding: 8px;
    border-bottom: 1px solid {t.grid_line};
}}
QListWidget::item:selected {{
    background-color: {t.selection_bg};
    color: {t.selection_text};
}}

/* ===== 左侧筛选栏（Quake Aggregations） ===== */
QWidget#sidebarContent {{
    background: transparent;
}}
QScrollArea#sidebarScroll {{
    background: transparent;
    border: none;
}}
QPushButton#facetHeader {{
    background: transparent;
    border: none;
    color: {t.text_primary};
    font-size: 13px;
    font-weight: bold;
    text-align: left;
    padding: 6px 2px;
}}
QPushButton#facetHeader:hover {{
    color: {t.primary};
}}
QPushButton#facetItemButton {{
    background: transparent;
    border: none;
    border-radius: 4px;
    padding: 0;
    text-align: left;
}}
QPushButton#facetItemButton:hover {{
    background-color: rgba(0, 171, 122, 0.10);
}}
QLabel#facetItemLabel {{
    color: {t.text_primary};
    font-size: 12px;
    background: transparent;
}}
QLabel#facetCountLabel {{
    color: {t.text_secondary};
    font-size: 12px;
    background: transparent;
}}
QLabel#facetEmpty {{
    color: {t.text_secondary};
    font-size: 12px;
    padding: 4px 8px;
}}
QPushButton#sidebarAction {{
    background: transparent;
    border: none;
    color: {t.text_secondary};
    font-size: 12px;
    padding: 2px 4px;
}}
QPushButton#sidebarAction:hover {{
    color: {t.primary};
}}

/* ===== 右侧详情面板 ===== */
QWidget#detailPanel {{
    background-color: {t.card_bg};
    border-left: 1px solid {t.card_border};
    border-top-right-radius: 4px;
    border-bottom-right-radius: 4px;
}}
QSplitter::handle {{
    background-color: {t.grid_line};
}}
QSplitter::handle:horizontal {{
    width: 1px;
}}

/* ===== 右键菜单与滚动条 ===== */
QMenu {{
    background-color: {t.card_bg};
    border: 1px solid {t.card_border};
    padding: 4px;
}}
QMenu::item {{
    padding: 6px 20px;
    color: {t.text_primary};
}}
QMenu::item:selected {{
    background-color: {t.selection_bg};
    color: {t.selection_text};
}}
QScrollBar:vertical {{
    background: transparent;
    width: 10px;
}}
QScrollBar::handle:vertical {{
    background-color: {t.input_border};
    border-radius: 5px;
    min-height: 30px;
}}
QScrollBar::handle:vertical:hover {{
    background-color: {t.text_secondary};
}}
QScrollBar:horizontal {{
    background: transparent;
    height: 10px;
}}
QScrollBar::handle:horizontal {{
    background-color: {t.input_border};
    border-radius: 5px;
    min-width: 30px;
}}
QScrollBar::handle:horizontal:hover {{
    background-color: {t.text_secondary};
}}
QScrollBar::add-line, QScrollBar::sub-line {{
    width: 0;
    height: 0;
}}
QToolTip {{
    background-color: {t.card_bg};
    color: {t.text_primary};
    border: 1px solid {t.card_border};
    padding: 4px;
}}
"""
