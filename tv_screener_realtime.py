"""
CHƯƠNG TRÌNH LỌC CỔ PHIẾU REALTIME TRỰC TIẾP TỪ TRADINGVIEW & DỮ LIỆU THỊ TRƯỜNG
Tài khoản: quanvcb@gmail.com
Tiêu chí lọc:
1. ĐIỀU KIỆN 1 (ĐK CŨ):
   - Đồ thị Tuần (1W): Đường xanh (MACD) cắt lên đường cam (Signal).
2. ĐIỀU KIỆN 2 (ĐK MỚI):
   - Đồ thị Tuần (1W): MACD xanh hướng lên và nằm trên Signal cam, Histogram đổi màu.
   - Đồ thị Ngày (1D): Histogram đổi màu, MACD xanh hướng lên Signal cam.
3. ĐIỀU KIỆN 3 (MỚI THÊM):
   - Kết hợp 2 chỉ báo: Volume- Trend Order Block Engine & SR Breaks and Resets.
   - Điều kiện: Cổ phiếu theo Ngày (1D) đang ở điểm BREAK RES hoặc GẦN ĐÁY HỘP XANH CÓ XU HƯỚNG ĐI LÊN,
     xu hướng thuận từ Trend Engine / Order Block và khối lượng xác nhận.
"""

import sys
import time
import requests
import pandas as pd
import numpy as np
from datetime import datetime, timedelta
from concurrent.futures import ThreadPoolExecutor

def rating_to_text(val):
    if val is None:
        return "N/A"
    if val >= 0.5:
        return "MUA MẠNH"
    elif val > 0.1:
        return "MUA"
    elif val <= -0.5:
        return "BÁN MẠNH"
    elif val < -0.1:
        return "BÁN"
    else:
        return "TRUNG TÍNH"

def get_hist_color_4c(h, h_prev):
    """
    Xác định màu sắc của thanh Histogram theo quy tắc MACD 4 màu (4C):
    - Histogram >= 0: Xanh đậm (tăng), Xanh nhạt (giảm)
    - Histogram < 0: Đỏ đậm (giảm), Đỏ nhạt (tăng/co lại)
    """
    if h is None or h_prev is None:
        return "N/A"
    if h >= 0:
        return "Xanh đậm" if h >= h_prev else "Xanh nhạt"
    else:
        return "Đỏ đậm" if h <= h_prev else "Đỏ nhạt"

