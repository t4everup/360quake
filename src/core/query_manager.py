"""
Query manager for the Quake Query tool.
"""
import json
import re
import time
from datetime import datetime, timedelta
from typing import Dict, Any, Optional, List, Callable

import requests

from ..config.settings import settings
from ..utils.logger import logger


class QueryManager:
    """负责构造查询请求并调用 360 Quake 接口。

    支持两种认证方式：
    - cookie: 使用网页端接口 + Cookie
    - api_key: 使用官方 v3 接口 + X-QuakeToken 请求头
    """

    # 活跃时间筛选：界面选项 -> 回溯天数
    TIME_RANGE_DAYS = {
        'month': 30,       # 月活：近 30 天
        'half_year': 180,  # 半年活：近 180 天
        'year': 365,       # 年活：近 365 天
    }
    TIME_RANGE_LABELS = {
        'all': '全部',
        'month': '月活（近30天）',
        'half_year': '半年活（近180天）',
        'year': '年活（近365天）',
    }

    # Quake 官网左侧筛选栏使用的聚合字段列表
    DEFAULT_AGGREGATION_FIELDS = [
        'asn', 'city', 'country_code', 'org', 'isp', 'os', 'port',
        'product', 'province', 'province_of_china', 'service_and_version',
        'server', 'title', 'app_and_version', 'catalog', 'type', 'level',
        'vendor'
    ]

    def __init__(self, cookies: Optional[Dict[str, str]] = None,
                 api_key: Optional[str] = None, time_range: str = 'all',
                 latest: bool = True, ignore_cache: bool = False):
        """Initialize query manager with authentication and optional query options"""
        self.headers = settings.get('api.headers').copy()
        self.api_key = (api_key or '').strip()
        self.time_range = time_range or 'all'
        self.latest = bool(latest)
        self.ignore_cache = bool(ignore_cache)
        self.device_info = settings.get('device_info')
        self.progress_callback = None
        self.timeout = 30
        self.last_aggregation_status = 'not_started'
        self.last_aggregation_message = ''

        if self.api_key:
            # API Key 认证：官方 v3 接口 + X-QuakeToken
            self.auth_mode = 'api_key'
            self.base_url = settings.get(
                'api.key_base_url',
                'https://quake.360.net/api/v3/search/quake_service'
            )
            self.headers['X-QuakeToken'] = self.api_key
            self.cookies = {}
        else:
            # Cookie 认证：沿用网页端接口
            self.auth_mode = 'cookie'
            self.base_url = settings.get(
                'api.base_url',
                'https://quake.360.net/api/search/query_string/quake_service'
            )
            self.cookies = cookies or {}

        # 创建不使用代理的 session
        self.session = requests.Session()
        self.session.trust_env = False  # 仅使用程序内显式代理，不隐式读取系统环境变量
        self._configure_proxy(self.session)

    @staticmethod
    def _configure_proxy(session: requests.Session) -> None:
        """将用户配置的 HTTP/HTTPS 代理应用到请求会话。"""
        enabled = bool(settings.get('network.proxy_enabled', False))
        proxy_url = str(settings.get('network.proxy_url', '') or '').strip()
        if enabled and proxy_url:
            session.proxies.update({
                'http': proxy_url,
                'https': proxy_url,
            })

    @staticmethod
    def _new_request_session() -> requests.Session:
        """创建独立请求会话，适合聚合线程并发使用。"""
        session = requests.Session()
        session.trust_env = False
        QueryManager._configure_proxy(session)
        return session

    @staticmethod
    def _aggregation_payload(result: Any) -> Dict[str, Any]:
        """展开聚合接口常见的 data/aggregations/results 包装层。"""
        if not isinstance(result, dict):
            return {}
        payload = result.get('data', result)
        for _ in range(4):
            if not isinstance(payload, dict):
                return {}
            nested = None
            for key in ('aggregations', 'aggregation', 'results', 'result', 'data'):
                candidate = payload.get(key)
                if isinstance(candidate, dict):
                    nested = candidate
                    break
            if nested is None:
                return payload
            payload = nested
        return payload if isinstance(payload, dict) else {}

    @classmethod
    def _canonical_aggregation_values(cls, payload: Dict[str, Any],
                                      fields: List[str]) -> Dict[str, Any]:
        """按请求字段和字段映射提取非空分类，兼容接口返回别名。"""
        if not isinstance(payload, dict):
            return {}
        values: Dict[str, Any] = {}
        for field in fields:
            candidates = [field, cls.AGGREGATION_FIELD_MAP.get(field, field)]
            candidates.extend(cls.AGGREGATION_FIELD_CANDIDATES.get(field, []))
            for candidate in candidates:
                value = payload.get(candidate)
                if isinstance(value, (list, dict)) and value:
                    values[field] = value
                    break
        for key, value in payload.items():
            if key not in values and isinstance(value, (list, dict)) and value:
                values[key] = value
        return values

    def _web_headers(self) -> Dict[str, str]:
        """网页端接口请求头：API Key 模式下同时带上 Authorization（网页前端使用该头）"""
        headers = self.headers.copy()
        if self.api_key:
            headers.setdefault('Authorization', self.api_key)
        return headers

    def _device_payload(self) -> Dict[str, Any]:
        """网页端接口 POST 请求体统一携带的 device 字段（与网页端一致）"""
        device_info = dict(self.device_info or {})
        device_info.update({
            "user_agent": self.headers.get("User-Agent", ""),
            "date": datetime.now().strftime("%Y/%m/%d %H:%M:%S"),
        })
        return device_info

    def build_query_data(self, query: str, size: int = None, start: int = 0) -> Dict[str, Any]:
        """Build query data including time range filter and device information"""
        if size is None:
            size = settings.get('query.default_size')

        # 清理查询语句
        query = self._clean_query(query)
        logger.debug(f"Cleaned query: {query}")

        data = {
            "query": query,
            "size": min(size, 100),  # 每页最大100条
            "latest": self.latest,
            "ignore_cache": self.ignore_cache,
            "start": start,
        }

        # 活跃时间筛选：使用 Quake 请求体的 start_time / end_time 字段
        self._apply_time_range(data)

        # 网页端接口需要 device 参数；官方 API 不需要
        if self.auth_mode == 'cookie':
            device_info = self.device_info.copy()
            device_info.update({
                "user_agent": self.headers["User-Agent"],
                "date": datetime.now().strftime("%Y/%m/%d %H:%M:%S")
            })
            data["device"] = device_info

        logger.debug(f"Built query data: {json.dumps(data, ensure_ascii=False)}")
        return data

    def _apply_time_range(self, data: Dict[str, Any]) -> None:
        """按活跃时间筛选给请求体附加 start_time / end_time"""
        days = self.TIME_RANGE_DAYS.get(self.time_range)
        if not days:
            return
        end_time = datetime.now()
        start_time = end_time - timedelta(days=days)
        fmt = "%Y-%m-%d %H:%M:%S"
        data["start_time"] = start_time.strftime(fmt)
        data["end_time"] = end_time.strftime(fmt)

    def _clean_query(self, query: str) -> str:
        """Clean and format query string"""
        query = query.strip()
        # 仅当整句被双引号完整包裹时才移除外层引号，
        # 避免误剥字段值尾部引号导致 icp="xxx" 变成 icp="xxx（issue #7）
        if len(query) >= 2 and query.startswith('"') and query.endswith('"'):
            query = query[1:-1]

        # 如果查询以 "服务数据 |" 开头，移除它
        if query.startswith("服务数据 |"):
            query = query[len("服务数据 |"):].strip()

        # 移除末尾多余的括号
        while query.endswith(')') and query.count('(') < query.count(')'):
            query = query[:-1]

        # 规范化域名查询格式
        if query.startswith('domain:'):
            domain_part = query[7:].strip()
            # 仅对简单值补全双引号；含逻辑运算符/括号的复合查询原样保留，
            # 避免 domain: x.com AND port: 80 被整句裹进引号
            if not re.search(r'\b(AND|OR|NOT)\b|[()]', domain_part, re.IGNORECASE):
                domain_part = domain_part.strip('"')  # 移除domain:后的内容中的引号
                query = f'domain:"{domain_part}"'  # 重新添加正确的引号
        elif query.startswith('app:'):
            # 确保app查询有正确的引号
            app_part = query[4:].strip().strip('"')  # 移除app:后的内容中的引号
            query = f'app:"{app_part}"'  # 重新添加正确的引号

        logger.debug(f"Original query: {query}")
        return query.strip()

    def _time_cutoff(self) -> Optional[datetime]:
        """返回当前活跃时间筛选对应的时间下界，全部筛选返回 None"""
        days = self.TIME_RANGE_DAYS.get(self.time_range)
        if not days:
            return None
        return datetime.now() - timedelta(days=days)

    @staticmethod
    def _parse_result_time(value: Any) -> Optional[datetime]:
        """解析结果中的时间字段，解析失败返回 None"""
        if not isinstance(value, str) or not value.strip():
            return None
        text = value.strip().replace('T', ' ')
        if text.endswith('Z'):
            text = text[:-1]
        text = text.split('.')[0]
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
            try:
                return datetime.strptime(text, fmt)
            except ValueError:
                continue
        return None

    def _filter_results_by_time(self, results: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """客户端兜底过滤：当接口未按 start_time/end_time 过滤时按结果时间字段再筛一遍"""
        cutoff = self._time_cutoff()
        if cutoff is None or not results:
            return results

        filtered = []
        for item in results:
            if not isinstance(item, dict):
                filtered.append(item)
                continue
            raw_time = None
            for key in ('time', 'update_time', 'updated_at', 'scan_time'):
                if item.get(key):
                    raw_time = item.get(key)
                    break
            parsed = self._parse_result_time(raw_time)
            # 时间字段缺失或格式无法识别时保留，避免误删数据
            if parsed is None or parsed >= cutoff:
                filtered.append(item)
        return filtered

    def _sanitized_headers(self) -> Dict[str, str]:
        """返回脱敏后的请求头，避免在日志中泄露 API Key / Cookie"""
        sensitive = {'x-quaketoken', 'cookie', 'authorization'}
        return {
            k: ('***' if k.lower() in sensitive else v)
            for k, v in self.headers.items()
        }

    def _post_search(self, data: Dict[str, Any]) -> Dict[str, Any]:
        """发送搜索请求并统一检查 HTTP / 业务错误"""
        logger.debug(f"Request URL: {self.base_url}")
        logger.debug(f"Request Headers: {json.dumps(self._sanitized_headers(), ensure_ascii=False)}")
        logger.debug(f"Request Data: {json.dumps(data, ensure_ascii=False)}")

        response = self.session.post(
            self.base_url,
            headers=self.headers,
            json=data,
            cookies=self.cookies,
            timeout=self.timeout,
        )

        logger.debug(f"Response status code: {response.status_code}")
        response.raise_for_status()
        result = response.json()

        code = result.get('code', 0) if isinstance(result, dict) else 0
        if code not in (0, '0', None):
            message = result.get('message') or result.get('msg') or f"接口返回错误码 {code}"
            raise ValueError(f"查询失败: {message}")

        return result

    def execute_paged_query(self, query: str, total_size: int) -> Dict[str, Any]:
        """Execute query with pagination support"""
        try:
            logger.info(
                f"Executing paged query: {query}, total size: {total_size}, "
                f"time range: {self.time_range}"
            )
            all_results = []
            first_meta: Dict[str, Any] = {}
            pages = (total_size + 99) // 100  # 向上取整

            for page in range(pages):
                # 检查是否取消
                if self.progress_callback and not self.progress_callback(page + 1, pages):
                    logger.info("Query cancelled by user")
                    break

                # 添加延迟，避免请求过快
                if page > 0:  # 第一页不延迟
                    time.sleep(0.1)  # 延迟100毫秒

                start = page * 100
                size = min(100, total_size - start)

                logger.info(f"Fetching page {page + 1}/{pages} (start: {start}, size: {size})")
                data = self.build_query_data(query, size, start)
                result = self._post_search(data)
                if page == 0 and isinstance(result.get('meta'), dict):
                    first_meta = dict(result['meta'])
                raw_results = result.get('data', [])
                page_results = self._filter_results_by_time(raw_results)
                all_results.extend(page_results)

                logger.info(
                    f"Retrieved {len(raw_results)} results from page {page + 1}"
                    f" (kept {len(page_results)} after time filter)"
                )

                if len(raw_results) < size:
                    logger.warning(f"Received fewer results than requested ({len(raw_results)} < {size})")
                    break

            # 构建最终结果
            final_result = {
                "code": 0,
                "data": all_results,
                "message": "Success",
                "timestamp": int(datetime.now().timestamp())
            }
            if first_meta:
                final_result['meta'] = first_meta

            total = len(all_results)
            logger.info(f"Query completed. Total results: {total}")

            if total == 0:
                logger.warning("No results found for the query")

            return final_result

        except requests.exceptions.RequestException as e:
            logger.error(f"Query failed: {str(e)}")
            if hasattr(e.response, 'text') and e.response is not None:
                logger.error(f"Error response: {e.response.text[:1000]}")
            raise ValueError(f"查询失败: {str(e)}")
        except ValueError:
            raise
        except Exception as e:
            logger.error(f"Unexpected error: {str(e)}")
            raise ValueError(f"未知错误: {str(e)}")

    def execute_query(self, query: str, size: int = None, start: int = 0) -> Optional[Dict[str, Any]]:
        """Execute query and return results (supports explicit start offset)"""
        if size is None:
            size = settings.get('query.default_size')

        # 大于100且从头开始时使用分页；单页查询（含并发分页的每一页）直接请求
        if start == 0 and size > 100:
            return self.execute_paged_query(query, size)

        try:
            logger.info(f"Executing single query: {query}, size: {size}, start: {start}")
            data = self.build_query_data(query, size, start)
            result = self._post_search(data)
            if isinstance(result, dict) and isinstance(result.get('data'), list):
                result['data'] = self._filter_results_by_time(result['data'])
            total = len(result.get('data', []))
            logger.info(f"Query successful. Found {total} results")

            if total == 0:
                logger.warning("No results found for the query")

            return result

        except requests.exceptions.RequestException as e:
            logger.error(f"Query failed: {str(e)}")
            if hasattr(e.response, 'text') and e.response is not None:
                logger.error(f"Error response: {e.response.text[:1000]}")
            raise ValueError(f"查询失败: {str(e)}")
        except ValueError:
            raise
        except Exception as e:
            logger.error(f"Unexpected error: {str(e)}")
            raise ValueError(f"未知错误: {str(e)}")

    # 网页聚合字段名 -> v3 聚合字段名映射（部分派生字段在 v3 中名称不同）
    AGGREGATION_FIELD_MAP = {
        'service_and_version': 'service',
        'app_and_version': 'app',
        'province_of_china': 'province',
    }

    # 每个分类在 v3 聚合接口可能使用的字段名候选（按优先级）
    AGGREGATION_FIELD_CANDIDATES = {
        'service_and_version': ['service', 'service_and_version', 'service.name'],
        'app_and_version': ['app', 'app_and_version', 'service.product'],
        'province': ['province', 'province_cn', 'province_of_china'],
        'city': ['city', 'city_cn'],
        'country_code': ['country_code', 'country', 'country_cn'],
        'product': ['product', 'service.product'],
        'server': ['server', 'service.http.server'],
        'title': ['title', 'service.http.title'],
    }

    def _fetch_single_aggregation(self, cleaned_query: str, field: str,
                                  size: int, time_data: Dict[str, Any]) -> Optional[Any]:
        """获取单个聚合字段（API Key 优先 v3 聚合，多次字段名/参数尝试后回退网页接口）"""
        web_url = settings.get(
            'api.aggregation_url',
            'https://quake.360.net/api/aggregations/quake_service'
        )
        key_url = settings.get(
            'api.key_aggregation_url',
            'https://quake.360.net/api/v3/aggregation/quake_service'
        )
        mapped = self.AGGREGATION_FIELD_MAP.get(field, field)
        candidates = [mapped]
        for candidate in self.AGGREGATION_FIELD_CANDIDATES.get(field, []):
            if candidate not in candidates:
                candidates.append(candidate)

        web_data = {
            "query": cleaned_query,
            "ignore_cache": self.ignore_cache,
            "shortcuts": [],
            "start": 0,
            "size": size,
            "aggregation_list": [field],
            "latest": self.latest,
            "device": self._device_payload(),
        }
        web_data.update(time_data)

        attempts = []
        if self.api_key:
            first = True
            for candidate in candidates:
                v3_full = {
                    "query": cleaned_query,
                    "ignore_cache": self.ignore_cache,
                    "shortcuts": [],
                    "start": 0,
                    "size": size,
                    "aggregation_list": [candidate],
                    "latest": self.latest,
                }
                v3_full.update(time_data)
                v3_min = {
                    "query": cleaned_query,
                    "ignore_cache": self.ignore_cache,
                    "start": 0,
                    "size": size,
                    "aggregation_list": [candidate],
                }
                attempts.append((key_url, f'v3:{candidate}', v3_full, candidate))
                attempts.append((key_url, f'v3min:{candidate}', v3_min, candidate))
                if first:
                    # 优先候选失败后立即尝试网页聚合接口（带 Authorization + device）
                    attempts.append((web_url, 'web', web_data, field))
                    first = False
            if not first:
                pass
            else:
                attempts.append((web_url, 'web', web_data, field))
        else:
            attempts.append((web_url, 'web', web_data, field))

        session = self._new_request_session()
        try:
            for url, mode, data, response_key in attempts:
                try:
                    response = session.post(
                        url,
                        headers=self._web_headers() if mode == 'web' else self.headers,
                        json=data,
                        cookies=self.cookies,
                        timeout=min(self.timeout, 8),
                    )
                    response.raise_for_status()
                    result = response.json()
                    code = result.get('code', 0) if isinstance(result, dict) else 0
                    if code not in (0, '0', None):
                        message = result.get('message') or result.get('msg') or code
                        logger.debug(f"Aggregation ({field}/{mode}) error: {message}")
                        continue
                    payload = self._aggregation_payload(result)
                    if not isinstance(payload, dict):
                        continue
                    for key in (response_key, field, mapped):
                        value = payload.get(key)
                        if isinstance(value, (list, dict)) and value:
                            # 补齐字段名（部分 v3 返回使用请求字段名）
                            logger.info(
                                f"Aggregation field '{field}' ({mode}) -> {len(value)} items"
                            )
                            return value
                    for value in payload.values():
                        if isinstance(value, (list, dict)) and value:
                            logger.info(
                                f"Aggregation field '{field}' ({mode}) -> {len(value)} items"
                            )
                            return value
                except Exception as e:
                    logger.debug(f"Aggregation ({field}/{mode}) failed: {e}")
        finally:
            session.close()
        logger.warning(f"Aggregation field '{field}' unavailable on all endpoints")
        return None

    def _fetch_web_aggregations_batch(self, cleaned_query: str,
                                      fields: List[str], size: int,
                                      time_data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """按 Quake 网页端方式一次请求全部左侧分类聚合。

        Cookie 模式的网页接口本身支持 aggregation_list 批量返回。优先
        使用这个请求，避免为 18 个分类逐个建立 HTTP 请求。
        """
        url = settings.get(
            'api.aggregation_url',
            'https://quake.360.net/api/aggregations/quake_service'
        )
        data = {
            "query": cleaned_query,
            "ignore_cache": self.ignore_cache,
            "shortcuts": [],
            "start": 0,
            "size": size,
            "aggregation_list": list(fields),
            "latest": self.latest,
            "device": self._device_payload(),
        }
        data.update(time_data)
        session = self._new_request_session()
        try:
            response = session.post(
                url,
                headers=self._web_headers(),
                json=data,
                cookies=self.cookies,
                timeout=min(self.timeout, 20),
            )
            response.raise_for_status()
            result = response.json()
            code = result.get('code', 0) if isinstance(result, dict) else 0
            if code not in (0, '0', None):
                message = result.get('message') or result.get('msg') or code
                logger.warning(f"Batch web aggregation error: {message}")
                return None
            payload = self._aggregation_payload(result)
            if not payload:
                self.last_aggregation_status = 'empty'
                self.last_aggregation_message = '聚合接口返回空数据'
                return {}
            values = self._canonical_aggregation_values(payload, fields)
            logger.info(
                f"Batch web aggregation returned {len(values)}/{len(fields)} fields"
            )
            self.last_aggregation_status = 'partial' if len(values) < len(fields) else 'success'
            self.last_aggregation_message = (
                f"返回 {len(values)}/{len(fields)} 个聚合分类"
            )
            return values
        except requests.exceptions.Timeout as e:
            self.last_aggregation_status = 'timeout'
            self.last_aggregation_message = 'Cookie 聚合请求超时'
            logger.warning(f"Batch web aggregation timed out: {e}")
            return None
        except requests.exceptions.HTTPError as e:
            status = getattr(getattr(e, 'response', None), 'status_code', None)
            self.last_aggregation_status = 'auth' if status in (401, 403) else 'http_error'
            self.last_aggregation_message = (
                f"Cookie 聚合接口 HTTP {status or '错误'}"
            )
            logger.warning(f"Batch web aggregation HTTP error: {status or 'unknown'}")
            return None
        except requests.exceptions.RequestException as e:
            self.last_aggregation_status = 'network_error'
            self.last_aggregation_message = 'Cookie 聚合网络请求失败'
            logger.warning(f"Batch web aggregation network error: {e}")
            return None
        except Exception as e:
            self.last_aggregation_status = 'error'
            self.last_aggregation_message = 'Cookie 聚合接口响应解析失败'
            logger.warning(f"Batch web aggregation failed: {e}")
            return None
        finally:
            session.close()

    def fetch_aggregations(self, query: str,
                           aggregation_list: Optional[List[str]] = None,
                           size: int = 5) -> Dict[str, Any]:
        """获取左侧筛选栏聚合统计。

        Cookie 模式优先按网页端一次请求全部字段；API Key 模式继续逐字段
        尝试 v3 候选字段，避免某一个不支持的字段影响其它分类。
        """
        cleaned = self._clean_query(query)
        fields = list(aggregation_list or self.DEFAULT_AGGREGATION_FIELDS)
        self.last_aggregation_status = 'running'
        self.last_aggregation_message = ''
        time_data: Dict[str, Any] = {}
        self._apply_time_range(time_data)

        results: Dict[str, Any] = {}

        if not self.api_key:
            batch = self._fetch_web_aggregations_batch(cleaned, fields, size, time_data)
            if batch:
                # 网页接口正常时直接使用全量批量结果；仅对确实缺失的字段
                # 做单字段补请求，兼容账号/接口返回字段不完整的情况。
                results.update(batch)
                missing = [field for field in fields if not batch.get(field)]
                if not missing:
                    logger.info(f"Batch web aggregation fields fetched: {sorted(results.keys())}")
                    return results
                logger.info(f"Batch web aggregation missing fields: {missing}; fetching individually")
                fields = missing

        # 部分字段映射后同名（如 province 与 province_of_china），避免重复请求
        unique_fields = []
        for field in fields:
            mapped = self.AGGREGATION_FIELD_MAP.get(field, field)
            if any(self.AGGREGATION_FIELD_MAP.get(f, f) == mapped for f in unique_fields):
                continue
            unique_fields.append(field)

        try:
            import concurrent.futures
            with concurrent.futures.ThreadPoolExecutor(max_workers=min(8, max(1, len(unique_fields)))) as executor:
                future_map = {
                    executor.submit(self._fetch_single_aggregation, cleaned, field, size, time_data): field
                    for field in unique_fields
                }
                for future in concurrent.futures.as_completed(future_map):
                    field = future_map[future]
                    try:
                        value = future.result()
                    except Exception as e:
                        logger.warning(f"Aggregation field '{field}' failed: {e}")
                        value = None
                    if value:
                        results[field] = value
        except Exception as e:
            logger.warning(f"Fetch aggregations failed: {e}")
        if results:
            if self.last_aggregation_status in ('running', 'not_started', 'empty', 'timeout', 'network_error'):
                self.last_aggregation_status = 'partial'
            self.last_aggregation_message = (
                f"已获取 {len(results)} 个聚合分类"
                if not self.last_aggregation_message
                else self.last_aggregation_message
            )
            logger.info(f"Aggregation fields fetched: {sorted(results.keys())}")
        else:
            if self.last_aggregation_status == 'running':
                self.last_aggregation_status = 'empty'
                self.last_aggregation_message = 'Cookie 聚合未返回分类数据'
            logger.warning("No aggregation fields available, fallback to local stats")
        return results

    @staticmethod
    def _parse_unique_ip(value: Any) -> Optional[int]:
        if isinstance(value, dict):
            for key in ('value', 'doc_count', 'count', 'total'):
                if value.get(key) is not None:
                    try:
                        return int(value.get(key))
                    except (TypeError, ValueError):
                        pass
            return None
        if isinstance(value, list):
            if not value:
                return None
            total = 0
            found = False
            for entry in value:
                parsed = QueryManager._parse_unique_ip(entry)
                if parsed is not None:
                    total += parsed
                    found = True
            return total if found else None
        if isinstance(value, (int, float)):
            try:
                return int(value)
            except (TypeError, ValueError):
                return None
        return None

    def fetch_unique_ip(self, query: str) -> Optional[int]:
        """获取独立 IP 数量（对应网页端“含 N 个独立IP”）。

        API Key 模式优先使用官方 v3 聚合接口；失败时尝试网页聚合接口。
        """
        cleaned = self._clean_query(query)
        time_data: Dict[str, Any] = {}
        self._apply_time_range(time_data)

        endpoints = []
        if self.api_key:
            key_url = settings.get(
                'api.key_aggregation_url',
                'https://quake.360.net/api/v3/aggregation/quake_service'
            )
            endpoints.append((key_url, 'v3'))
            endpoints.append((key_url, 'v3_min'))
        web_url = settings.get(
            'api.aggregation_url',
            'https://quake.360.net/api/aggregations/quake_service'
        )
        endpoints.append((web_url, 'web'))
        session = self._new_request_session()
        try:
            for url, mode in endpoints:
                data = {
                    "query": cleaned,
                    "start": 0,
                    "size": 1,
                    "ignore_cache": self.ignore_cache,
                    "aggregation_list": ["unique_ip"],
                }
                if mode != 'v3_min':
                    data.update({
                        "latest": self.latest,
                        "shortcuts": [],
                    })
                    data.update(time_data)
                if mode == 'web':
                    data["device"] = self._device_payload()
                try:
                    response = session.post(
                        url,
                        headers=self._web_headers() if mode == 'web' else self.headers,
                        json=data,
                        cookies=self.cookies,
                        timeout=min(self.timeout, 12),
                    )
                    response.raise_for_status()
                    result = response.json()
                    code = result.get('code', 0) if isinstance(result, dict) else 0
                    if code not in (0, '0', None):
                        message = result.get('message') or result.get('msg') or code
                        logger.warning(f"Unique IP aggregation ({mode}) error: {message}")
                        continue
                    payload = self._aggregation_payload(result)
                    parsed = self._parse_unique_ip(payload.get('unique_ip'))
                    if parsed is not None:
                        logger.info(f"Unique IP count ({mode}): {parsed}")
                        return parsed
                    logger.warning(f"Unique IP missing in {mode} aggregation response: "
                                   f"{list(payload.keys())[:10]}")
                except Exception as e:
                    logger.warning(f"Unique IP aggregation ({mode}) failed: {e}")
        finally:
            session.close()
        return None

    @staticmethod
    def _favicon_values_from_result(item: Dict[str, Any]) -> List[Dict[str, Any]]:
        """从一条 quake_service 结果中提取所有 favicon 值。

        不同接口/历史数据的 favicon 结构有差异：可能位于
        service.http.favicon、service.favicon 或顶层 favicon，也可能是
        dict、list 或直接的 hash 字符串。统一转成 hash/data/url 三个字段。
        """
        if not isinstance(item, dict):
            return []
        service = item.get('service') if isinstance(item.get('service'), dict) else {}
        http = service.get('http') if isinstance(service.get('http'), dict) else {}
        candidates = [
            http.get('favicon'),
            service.get('favicon'),
            item.get('favicon'),
        ]
        values: List[Dict[str, Any]] = []
        for candidate in candidates:
            entries = candidate if isinstance(candidate, list) else [candidate]
            for entry in entries:
                if isinstance(entry, dict):
                    fav_hash = (entry.get('hash') or entry.get('key')
                                or entry.get('value') or entry.get('favicon'))
                    data = entry.get('data')
                    url = entry.get('s3_url') or entry.get('url')
                elif isinstance(entry, (str, int, float)):
                    fav_hash, data, url = entry, None, None
                else:
                    continue
                if fav_hash is None or str(fav_hash).strip() == '':
                    continue
                values.append({
                    'key': str(fav_hash).strip(),
                    'data': data if isinstance(data, str) else None,
                    's3_url': url if isinstance(url, str) else None,
                })
            if values:
                # 一个结果只应有一份 favicon；避免同一 hash 同时出现在
                # service.http 和顶层时被重复计数。
                break
        return values

    def _fetch_favicon_by_scroll(self, query: str, size: int,
                                 expected_total: Optional[int]) -> List[Dict[str, Any]]:
        """通过 v3 scroll 对完整查询结果做 favicon 精确计数。

        v3 aggregation 对 favicon 的返回在不同账号/版本中并不稳定。
        scroll 返回的是与搜索结果相同的数据集，因此这里直接计数，保证
        ICON 数量与查询结果使用同一查询、同一时间范围和同一 latest 设置。
        """
        if not self.api_key or not expected_total or expected_total <= 100:
            return []
        counts: Dict[str, int] = {}
        samples: Dict[str, Dict[str, Any]] = {}
        pagination_id = None
        seen_pagination_ids = set()
        fetched = 0
        batch_size = 100
        page = 0
        while True:
            result = self.execute_scroll_query(
                query, size=batch_size, pagination_id=pagination_id
            )
            data = result.get('data', []) if isinstance(result, dict) else []
            if not isinstance(data, list) or not data:
                break
            page += 1
            for item in data:
                for favicon in self._favicon_values_from_result(item):
                    key = favicon['key']
                    counts[key] = counts.get(key, 0) + 1
                    if key not in samples:
                        samples[key] = favicon
            fetched += len(data)
            meta = result.get('meta', {}) if isinstance(result, dict) else {}
            if not isinstance(meta, dict):
                meta = {}
            next_pagination_id = (
                meta.get('pagination_id') or meta.get('scroll_id')
                or result.get('pagination_id') or result.get('scroll_id')
            )
            if next_pagination_id and next_pagination_id in seen_pagination_ids:
                logger.warning("Favicon scroll returned a repeated pagination id; stopping")
                break
            if next_pagination_id:
                seen_pagination_ids.add(next_pagination_id)
            pagination_id = next_pagination_id
            logger.info(
                f"Favicon scroll page {page}: {len(data)} records, "
                f"{fetched}/{expected_total} records, {len(counts)} icons"
            )
            # pagination_id 是 scroll 是否还有下一批的可靠标志；最后一批
            # 可能少于 batch_size，但只要服务端仍返回 id 就继续读取。
            if not pagination_id:
                break
            if expected_total and fetched >= expected_total:
                break
            if self.progress_callback and not self.progress_callback(fetched, expected_total):
                logger.info("Favicon scroll aggregation cancelled")
                break

        if expected_total and fetched < expected_total:
            logger.warning(
                f"Favicon scroll aggregation incomplete: fetched={fetched}, "
                f"expected={expected_total}; refusing partial ICON counts"
            )
            return []
        if not counts:
            logger.warning(
                f"Favicon scroll aggregation returned no hashes "
                f"(fetched={fetched}, expected={expected_total})"
            )
            return []
        entries = []
        for key, count in counts.items():
            sample = samples.get(key, {})
            entries.append({
                'key': key,
                'doc_count': count,
                'data': sample.get('data'),
                's3_url': sample.get('s3_url'),
            })
        entries.sort(key=lambda item: item['doc_count'], reverse=True)
        logger.info(
            f"Favicon icons from full scroll aggregation: {len(entries)} "
            f"icons across {fetched} records"
        )
        return entries[:max(1, min(int(size), 50))]

    def fetch_favicon_aggregation(self, query: str, size: int = 30,
                                  expected_total: Optional[int] = None) -> List[Dict[str, Any]]:
        """获取查询关联的 favicon 列表（含 hash / base64 图片 / s3_url）。

        API Key 模式且查询超过当前页时，优先使用 v3 scroll 对完整结果
        精确计数；网页端 ICON 聚合和 v3 聚合仅作为兜底。这样不会把某个
        不完整的 v3 favicon 聚合结果误当成全量统计。
        """
        cleaned = self._clean_query(query)
        size = max(1, min(int(size), 50))

        if self.api_key and expected_total and expected_total > 100:
            try:
                exact = self._fetch_favicon_by_scroll(cleaned, size, int(expected_total))
                if exact:
                    return exact
            except Exception as e:
                logger.warning(f"Exact favicon scroll aggregation failed: {e}")
        size = max(1, min(int(size), 50))
        time_data: Dict[str, Any] = {}
        self._apply_time_range(time_data)

        # 1) 网页端图标聚合（返回 data / s3_url 等图片信息）
        web_url = settings.get(
            'api.favicon_aggregation_url',
            'https://quake.360.net/api/query/icon/aggregation'
        )
        web_data = {
            "query": cleaned,
            "size": size,
            "ignore_cache": self.ignore_cache,
            "shortcuts": [],
            "latest": self.latest,
            "device": self._device_payload(),
        }
        web_data.update(time_data)
        # 网页端非特权账号默认 size=10，若 30 失败则尝试 10
        sizes_to_try = [size] if size <= 10 else [size, 10]
        for req_size in sizes_to_try:
            payload_data = dict(web_data)
            payload_data["size"] = req_size
            try:
                response = self.session.post(
                    web_url,
                    headers=self._web_headers(),
                    json=payload_data,
                    cookies=self.cookies,
                    timeout=min(self.timeout, 12),
                )
                response.raise_for_status()
                result = response.json()
                code = result.get('code', 0) if isinstance(result, dict) else 0
                if code in (0, '0', None):
                    payload = result.get('data', []) if isinstance(result, dict) else []
                    if isinstance(payload, dict):
                        payload = (
                            payload.get('items') or payload.get('results')
                            or payload.get('buckets') or []
                        )
                    if isinstance(payload, list) and payload:
                        logger.info(
                            f"Favicon icons from web aggregation: {len(payload)} "
                            f"(size={req_size})"
                        )
                        return payload
                else:
                    message = result.get('message') or result.get('msg') or code
                    logger.warning(f"Web favicon aggregation error: {message}")
            except Exception as e:
                logger.warning(f"Web favicon aggregation failed: {e}")

        # 2) API Key：尝试 v3 聚合接口（仅返回 hash 与计数）
        if not self.api_key:
            return []
        key_url = settings.get(
            'api.key_aggregation_url',
            'https://quake.360.net/api/v3/aggregation/quake_service'
        )
        # 尝试 v3 聚合接口的多个 favicon 字段名
        for fields in (["favicon"], ["service.http.favicon.hash"], ["service.http.favicon"]):
            for minimal in (False, True):
                data = {
                    "query": cleaned,
                    "start": 0,
                    "size": size,
                    "ignore_cache": self.ignore_cache,
                    "aggregation_list": fields,
                }
                if not minimal:
                    data.update({
                        "latest": self.latest,
                        "shortcuts": [],
                    })
                    data.update(time_data)
                try:
                    response = self.session.post(
                        key_url,
                        headers=self.headers,
                        json=data,
                        cookies=self.cookies,
                        timeout=min(self.timeout, 12),
                    )
                    response.raise_for_status()
                    result = response.json()
                    code = result.get('code', 0) if isinstance(result, dict) else 0
                    if code not in (0, '0', None):
                        message = result.get('message') or result.get('msg') or code
                        logger.warning(f"v3 favicon aggregation {fields} error: {message}")
                        continue
                    payload = self._aggregation_payload(result)
                    if not isinstance(payload, dict):
                        continue
                    entries = None
                    for field in fields:
                        if isinstance(payload.get(field), list):
                            entries = payload.get(field)
                            break
                    if entries is None:
                        # 字段名可能被归一化，尝试取第一个列表值
                        for value in payload.values():
                            if isinstance(value, list):
                                entries = value
                                break
                    if not entries:
                        continue
                    normalized = []
                    for entry in entries:
                        if not isinstance(entry, dict):
                            continue
                        key = entry.get('key')
                        if key is None or str(key).strip() == '':
                            continue
                        normalized.append({
                            'key': str(key),
                            'doc_count': int(entry.get('doc_count', 0) or 0),
                            'data': entry.get('data'),
                            's3_url': entry.get('s3_url') or entry.get('url'),
                        })
                    if normalized:
                        logger.info(
                            f"Favicon icons from v3 aggregation ({fields}): {len(normalized)}"
                        )
                        return normalized
                except Exception as e:
                    logger.warning(f"v3 favicon aggregation ({fields}) failed: {e}")
        return []

    def fetch_user_info(self) -> Dict[str, Any]:
        """查询当前 API Key 的用户信息与剩余额度（官方 v3 接口）"""
        if not self.api_key:
            raise ValueError("余额查询仅支持 API Key 认证")
        url = settings.get(
            'api.user_info_url',
            'https://quake.360.net/api/v3/user/info'
        )
        try:
            response = self.session.get(
                url,
                headers=self.headers,
                timeout=min(self.timeout, 15),
            )
            response.raise_for_status()
            result = response.json()
            code = result.get('code', 0) if isinstance(result, dict) else 0
            if code not in (0, '0', None):
                message = result.get('message') or result.get('msg') or f"code={code}"
                raise ValueError(str(message))
            payload = result.get('data', {}) if isinstance(result, dict) else {}
            return payload if isinstance(payload, dict) else {}
        except requests.exceptions.RequestException as e:
            raise ValueError(f"余额查询失败: {e}")

    def scroll_base_url(self) -> str:
        return settings.get(
            'api.scroll_url',
            'https://quake.360.net/api/v3/scroll/quake_service'
        )

    def execute_scroll_query(self, query: str, size: int = 100,
                             pagination_id: Optional[str] = None) -> Dict[str, Any]:
        """使用 v3 滚动接口拉取一批数据（用于超过 10000 条的全量导出）"""
        url = self.scroll_base_url()
        data: Dict[str, Any] = {
            "query": self._clean_query(query),
            "size": max(1, min(size, 100)),
            "ignore_cache": self.ignore_cache,
            "latest": self.latest,
        }
        self._apply_time_range(data)
        if pagination_id:
            data["pagination_id"] = pagination_id

        logger.debug(f"Scroll request: {url} pagination_id={pagination_id}")
        response = self.session.post(
            url,
            headers=self.headers,
            json=data,
            cookies=self.cookies,
            timeout=self.timeout,
        )
        response.raise_for_status()
        result = response.json()
        code = result.get('code', 0) if isinstance(result, dict) else 0
        if code not in (0, '0', None):
            message = result.get('message') or result.get('msg') or f"接口返回错误码 {code}"
            raise ValueError(f"查询失败: {message}")
        if isinstance(result, dict) and isinstance(result.get('data'), list):
            result['data'] = self._filter_results_by_time(result['data'])
        return result

    def validate_cookie(self) -> tuple[bool, str]:
        """通过轻量网页聚合请求验证 Cookie 是否仍可访问 Quake。

        不执行资产搜索，只对一个不可能命中的 IP 请求单个端口聚合；成功
        返回业务 code=0 即视为 Cookie 有效，避免使用需要消耗搜索积分的查询接口。
        """
        if not self.cookies:
            return False, "未填写 Cookie"

        url = settings.get(
            'api.aggregation_url',
            'https://quake.360.net/api/aggregations/quake_service'
        )
        data = {
            "query": 'ip:"0.0.0.0"',
            "ignore_cache": True,
            "shortcuts": [],
            "start": 0,
            "size": 1,
            "aggregation_list": ["port"],
            "latest": True,
            "device": self._device_payload(),
        }
        try:
            response = self.session.post(
                url,
                headers=self._web_headers(),
                json=data,
                cookies=self.cookies,
                timeout=min(self.timeout, 15),
            )
            response.raise_for_status()
            result = response.json()
            if not isinstance(result, dict):
                return False, "验证接口返回格式异常"
            code = result.get('code', 0)
            if code in (0, '0', None):
                return True, "Cookie 有效"
            message = str(result.get('message') or result.get('msg') or f"接口错误码 {code}")
            return False, message[:240]
        except requests.exceptions.HTTPError as e:
            status = getattr(getattr(e, 'response', None), 'status_code', None)
            if status in (401, 403):
                return False, f"Cookie 无效或已过期（HTTP {status}）"
            return False, f"Cookie 验证请求失败（HTTP {status or '错误'}）"
        except requests.exceptions.Timeout:
            return False, "Cookie 验证超时，请检查网络后重试"
        except requests.exceptions.RequestException as e:
            logger.warning(f"Cookie validation request failed: {e}")
            return False, "Cookie 验证请求失败，请检查网络连接"
        except (ValueError, json.JSONDecodeError):
            return False, "验证接口响应不是有效 JSON，Cookie 可能已失效"
        except Exception as e:
            logger.warning(f"Unexpected Cookie validation error: {e}")
            return False, "Cookie 验证遇到未知错误"

    def validate_auth(self) -> bool:
        """Validate authentication credentials (Cookie validity requires validate_cookie)."""
        if self.auth_mode == 'api_key':
            return bool(self.api_key)
        return bool(self.cookies)

    def update_auth(self, cookies: Optional[Dict[str, str]] = None,
                    api_key: Optional[str] = None):
        """更新认证信息，并同步认证模式、请求地址和请求头。"""
        if cookies is not None:
            self.cookies = cookies or {}
        if api_key is not None:
            self.api_key = api_key.strip()

        if self.api_key:
            self.auth_mode = 'api_key'
            self.base_url = settings.get(
                'api.key_base_url',
                'https://quake.360.net/api/v3/search/quake_service'
            )
            self.headers['X-QuakeToken'] = self.api_key
            self.cookies = {}
        else:
            self.auth_mode = 'cookie'
            self.base_url = settings.get(
                'api.base_url',
                'https://quake.360.net/api/search/query_string/quake_service'
            )
            self.headers.pop('X-QuakeToken', None)
