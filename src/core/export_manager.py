"""
Export manager for the Quake Query tool.
"""
import json
import csv
import os
import time
from typing import Dict, Any, List, Iterable, Tuple
from datetime import datetime
from ..config.settings import settings
from ..utils.logger import logger


class ExportStreamWriter:
    """流式导出写入器：逐批写入文件，避免一次性把所有数据放在内存中。

    支持的格式：
    - JSON：与其他接口一致的 {"code": 0, "data": [...], "message": "Success", ...}
    - CSV：带 BOM 的 UTF-8，Excel 直接打开不乱码
    - URL：protocol://ip:port 每行一条
    """

    def __init__(self, export_manager: 'ExportManager', format_type: str, file_path: str):
        self.manager = export_manager
        self.format_type = format_type
        self.file_path = file_path
        self.count = 0
        self._first_json = True
        self._finished = False

        if format_type == "JSON":
            self._file = open(file_path, 'w', encoding='utf-8')
            self._file.write('{"code": 0, "data": [')
            self._writer = None
            self._fields: List[str] = []
            self._field_specs: List[Tuple[str, List[str]]] = []
        elif format_type == "CSV":
            self._file = open(file_path, 'w', newline='', encoding='utf-8-sig')
            self._writer = csv.writer(self._file)
            self._fields = self.manager._get_fields()
            self._writer.writerow(self._fields)
            self._field_specs = [
                (field, field.split('.')) if '.' in field else (field, [])
                for field in self._fields
            ]
        else:
            self._file = open(file_path, 'w', encoding='utf-8')
            self._writer = None
            self._fields = []
            self._field_specs = []

    def write_items(self, items: Iterable[Dict[str, Any]]):
        if self.format_type == "JSON":
            for item in items:
                try:
                    text = json.dumps(item, ensure_ascii=False, separators=(',', ':'))
                except (TypeError, ValueError):
                    text = json.dumps(item, ensure_ascii=False, separators=(',', ':'), default=str)
                if not self._first_json:
                    self._file.write(',')
                self._file.write(text)
                self._first_json = False
                self.count += 1
        elif self.format_type == "CSV":
            extract = self.manager._extract_row_with_specs
            for item in items:
                self._writer.writerow(extract(item, self._fields, self._field_specs))
                self.count += 1
        else:
            write_url = self.manager._format_url
            for item in items:
                url = write_url(item)
                if url:
                    self._file.write(url + '\n')
                    # URL 格式的“已导出数量”应对应实际写入的行数。
                    self.count += 1

    def finish(self):
        if self._finished:
            return
        self._finished = True
        if self.format_type == "JSON":
            total = self.count
            self._file.write(
                f'], "message": "Success", "total": {total}, '
                f'"timestamp": {int(time.time())}}}'
            )
        self._file.close()

    def finish_partial(self):
        """异常/取消时保留已写入的数据并尽力补全文件结构（不删除文件）"""
        if self._finished:
            return
        try:
            self.finish()
        except Exception:
            self._finished = True
            try:
                self._file.close()
            except Exception:
                pass

    def abort(self):
        """中断导出：保留已经写出的数据，避免浪费已消耗的积分"""
        self.finish_partial()


class ExportManager:
    def __init__(self):
        """Initialize export manager"""
        self.export_fields = settings.get('export.fields')

    def _get_fields(self) -> List[str]:
        """始终读取最新的导出字段顺序（表格列拖拽排序后立即生效）"""
        fields = settings.get('export.fields')
        if isinstance(fields, list) and fields:
            self.export_fields = fields
        return self.export_fields or []

    def create_stream_writer(self, format_type: str, file_path: str) -> ExportStreamWriter:
        """创建流式写入器（大数据量导出推荐）"""
        return ExportStreamWriter(self, format_type, file_path)

    def export_json(self, data: Dict[str, Any], file_path: str) -> None:
        """Export data to JSON file"""
        try:
            logger.info(f"Exporting JSON to {file_path}")
            data_len = len(data.get('data', [])) if isinstance(data, dict) else 0
            with open(file_path, 'w', encoding='utf-8') as f:
                if data_len > 500:
                    json.dump(data, f, ensure_ascii=False, separators=(',', ':'))
                else:
                    json.dump(data, f, ensure_ascii=False, indent=2)
            logger.info("JSON export successful")
        except Exception as e:
            logger.error(f"JSON export failed: {str(e)}")
            raise

    def export_csv(self, data: Dict[str, Any], file_path: str) -> None:
        """Export data to CSV file"""
        try:
            logger.info(f"Exporting CSV to {file_path}")
            if not data or 'data' not in data:
                logger.warning("No data to export")
                return

            results = data['data']
            if not results:
                logger.warning("Empty results set")
                return

            # 使用 utf-8-sig 写入 BOM，Windows Excel 打开时才能正确识别中文
            fields = self._get_fields()
            field_specs = [
                (field, field.split('.')) if '.' in field else (field, [])
                for field in fields
            ]
            with open(file_path, 'w', newline='', encoding='utf-8-sig') as f:
                writer = csv.writer(f)
                writer.writerow(fields)
                for item in results:
                    writer.writerow(self._extract_row_with_specs(item, fields, field_specs))

            logger.info("CSV export successful")
        except Exception as e:
            logger.error(f"CSV export failed: {str(e)}")
            raise

    def _extract_row_data(self, item: Dict[str, Any]) -> List[str]:
        """Extract row data based on export fields"""
        fields = self._get_fields()
        field_specs = [
            (field, field.split('.')) if '.' in field else (field, [])
            for field in fields
        ]
        return self._extract_row_with_specs(item, fields, field_specs)

    def _extract_row_with_specs(self, item: Dict[str, Any], fields: List[str],
                                field_specs: List[Tuple[str, List[str]]]) -> List[str]:
        """按预拆分的字段路径提取一行数据（避免每行重复解析配置）"""
        row = []
        for field, parts in field_specs:
            if parts:
                value = self._get_nested_value(item, parts)
            elif isinstance(item, dict):
                value = item.get(field, '')
            else:
                value = ''
            if value is None:
                value = ''
            elif isinstance(value, (dict, list)):
                value = json.dumps(value, ensure_ascii=False, separators=(',', ':'))
            row.append(str(value))
        return row

    def _get_nested_value(self, item: Dict[str, Any], parts: List[str]) -> Any:
        """Get nested dictionary value"""
        value = item
        for part in parts:
            if isinstance(value, dict):
                value = value.get(part, '')
            else:
                return ''
        return value

    @staticmethod
    def _format_url(item: Dict[str, Any]) -> str:
        """将单条结果转为 protocol://ip:port 格式"""
        if not isinstance(item, dict):
            return ''
        ip = item.get('ip', '')
        port = item.get('port', '')
        service = item.get('service', {}) if isinstance(item.get('service'), dict) else {}
        protocol = str(service.get('name', 'http')).lower()
        if protocol in ('http/ssl', 'https'):
            protocol = 'https'
        elif protocol == 'http':
            protocol = 'http'
        if ip and port:
            return f"{protocol}://{ip}:{port}"
        return ''

    def generate_filename(self, format: str) -> str:
        """Generate default filename with timestamp"""
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        ext = {'json': 'json', 'csv': 'csv', 'url格式': 'txt'}.get(format.lower(), format.lower())
        return f"quake_results_{timestamp}.{ext}"
