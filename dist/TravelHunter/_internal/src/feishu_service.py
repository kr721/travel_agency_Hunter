import requests
import time
import os
import json


class FeishuService:
    def __init__(self):
        # 加载环境变量
        self.app_id = os.getenv("FEISHU_APP_ID")
        self.app_secret = os.getenv("FEISHU_APP_SECRET")
        self.app_token = os.getenv("FEISHU_APP_TOKEN")
        self.table_id = os.getenv("FEISHU_TABLE_ID")

    def _get_tenant_access_token(self):
        """获取飞书 API 凭证"""
        url = "https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal"
        payload = {"app_id": self.app_id, "app_secret": self.app_secret}
        try:
            r = requests.post(url, json=payload)
            if r.status_code == 200:
                return r.json().get("tenant_access_token")
            else:
                print(f"[!] Token 获取失败: {r.text}")
                return None
        except Exception as e:
            print(f"[!] 网络请求错误: {e}")
            return None

    def get_existing_names_set(self, log_func=print):
        """
        全量获取云端已存在的公司名 (用于爬虫运行前过滤)
        """
        log_func("[*] 正在连接飞书，获取已存在数据以进行去重...")
        token = self._get_tenant_access_token()
        if not token:
            log_func("[!] 无法连接飞书，将跳过云端去重步骤。")
            return set()

        existing_companies = set()
        base_url = f"https://open.feishu.cn/open-apis/bitable/v1/apps/{self.app_token}/tables/{self.table_id}/records"
        headers = {"Authorization": f"Bearer {token}"}

        # 仅查询 Company 字段，提高速度
        params = {"page_size": 100, "field_names": '["Company"]'}
        page_token = None

        try:
            while True:
                if page_token:
                    params["page_token"] = page_token

                r = requests.get(base_url, headers=headers, params=params)
                if r.status_code != 200:
                    break

                data = r.json().get("data", {})
                items = data.get("items", [])

                for item in items:
                    name = item.get("fields", {}).get("Company")
                    if name:
                        # 统一存为小写，提高匹配精度
                        existing_companies.add(str(name).strip().lower())

                if data.get("has_more"):
                    page_token = data.get("page_token")
                else:
                    break

            log_func(f"[*] 云端已有 {len(existing_companies)} 条数据，爬虫将自动跳过这些公司。")
            return existing_companies
        except Exception as e:
            log_func(f"[!] 查重数据获取失败: {e}")
            return set()

    def add_records(self, leads, log_func):
        """
        推送新数据到飞书
        """
        if not leads: return

        log_func("[*] 正在同步新数据到飞书...")
        token = self._get_tenant_access_token()
        if not token: return

        url = f"https://open.feishu.cn/open-apis/bitable/v1/apps/{self.app_token}/tables/{self.table_id}/records"
        headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json; charset=utf-8"}

        success_count = 0

        for lead in leads:
            # 构建 payload
            payload = {
                "fields": {
                    "Company": lead.get('company', ''),
                    "Email": lead.get('email', ''),
                    "Phone": lead.get('phone', ''),
                    "Rating": lead.get('rating', 0),
                    "Reviews": lead.get('reviews', 0),
                    "Website": lead.get('website', '')
                }
            }

            try:
                r = requests.post(url, headers=headers, json=payload)
                if r.status_code == 200:
                    success_count += 1
                time.sleep(0.2)  # 避免触发 QPS 限制
            except:
                pass

        log_func(f"=== 同步完成: 成功写入 {success_count} 条新数据 ===")