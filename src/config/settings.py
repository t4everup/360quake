"""
Configuration settings for the Quake Query tool.
"""
import os
import json
from typing import Dict, Any

class Settings:
    def __init__(self):
        self.config_file = "config.json"
        self.load_config()

    def load_config(self) -> None:
        """Load configuration from file or use defaults"""
        if os.path.exists(self.config_file):
            with open(self.config_file, 'r', encoding='utf-8') as f:
                self._config = json.load(f)
            self._migrate_config()
        else:
            self._config = self.get_default_config()
            self.save_config()

    def _migrate_config(self) -> None:
        """兼容旧版配置：补齐新增默认项，并升级旧版默认导出字段"""
        defaults = self.get_default_config()

        # 旧版默认导出格式从 JSON 调整为 CSV（只迁移一次，之后尊重用户选择）
        query_cfg = self._config.get('query')
        if isinstance(query_cfg, dict) and 'format_migrated' not in query_cfg:
            if str(query_cfg.get('default_format', '')).upper() == 'JSON':
                query_cfg['default_format'] = 'CSV'
            query_cfg['format_migrated'] = True

        self._merge_defaults(self._config, defaults)

        # 旧版默认表格字段升级为官网风格字段（增加标题与测绘时间）
        old_fields = [
            "domain", "ip", "port", "service.name",
            "location.country_cn", "location.province_cn", "location.city_cn"
        ]
        export_cfg = self._config.get('export')
        if isinstance(export_cfg, dict) and export_cfg.get('fields') == old_fields:
            export_cfg['fields'] = defaults['export']['fields']

    @classmethod
    def _merge_defaults(cls, config: Dict[str, Any], defaults: Dict[str, Any]) -> None:
        """递归补齐缺失配置项，不覆盖用户已有配置"""
        if not isinstance(config, dict):
            return
        for key, value in defaults.items():
            if key not in config:
                config[key] = value
            elif isinstance(value, dict) and isinstance(config.get(key), dict):
                cls._merge_defaults(config[key], value)

    def save_config(self) -> None:
        """Save current configuration to file"""
        with open(self.config_file, 'w', encoding='utf-8') as f:
            json.dump(self._config, f, indent=2, ensure_ascii=False)

    def get_default_config(self) -> Dict[str, Any]:
        """Return default configuration settings"""
        return {
            "api": {
                # Cookie 模式使用的网页端接口
                "base_url": "https://quake.360.net/api/search/query_string/quake_service",
                # API Key 模式使用的官方 v3 接口
                "key_base_url": "https://quake.360.net/api/v3/search/quake_service",
                # 左侧筛选栏聚合统计接口（官方网页端使用）
                "aggregation_url": "https://quake.360.net/api/aggregations/quake_service",
                # API Key 用户信息 / 余额查询接口
                "user_info_url": "https://quake.360.net/api/v3/user/info",
                # favicon 图标聚合接口（返回图标 hash / 图片 data / s3_url）
                "favicon_aggregation_url": "https://quake.360.net/api/query/icon/aggregation",
                # v3 滚动分页接口（用于导出超过 10000 条的数据）
                "scroll_url": "https://quake.360.net/api/v3/scroll/quake_service",
                # v3 聚合接口（API Key 模式统计独立 IP 等）
                "key_aggregation_url": "https://quake.360.net/api/v3/aggregation/quake_service",
                "headers": {
                    "Content-Type": "application/json",
                    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
                }
            },
            "network": {
                # 可选 HTTP/HTTPS 代理；地址示例：http://127.0.0.1:7890
                "proxy_enabled": False,
                "proxy_url": "",
            },
            "auth": {
                # 认证方式：cookie（网页 Cookie）/ api_key（X-QuakeToken）
                "mode": "cookie",
                # 默认不内置任何认证信息，由用户在界面中输入并保存在本地 config.json（不纳入版本控制）
                "cookie": "",
                "api_key": "",
                "remember_auth": True
            },
            "ui": {
                # 界面主题：system（跟随系统）/ light（浅色）/ dark（深色）
                "theme": "system",
                # 窗口几何信息（Base64 编码的 QByteArray）与左右分栏宽度
                "window_geometry": "",
                "splitter_sizes": []
            },
            "query": {
                "default_size": 100,
                "max_size": 1000,
                "default_format": "CSV",
                # 活跃时间筛选：all（全部）/ month（月活）/ half_year（半年活）/ year（年活）
                "time_range": "all",
                # 最新数据（latest）与忽略缓存（ignore_cache）
                "latest": True,
                "ignore_cache": False,
                # 导出格式迁移标记（避免用户选择 JSON 后被旧迁移逻辑改回 CSV）
                "format_migrated": True,
                # 历史查询语句（最新在前，最多 30 条）
                "history": []
            },
            "device_info": {
                "device_type": "PC",
                "os": "Windows",
                "os_version": "10.0",
                "language": "zh_CN",
                "network": "3g",
                "browser_info": "Chrome（版本: 100.0.4896.60  内核: Blink）"
            },
            "export": {
                "fields": [
                    "ip",
                    "port",
                    "domain",
                    "service.http.title",
                    "service.name",
                    "location.country_cn",
                    "location.province_cn",
                    "location.city_cn",
                    "time"
                ]
            }
        }

    def get(self, key: str, default: Any = None) -> Any:
        """Get a configuration value"""
        try:
            parts = key.split('.')
            value = self._config
            for part in parts:
                value = value[part]
            return value
        except (KeyError, TypeError):
            return default

    def set(self, key: str, value: Any, save: bool = True) -> None:
        """Set a configuration value (optionally defer saving to disk)"""
        parts = key.split('.')
        config = self._config
        for part in parts[:-1]:
            if part not in config:
                config[part] = {}
            config = config[part]
        config[parts[-1]] = value
        if save:
            self.save_config()

# Global settings instance
settings = Settings() 