def check_condition_3_break_or_retest(bars):
    """
    Kiểm tra ĐIỀU KIỆN 3: Kết hợp Volume-Trend Order Block Engine & SR Breaks and Resets:
    - TH1 - ĐIỂM BREAK RES: CHỈ lấy đúng phiên nến vừa bứt phá qua cản (Close >= Res và Close[1] < Res),
      tức là phiên nến hiện tại chính là phiên đầu tiên vượt cản.
    - TH2 - GẦN ĐÁY HỘP XANH CÓ XU HƯỚNG ĐI LÊN: Cổ phiếu theo Ngày (1D) đang ở gần đáy hộp xanh
      của chỉ báo SR Breaks and Resets (đáy hỗ trợ Pivot Low) và có nến bật tăng/rút chân hướng lên.
    """
    if not bars or 'c' not in bars:
        return False, {}
        
    c = np.array(bars['c'], dtype=float)
    h = np.array(bars['h'], dtype=float)
    l = np.array(bars['l'], dtype=float)
    o = np.array(bars['o'], dtype=float)
    v = np.array(bars['v'], dtype=float)
    n = len(c)
    if n < 25:
        return False, {}
        
    # --- 1. CHỈ BÁO VOLUME-TREND ORDER BLOCK ENGINE ---
    tr = np.maximum(h[1:] - l[1:], np.maximum(np.abs(h[1:] - c[:-1]), np.abs(l[1:] - c[:-1])))
    tr = np.insert(tr, 0, h[0] - l[0])
    atr = pd.Series(tr).rolling(14, min_periods=1).mean().values
    hl2 = (h + l) / 2
    up_band = hl2 - 2.0 * atr
    dn_band = hl2 + 2.0 * atr
    trend = 1
    trail_up = up_band[0]
    trail_dn = dn_band[0]
    
    for i in range(1, n):
        trail_up = max(up_band[i], trail_up) if c[i-1] > trail_up else up_band[i]
        trail_dn = min(dn_band[i], trail_dn) if c[i-1] < trail_dn else dn_band[i]
        if trend == 1 and c[i] < trail_up:
            trend = -1
        elif trend == -1 and c[i] > trail_dn:
            trend = 1

    # Buy/Sell volume ratio trong 10 phiên gần nhất (Order block volume split)
    recent_buy_v = np.sum(v[-10:][c[-10:] >= o[-10:]])
    recent_tot_v = np.sum(v[-10:])
    buy_vol_pct = (recent_buy_v / recent_tot_v * 100) if recent_tot_v > 0 else 50.0

    # --- 2. CHỈ BÁO SR BREAKS AND RESETS (Mô hình chuẩn ChartPrime) ---
    left, right = 5, 1
    active_res = None
    broken_res = None
    breakout_at_current_bar = False
    last_break_res = None

    active_sup = None
    sup_top = None
    sup_bar = None

    for i in range(left + right, n):
        pivot_bar = i - right
        # 1. Pivot High -> Kháng cự (Resistance)
        if h[pivot_bar] == np.max(h[pivot_bar - left : pivot_bar + right + 1]):
            active_res = h[pivot_bar]
            
        if active_res is not None and c[i] >= active_res and c[i-1] < active_res:
            broken_res = active_res
            last_break_res = active_res
            active_res = None
            if i == n - 1:
                breakout_at_current_bar = True

        # 2. Pivot Low -> Đáy Hộp Xanh Hỗ Trợ (Support Box)
        if l[pivot_bar] == np.min(l[pivot_bar - left : pivot_bar + right + 1]):
            active_sup = l[pivot_bar]
            sup_top = min(o[pivot_bar], c[pivot_bar]) if o[pivot_bar] != c[pivot_bar] else active_sup * 1.015
            sup_bar = pivot_bar
            
        # Hộp xanh bị hủy khi giá đóng cửa thủng đáy hộp
        if active_sup is not None and c[i] < active_sup * 0.985:
            active_sup = None

    # Tính khối lượng mua vs bán trong tuần hiện tại (từ thứ 2 đến nay)
    t = bars.get('t', [])
    if t and len(t) == n:
        dt_last = datetime.fromtimestamp(t[-1])
        start_of_week = dt_last - timedelta(days=dt_last.weekday())
        start_of_week = start_of_week.replace(hour=0, minute=0, second=0, microsecond=0)
        start_of_week_ts = int(start_of_week.timestamp())
        week_indices = [idx for idx, ts in enumerate(t) if ts >= start_of_week_ts]
        if not week_indices:
            week_indices = [n - 1]
    else:
        week_len = min(5, n)
        week_indices = list(range(n - week_len, n))

    w_buy_v = sum(v[idx] for idx in week_indices if c[idx] >= o[idx])
    w_sell_v = sum(v[idx] for idx in week_indices if c[idx] < o[idx])
    w_tot_v = sum(v[idx] for idx in week_indices)
    w_buy_pct = (w_buy_v / w_tot_v * 100) if w_tot_v > 0 else 50.0

    w_open = o[week_indices[0]]
    w_close = c[week_indices[-1]]
    w_high = max(h[idx] for idx in week_indices)
    w_low = min(l[idx] for idx in week_indices)

    curr_c, prev_c = c[-1], c[-2]
    curr_l, prev_l = l[-1], l[-2]
    curr_v = v[-1]
    avg_v = np.mean(v[-20:]) if len(v) >= 20 else np.mean(v)
    vol_surge = (curr_v / avg_v) if avg_v > 0 else 1.0

    # TH1: ĐIỂM BREAK RES CHUẨN XÁC (Đúng phiên bứt phá hôm nay)
    if breakout_at_current_bar and last_break_res is not None:
        pct = ((curr_c - last_break_res) / last_break_res) * 100
        desc = f"Break Res {last_break_res:.1f} ({pct:+.1f}%), Vol x{vol_surge:.1f} (Đúng phiên nay)"
        return True, {
            "type": "Break Res",
            "tag": "Break Res",
            "res_level": round(float(last_break_res), 2),
            "pct": round(float(pct), 2),
            "timing": "Đúng phiên nay",
            "trend": "Tăng (Bullish)" if trend == 1 else "Đang hồi phục",
            "buy_vol_pct": round(float(buy_vol_pct), 1),
            "vol_surge": round(float(vol_surge), 2),
            "desc": desc
        }

    # TH2: GIÁ TUẦN GẦN ĐÁY HỘP XANH & KHỐI LƯỢNG MUA TUẦN NHIỀU HƠN BÁN
    if active_sup is not None and sup_bar is not None and (2 <= n - 1 - sup_bar <= 30):
        # 1. Giá tuần gần đáy hộp xanh (khoảng cách 0.0% đến 3.0%)
        touch_box = (w_low <= max(sup_top, active_sup * 1.025)) or (curr_l <= max(sup_top, active_sup * 1.025))
        pct_from_bot = ((w_close - active_sup) / active_sup) * 100
        near_bottom = (0.0 <= pct_from_bot <= 3.0) and (w_close >= active_sup)

        # 2. Bắt buộc nến tuần phải là NẾN XANH / TĂNG (w_close >= w_open) VÀ Khối lượng mua tuần nhiều hơn bán
        is_green_week = (w_close >= w_open)
        buy_more_than_sell = is_green_week and (w_buy_v >= w_sell_v or w_buy_pct >= 48.0)

        # 3. LOẠI TRỪ CỔ PHIẾU GẦN HỘP ĐỎ (KHÁNG CỰ) HƠN HỘP XANH:
        # Tránh các cổ phiếu đang áp sát cản trên đầu (khoảng cách cản đỏ <= 3.0% hoặc gần cản đỏ hơn đáy hỗ trợ)
        is_blocked_by_res = False
        if active_res is not None and active_res > w_close:
            dist_to_res_pct = (active_res - w_close) / active_res * 100
            if dist_to_res_pct <= 3.0 or (abs(w_close - active_res) < abs(w_close - active_sup)):
                is_blocked_by_res = True

        # Kiểm tra thêm tương quan Hộp Đỏ / Hộp Xanh trên khung Tuần (1W)
        if not is_blocked_by_res and t and len(t) == n and n >= 35:
            try:
                df_d = pd.DataFrame({'c': c, 'h': h, 'l': l, 'o': o, 't': pd.to_datetime(t, unit='s')}).set_index('t')
                df_w = df_d.resample('W-FRI').agg({'o':'first','h':'max','l':'min','c':'last'}).dropna()
                c_w, h_w, l_w = df_w['c'].values, df_w['h'].values, df_w['l'].values
                n_w = len(c_w)
                w_res, w_sup = None, None
                for idx_w in range(5, n_w):
                    p_w = idx_w - 1
                    if h_w[p_w] == np.max(h_w[p_w-4:p_w+2]): w_res = h_w[p_w]
                    if w_res and c_w[idx_w] >= w_res: w_res = None
                    if l_w[p_w] == np.min(l_w[p_w-4:p_w+2]): w_sup = l_w[p_w]
                    if w_sup and c_w[idx_w] < w_sup * 0.985: w_sup = None
                if w_res and w_sup and abs(w_close - w_res) < abs(w_close - w_sup):
                    is_blocked_by_res = True
                elif w_res and (w_res - w_close) / w_res * 100 <= 3.5:
                    is_blocked_by_res = True
            except Exception:
                pass

        if touch_box and near_bottom and buy_more_than_sell and not is_blocked_by_res:
            green_week_tag = " (Nến tuần xanh)" if w_close >= w_open else ""
            desc = f"Gần đáy hộp {active_sup:.1f} (+{pct_from_bot:.1f}%), Vol Mua tuần {w_buy_pct:.0f}% > Bán {100-w_buy_pct:.0f}%{green_week_tag}"
            return True, {
                "type": "Gần Đáy Hộp Xanh",
                "tag": "Gần Đáy Hộp Xanh",
                "res_level": round(float(active_sup), 2),
                "pct": round(float(pct_from_bot), 2),
                "timing": "Đáy hộp xanh (Tuần Mua > Bán)",
                "trend": "Tăng (Bullish)" if trend == 1 else "Đang hồi phục",
                "buy_vol_pct": round(float(w_buy_pct), 1),
                "vol_surge": round(float(vol_surge), 2),
                "desc": desc
            }

    return False, {}

