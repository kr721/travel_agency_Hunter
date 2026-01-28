from playwright.sync_api import sync_playwright
import time
import random
import re
from urllib.parse import urlparse, parse_qs, quote_plus, urljoin


class ScraperService:
    def __init__(self):
        # 模拟高权重设备
        self.user_agent = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"

    def _clean_url(self, raw_url):
        if not raw_url: return ""
        if "google.com/url" in raw_url or "googleusercontent" in raw_url:
            try:
                parsed = urlparse(raw_url)
                return parse_qs(parsed.query).get('q', [''])[0]
            except:
                return raw_url
        return raw_url

    def _normalize_email(self, raw_text):
        if not raw_text: return None
        text = raw_text.lower()
        text = text.replace(" [at] ", "@").replace("(at)", "@").replace(" at ", "@")
        text = text.replace(" [dot] ", ".").replace("(dot)", ".").replace(" dot ", ".")
        match = re.search(r'[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}', text)
        if match:
            email = match.group(0)
            exclude = ['.png', '.jpg', '.jpeg', '.gif', '.css', '.js', '.svg', '.webp']
            if not any(ext in email for ext in exclude): return email
        return None

    def _scan_text_for_contacts(self, text):
        data = {'email': None, 'phone': None}
        if not text: return data
        data['email'] = self._normalize_email(text)
        phones = re.findall(r'(?<!\d)(?:\+?\d{1,3}[-.\s]?)?\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4}(?!\d)', text)
        for p in phones:
            clean_p = re.sub(r'\D', '', p)
            if len(clean_p) >= 10 and not clean_p.startswith('202'):
                data['phone'] = p.strip();
                break
        return data

    def _extract_deep_info(self, context, website_url, log_func=print):
        if not website_url: return {'email': '', 'phone': ''}
        final_data = {'email': '', 'phone': ''}
        try:
            page = context.new_page()
            log_func(f"       -> 正在扫描官网: {website_url}")
            try:
                page.goto(website_url, timeout=20000, wait_until="domcontentloaded")
                content = page.content()
                res = self._scan_text_for_contacts(content)
                final_data = res

                mailto = page.locator('a[href^="mailto:"]').first
                if mailto.count() > 0:
                    final_data['email'] = mailto.get_attribute("href").replace("mailto:", "").split("?")[0]

                if not final_data['email']:
                    contact_links = page.locator('a',
                                                 has_text=re.compile(r"contact|about|us|联系", re.IGNORECASE)).all()
                    for link in contact_links:
                        if link.is_visible():
                            href = link.get_attribute("href")
                            if href:
                                full_url = urljoin(website_url, href)
                                log_func(f"       -> 跳转详情页: {full_url}")
                                page.goto(full_url, timeout=15000, wait_until="domcontentloaded")
                                content = page.content()
                                res = self._scan_text_for_contacts(content)
                                if res['email']: final_data['email'] = res['email']
                                if res['phone'] and not final_data['phone']: final_data['phone'] = res['phone']
                                break
            except:
                pass
            finally:
                page.close()
        except:
            pass
        return final_data

    def run_scraper(self, city, limit=20, status_callback=None, existing_companies=None):
        def log(msg):
            if status_callback:
                status_callback(msg)
            else:
                print(msg)

        if existing_companies is None: existing_companies = set()
        results = []

        # 本地去重池 (防止这次运行里重复抓)
        seen_urls_in_session = set()

        with sync_playwright() as p:
            log(f"[*] 启动内核 (Target: {city})...")
            browser = p.chromium.launch(
                headless=False,
                channel="chrome",  # <--- 核心修改：指定使用本机 Chrome
                args=["--start-maximized", "--disable-blink-features=AutomationControlled"]
            )

            context = browser.new_context(
                user_agent=self.user_agent,
                locale='en-US',
                timezone_id='America/New_York',
                permissions=['geolocation'],
                geolocation={'latitude': 40.7128, 'longitude': -74.0060},
                viewport={'width': 1440, 'height': 1000}
            )
            page = context.new_page()

            search_query = quote_plus(f"{city} travel agency")
            target_url = f"https://www.google.com/maps/search/{search_query}/?hl=en&gl=us"

            log(f"[*] 访问 Google Maps 列表页...")
            try:
                page.goto(target_url, timeout=60000)
                try:
                    page.locator("button", has_text=re.compile("Accept all|Agree")).first.click(timeout=3000)
                except:
                    pass
            except:
                browser.close();
                return []

            sidebar_selector = 'div[role="feed"]'
            try:
                page.wait_for_selector(sidebar_selector, timeout=30000)
                log("[*] 侧边栏加载成功")
            except:
                log("[!] 找不到侧边栏，退出。")
                browser.close();
                return []

            # ==========================================
            # 阶段 1: 智能补位采集 (Collect & Filter)
            # ==========================================
            log(f"[*] 正在扫描列表，目标收集: {limit} 个新客户...")

            collected_targets = []
            consecutive_no_new_data = 0
            last_collected_count = 0

            # === 循环直到凑齐 limit 个新数据 ===
            while len(collected_targets) < limit:
                # 寻找所有带 href 的链接
                cards = page.locator(f'{sidebar_selector} a[href*="/maps/place/"]').all()

                new_items_found_in_this_scroll = 0

                for card in cards:
                    try:
                        url = card.get_attribute("href")

                        # 1. 基础去重: 链接是否已经在本次采集池里
                        if url in seen_urls_in_session:
                            continue

                        aria = card.get_attribute("aria-label")
                        raw_name = aria if aria else card.inner_text().split("\n")[0]
                        clean_name = raw_name.split(" · ")[0].strip()
                        clean_name_lower = str(clean_name).strip().lower()

                        # 2. 云端去重: 名字是否在飞书黑名单里
                        if clean_name_lower in existing_companies:
                            # 默默跳过，只记录 URL 防止重复检查
                            seen_urls_in_session.add(url)
                            continue

                        # 通过所有检查 -> 加入采集列表
                        collected_targets.append({
                            'name': clean_name,
                            'url': url
                        })
                        seen_urls_in_session.add(url)
                        new_items_found_in_this_scroll += 1

                        log(f"    [+] 发现新目标: {clean_name} (进度: {len(collected_targets)}/{limit})")

                        # 如果凑齐了，直接退出循环
                        if len(collected_targets) >= limit:
                            break

                    except:
                        pass

                if len(collected_targets) >= limit:
                    break

                # 滚动逻辑
                page.hover(sidebar_selector)
                page.mouse.wheel(0, 5000)
                time.sleep(2.5)  # 稍微多等一下，防止滚太快

                # 到底检查
                if "You've reached the end" in page.content():
                    log("[!] 已滚动到底部，没有更多结果了。")
                    break

                # 防死循环检查 (如果滚了3次都没新数据，就停)
                if new_items_found_in_this_scroll == 0:
                    consecutive_no_new_data += 1
                    if consecutive_no_new_data >= 4:
                        log("[!] 连续多次未加载出新内容，停止扫描。")
                        break
                else:
                    consecutive_no_new_data = 0

            log(f"[*] 链接采集完毕，实际获取 {len(collected_targets)} 个有效目标。开始访问...")

            # ==========================================
            # 阶段 2: 暴力直达 (Direct Visit)
            # ==========================================
            # 这里不需要再查重了，因为阶段1已经过滤过了
            for i, target in enumerate(collected_targets):
                target_url = target['url']
                target_name = target['name']

                item = {'company': target_name, 'rating': 0.0, 'reviews': 0, 'website': '', 'email': '', 'phone': ''}

                try:
                    # 直接跳转详情页
                    page.goto(target_url)

                    try:
                        page.wait_for_selector("h1", timeout=8000)
                    except:
                        log(f"  [x] {target_name} 页面加载失败，跳过")
                        continue

                    # 电话
                    try:
                        btn = page.locator('button[data-item-id^="phone:tel:"]').first
                        if btn.count() > 0:
                            item['phone'] = btn.get_attribute("data-item-id").replace("phone:tel:", "").strip()
                        else:
                            sidebar_text = page.locator('div[role="main"]').inner_text()
                            res = self._scan_text_for_contacts(sidebar_text)
                            if res['phone']: item['phone'] = res['phone']
                    except:
                        pass

                    # 评分
                    try:
                        stars = page.locator('span[role="img"][aria-label*="stars"]').first
                        if stars.count() > 0:
                            lbl = stars.get_attribute("aria-label")
                            item['rating'] = float(lbl.split(" ")[0])
                            rev = re.search(r'([\d,]+)\s+reviews', lbl)
                            if rev: item['reviews'] = int(rev.group(1).replace(',', ''))
                    except:
                        pass

                    # 官网
                    try:
                        web_btn = page.locator('a[data-item-id="authority"]').first
                        if web_btn.count() > 0:
                            item['website'] = self._clean_url(web_btn.get_attribute("href"))
                            if "hinewyorking.com" in item['website']: item['website'] = ""

                            if item['website']:
                                deep_data = self._extract_deep_info(context, item['website'], log_func=log)
                                item['email'] = deep_data['email']
                                if not item['phone'] and deep_data['phone']:
                                    item['phone'] = deep_data['phone']
                                    log(f"       [+] 官网补全电话: {item['phone']}")
                                if item['email']: log(f"       [+] 官网挖掘邮箱: {item['email']}")
                    except:
                        pass

                    log(f"  [{i + 1}] {item['company']} | ⭐{item['rating']} | 📧{item['email']}")
                    results.append(item)

                    time.sleep(random.uniform(1, 2))

                except Exception as e:
                    continue

            browser.close()
        return results