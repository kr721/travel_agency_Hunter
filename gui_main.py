import customtkinter as ctk
import threading
import os
import time
import pandas as pd
import re
from urllib.parse import urlparse, parse_qs
from dotenv import load_dotenv

# 导入业务逻辑
from src.scraper_service import ScraperService
from src.feishu_service import FeishuService

# 加载环境变量
load_dotenv()

ctk.set_appearance_mode("System")
ctk.set_default_color_theme("blue")


class TravelHunterApp(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title("Travel Hunter - 客户开发工具 V3.0 (增强版)")
        self.geometry("700x650")
        self.resizable(False, False)

        self.is_running = False
        self._create_widgets()

    def _create_widgets(self):
        # 标题
        ctk.CTkLabel(self, text="✈️ Travel Hunter 客户开发终端", font=ctk.CTkFont(size=20, weight="bold")).pack(
            pady=(20, 10))

        # 输入区
        input_frame = ctk.CTkFrame(self)
        input_frame.pack(pady=10, padx=20, fill="x")

        # 城市
        ctk.CTkLabel(input_frame, text="目标城市:").grid(row=0, column=0, padx=10, pady=10, sticky="w")
        self.city_entry = ctk.CTkEntry(input_frame, placeholder_text="例如: New York", width=300)
        self.city_entry.grid(row=0, column=1, padx=10, pady=10, sticky="w")

        # 数量
        ctk.CTkLabel(input_frame, text="抓取数量:").grid(row=1, column=0, padx=10, pady=10, sticky="w")
        self.limit_entry = ctk.CTkEntry(input_frame, width=100)
        self.limit_entry.grid(row=1, column=1, padx=10, pady=10, sticky="w")
        self.limit_entry.insert(0, "20")

        # 飞书链接
        ctk.CTkLabel(input_frame, text="飞书链接 (选填):").grid(row=2, column=0, padx=10, pady=10, sticky="w")
        self.feishu_url_entry = ctk.CTkEntry(input_frame, placeholder_text="粘贴链接可临时更换目标表格", width=400)
        self.feishu_url_entry.grid(row=2, column=1, padx=10, pady=10, sticky="w")

        # 按钮
        self.start_button = ctk.CTkButton(self, text="🚀 开始抓取并同步", command=self.start_task_thread, height=40,
                                          font=ctk.CTkFont(size=16, weight="bold"))
        self.start_button.pack(pady=10, padx=20, fill="x")

        # 日志框
        ctk.CTkLabel(self, text="运行日志:", font=ctk.CTkFont(size=12, weight="bold"), anchor="w").pack(pady=(10, 0),
                                                                                                        padx=20,
                                                                                                        fill="x")
        self.log_textbox = ctk.CTkTextbox(self, width=660, height=250, state="disabled")
        self.log_textbox.pack(pady=(5, 20), padx=20)

    def log_to_gui(self, message):
        """线程安全的日志打印"""
        self.after(0, self._update_log_textbox, message)

    def _update_log_textbox(self, message):
        self.log_textbox.configure(state="normal")
        self.log_textbox.insert("end", f"[{time.strftime('%H:%M:%S')}] {message}\n")
        self.log_textbox.see("end")
        self.log_textbox.configure(state="disabled")

    def parse_feishu_url(self, url):
        try:
            token = re.search(r'/base/([^/?]+)', url)
            tid = parse_qs(urlparse(url).query).get('table', [None])[0]
            return (token.group(1), tid) if token else (None, None)
        except:
            return None, None

    def start_task_thread(self):
        if self.is_running: return
        threading.Thread(target=self.run_backend_task, daemon=True).start()

    def run_backend_task(self):
        self.is_running = True
        self.after(0, lambda: self.start_button.configure(state="disabled", text="⏳ 正在运行..."))

        try:
            city = self.city_entry.get().strip()
            if not city:
                self.log_to_gui("[!] 错误：请输入城市")
                return

            try:
                limit = int(self.limit_entry.get())
            except:
                limit = 20

            # 处理飞书配置
            url = self.feishu_url_entry.get().strip()
            if url:
                t, i = self.parse_feishu_url(url)
                if t and i:
                    os.environ["FEISHU_APP_TOKEN"] = t
                    os.environ["FEISHU_TABLE_ID"] = i
                    self.log_to_gui(f"[*] 使用临时表格: {i}")

            # === 核心逻辑变更 ===

            # 1. 先初始化飞书服务
            feishu = FeishuService()

            # 2. 先获取云端黑名单 (已存在的公司)
            # 这一步能大幅节省爬虫时间
            existing_set = feishu.get_existing_names_set(log_func=self.log_to_gui)

            # 3. 启动爬虫，并传入黑名单
            scraper = ScraperService()
            leads = scraper.run_scraper(city, limit=limit, status_callback=self.log_to_gui,
                                        existing_companies=existing_set)

            if leads:
                self.log_to_gui("[*] 正在按评分排序...")
                leads.sort(key=lambda x: x.get('rating', 0), reverse=True)

                # 本地备份
                ts = time.strftime("%Y%m%d_%H%M%S")
                if not os.path.exists("data"): os.makedirs("data")
                pd.DataFrame(leads).to_excel(f"data/leads_{city}_{ts}.xlsx", index=False)
                self.log_to_gui(f"[*] 本地备份已保存: data/leads_{city}_{ts}.xlsx")

                # 4. 飞书同步 (leads 全是新数据，直接上传)
                feishu.add_records(leads, self.log_to_gui)
            else:
                self.log_to_gui("[!] 未发现新数据 (可能全都在云端已存在)")

        except Exception as e:
            self.log_to_gui(f"[!] 发生未捕获错误: {e}")
            import traceback
            print(traceback.format_exc())
        finally:
            self.is_running = False
            self.after(0, lambda: self.start_button.configure(state="normal", text="🚀 开始抓取并同步"))


if __name__ == "__main__":
    app = TravelHunterApp()
    app.mainloop()