class TradingViewScreener:
    def __init__(self, username="quanvcb@gmail.com", password="Quochien@2021"):
        self.username = username
        self.password = password
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            "Referer": "https://vn.tradingview.com/"
        })
        self.is_logged_in = False
        self.user_info = None

    def login(self):
        """Đăng nhập vào tài khoản TradingView để lấy phiên làm việc"""
        login_url = "https://www.tradingview.com/accounts/signin/"
        payload = {
            "username": self.username,
            "password": self.password,
            "remember": "true"
        }
        try:
            res = self.session.post(login_url, data=payload, timeout=15)
            if res.status_code == 200:
                data = res.json()
                if "error" in data and not data["error"]:
                    self.is_logged_in = True
                    self.user_info = data.get("user", {})
                    username = self.user_info.get("username", self.username)
                    print(f"✅ Đăng nhập TradingView thành công! Tài khoản: {username}")
                    return True
                else:
                    print(f"⚠️ Đăng nhập không thành công: {data.get('error')}")
            else:
                print(f"⚠️ Phản hồi đăng nhập HTTP {res.status_code}")
        except Exception as e:
            print(f"❌ Lỗi kết nối đăng nhập: {e}")
        return False

    def fetch_all_daily_bars(self, symbols):
        """Tải dữ liệu nến ngày đồng thời (parallel) từ hệ thống DChart"""
        now = int(time.time())
        from_t = now - 120 * 86400

        def _fetch_one(sym):
            url = f"https://dchart-api.vndirect.com.vn/dchart/history?symbol={sym}&resolution=D&from={from_t}&to={now}"
            try:
                r = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=5)
                d = r.json()
                if d.get("s") == "ok" and len(d.get("c", [])) >= 25:
                    return sym, d
            except Exception:
                pass
            return sym, None

        bars_dict = {}
        with ThreadPoolExecutor(max_workers=25) as executor:
            results = executor.map(_fetch_one, symbols)
            for sym, data in results:
                if data:
                    bars_dict[sym] = data
        return bars_dict

    def scan_macd_weekly_hose(self, min_volume=0):
        """
        Quét toàn bộ cổ phiếu sàn HOSE và lọc kết hợp 3 điều kiện:
        - Điều kiện 1 (cũ): Tuần MACD cắt lên Signal.
        - Điều kiện 2 (mới): Tuần MACD hướng lên & nằm trên Signal, Hist đổi màu;
                             Ngày Hist đổi màu, MACD hướng lên Signal.
        - Điều kiện 3 (mới thêm): Kết hợp Volume-Trend Order Block Engine & SR Breaks and Resets:
                                 Tìm cổ phiếu theo Ngày đang ở điểm Break Res HOẶC Gần Đáy Hộp Xanh (Hướng lên).
        """
        scan_url = "https://scanner.tradingview.com/vietnam/scan"
        payload = {
            "filter": [
                {"left": "exchange", "operation": "equal", "right": "HOSE"},
                {"left": "type", "operation": "equal", "right": "stock"}
            ],
            "options": {"lang": "vi"},
            "symbols": {"query": {"types": []}, "tickers": []},
            "columns": [
                "name",                     # 0: Mã cổ phiếu
                "description",              # 1: Tên doanh nghiệp
                "close",                    # 2: Giá đóng cửa
                "change",                   # 3: % Thay đổi giá
                "volume",                   # 4: Khối lượng giao dịch
                "MACD.macd",                # 5: MACD Ngày (1D)
                "MACD.signal",              # 6: Signal Ngày (1D)
                "MACD.hist",                # 7: Histogram Ngày (1D)
                "MACD.macd[1]",             # 8: MACD Ngày nến trước [1]
                "MACD.signal[1]",           # 9: Signal Ngày nến trước [1]
                "MACD.hist[1]",             # 10: Histogram Ngày nến trước [1]
                "MACD.macd[2]",             # 11: MACD Ngày nến [2]
                "MACD.signal[2]",           # 12: Signal Ngày nến [2]
                "MACD.hist[2]",             # 13: Histogram Ngày nến [2]
                "MACD.macd|1W",             # 14: MACD Tuần (1W)
                "MACD.signal|1W",           # 15: Signal Tuần (1W)
                "MACD.hist|1W",             # 16: Histogram Tuần (1W)
                "MACD.macd[1]|1W",          # 17: MACD Tuần nến trước [1]
                "MACD.signal[1]|1W",        # 18: Signal Tuần nến trước [1]
                "MACD.hist[1]|1W",          # 19: Histogram Tuần nến trước [1]
                "RSI",                      # 20: RSI
                "Recommend.All",            # 21: Xếp hạng kỹ thuật tổng hợp
                "Recommend.MA",             # 22: Đánh giá MA
                "Recommend.Other"           # 23: Đánh giá Dao động
            ],
            "range": [0, 500]
        }

        try:
            print("⏳ Đang truy vấn bảng dữ liệu toàn diện sàn HOSE từ TradingView Scanner API...")
            res = self.session.post(scan_url, json=payload, timeout=20)
            if res.status_code != 200:
                print(f"❌ Lỗi truy vấn bộ lọc (HTTP {res.status_code}): {res.text[:100]}")
                return pd.DataFrame()

            data = res.json()
            items = data.get("data", [])
            print(f"✅ Đã nhận phản hồi từ TradingView: {len(items)} mã niêm yết.")

            active_symbols = [
                it["d"][0] for it in items 
                if len(it.get("d", [])) >= 5 and it["d"][0] and it["d"][4] and it["d"][4] >= 10000
            ]
            print(f"⚡ Đang phân tích chỉ báo Volume-Trend OB & SR Breaks/Đáy Hộp Xanh cho {len(active_symbols)} mã có thanh khoản...")
            daily_bars_map = self.fetch_all_daily_bars(active_symbols)

            records = []
            for item in items:
                d = item.get("d", [])
                if len(d) < 24:
                    continue

                symbol = d[0]
                name = d[1]
                close = d[2]
                change = d[3]
                volume = d[4]

                m_d, s_d, h_d = d[5], d[6], d[7]
                m_d1, s_d1, h_d1 = d[8], d[9], d[10]
                m_d2, s_d2, h_d2 = d[11], d[12], d[13]

                m_w, s_w, h_w = d[14], d[15], d[16]
                m_w1, s_w1, h_w1 = d[17], d[18], d[19]

                rsi = d[20]
                rec_str = rating_to_text(d[21])
                rec_ma = rating_to_text(d[22])
                rec_osc = rating_to_text(d[23])
                ma_osc_desc = f"MA: {rec_ma}, Dao động: {rec_osc}"

                # 1. KIỂM TRA ĐIỀU KIỆN 1 (ĐIỀU KIỆN CŨ):
                cond_old = False
                if m_w is not None and s_w is not None and m_w1 is not None and s_w1 is not None:
                    if m_w1 <= s_w1 and m_w > s_w:
                        cond_old = True

                # 2. KIỂM TRA ĐIỀU KIỆN 2 (ĐIỀU KIỆN MỚI):
                cond_new = False
                day_status_desc = ""
                if (m_w is not None and m_w1 is not None and s_w is not None and h_w is not None and h_w1 is not None):
                    week_green_up = (m_w > m_w1)
                    week_above_cam = (m_w > s_w)
                    week_hist_change = ((h_w1 <= 0 and h_w > 0) or (h_w > h_w1))

                    if week_green_up and week_above_cam and week_hist_change:
                        if (m_d is not None and m_d1 is not None and s_d is not None and 
                            h_d is not None and h_d1 is not None and h_d2 is not None):
                            c_d = get_hist_color_4c(h_d, h_d1)
                            c_d1 = get_hist_color_4c(h_d1, h_d2)
                            day_hist_change = (c_d != c_d1 and c_d in ["Đỏ nhạt", "Xanh đậm"])
                            day_green_up = (m_d > m_d1)

                            if day_hist_change and day_green_up:
                                cond_new = True
                                if m_d <= s_d:
                                    day_status_desc = f"{c_d1} ➔ {c_d} (Dưới cam)"
                                else:
                                    day_status_desc = f"{c_d1} ➔ {c_d} (Trên cam)"

                # 3. KIỂM TRA ĐIỀU KIỆN 3 (MỚI THÊM): Điểm Break Res hoặc Gần Đáy Hộp Xanh
                cond_sr_ob = False
                sr_ob_type = ""
                sr_ob_detail = ""
                bars = daily_bars_map.get(symbol)
                if bars:
                    is_match, info = check_condition_3_break_or_retest(bars)
                    if is_match:
                        cond_sr_ob = True
                        sr_ob_type = info.get("type", "")
                        sr_ob_detail = info.get("desc", "")

                # Phân loại nhãn vào cột 'ĐK Lọc'
                filter_cond_key = ""
                if cond_old and cond_new and cond_sr_ob:
                    filter_cond_label = f"🌟 Cả 3 ĐK ({sr_ob_type})"
                    filter_cond_key = "all_3"
                    cond_rank = 1
                elif cond_new and cond_sr_ob:
                    filter_cond_label = f"🔥 ĐK mới + {sr_ob_type}"
                    filter_cond_key = "new_sr"
                    cond_rank = 2
                elif cond_old and cond_sr_ob:
                    filter_cond_label = f"⚡ ĐK cũ + {sr_ob_type}"
                    filter_cond_key = "old_sr"
                    cond_rank = 3
                elif cond_old and cond_new:
                    filter_cond_label = "🟢 Cả 2 ĐK cũ/mới"
                    filter_cond_key = "old_new"
                    cond_rank = 4
                elif cond_sr_ob:
                    filter_cond_label = f"🟣 ĐK 3 ({sr_ob_type})"
                    filter_cond_key = "sr_only"
                    cond_rank = 5
                elif cond_new:
                    filter_cond_label = "🔵 ĐK mới"
                    filter_cond_key = "new"
                    cond_rank = 6
                elif cond_old:
                    filter_cond_label = "🟠 ĐK cũ"
                    filter_cond_key = "old"
                    cond_rank = 7
                else:
                    continue  # Không thỏa mãn điều kiện nào thì bỏ qua

                tv_link = f"https://vn.tradingview.com/chart/xKsA49eB/?symbol=HOSE:{symbol}"

                records.append({
                    "Mã CP": symbol,
                    "ĐK Lọc": filter_cond_label,
                    "cond_key": filter_cond_key,
                    "cond_rank": cond_rank,
                    "is_sr": cond_sr_ob,
                    "sr_type": sr_ob_type,
                    "is_new": cond_new,
                    "is_old": cond_old,
                    "_cond_rank": cond_rank,
                    "Xếp hạng kỹ thuật": rec_str,
                    "Chi tiết ĐK 3 (Break / Đáy Hộp Xanh)": sr_ob_detail if sr_ob_detail else "Chưa xuất hiện",
                    "Đánh giá MA / Dao động": ma_osc_desc,
                    "Link TradingView": tv_link,
                    "Xem Biểu đồ TV": tv_link,
                    "Giá (VNĐ)": close,
                    "Giá (đ)": close,
                    "Thay đổi (%)": round(change, 2) if change is not None else 0.0,
                    "Khối lượng": int(volume) if volume is not None else 0,
                    "MACD (1W)": round(m_w, 2) if m_w is not None else 0,
                    "Signal (1W)": round(s_w, 2) if s_w is not None else 0,
                    "Histogram (1W)": round(h_w, 2) if h_w is not None else 0,
                    "MACD (1D)": round(m_d, 2) if m_d is not None else 0,
                    "Signal (1D)": round(s_d, 2) if s_d is not None else 0,
                    "Histogram (1D)": round(h_d, 2) if h_d is not None else 0,
                    "Chi tiết Ngày": day_status_desc if day_status_desc else "N/A",
                    "RSI": round(rsi, 2) if rsi is not None else 0,
                    "Tên Doanh Nghiệp": name
                })

            df = pd.DataFrame(records)
            if not df.empty:
                rank_map = {
                    "MUA MẠNH": 1,
                    "MUA": 2,
                    "TRUNG TÍNH": 3,
                    "BÁN": 4,
                    "BÁN MẠNH": 5
                }
                df["_rec_rank"] = df["Xếp hạng kỹ thuật"].map(lambda x: rank_map.get(x, 99))
                df = df.sort_values(by=["_cond_rank", "_rec_rank", "RSI"], ascending=[True, True, False]).drop(columns=["_cond_rank", "_rec_rank"]).reset_index(drop=True)

            if not df.empty and min_volume > 0:
                df = df[df["Khối lượng"] >= min_volume].reset_index(drop=True)

            return df

        except Exception as e:
            print(f"❌ Lỗi khi quét bộ lọc: {e}")
            import traceback
            traceback.print_exc()
            return pd.DataFrame()

def main():
    print("=" * 110)
    print("📈 TRADINGVIEW REALTIME STOCK SCREENER - VNINDEX (HOSE)")
    print("🎯 BỘ LỌC ĐA ĐIỀU KIỆN (Tối ưu cho hiển thị Điện thoại & Máy tính)")
    print("   1. [ĐIỀU KIỆN CŨ]: Tuần (1W) MACD Xanh cắt lên Signal Cam.")
    print("   2. [ĐIỀU KIỆN MỚI]: Tuần (1W) MACD Xanh hướng lên & trên Signal Cam, Histogram đổi màu;")
    print("                        Ngày (1D) Histogram đổi màu, MACD Xanh hướng lên Signal Cam.")
    print("   3. [ĐIỀU KIỆN 3 (MỚI)]: Kết hợp Volume-Trend Order Block Engine & SR Breaks and Resets")
    print("                           -> Tìm cổ phiếu theo Ngày đang ở điểm BREAK RES hoặc GIÁ TUẦN GẦN ĐÁY HỘP XANH (Khối lượng mua tuần > bán).")
    print("=" * 110)

    screener = TradingViewScreener()
    print("\n🔐 Đang kết nối tài khoản TradingView...")
    screener.login()

    print("\n⚡ Đang thực hiện quét toàn bộ cổ phiếu sàn HOSE qua TradingView & DChart...")
    df_result = screener.scan_macd_weekly_hose(min_volume=0)

    if df_result.empty:
        print("⚠️ Hiện tại chưa có mã nào thỏa mãn điều kiện hoặc có lỗi khi tải.")
        return

    print(f"\n🎉 Tìm thấy {len(df_result)} cổ phiếu thỏa mãn các tiêu chí lọc:")
    print("-" * 130)
    
    show_cols = [
        "Mã CP", 
        "ĐK Lọc",
        "Chi tiết ĐK 3 (Break / Đáy Hộp Xanh)",
        "Xếp hạng kỹ thuật", 
        "Giá (VNĐ)", 
        "Thay đổi (%)", 
        "Khối lượng",
        "Link TradingView"
    ]
    print(df_result[show_cols].to_string(index=False))
    print("-" * 130)

    # Thống kê số lượng
    c_br = len(df_result[df_result["ĐK Lọc"].str.contains("Break Res")])
    c_box = len(df_result[df_result["ĐK Lọc"].str.contains("Đáy Hộp Xanh")])
    c_new = len(df_result[df_result["ĐK Lọc"].str.contains("ĐK mới")])
    c_old = len(df_result[df_result["ĐK Lọc"].str.contains("ĐK cũ")])
    print(f"\n📊 Thống kê: {len(df_result)} tổng mã | {c_br} mã Break Res | {c_box} mã Gần Đáy Hộp Xanh | {c_new} mã ĐK mới | {c_old} mã ĐK cũ.")

    output_csv = "ket_qua_loc_tradingview.csv"
    df_result.to_csv(output_csv, index=False, encoding="utf-8-sig")
    print(f"💾 Đã lưu kết quả chi tiết ra file: {output_csv}")

    try:
        with open("screener_cache.json", "w", encoding="utf-8") as f:
            df_result.to_json(f, orient="records", force_ascii=False, indent=2)
        print("💾 Đã cập nhật bộ nhớ đệm web: screener_cache.json")
    except Exception as e:
        print(f"⚠️ Lỗi lưu cache: {e}")

if __name__ == "__main__":
    main()
